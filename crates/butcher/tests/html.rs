// clippy.toml's allow-*-in-tests covers #[test] fns only, not the helpers of an integration test crate
#![allow(clippy::unwrap_used, clippy::panic)]

//! HTML adapter (plan C-03) on hand-written excerpts: `fixtures/html/page.html` has one entity per rule, so each
//! rule's test asserts the rule id it records, and removing the rule fails it. All tests live in `mod html`, so
//! `cargo test -p butcher html` selects them.

mod html {
    use std::collections::BTreeMap;
    use std::path::Path;

    use butcher::ir::{Direction, Field, Ir, Method, Prim, Provenance, TypeRef};
    use butcher::sources::html::{Page, UPCOMING, mentions_unix_time, parse, plain};
    use serde_json::json;

    const DIR: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/html/");

    fn read(name: &str) -> String {
        std::fs::read_to_string(format!("{DIR}{name}")).unwrap()
    }

    fn pins() -> BTreeMap<String, TypeRef> {
        BTreeMap::from([(
            "getChatMenuButton".to_owned(),
            TypeRef::Ref("Widget".to_owned()),
        )])
    }

    fn page(text: &str) -> Page<'_> {
        Page {
            path: Path::new("page.html"),
            text,
        }
    }

    fn main_only() -> Ir {
        parse(page(&read("page.html")), None, &pins()).unwrap()
    }

    fn with_preview() -> Ir {
        let preview = read("preview.html");
        let preview = Page {
            path: Path::new("preview.html"),
            text: &preview,
        };
        parse(page(&read("page.html")), Some(preview), &pins()).unwrap()
    }

    /// A page with a valid release heading and `body` after it.
    fn wrap(body: &str) -> String {
        format!(
            r##"<h3><a class="anchor" name="recent-changes"></a>Recent changes</h3>
<h4><a class="anchor" name="d"></a>November 22, 2026</h4><p>Bot API 10.5</p>
<h3><a class="anchor" name="s"></a>Section</h3>{body}"##
        )
    }

    fn table(header: &str, rows: &[&str]) -> String {
        let cells = |row: &str, tag: &str| -> String {
            row.split('|')
                .map(|c| format!("<{tag}>{c}</{tag}>"))
                .collect()
        };
        let body: String = rows
            .iter()
            .map(|r| format!("<tr>{}</tr>", cells(r, "td")))
            .collect();
        format!(
            "<table><thead><tr>{}</tr></thead><tbody>{body}</tbody></table>",
            cells(header, "th")
        )
    }

    fn entity(name: &str, doc: &str, table: &str) -> String {
        format!(r#"<h4><a class="anchor" name="{name}"></a>{name}</h4><p>{doc}</p>{table}"#)
    }

    fn errors(text: &str) -> Vec<String> {
        match parse(page(text), None, &BTreeMap::new()) {
            Ok(_) => panic!("parsed"),
            Err(errors) => errors.iter().map(ToString::to_string).collect(),
        }
    }

    fn field<'a>(ir: &'a Ir, ty: &str, name: &str) -> &'a Field {
        let t = ir.types.iter().find(|t| t.name == ty).unwrap();
        t.fields.iter().find(|f| f.name == name).unwrap()
    }

    fn method<'a>(ir: &'a Ir, name: &str) -> &'a Method {
        ir.methods.iter().find(|m| m.name == name).unwrap()
    }

    fn rule(by: &Provenance) -> &str {
        match by {
            Provenance::Heuristic(rule) => rule,
            Provenance::Explicit => "explicit",
            Provenance::Overlay { key, .. } => key,
        }
    }

    fn r(name: &str) -> TypeRef {
        TypeRef::Ref(name.to_owned())
    }

    fn array(item: TypeRef) -> TypeRef {
        TypeRef::Array(Box::new(item))
    }

    #[test]
    fn golden_output_is_byte_identical() {
        let first = with_preview().to_json().unwrap();
        assert_eq!(first, with_preview().to_json().unwrap());
        let path = format!("{DIR}ir.html.json");
        if std::env::var_os("BUTCHER_BLESS").is_some() {
            std::fs::write(&path, &first).unwrap();
        }
        assert_eq!(first, std::fs::read_to_string(&path).unwrap());
        assert_eq!(Ir::load(Path::new(&path)).unwrap(), with_preview());
    }

    #[test]
    fn header() {
        let ir = main_only();
        assert_eq!(ir.header.api_version, "10.5");
        assert_eq!(ir.header.api_date.as_deref(), Some("2026-11-22"));
        assert!(!ir.header.preview && !ir.header.html_only);
        assert!(with_preview().header.preview);
    }

    #[test]
    fn entities_sections_and_order() {
        let ir = main_only();
        let names = |v: Vec<&str>| v.join(" ");
        let types: Vec<&str> = ir.types.iter().map(|t| t.name.as_str()).collect();
        assert_eq!(
            names(types),
            "Update User Message PhotoSize MessageOriginUser MessageOriginChannel InputFile InputMedia Widget Sticker"
        );
        let methods: Vec<&str> = ir.methods.iter().map(|m| m.name.as_str()).collect();
        assert_eq!(
            methods[..3],
            ["getUpdates", "sendMessage", "editMessageText"]
        );
        assert_eq!(ir.types[0].section.as_deref(), Some("Getting updates"));
        assert_eq!(ir.types[1].section.as_deref(), Some("Available types"));
        assert_eq!(
            method(&ir, "sendMessage").section.as_deref(),
            Some("Available methods")
        );
        // the multi-word h4 ends getUpdates: its paragraph is not in the doc
        assert!(!method(&ir, "getUpdates").doc.contains("multi-word"));
        assert!(!ir.types[0].doc.contains("blog_image_wrap"));
    }

    #[test]
    fn docs_are_source_html() {
        let ir = main_only();
        let update = &ir.types[0];
        assert!(
            update
                .doc
                .starts_with(r##"<p>This <a href="#available-types">object</a>"##)
        );
        assert_eq!(
            field(&ir, "Update", "message").doc,
            "<em>Optional</em>. New incoming message of any kind - text, photo, sticker, etc."
        );
        let get_updates = method(&ir, "getUpdates");
        assert!(
            get_updates.doc.contains("<blockquote>"),
            "{}",
            get_updates.doc
        );
    }

    #[test]
    fn requiredness() {
        let ir = main_only();
        let required = |ty, name| {
            let f = field(&ir, ty, name);
            f.request
                .as_ref()
                .or(f.response.as_ref())
                .unwrap()
                .required
                .clone()
        };
        assert!(required("Update", "update_id").value);
        assert!(!required("Update", "message").value);
        assert_eq!(required("Update", "message").by, Provenance::Explicit);
        let send = method(&ir, "sendMessage");
        assert!(send.params[0].required.value && !send.params[1].required.value);
        assert_eq!(send.params[0].required.by, Provenance::Explicit);
    }

    #[test]
    fn type_rules() {
        let ir = main_only();
        let ty = |t, f| {
            let field = field(&ir, t, f);
            (field.ty.value.clone(), rule(&field.ty.by).to_owned())
        };
        let prim = |p| (TypeRef::Prim(p), "explicit".to_owned());
        let prim_rule = |p, rule: &str| (TypeRef::Prim(p), rule.to_owned());
        assert_eq!(ty("Update", "update_id"), prim(Prim::Int));
        assert_eq!(ty("User", "is_bot"), prim(Prim::Bool));
        assert_eq!(ty("User", "first_name"), prim(Prim::String));
        assert_eq!(ty("User", "rating"), prim(Prim::Float));
        assert_eq!(ty("User", "has_main_web_app"), prim(Prim::True));
        assert_eq!(ty("Message", "from"), (r("User"), "type.ref".to_owned()));
        assert_eq!(
            ty("Message", "photo"),
            (array(r("PhotoSize")), "type.array".to_owned())
        );
        assert_eq!(
            ty("Message", "keyboard"),
            (array(array(r("User"))), "type.array".to_owned())
        );
        let media = TypeRef::Union(vec![r("InputFile"), TypeRef::Prim(Prim::String)]);
        assert_eq!(ty("InputMedia", "media"), (media, "type.union".to_owned()));
        let targets = TypeRef::Union(vec![r("User"), r("PhotoSize"), r("Message")]);
        assert_eq!(
            ty("InputMedia", "targets"),
            (targets, "type.list".to_owned())
        );
        assert_eq!(
            ty("User", "latitude"),
            prim_rule(Prim::Float, "type.number")
        );
        assert_eq!(
            ty("Message", "album"),
            (array(r("Message")), "type.messages".to_owned())
        );
        let history = TypeRef::Union(vec![TypeRef::Prim(Prim::Int), array(r("Message"))]);
        assert_eq!(
            ty("Message", "history"),
            (history, "type.messages".to_owned())
        );
        let chat_id = &method(&ir, "sendMessage").params[0].ty;
        assert_eq!(rule(&chat_id.by), "type.union");
    }

    #[test]
    fn return_rules() {
        let ir = main_only();
        let message_or_true = TypeRef::Union(vec![r("Message"), TypeRef::Prim(Prim::True)]);
        let cases = [
            ("editMessageText", message_or_true.clone(), "returns.r01"),
            ("editMessageCaption", message_or_true, "returns.r02"),
            ("stopPoll", r("Message"), "returns.r03"),
            ("sendMediaGroup", array(r("Message")), "returns.r04"),
            ("copyMessage", r("PhotoSize"), "returns.r05"),
            ("getUserList", array(r("User")), "returns.r06"),
            ("getUpdates", array(r("Update")), "returns.r06"),
            ("getPhotos", array(r("PhotoSize")), "returns.r07"),
            ("getMyCommands", array(r("User")), "returns.r08"),
            ("getMe", r("User"), "returns.r09"),
            ("deleteWebhook", TypeRef::Prim(Prim::True), "returns.r10"),
            (
                "getChatMemberCount",
                TypeRef::Prim(Prim::Int),
                "returns.r10",
            ),
            ("uploadStickerFile", r("PhotoSize"), "returns.r11"),
            ("forwardMessage", r("Message"), "returns.r12"),
            ("sendMessage", r("Message"), "returns.r12"),
            ("revokeChatInviteLink", r("PhotoSize"), "returns.r13"),
            ("getGifts", r("Update"), "returns.r14"),
        ];
        for (name, value, id) in cases {
            let returns = &method(&ir, name).returns;
            assert_eq!(
                (name, &returns.value, rule(&returns.by)),
                (name, &value, id)
            );
        }
    }

    #[test]
    fn return_pin_is_used_only_without_a_match() {
        let ir = main_only();
        let pinned = &method(&ir, "getChatMenuButton").returns;
        assert_eq!(pinned.value, r("Widget"));
        let overlay = Provenance::Overlay {
            file: "heuristics.toml".to_owned(),
            key: "returns.getChatMenuButton".to_owned(),
        };
        assert_eq!(pinned.by, overlay);
        // a matching method keeps its regex result even when pinned
        let mut pins = pins();
        pins.insert("getMe".to_owned(), r("Widget"));
        let ir = parse(page(&read("page.html")), None, &pins).unwrap();
        assert_eq!(method(&ir, "getMe").returns.value, r("User"));
    }

    #[test]
    fn const_rules() {
        let ir = main_only();
        let constant = |t, f| {
            let field = field(&ir, t, f);
            let c = field.response.as_ref().unwrap().constant.clone().unwrap();
            (c.value, rule(&c.by).to_owned())
        };
        assert_eq!(
            constant("MessageOriginChannel", "type"),
            (json!("channel"), "const.c01".to_owned())
        );
        assert_eq!(
            constant("MessageOriginChannel", "scope"),
            (json!("chat_admins"), "const.c02".to_owned())
        );
        assert_eq!(
            constant("MessageOriginUser", "type"),
            (json!("user"), "const.c03".to_owned())
        );
        assert_eq!(
            constant("MessageOriginUser", "kind"),
            (json!("user"), "const.c03".to_owned())
        );
        assert!(
            field(&ir, "Message", "date")
                .response
                .as_ref()
                .unwrap()
                .constant
                .is_none()
        );
        let sender = method(&ir, "sendMessage").params[2]
            .constant
            .clone()
            .unwrap();
        assert_eq!(
            (sender.value, rule(&sender.by)),
            (json!("bot"), "const.c01")
        );
    }

    #[test]
    fn subtypes_rule() {
        let ir = main_only();
        assert_eq!(ir.unions.len(), 1);
        let origin = &ir.unions[0];
        assert_eq!(origin.name, "MessageOrigin");
        assert_eq!(
            origin.members.value,
            ["MessageOriginUser", "MessageOriginChannel"]
        );
        assert_eq!(rule(&origin.members.by), "subtypes.list");
        assert_eq!(origin.section.as_deref(), Some("Available types"));
        // a list of things that are not types keeps a fieldless type a type
        let input_file = ir.types.iter().find(|t| t.name == "InputFile").unwrap();
        assert!(input_file.fields.is_empty());
    }

    #[test]
    fn direction_rule() {
        let ir = main_only();
        let direction = |name| {
            let t = ir.types.iter().find(|t| t.name == name).unwrap();
            assert_eq!(rule(&t.direction.by), "direction.reach");
            t.direction.value
        };
        assert_eq!(direction("Update"), Direction::Response);
        assert_eq!(direction("InputMedia"), Direction::Request);
        assert_eq!(direction("Message"), Direction::Both);
        // through the MessageOrigin union, from both sides
        assert_eq!(direction("MessageOriginUser"), Direction::Both);
        // only the pinned getChatMenuButton returns it
        assert_eq!(direction("Widget"), Direction::Response);
        // no method reaches it
        assert_eq!(direction("Sticker"), Direction::Both);
        let id = field(&ir, "Update", "update_id");
        assert!(id.request.is_none() && id.response.is_some());
        let media = field(&ir, "InputMedia", "media");
        assert!(media.request.is_some() && media.response.is_none());
        let from = field(&ir, "Message", "from");
        assert!(from.request.is_some() && from.response.is_some());
    }

    #[test]
    fn plain_text() {
        let ir = main_only();
        assert_eq!(
            plain(&ir.types[0].doc),
            "This object represents an incoming update.\nAt most one of the optional fields can be present."
        );
        assert_eq!(
            plain(&field(&ir, "Update", "update_id").doc),
            "The update's unique identifier."
        );
        assert_eq!(
            plain(&method(&ir, "getUpdates").doc),
            "Use this method to receive incoming updates. Returns an Array of Update objects.\nNotes\n\
             1. This method will not work if an outgoing webhook is set up."
        );
        assert_eq!(
            plain(&ir.unions[0].doc),
            "This object describes the origin of a message. It can be one of\n - MessageOriginUser\n - MessageOriginChannel"
        );
        assert_eq!(
            plain(&field(&ir, "MessageOriginUser", "type").doc),
            "Type of the message origin, always 'user'"
        );
        // Python `splitlines` boundaries, a bare ` »`, and `More about` running to the last `»`
        assert_eq!(plain("<p>a\r\nb\rc\u{2028}d\u{b}e\n</p>"), "a\nb\nc\nd\ne");
        assert_eq!(plain("<p>a&#13;b&#13;&#10;c</p>"), "a\nb\nc");
        assert_eq!(plain("x » y"), "x y");
        assert_eq!(plain("x More about » it » z"), "x z");
        assert_eq!(plain("x More about it"), "x More about it");
    }

    #[test]
    fn unix_time() {
        let ir = main_only();
        assert!(mentions_unix_time(&field(&ir, "Message", "date").doc));
        assert!(!mentions_unix_time(
            &field(&ir, "Message", "message_id").doc
        ));
    }

    #[test]
    fn preview_merge() {
        let ir = with_preview();
        assert_eq!(
            ir.header.api_version, "10.5",
            "the version comes from the main page"
        );
        let message = ir.types.iter().find(|t| t.name == "Message").unwrap();
        let names: Vec<&str> = message.fields.iter().map(|f| f.name.as_str()).collect();
        assert_eq!(
            names,
            [
                "message_id",
                "date",
                "from",
                "photo",
                "album",
                "history",
                "origin",
                "story"
            ]
        );
        assert_eq!(
            message.doc,
            main_only().types[2].doc,
            "the description is not merged"
        );
        let date = field(&ir, "Message", "date");
        assert!(!date.response.as_ref().unwrap().required.value);
        assert_eq!(message.section.as_deref(), Some("Available types"));
        let album = ir.types.iter().find(|t| t.name == "Album").unwrap();
        assert!(album.fields.is_empty() && album.section.as_deref() == Some(UPCOMING));
        for name in ["Story", "Gift"] {
            let t = ir.types.iter().find(|t| t.name == name).unwrap();
            assert_eq!(t.section.as_deref(), Some(UPCOMING));
            let fields: Vec<&str> = t.fields.iter().map(|f| f.name.as_str()).collect();
            assert_eq!(fields, ["id"], "{name}");
        }
        let get_story = method(&ir, "getStory");
        assert_eq!(get_story.section.as_deref(), Some(UPCOMING));
        assert_eq!(rule(&get_story.returns.by), "returns.r09");
    }

    #[test]
    fn unsupported_types_name_the_field_and_rule() {
        let header = "Field|Type|Description";
        let rows = [
            "a|lower case|d",
            "b|Array|d",
            "c|Array to Message|d",
            "d|Integer or lower|d",
            "e|Nope|d",
        ];
        let text = wrap(&entity("Bad", "Bad type.", &table(header, &rows)));
        assert_eq!(
            errors(&text),
            [
                r#"page.html: Bad.a: unsupported type "lower case" (rule type.ref)"#,
                r#"page.html: Bad.b: unsupported type "Array" (rule type.array)"#,
                r#"page.html: Bad.c: unsupported type "Array to Message" (rule type.array)"#,
                r#"page.html: Bad.d: unsupported type "Integer or lower" (rule type.ref)"#,
                r#"page.html: Bad.e: unknown type "Nope" in "Nope""#,
            ]
        );
    }

    #[test]
    fn type_separators_are_words() {
        // any whitespace separates (a `<br>`, `&nbsp;` or newline), and every split consumes its separator
        let rows = [
            "a|Integer\nor String|d",
            "b|Integer\u{a0}or\u{a0}String|d",
            "c|Array\u{a0}of  Integer|d",
            "d|Integer, String\nand Float|d",
        ];
        let text = wrap(&entity(
            "Spaced",
            "x",
            &table("Field|Type|Description", &rows),
        ));
        let ir = parse(page(&text), None, &BTreeMap::new()).unwrap();
        let int_or_string =
            TypeRef::Union(vec![TypeRef::Prim(Prim::Int), TypeRef::Prim(Prim::String)]);
        let types: Vec<&TypeRef> = ir.types[0].fields.iter().map(|f| &f.ty.value).collect();
        assert_eq!(types[0], &int_or_string);
        assert_eq!(types[1], &int_or_string);
        assert_eq!(types[2], &array(TypeRef::Prim(Prim::Int)));
        let list = TypeRef::Union(vec![
            TypeRef::Prim(Prim::Int),
            TypeRef::Prim(Prim::String),
            TypeRef::Prim(Prim::Float),
        ]);
        assert_eq!(types[3], &list);
        let rows = [
            "a|or String|d",
            "b|String or|d",
            "c|and Float|d",
            "d|Integer,|d",
        ];
        let text = wrap(&entity(
            "Edges",
            "x",
            &table("Field|Type|Description", &rows),
        ));
        assert_eq!(
            errors(&text),
            [
                r#"page.html: Edges.a: unsupported type "or String" (rule type.ref)"#,
                r#"page.html: Edges.b: unsupported type "String or" (rule type.ref)"#,
                r#"page.html: Edges.c: unsupported type "and Float" (rule type.ref)"#,
                r#"page.html: Edges.d: unsupported type "Integer," (rule type.ref)"#,
            ]
        );
    }

    #[test]
    fn preview_removes_a_method_param() {
        let main = wrap(&entity(
            "getThing",
            "Returns True on success.",
            &table(
                "Parameter|Type|Required|Description",
                &["a|String|Yes|d", "b|String|Optional|d"],
            ),
        ));
        let preview = entity(
            "getThing",
            "x",
            &table("Parameter|Type|Required|Description", &["-b|||"]),
        );
        let preview = Page {
            path: Path::new("preview.html"),
            text: &preview,
        };
        let ir = parse(page(&main), Some(preview), &BTreeMap::new()).unwrap();
        let params: Vec<&str> = ir.methods[0]
            .params
            .iter()
            .map(|p| p.name.as_str())
            .collect();
        assert_eq!(params, ["a"]);
    }

    #[test]
    fn table_errors() {
        let bad = [
            entity("NoColumns", "x", &table("Field|Description", &["a|b"])),
            entity("Empty", "x", "<table></table>"),
            entity(
                "getNoRequired",
                "Returns True on success.",
                &table("Parameter|Type|Description", &["a|String|d"]),
            ),
            entity(
                "getMaybe",
                "Returns True on success.",
                &table("Parameter|Type|Required|Description", &["a|String|Maybe|d"]),
            ),
            entity(
                "Short",
                "x",
                &table("Field|Type|Description", &["a|String"]),
            ),
            entity(
                "getShort",
                "Returns True on success.",
                &table("Parameter|Type|Description|Required", &["a|String|d"]),
            ),
        ];
        let errors = errors(&wrap(&bad.concat()));
        let expected = [
            r#"page.html: NoColumns: table header ["field", "description"] lacks a name, `Type` or `Description` column"#,
            "page.html: Empty: table header [] lacks a name, `Type` or `Description` column",
            "page.html: getNoRequired: method table has no `Required` column",
            r#"page.html: getMaybe.a: `Required` is "Maybe", expected `Yes` or `Optional`"#,
            "page.html: Short[0]: row has fewer cells than the header",
            r#"page.html: getShort.a: `Required` is "", expected `Yes` or `Optional`"#,
        ];
        assert_eq!(errors, expected);
    }

    #[test]
    fn return_errors() {
        let bad = [
            entity("getNothing", "Gets nothing.", ""),
            entity("getNope", "Returns Nope on success.", ""),
            entity("getLower", "Returns the thing as thing object.", ""),
            entity(
                "getBadParam",
                "Returns True on success.",
                &table("Parameter|Type|Required|Description", &["a|bad type|Yes|d"]),
            ),
        ];
        assert_eq!(
            errors(&wrap(&bad.concat())),
            [
                r#"page.html: getNothing: no return-type rule matches """#,
                r#"page.html: getNope: unknown return type "Nope" (rule returns.r10)"#,
                r#"page.html: getLower: unsupported return type "thing" (rule returns.r13, type.ref)"#,
                r#"page.html: getBadParam.a: unsupported type "bad type" (rule type.ref)"#,
            ]
        );
    }

    #[test]
    fn release_errors() {
        assert_eq!(
            errors("<h3><a class=\"anchor\" name=\"s\"></a>Section</h3>"),
            ["page.html: recent-changes: no release heading found"]
        );
        for heading in [
            "Smarch 22, 2026</h4><p>Bot API 10.5</p>",
            "Soon</h4>",
            "November 22, 2026</h4>",
            "November 99, 2026</h4><p>Bot API 10.5</p>",
            "February 29, 2025</h4><p>Bot API 10.5</p>",
            "November 22, 2026</h4><p>Some random words</p>",
            "November 22, 2026</h4><p>Bot API ten</p>",
            "November 22, 2026</h4><h3>Next section</h3>",
        ] {
            let text = format!(
                r#"<h3><a class="anchor" name="recent-changes"></a>Recent changes</h3><h4><a class="anchor" name="d"></a>{heading}"#
            );
            let errors = errors(&text);
            assert_eq!(errors.len(), 1, "{errors:?}");
            assert!(
                errors[0].starts_with("page.html: recent-changes: release heading `"),
                "{errors:?}"
            );
        }
    }

    #[test]
    fn leap_day_release() {
        let text = r#"<h3><a class="anchor" name="recent-changes"></a>Recent changes</h3>
<h4><a class="anchor" name="d"></a>February 29, 2028</h4><p><strong>Bot API 11.0</strong></p>"#;
        let ir = parse(page(text), None, &BTreeMap::new()).unwrap();
        assert_eq!(
            (
                ir.header.api_version.as_str(),
                ir.header.api_date.as_deref()
            ),
            ("11.0", Some("2028-02-29"))
        );
        let text = text.replace("February 29, 2028", "January 31, 2027");
        let ir = parse(page(&text), None, &BTreeMap::new()).unwrap();
        assert_eq!(ir.header.api_date.as_deref(), Some("2027-01-31"));
    }

    #[test]
    fn preview_row_errors_name_the_preview() {
        let main = wrap(&entity(
            "Foo",
            "x",
            &table("Field|Type|Description", &["a|String|d"]),
        ));
        let preview = entity("Foo", "x", &table("Field|Type|Description", &["b|Nope|d"]));
        let preview = Page {
            path: Path::new("preview.html"),
            text: &preview,
        };
        let errors = parse(page(&main), Some(preview), &BTreeMap::new()).unwrap_err();
        assert_eq!(
            errors[0].to_string(),
            r#"preview.html: Foo.b: unknown type "Nope" in "Nope""#
        );
    }

    #[test]
    fn duplicate_preview_entity_last_wins() {
        let main = wrap("");
        let gift = |rows: &[&str]| entity("Gift", "x", &table("Field|Type|Description", rows));
        let preview = [
            gift(&["id|String|d", "old|String|d"]),
            gift(&["id|String|d", "name|String|d"]),
        ]
        .concat();
        let preview = Page {
            path: Path::new("preview.html"),
            text: &preview,
        };
        let ir = parse(page(&main), Some(preview), &BTreeMap::new()).unwrap();
        let fields: Vec<&str> = ir.types[0].fields.iter().map(|f| f.name.as_str()).collect();
        assert_eq!((ir.types.len(), fields), (1, vec!["id", "name"]));
    }

    #[test]
    fn both_pages_report_errors() {
        let main = wrap(&entity(
            "Main",
            "x",
            &table("Field|Type|Description", &["a|bad one|d"]),
        ));
        let preview = entity(
            "Preview",
            "x",
            &table("Field|Type|Description", &["a|bad two|d"]),
        );
        let preview = Page {
            path: Path::new("preview.html"),
            text: &preview,
        };
        let errors: Vec<String> = parse(page(&main), Some(preview), &BTreeMap::new())
            .unwrap_err()
            .iter()
            .map(ToString::to_string)
            .collect();
        assert_eq!(
            errors,
            [
                r#"page.html: Main.a: unsupported type "bad one" (rule type.ref)"#,
                r#"preview.html: Preview.a: unsupported type "bad two" (rule type.ref)"#,
            ]
        );
    }

    #[test]
    fn stray_anchors_are_ignored() {
        let text = wrap(
            r#"<p><a class="anchor" name="p">Not a heading</a></p><h4><a class="anchor">Nameless</a></h4>
<h4><a class="anchor-x" name="x"></a>Other</h4>"#,
        );
        let ir = parse(page(&text), None, &BTreeMap::new()).unwrap();
        assert!(ir.types.is_empty() && ir.methods.is_empty());
    }
}
