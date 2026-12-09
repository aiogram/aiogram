//! C-10: the compat ledger, `butcher diff` and the due list of `butcher check`.
// clippy.toml's allow-*-in-tests covers #[test] fns only, not the helpers of an integration test crate
#![allow(clippy::unwrap_used)]

use std::path::{Path, PathBuf};

use butcher::cli::{CheckArgs, Cli, Command, DiffArgs, run};
use butcher::diff::{self, Change, Kind, Record};
use butcher::fetch::sha256;
use butcher::ir::{Deprecated, ErrorEntry, Fact, Ir, Prim, TypeRef};
use butcher::ledger::{self, EntityDef, FieldDef, HEADER, Ledger, RemovedEntity, RemovedField};
use butcher::manifest::Manifest;
use clap::Parser;
use toml::value::Date;

const FIXTURES: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures");
const ROOT: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../..");

fn scratch(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("butcher-ledger-{name}-{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(dir.join("overlay")).unwrap();
    dir
}

fn fixture() -> Ir {
    Ir::load(&Path::new(FIXTURES).join("ir.json")).unwrap()
}

fn date(year: u16, month: u8, day: u8) -> Date {
    Date { year, month, day }
}

fn read(path: &Path) -> String {
    std::fs::read_to_string(path).unwrap()
}

/// Writes a snapshot directory (`ir.json` + the fixture manifest).
fn snapshot(dir: &Path, ir: &Ir) -> PathBuf {
    std::fs::create_dir_all(dir).unwrap();
    ir.write(&dir.join("ir.json")).unwrap();
    std::fs::copy(
        Path::new(FIXTURES).join("manifest.toml"),
        dir.join("manifest.toml"),
    )
    .unwrap();
    dir.to_owned()
}

/// 10.4 -> 10.5 where `Message.from` disappears and nothing else changes.
fn bumped(mut ir: Ir) -> Ir {
    ir.header.api_version = "10.5".to_owned();
    ir.header.api_date = Some("2027-01-15".to_owned());
    let message = ir.types.iter_mut().find(|t| t.name == "Message").unwrap();
    message.fields.retain(|f| f.name != "from");
    ir
}

struct Setup {
    dir: PathBuf,
    args: DiffArgs,
}

fn setup(name: &str, new: &Ir) -> Setup {
    let dir = scratch(name);
    let old = snapshot(&dir.join("old"), &fixture());
    let new = snapshot(&dir.join("new"), new);
    std::fs::write(dir.join("ledger.toml"), HEADER).unwrap();
    std::fs::copy(
        Path::new(ROOT).join("aiogram/_migration/registry.toml"),
        dir.join("registry.toml"),
    )
    .unwrap();
    let args = DiffArgs {
        old,
        new,
        removed_on: None,
        ledger: dir.join("ledger.toml"),
        overlay: dir.join("overlay"),
        registry: dir.join("registry.toml"),
        out: dir.join("out"),
    };
    Setup { dir, args }
}

#[test]
fn ledger_committed_file_is_the_empty_header() {
    let path = Path::new(ROOT).join("butcher/ledger.toml");
    assert_eq!(read(&path), HEADER);
    let ledger = Ledger::load(&path).unwrap();
    assert!(ledger.is_empty());
    assert_eq!(ledger.to_toml().unwrap(), HEADER);
}

#[test]
fn ledger_diff_of_one_removed_field() {
    let Setup { dir, args } = setup("one-field", &bumped(fixture()));
    let registry_before = read(&args.registry);
    let first = diff::next_id(&registry_before).unwrap();
    run(Command::Diff(args.clone())).unwrap();

    // exactly one removed_field entry, with the old definition
    let ledger = Ledger::load(&args.ledger).unwrap();
    assert!(ledger.removed_entity.is_empty());
    let [entry] = ledger.removed_field.as_slice() else {
        panic!("{ledger:?}")
    };
    assert_eq!(entry.label(), "Message.from");
    assert_eq!(
        (entry.removed_in.as_str(), entry.removed_on),
        ("10.5", date(2027, 1, 15))
    );
    let old_field = fixture().types[0]
        .fields
        .iter()
        .find(|f| f.name == "from")
        .cloned()
        .unwrap();
    assert_eq!(entry.definition, FieldDef::Field(old_field));
    assert!(ledger.check(&bumped(fixture())).is_empty());

    // exactly one changelog line
    let changelog = read(&dir.join("out/CHANGES.misc.rst"));
    assert_eq!(changelog.lines().count(), 1, "{changelog}");
    assert!(changelog.contains("``Message.from`` was removed from Bot API 10.5"));

    // exactly one registry record, appended in the api-ledger block; the registry test validates its keys
    let registry = read(&args.registry);
    let added = registry.strip_prefix(registry_before.as_str()).unwrap();
    assert_eq!(added.matches("[[entry]]").count(), 1, "{added}");
    assert!(added.contains(&format!("id = \"AG{first}\"")));
    assert!(added.contains("title = \"Bot API Message.from removed in 10.5\""));
    assert!(added.contains("fields = [\"from\"]"));
    assert!(added.contains("area = \"types\""));
    let parsed: toml::Table = toml::from_str(&registry).unwrap();
    assert!(parsed["entry"].as_array().unwrap().len() > 1);

    // the change list and the manifest digest
    let changes: serde_json::Value =
        serde_json::from_str(&read(&dir.join("out/changes.json"))).unwrap();
    assert_eq!(
        changes["changes"],
        serde_json::json!([{"change": "removed", "path": "types.Message.fields.from"}])
    );
    let manifest = Manifest::load(&args.new.join("manifest.toml")).unwrap();
    assert_eq!(
        manifest.ledger_sha256,
        Some(sha256(read(&args.ledger).as_bytes()))
    );
    assert!(
        read(&dir.join("out/pr-body.md")).contains(&format!("- AG{first}: Bot API Message.from"))
    );

    // a re-run adds nothing and writes the same drafts
    let ledger_text = read(&args.ledger);
    let body = read(&dir.join("out/pr-body.md"));
    run(Command::Diff(args.clone())).unwrap();
    assert_eq!(read(&args.ledger), ledger_text);
    assert_eq!(read(&args.registry), registry);
    assert_eq!(read(&dir.join("out/CHANGES.misc.rst")), changelog);
    assert_eq!(read(&dir.join("out/pr-body.md")), body);
    // a registry that lost the record (a failed write, a revert) gets it back with the ledger already updated
    std::fs::write(&args.registry, &registry_before).unwrap();
    run(Command::Diff(args.clone())).unwrap();
    assert_eq!(read(&args.registry), registry);
}

#[test]
fn ledger_apply_marks_the_node_deprecated() {
    let old = fixture();
    let mut new = bumped(fixture());
    new.methods.retain(|m| m.name != "getMe");
    new.unions.retain(|u| u.name != "MessageOrigin");
    new.enums.retain(|e| e.name != "ChatType");
    new.types.retain(|t| t.name != "ChatPermissions");
    let send = new
        .methods
        .iter_mut()
        .find(|m| m.name == "sendMessage")
        .unwrap();
    let param = send.params.pop().unwrap();
    let mut ledger = diff::removals(&old, &new, date(2027, 1, 15));
    assert_eq!(ledger.removed_entity.len(), 4);
    assert_eq!(ledger.removed_field.len(), 2);
    ledger.removed_field[0].replacement = Some("from_user".to_owned());
    assert!(ledger.check(&new).is_empty(), "{:?}", ledger.check(&new));

    let mut ir = new.clone();
    ledger::apply(&mut ir, &ledger).unwrap();
    let dep = |replacement: Option<&str>| {
        Some(Deprecated {
            removed_in: "10.5".to_owned(),
            removed_on: "2027-01-15".to_owned(),
            replacement: replacement.map(str::to_owned),
        })
    };
    let message = ir.types.iter().find(|t| t.name == "Message").unwrap();
    let from = message.fields.last().unwrap();
    // the replacement is the entry's
    assert_eq!(ledger.removed_field[0].label(), "Message.from");
    assert_eq!(
        (from.name.as_str(), &from.deprecated),
        ("from", &dep(Some("from_user")))
    );
    let send = ir.methods.iter().find(|m| m.name == "sendMessage").unwrap();
    assert_eq!(send.params.last().unwrap().name, param.name);
    assert_eq!(send.params.last().unwrap().deprecated, dep(None));
    assert_eq!(ir.methods.last().unwrap().deprecated, dep(None));
    assert_eq!(ir.unions.last().unwrap().deprecated, dep(None));
    assert_eq!(ir.enums.last().unwrap().deprecated, dep(None));
    assert_eq!(ir.types.last().unwrap().name, "ChatPermissions");
    assert_eq!(ir.types.last().unwrap().deprecated, dep(None));
    // deprecated nodes serialize, and an IR without them is unchanged on disk
    assert!(ir.to_json().unwrap().contains("\"deprecated\""));
    assert!(!new.to_json().unwrap().contains("\"deprecated\""));

    // the ledger round-trips through TOML, sorted
    let text = ledger.to_toml().unwrap();
    assert!(text.starts_with(HEADER));
    let path = scratch("roundtrip").join("ledger.toml");
    std::fs::write(&path, &text).unwrap();
    let back = Ledger::load(&path).unwrap();
    assert_eq!(back.to_toml().unwrap(), text);
    assert_eq!(back.removed_field.len(), 2);

    // a field removed before its entity goes into the entity's stored definition
    let mut gone = new.clone();
    gone.types.retain(|t| t.name != "Message");
    let mut both = ledger.clone();
    both.removed_entity
        .extend(diff::removals(&new, &gone, date(2028, 1, 1)).removed_entity);
    assert!(both.check(&gone).is_empty(), "{:?}", both.check(&gone));
    let mut ir = gone.clone();
    ledger::apply(&mut ir, &both).unwrap();
    let message = ir.types.iter().find(|t| t.name == "Message").unwrap();
    assert_eq!(message.deprecated.as_ref().unwrap().removed_in, "10.5");
    assert!(
        message
            .fields
            .iter()
            .any(|f| f.name == "from" && f.deprecated.is_some())
    );
}

#[test]
fn ledger_due_truth_table() {
    let on = date(2027, 3, 1);
    let cases = [
        // (today, current major, due)
        (date(2028, 3, 1), 12, true),
        (date(2028, 2, 29), 12, false),
        (date(2028, 3, 1), 11, false),
        (date(2028, 2, 29), 11, false),
    ];
    for (today, current, due) in cases {
        assert_eq!(
            ledger::is_due("10.5", on, current, today),
            due,
            "{today} {current}"
        );
    }
    // Feb 29 + 12 months is Feb 28
    assert!(ledger::is_due(
        "10.0",
        date(2028, 2, 29),
        12,
        date(2029, 2, 28)
    ));
    assert!(!ledger::is_due(
        "10.0",
        date(2028, 2, 29),
        12,
        date(2029, 2, 27)
    ));
    // an unparsable version is never due
    assert!(!ledger::is_due("ten", on, 99, date(2099, 1, 1)));

    let entries = diff::removals(&fixture(), &bumped(fixture()), on);
    let mut ledger = entries.clone();
    ledger.removed_entity.push(RemovedEntity {
        entity: "Gone".to_owned(),
        removed_in: "11.0".to_owned(),
        removed_on: on,
        definition: EntityDef::Enum(fixture().enums[0].clone()),
    });
    assert_eq!(
        ledger.due("12.0", date(2028, 3, 1)).unwrap(),
        ["Message.from"]
    );
    assert_eq!(
        ledger.due("13.1", date(2028, 3, 1)).unwrap(),
        ["Message.from", "Gone"]
    );
    assert!(
        ledger
            .due("12", date(2028, 3, 1))
            .unwrap_err()
            .contains("`12` is not a Bot API version")
    );
    assert_eq!(ledger::major("10.12"), Ok(10));
    assert!(ledger::major("10.x").is_err());
}

#[test]
fn ledger_loader_rejects_unknown_keys() {
    let dir = scratch("loader");
    let path = dir.join("ledger.toml");
    let base = "[[removed_entity]]\nentity = \"ChatType\"\nremoved_in = \"10.5\"\nremoved_on = 2027-01-15\n";
    let cases = [
        (
            "drop_after = \"11.0\"\n[removed_entity.definition.enum]\nname = \"ChatType\"\nvalues = { value = [] }\n",
            "removed_entity[0].drop_after",
        ),
        (
            "[removed_entity.definition.thing]\nname = \"ChatType\"\n",
            "removed_entity[0].definition",
        ),
        (
            "[removed_entity.definition.enum]\nname = \"ChatType\"\nvalues = { value = [] }\nkeep_position = 1\n",
            "removed_entity[0].definition.enum.keep_position",
        ),
    ];
    for (tail, at) in cases {
        std::fs::write(&path, format!("{base}{tail}")).unwrap();
        let message = Ledger::load(&path).unwrap_err().to_string();
        assert!(message.contains(&format!(": {at}: ")), "{message}");
    }
    std::fs::write(
        &path,
        "[[removed_field]]\nentity = \"Message\"\nremoved_on = 2027-01-15T10:00:00Z\n",
    )
    .unwrap();
    assert!(Ledger::load(&path).is_err());
    std::fs::write(&path, "[[removed_field]\n").unwrap();
    assert!(Ledger::load(&path).is_err());
}

#[test]
fn ledger_check_reports_bad_references() {
    let ir = bumped(fixture());
    let on = date(2027, 1, 15);
    let field = fixture().types[0]
        .fields
        .iter()
        .find(|f| f.name == "from")
        .cloned()
        .unwrap();
    let param = fixture().methods[0].params[0].clone();
    let entry = |entity: &str, name: &str, definition: FieldDef| RemovedField {
        entity: entity.to_owned(),
        field: name.to_owned(),
        removed_in: "10.5".to_owned(),
        removed_on: on,
        replacement: None,
        definition,
    };
    let enum_ = fixture().enums[0].clone();
    let ledger = Ledger {
        removed_field: vec![
            entry("Message", "from", FieldDef::Field(field.clone())),
            entry("Message", "from", FieldDef::Field(field.clone())),
            entry("Message", "sender", FieldDef::Field(field.clone())),
            entry(
                "Message",
                "entities",
                FieldDef::Field(
                    ir.types[0]
                        .fields
                        .iter()
                        .find(|f| f.name == "entities")
                        .cloned()
                        .unwrap(),
                ),
            ),
            entry("Nowhere", "from", FieldDef::Field(field.clone())),
            entry("sendNothing", &param.name, FieldDef::Param(param.clone())),
            entry("sendMessage", &param.name, FieldDef::Param(param.clone())),
            RemovedField {
                removed_in: "11".to_owned(),
                ..entry("Message", "x", FieldDef::Field(ir::field("x")))
            },
        ],
        removed_entity: vec![
            RemovedEntity {
                entity: "ChatType".to_owned(),
                removed_in: "10.5".to_owned(),
                removed_on: on,
                definition: EntityDef::Enum(enum_.clone()),
            },
            RemovedEntity {
                entity: "Gone".to_owned(),
                removed_in: "v10".to_owned(),
                removed_on: on,
                definition: EntityDef::Union(fixture().unions[0].clone()),
            },
            RemovedEntity {
                entity: "Gone".to_owned(),
                removed_in: "10.5".to_owned(),
                removed_on: on,
                definition: EntityDef::Union(fixture().unions[0].clone()),
            },
        ],
    };
    let errors = ledger.check(&ir);
    let expected = [
        "removed_entity[0] (ChatType): `ChatType` is in the IR again; delete the entry (R28)",
        "removed_entity[1] (Gone): `v10` is not a Bot API version `X.Y`",
        "removed_entity[1] (Gone): definition is `MessageOrigin`",
        "removed_entity[2] (Gone): definition is `MessageOrigin`",
        "removed_entity[2] (Gone): duplicate entry",
        "removed_field[1] (Message.from): duplicate entry",
        "removed_field[1] (Message.from): `Message.from` is in the IR again; delete the entry (R28)",
        "removed_field[2] (Message.sender): definition is `from`",
        "removed_field[3] (Message.entities): `Message.entities` is in the IR again; delete the entry (R28)",
        "removed_field[4] (Nowhere.from): no type `Nowhere`",
        "removed_field[5] (sendNothing.",
        "removed_field[6] (sendMessage.",
        "removed_field[7] (Message.x): `11` is not a Bot API version `X.Y`",
    ];
    for (line, want) in errors.iter().zip(expected) {
        assert!(line.starts_with(want), "{line}\n  want {want}");
    }
    assert_eq!(errors.len(), expected.len(), "{errors:#?}");
    assert!(errors[10].ends_with("no method `sendNothing`"));
    assert!(errors[11].ends_with("is in the IR again; delete the entry (R28)"));

    let broken = Ledger {
        removed_field: vec![entry("Nowhere", "from", FieldDef::Field(field))],
        ..Ledger::default()
    };
    let mut copy = ir.clone();
    assert_eq!(
        ledger::apply(&mut copy, &broken).unwrap_err(),
        "Nowhere.from: no type `Nowhere`"
    );
    let back = Ledger {
        removed_entity: vec![RemovedEntity {
            entity: "ChatType".to_owned(),
            removed_in: "10.5".to_owned(),
            removed_on: on,
            definition: EntityDef::Enum(enum_),
        }],
        ..Ledger::default()
    };
    assert!(
        ledger::apply(&mut copy, &back)
            .unwrap_err()
            .contains("in the IR again")
    );
}

mod ir {
    use super::*;

    /// A bare string field.
    pub fn field(name: &str) -> butcher::ir::Field {
        butcher::ir::Field {
            name: name.to_owned(),
            doc: String::new(),
            ty: Fact::explicit(TypeRef::Prim(Prim::String)),
            request: None,
            response: None,
            values: None,
            constraints: Vec::new(),
            deprecated: None,
        }
    }
}

#[test]
fn ledger_diff_change_list() {
    let old = fixture();
    let mut new = fixture();
    new.header.api_version = "10.5".to_owned();
    let message = new.types.iter_mut().find(|t| t.name == "Message").unwrap();
    message.direction.value = butcher::ir::Direction::Both;
    message.fields.push(ir::field("added"));
    let text = message
        .fields
        .iter_mut()
        .find(|f| f.name == "entities")
        .unwrap();
    text.ty = Fact::explicit(TypeRef::Prim(Prim::Int));
    text.request = Some(text.response.clone().unwrap());
    let from = message
        .fields
        .iter_mut()
        .find(|f| f.name == "from")
        .unwrap();
    from.response.as_mut().unwrap().required.value = true;
    from.values = Some(Fact::explicit(vec![serde_json::json!("x")]));
    let send = new
        .methods
        .iter_mut()
        .find(|m| m.name == "sendMessage")
        .unwrap();
    send.returns = Fact::explicit(TypeRef::Prim(Prim::True));
    send.params[0].ty = Fact::explicit(TypeRef::Prim(Prim::Float));
    send.params[0].required.value = !send.params[0].required.value;
    send.params[1].values = Some(Fact::explicit(vec![serde_json::json!(1)]));
    send.params[2].doc = "docs are not compared".to_owned();
    new.enums[0].values.value.push(serde_json::json!("new"));
    new.enums[0].values.value.remove(0);
    new.unions[0].members.value.push("Added".to_owned());
    new.unions[0].members.value.remove(0);
    new.unions[1].other.push(TypeRef::Prim(Prim::String));
    new.types.push(butcher::ir::Type {
        name: "Fresh".to_owned(),
        ..fixture().types[2].clone()
    });
    let first = old.errors[0].clone();
    new.errors.remove(0);
    new.errors.push(ErrorEntry {
        message: "Bad Request: renamed".to_owned(),
        ..first.clone()
    });
    let second = new.errors.remove(0);
    // an unnamed removed message is no rename candidate
    new.errors.retain(|e| e.code != -503);

    let mut names = std::collections::BTreeMap::new();
    names.insert(first.message.clone(), "FIRST".to_owned());
    names.insert(second.message.clone(), "SECOND".to_owned());
    let changes = diff::compare(&old, &new, &names);
    let lines: Vec<String> = changes
        .changes
        .iter()
        .map(|c| format!("{:?} {} {}", c.change, c.path, c.what.join(",")))
        .collect();
    let enum_name = &old.enums[0].name;
    let union_name = &old.unions[0].name;
    let removed_value = old.enums[0].values.value[0].to_string();
    let removed_member = &old.unions[0].members.value[0];
    let p = |i: usize| {
        &old.methods
            .iter()
            .find(|m| m.name == "sendMessage")
            .unwrap()
            .params[i]
            .name
    };
    let want = vec![
        "Added types.Fresh ".to_owned(),
        "Changed types.Message direction".to_owned(),
        "Added types.Message.fields.added ".to_owned(),
        "Changed types.Message.fields.entities type,direction,required".to_owned(),
        "Changed types.Message.fields.from required,values".to_owned(),
        "Changed methods.sendMessage returns".to_owned(),
        format!("Changed methods.sendMessage.params.{} type,required", p(0)),
        format!("Changed methods.sendMessage.params.{} values", p(1)),
        format!("Added enums.{enum_name}.values.\"new\" "),
        format!("Removed enums.{enum_name}.values.{removed_value} "),
        "Added unions.MaybeInaccessibleMessage.other.{\"prim\":\"string\"} ".to_owned(),
        format!("Added unions.{union_name}.members.Added "),
        format!("Removed unions.{union_name}.members.{removed_member} "),
        format!("Added errors.{}.Bad Request: renamed ", first.code),
        // errors are listed by (code, message)
        "Removed errors.-503.Timeout ".to_owned(),
        format!("Removed errors.{}.{} ", first.code, first.message),
        format!("Removed errors.{}.{} ", second.code, second.message),
    ];
    assert_eq!(lines, want);
    let rename = changes.renames.iter().find(|r| r.name == "FIRST").unwrap();
    assert_eq!(rename.candidates, ["Bad Request: renamed"]);

    // names, drafts
    let name = |path: &str| {
        Change {
            change: Kind::Added,
            path: path.to_owned(),
            what: Vec::new(),
        }
        .name()
    };
    assert_eq!(name("types.Message"), "Message");
    assert_eq!(name("types.Message.fields.from"), "Message.from");
    assert_eq!(
        name("errors.400.Bad Request: x"),
        "errors.400.Bad Request: x"
    );
    assert_eq!(name("errors.400"), "errors.400");
    let fresh = diff::removals(&old, &new, date(2027, 1, 15));
    assert!(fresh.is_empty());
    let changelog = diff::changelog(&changes, &fresh);
    let lines: Vec<&str> = changelog.lines().collect();
    assert_eq!(lines.len(), 3, "{changelog}");
    assert_eq!(
        lines[2],
        "Removed from Bot API 10.5: ``ChatType.\"private\"``, ``MessageOrigin.MessageOriginUser``."
    );
    assert!(lines[0].starts_with("Added from Bot API 10.5: ``Fresh``, ``Message.added``"));
    assert!(lines[1].starts_with(
        "Changed in Bot API 10.5: ``Message``, ``Message.entities``, ``Message.from``"
    ));
    let body = diff::pr_body(&changes, &fresh, &[], &["Message.x".to_owned()]);
    assert!(body.contains("- changed `types.Message.fields.entities` (type, direction, required)"));
    assert!(body.contains("## ErrorReason renames"));
    assert!(body.contains("- `FIRST` ("));
    assert!(body.contains(": `Bad Request: renamed`"));
    assert!(
        body.contains("## Back upstream (delete these ledger entries by hand)\n\n- `Message.x`")
    );
    if second.code != first.code {
        assert!(body.contains("no added message with that code"));
    }
}

#[test]
fn ledger_registry_records() {
    let entry = |id: &str| format!("[[entry]]\nid = \"{id}\"\n");
    assert_eq!(diff::next_id(&entry("AG4073")).unwrap(), 4800);
    // ids are read from the parsed entries, whatever their spacing
    let two = format!(
        "{}[[entry]]\nid=\"AG4802\"\n[[entry]]\nid = 4900\n",
        entry("AG4800")
    );
    assert_eq!(diff::next_id(&two).unwrap(), 4803);
    assert!(
        diff::next_id(&entry("AG4999"))
            .unwrap_err()
            .contains("is full")
    );

    let old = fixture();
    let mut new = bumped(fixture());
    new.methods.retain(|m| m.name != "getMe");
    new.types.retain(|t| t.name != "ChatPermissions");
    let message = new.types.iter_mut().find(|t| t.name == "Message").unwrap();
    message.fields.retain(|f| f.name != "entities");
    new.methods[0].params.remove(0);
    let fresh = diff::removals(&old, &new, date(2027, 1, 15));
    let records = diff::records(&fresh, "").unwrap();
    let titles: Vec<(u32, String, &str)> =
        records.iter().map(|r| (r.id, r.title(), r.area)).collect();
    let param = &old.methods[0].params[0].name;
    assert_eq!(
        titles,
        [
            (
                4800,
                "Bot API Message.from, Message.entities removed in 10.5".to_owned(),
                "types"
            ),
            (
                4801,
                format!("Bot API sendMessage.{param} removed in 10.5"),
                "client"
            ),
            (
                4802,
                "Bot API ChatPermissions removed in 10.5".to_owned(),
                "types"
            ),
            (4803, "Bot API getMe removed in 10.5".to_owned(), "client"),
        ]
    );
    let full = "[[entry]]\nid = \"AG4998\"\ntitle = \"x\"\n";
    assert!(diff::records(&fresh, full).unwrap_err().contains("is full"));
    assert!(
        diff::records(&fresh, "[[")
            .unwrap_err()
            .starts_with("registry: ")
    );
    // a title the registry has keeps its id; the rest continue after the highest api-ledger id
    // a hand-written entry with the same title is not the record
    let known = "[[entry]]\nid = \"AG4810\"\nkind = \"api-ledger\"\ntitle = \"Bot API getMe removed in 10.5\"\n\
                 [[entry]]\nid = \"AG4705\"\nkind = \"removal-4.0\"\ntitle = \"Bot API ChatPermissions removed in 10.5\"\n\
                 [[entry]]\nid = \"AG4805\"\nkind = \"api-ledger\"\n";
    let again = diff::records(&fresh, known).unwrap();
    let ids: Vec<(u32, bool)> = again.iter().map(|r| (r.id, r.existing)).collect();
    assert_eq!(
        ids,
        [(4811, false), (4812, false), (4813, false), (4810, true)]
    );
    let changes = diff::compare(&old, &new, &Default::default());
    let body = diff::pr_body(&changes, &fresh, &records, &[]);
    assert!(body.contains("- removed_entity `ChatPermissions`\n- removed_entity `getMe`\n"));
    assert!(body.contains("- AG4803: Bot API getMe removed in 10.5\n"));
    let record = Record {
        id: 4803,
        entity: "getMe".to_owned(),
        fields: Vec::new(),
        removed_in: "10.5".to_owned(),
        area: "client",
        existing: false,
    };
    let text = record.to_toml();
    assert!(text.contains("fields = []\n"));
    assert!(text.contains("suppress = \"aiogram: ignore[AG4803]\"\n"));
    let parsed: toml::Table = toml::from_str(&text).unwrap();
    let entry = &parsed["entry"].as_array().unwrap()[0];
    assert_eq!(entry["decisions"].as_array().unwrap().len(), 3);
    assert_eq!(entry["generated"].as_bool(), Some(true));
}

#[test]
fn ledger_diff_command_edges() {
    // a removed entity whose definition holds a JSON null cannot be stored in TOML
    let mut new = bumped(fixture());
    new.types.retain(|t| t.name != "InputMediaPhoto");
    let Setup { args, .. } = setup("null", &new);
    let message = run(Command::Diff(args.clone())).unwrap_err();
    assert!(message.starts_with("encode: ledger: "), "{message}");

    // no api_date: --removed-on is required, and wins over the header
    let mut new = bumped(fixture());
    new.header.api_date = None;
    let Setup { dir, mut args } = setup("no-date", &new);
    let message = run(Command::Diff(args.clone())).unwrap_err();
    assert!(
        message.contains("no api_date in the header; pass --removed-on"),
        "{message}"
    );
    args.removed_on = Some(date(2027, 2, 2));
    run(Command::Diff(args.clone())).unwrap();
    let ledger = Ledger::load(&args.ledger).unwrap();
    assert_eq!(ledger.removed_field[0].removed_on, date(2027, 2, 2));

    // an entry back upstream is reported in the PR body, and check fails until it is deleted (R28)
    args.new = snapshot(&dir.join("again"), &fixture());
    run(Command::Diff(args.clone())).unwrap();
    assert!(read(&args.out.join("pr-body.md")).contains("- `Message.from`"));
    assert!(
        !Ledger::load(&args.ledger)
            .unwrap()
            .check(&fixture())
            .is_empty()
    );

    // nothing removed: the registry is not even read, nothing is written to the ledger
    let Setup { mut args, .. } = setup("same", &fixture());
    args.registry = args.out.join("missing.toml");
    run(Command::Diff(args.clone())).unwrap();
    assert_eq!(read(&args.ledger), HEADER);
    assert!(!args.registry.exists());
    assert_eq!(read(&args.out.join("CHANGES.misc.rst")), "");

    // a full api-ledger block
    let Setup { args, .. } = setup("full", &bumped(fixture()));
    std::fs::write(&args.registry, "[[entry]]\nid = \"AG4999\"\n").unwrap();
    let message = run(Command::Diff(args)).unwrap_err();
    assert!(message.contains("is full"), "{message}");
}

#[test]
fn ledger_check_command() {
    let dir = scratch("check");
    let snapshots = dir.join("snapshots");
    let mut ir = fixture();
    ir.header.api_version = "12.1".to_owned();
    snapshot(&snapshots.join("12.1"), &ir);
    let mut ledger = diff::removals(&fixture(), &bumped(fixture()), date(2027, 1, 15));
    ledger.removed_field[0].removed_in = "10.5".to_owned();
    let path = dir.join("ledger.toml");
    // `from` is back in this IR: drop it from the snapshot so the entry is valid
    let message = ir.types.iter_mut().find(|t| t.name == "Message").unwrap();
    message.fields.retain(|f| f.name != "from");
    ir.write(&snapshots.join("12.1/ir.json")).unwrap();
    ledger.write(&path).unwrap();
    let args = CheckArgs {
        ledger: path.clone(),
        snapshots: snapshots.clone(),
        today: Some(date(2028, 1, 15)),
        out: dir.join("out"),
    };
    run(Command::Check(args.clone())).unwrap();
    let draft = read(&dir.join("out/CHANGES.removal.rst"));
    assert_eq!(draft.lines().count(), 1);
    assert!(draft.starts_with("Removed ``Message.from``"));

    // not yet due: no draft; the default clock runs
    std::fs::remove_dir_all(dir.join("out")).unwrap();
    run(Command::Check(CheckArgs {
        today: Some(date(2028, 1, 14)),
        ..args.clone()
    }))
    .unwrap();
    assert!(!dir.join("out").exists());
    let parsed =
        Cli::try_parse_from(["butcher", "check", "--ledger", path.to_str().unwrap()]).unwrap();
    let Command::Check(defaults) = parsed.command else {
        panic!()
    };
    assert_eq!(defaults.today, None);
    run(Command::Check(CheckArgs {
        today: None,
        out: dir.join("never"),
        ..args.clone()
    }))
    .unwrap();

    // an invalid ledger, no snapshot, a snapshot version that is not X.Y
    let message = run(Command::Check(CheckArgs {
        snapshots: dir.join("missing"),
        ..args.clone()
    }))
    .unwrap_err();
    assert!(message.contains("no snapshot under"), "{message}");
    ir.types[0]
        .fields
        .push(ledger.removed_field[0].clone().into_field());
    ir.write(&snapshots.join("12.1/ir.json")).unwrap();
    let message = run(Command::Check(args.clone())).unwrap_err();
    assert!(
        message.contains("`Message.from` is in the IR again"),
        "{message}"
    );
    ir.types[0].fields.pop();
    ir.header.api_version = "twelve".to_owned();
    ir.write(&snapshots.join("12.1/ir.json")).unwrap();
    let message = run(Command::Check(args)).unwrap_err();
    assert!(
        message.contains("`twelve` is not a Bot API version"),
        "{message}"
    );

    // dates on the command line
    for bad in ["2027-13-01", "2027-01-01T00:00:00Z", "soon"] {
        let parsed = Cli::try_parse_from(["butcher", "check", "--today", bad]);
        assert!(parsed.is_err(), "{bad}");
    }
    let parsed =
        Cli::try_parse_from(["butcher", "diff", "a", "b", "--removed-on", "2027-01-15"]).unwrap();
    let Command::Diff(args) = parsed.command else {
        panic!()
    };
    assert_eq!(args.removed_on, Some(date(2027, 1, 15)));
}

trait IntoField {
    fn into_field(self) -> butcher::ir::Field;
}

impl IntoField for RemovedField {
    fn into_field(self) -> butcher::ir::Field {
        match self.definition {
            FieldDef::Field(f) => f,
            FieldDef::Param(_) => unreachable!(),
        }
    }
}

#[test]
fn ledger_diff_kind_change_is_not_a_removal() {
    let old = fixture();
    let mut new = fixture();
    // ChatPermissions becomes a union, getMe an enum (names only matter)
    let ty = new
        .types
        .iter()
        .position(|t| t.name == "ChatPermissions")
        .unwrap();
    new.types.remove(ty);
    new.unions.push(butcher::ir::Union {
        name: "ChatPermissions".to_owned(),
        ..fixture().unions[0].clone()
    });
    new.methods.retain(|m| m.name != "getMe");
    new.enums.push(butcher::ir::Enum {
        name: "getMe".to_owned(),
        ..fixture().enums[0].clone()
    });
    let union = new
        .unions
        .iter()
        .position(|u| u.name == "MessageOrigin")
        .unwrap();
    new.unions.remove(union);
    new.types.push(butcher::ir::Type {
        name: "MessageOrigin".to_owned(),
        ..fixture().types[2].clone()
    });
    let enum_ = new
        .enums
        .iter()
        .position(|e| e.name == "DiceValue")
        .unwrap();
    new.enums.remove(enum_);
    new.methods.push(butcher::ir::Method {
        name: "DiceValue".to_owned(),
        ..fixture().methods[2].clone()
    });
    assert!(diff::removals(&old, &new, date(2027, 1, 15)).is_empty());
    // and the change list says so in one change each
    let changes = diff::compare(&old, &new, &Default::default());
    let kinds: Vec<String> = changes
        .changes
        .iter()
        .filter(|c| c.what == ["kind"])
        .map(|c| format!("{:?} {}", c.change, c.path))
        .collect();
    assert_eq!(
        kinds,
        [
            "Changed types.MessageOrigin",
            "Changed methods.DiceValue",
            "Changed enums.getMe",
            "Changed unions.ChatPermissions",
        ]
    );
    assert!(!changes.changes.iter().any(|c| c.change == Kind::Removed));

    // a name dropped from two kinds and added in one is not folded: every change stays listed
    let mut old = old;
    old.enums.push(butcher::ir::Enum {
        name: "ChatPermissions".to_owned(),
        ..fixture().enums[0].clone()
    });
    let changes = diff::compare(&old, &new, &Default::default());
    let lines: Vec<String> = changes
        .changes
        .iter()
        .filter(|c| c.path.ends_with(".ChatPermissions"))
        .map(|c| format!("{:?} {}", c.change, c.path))
        .collect();
    assert_eq!(
        lines,
        [
            "Removed types.ChatPermissions",
            "Removed enums.ChatPermissions",
            "Added unions.ChatPermissions",
        ]
    );
}
