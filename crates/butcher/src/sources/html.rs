//! HTML adapter (plan C-03): the Bot API page (`core.telegram.org/bots/api`) as `ir.html.json`.
//!
//! A port of the legacy Python parser (`aiogram/butcher`, `parsers/api_parser.py`, `api_patch_parser.py` and the
//! returning / annotation / const / subtype resolvers). Facts read straight from a table cell are explicit; every
//! inferred fact names its rule:
//!
//! | rule | infers |
//! |---|---|
//! | `type.ref`, `type.array`, `type.union`, `type.list` | a type string (`Message`, `Array of X`, `X or Y`, `X, Y and Z`); the outermost rule is recorded |
//! | `type.messages`, `type.number` | older pages' spellings: `Messages` is `Array of Message`, `Float number` is `Float` |
//! | `returns.r01` ... `returns.r14` | a method's return type, the legacy regexes in their legacy order; first match wins |
//! | `const.c01` ... `const.c03` | a field's constant (`..., must be photo`) |
//! | `subtypes.list` | a union: a type without fields whose description lists only known types (` - X`) |
//! | `direction.reach` | a type's direction: reachable from method params (request), return types (response) |
//!
//! A rule number belongs to its regex: a new regex takes the next free number wherever it is inserted.
//! A one-word primitive type (`Integer`, `String`, `Float`, `Boolean`, `True`), the `Required` column and the
//! `Optional` prefix of a type field's description are explicit.
//!
//! Deliberately stricter than legacy `parse_type`, so a new shape fails loudly instead of becoming a wrong type: an
//! empty type cell is an error (legacy: `Any`), `True` must be spelt so (legacy: any case, and `False`, which the IR
//! cannot express), and a ref is one ASCII-alphanumeric word starting with a capital (legacy: anything capitalised).

use std::collections::{BTreeMap, BTreeSet};
use std::path::{Path, PathBuf};

use regex::Regex;
use scraper::{ElementRef, Html, Node};
use serde_json::Value;

use crate::Error;
use crate::ir::{
    Direction, Doc, Fact, Field, Header, Ir, Method, Param, Prim, Provenance, Source, Type,
    TypeRef, Union, Usage,
};

/// One page to parse; `path` only names it in error messages.
#[derive(Debug, Clone, Copy)]
pub struct Page<'a> {
    pub path: &'a Path,
    pub text: &'a str,
}

/// The legacy return-type regexes, in their legacy order (`returns.r01` is the first).
const RETURNS: [&str; 14] = [
    r"(?P<type>[a-z]+) is returned, otherwise (?P<other>[a-zA-Z]+) is returned",
    r"returns the edited (?P<type>[a-z]+), otherwise returns (?P<other>[a-zA-Z]+)",
    r"On success, the stopped (?P<type>[a-z]+) with the final results is returned",
    r"On success, an (?P<type>array of [a-z]+)s that were sent is returned",
    r"Returns the (?P<type>[a-z]+) of the sent message on success",
    r"(?P<type>Array of [a-z]+) objects",
    r"Returns (?P<type>Array of [a-z]+) on success",
    r"an (?P<type>array of [a-z]+)",
    r"a (?P<type>[a-z]+) object",
    r"Returns (?P<type>[a-z]+) on success",
    r"(?P<type>[a-z]+) on success",
    r"(?P<type>[a-z]+) is returned",
    r"Returns the [a-z ]+ as (?P<type>[a-z]+) object",
    r"Returns (?P<type>[a-z]+)",
];

/// The legacy const regexes (`const.c01` is the first). Python's `$` also matches before a final newline.
const CONSTS: [&str; 3] = [
    r", must be ([\w_]+)\n?$",
    r", must be '([\w_]+)'\n?$",
    r", always '([\w_]+)'",
];

/// Anchors under `h3` that are prose, not API sections (legacy list).
const SKIPPED: [&str; 4] = [
    "recent-changes",
    "authorizing-your-bot",
    "making-requests",
    "using-a-local-bot-api-server",
];

/// The section legacy `parse-patch` puts the preview's new entities in.
pub const UPCOMING: &str = "Upcoming update";

/// Parses the page and, when given, merges a preview page into it (legacy `parse-patch`).
///
/// `pins` are `heuristics.toml [returns]` (C-06): a pinned method's return type is used only when no return regex
/// gives one. Every problem of both pages is reported, each as `<page>: <entity>[.<field>]: <message>`.
pub fn parse(
    page: Page<'_>,
    preview: Option<Page<'_>>,
    pins: &BTreeMap<String, TypeRef>,
) -> Result<Ir, Vec<Error>> {
    let rules = Rules::new().map_err(|e| vec![e])?;
    let mut errors = Vec::new();
    let main = scan(page, false, &mut errors);
    let mut entities = main.entities;
    if let Some(preview) = preview {
        let mut patch = scan(preview, true, &mut errors).entities;
        rebuild_patch(&mut patch);
        merge_patch(&mut entities, patch);
    }
    let version = match main.version {
        Some(version) => version,
        None => {
            errors.push(error(
                page.path,
                "recent-changes",
                "no release heading found",
            ));
            None
        }
    };
    let (types, unions, methods) = build(&entities, pins, &rules, &mut errors);
    match version {
        Some((api_version, api_date)) if errors.is_empty() => Ok(Ir {
            header: Header {
                api_version,
                api_date: Some(api_date),
                sources: vec![Source::Html],
                html_only: false,
                preview: preview.is_some(),
            },
            types,
            methods,
            enums: vec![],
            unions,
            errors: vec![],
            shortcuts: vec![],
            events: vec![],
        }),
        _ => Err(errors),
    }
}

/// The legacy plain-text form of a [`Doc`]: the text the heuristics (and C-09's enum rules) run over.
///
/// Block docs (`p` / `blockquote` / `ul`) give one line per source line, a `blockquote` child or a list item
/// (` - item`); a table cell gives its text. `<br>` is a newline, curly double quotes become `'`, and the
/// `More info on ... »` links are dropped.
pub fn plain(doc: &str) -> String {
    let fragment = Html::parse_fragment(doc);
    let root = fragment.root_element();
    let blocks: Vec<ElementRef<'_>> = root
        .child_elements()
        .filter(|e| matches!(e.value().name(), "p" | "blockquote" | "ul"))
        .collect();
    let text = if blocks.is_empty() {
        text_of(root)
    } else {
        let mut lines = Vec::new();
        for block in blocks {
            match block.value().name() {
                "p" => lines.extend(split_lines(&text_of(block))),
                "blockquote" => {
                    for child in block.child_elements() {
                        lines.extend(split_lines(&text_of(child)));
                    }
                }
                _ => {
                    for item in block.child_elements() {
                        lines.push(format!(" - {}", text_of(item)));
                    }
                }
            }
        }
        lines.join("\n")
    };
    normalize(&text)
}

/// `Unix time` in a description: the input to C-09's warning for an int field missing from `datetime.toml`.
pub fn mentions_unix_time(doc: &str) -> bool {
    plain(doc).contains("Unix time")
}

struct Rules {
    returns: Vec<Regex>,
    consts: Vec<Regex>,
    subtype: Regex,
}

impl Rules {
    fn new() -> Result<Rules, Error> {
        let returns: Vec<String> = RETURNS.iter().map(|p| format!("(?i){p}")).collect();
        Ok(Rules {
            returns: compile(&returns)?,
            consts: compile(&CONSTS)?,
            subtype: one(r" - (.+)")?,
        })
    }
}

fn compile<S: AsRef<str>>(patterns: &[S]) -> Result<Vec<Regex>, Error> {
    patterns.iter().map(|p| one(p.as_ref())).collect()
}

fn one(pattern: &str) -> Result<Regex, Error> {
    Regex::new(pattern).map_err(|e| Error::Encode(format!("regex `{pattern}`: {e}")))
}

/// Legacy `normalize_description`: curly double quotes to `'`, then `READ_MORE_PATTERN` removed. That pattern,
/// ` ((More info on|More about)([\W\w]+»)|»)` (its `re.MULTILINE & re.IGNORECASE` flags are `0`), is spelled
/// out here: the first match is a ` »`, or a ` More info on` / ` More about` running to the last `»`.
fn normalize(text: &str) -> String {
    let text = text.replace(['\u{201c}', '\u{201d}'], "'");
    let mut out = String::with_capacity(text.len());
    let mut rest = text.as_str();
    while let Some(at) = rest.find(' ') {
        let tail = &rest[at..];
        let link = [" More info on", " More about"]
            .iter()
            .find(|p| tail.starts_with(**p))
            .and_then(|p| {
                tail[p.len()..]
                    .rfind('»')
                    .filter(|i| *i > 0)
                    .map(|i| p.len() + i)
            });
        let end = match link {
            Some(last) => last + '»'.len_utf8(),
            None if tail.starts_with(" »") => " »".len(),
            None => {
                out.push_str(&rest[..=at]);
                rest = &rest[at + 1..];
                continue;
            }
        };
        out.push_str(&rest[..at]);
        rest = &tail[end..];
    }
    out.push_str(rest);
    out
}

/// Python's `str.splitlines()`: every line boundary it knows (`\r\n` is one), no trailing empty line. A raw CR
/// byte is already `\n` after tokenizing, but `&#13;` still gives a `\r`.
fn split_lines(text: &str) -> Vec<String> {
    let mut lines = Vec::new();
    let mut line = String::new();
    let mut chars = text.chars().peekable();
    while let Some(c) = chars.next() {
        match c {
            '\r' | '\n' | '\u{b}' | '\u{c}' | '\u{1c}' | '\u{1d}' | '\u{1e}' | '\u{85}'
            | '\u{2028}' | '\u{2029}' => {
                if c == '\r' {
                    chars.next_if_eq(&'\n');
                }
                lines.push(std::mem::take(&mut line));
            }
            _ => line.push(c),
        }
    }
    if !line.is_empty() {
        lines.push(line);
    }
    lines
}

/// lxml's `text_content()` after the legacy `<br>` -> newline rewrite.
fn text_of(node: ElementRef<'_>) -> String {
    let mut out = String::new();
    for d in node.descendants() {
        match d.value() {
            Node::Text(t) => out.push_str(&t[..]),
            Node::Element(e) if e.name() == "br" => out.push('\n'),
            _ => {}
        }
    }
    out
}

fn error(path: &Path, at: impl Into<String>, message: impl Into<String>) -> Error {
    Error::Parse {
        path: path.to_owned(),
        at: at.into(),
        message: message.into(),
    }
}

/// One `h4` entity as the page states it, before any inference.
#[derive(Debug, Clone)]
struct Entity {
    name: String,
    section: String,
    doc: Doc,
    rows: Vec<Row>,
    path: PathBuf,
}

#[derive(Debug, Clone)]
struct Row {
    name: String,
    ty: String,
    /// The `Required` column of a method table; `None` for a type table.
    required: Option<bool>,
    doc: Doc,
    /// The page the row comes from: a preview row merged into a main-page entity keeps its page.
    path: PathBuf,
}

impl Entity {
    fn is_method(&self) -> bool {
        self.name.starts_with(|c: char| c.is_lowercase())
    }
}

struct Scanned {
    /// `(api_version, ISO date)` of the first release under `recent-changes`; `Some(None)`: reported unreadable.
    version: Option<Option<(String, String)>>,
    entities: Vec<Entity>,
}

/// Walks `a.anchor` under `h3` / `h4`. A preview page puts every entity in [`UPCOMING`].
fn scan(page: Page<'_>, preview: bool, errors: &mut Vec<Error>) -> Scanned {
    let html = Html::parse_document(page.text);
    let mut section = if preview {
        UPCOMING.to_owned()
    } else {
        String::new()
    };
    let mut anchor_section = String::new();
    let mut version = None;
    let mut entities = Vec::new();
    for a in html
        .root_element()
        .descendants()
        .filter_map(ElementRef::wrap)
    {
        if a.value().name() != "a" || a.value().attr("class") != Some("anchor") {
            continue;
        }
        // an element's parent is always an element once the document is parsed
        let (Some(anchor), Some(heading)) = (
            a.value().attr("name"),
            a.parent().and_then(ElementRef::wrap),
        ) else {
            continue;
        };
        let title = a
            .next_sibling()
            .and_then(|n| n.value().as_text().map(|t| t.to_string()))
            .unwrap_or_default();
        match heading.value().name() {
            "h3" => {
                anchor_section = anchor.to_owned();
                if !preview {
                    section = title;
                }
                continue;
            }
            "h4" => {}
            _ => continue,
        }
        if anchor_section == "recent-changes" {
            if version.is_none() && !preview {
                version = Some(release(page.path, &heading, &title, errors));
            }
            continue;
        }
        if title.split_whitespace().count() > 1 || SKIPPED.contains(&anchor) {
            continue;
        }
        entities.push(entity(page.path, &heading, &section, errors));
    }
    Scanned { version, entities }
}

/// `November 22, 2026` plus the paragraph after the heading, `Bot API 10.5`.
fn release(
    path: &Path,
    heading: &ElementRef<'_>,
    title: &str,
    errors: &mut Vec<Error>,
) -> Option<(String, String)> {
    const MONTHS: [&str; 12] = [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ];
    let words: Vec<&str> = title
        .split(|c: char| c == ',' || c.is_whitespace())
        .filter(|w| !w.is_empty())
        .collect();
    let date = match words.as_slice() {
        [month, day, year] => MONTHS
            .iter()
            .position(|m| m == month)
            .zip(day.parse::<u32>().ok())
            .zip(year.parse::<u32>().ok())
            .filter(|((m, d), y)| (1..=days_in_month(*m, *y)).contains(d))
            .map(|((m, d), y)| format!("{y:04}-{:02}-{d:02}", m + 1)),
        _ => None,
    };
    // legacy took the last word of the next element; the element must say `Bot API <dotted number>`
    let version = heading
        .next_siblings()
        .find_map(ElementRef::wrap)
        .map(text_of)
        .and_then(|t| t.trim().strip_prefix("Bot API ").map(str::to_owned))
        .filter(|v| {
            v.split('.')
                .all(|n| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()))
        });
    match (date, version) {
        (Some(date), Some(version)) => Some((version, date)),
        _ => {
            let message = format!(
                "release heading `{title}` is not `<Month> <day>, <year>` + `Bot API <version>`"
            );
            errors.push(error(path, "recent-changes", message));
            None
        }
    }
}

/// `month` counts from 0.
fn days_in_month(month: usize, year: u32) -> u32 {
    let leap = year.is_multiple_of(4) && (!year.is_multiple_of(100) || year.is_multiple_of(400));
    match month {
        1 if leap => 29,
        1 => 28,
        3 | 5 | 8 | 10 => 30,
        _ => 31,
    }
}

fn entity(path: &Path, heading: &ElementRef<'_>, section: &str, errors: &mut Vec<Error>) -> Entity {
    let mut entity = Entity {
        name: text_of(*heading),
        section: section.to_owned(),
        doc: Doc::new(),
        rows: Vec::new(),
        path: path.to_owned(),
    };
    let method = entity.is_method();
    let mut blocks = Vec::new();
    for sibling in heading.next_siblings().filter_map(ElementRef::wrap) {
        match sibling.value().name() {
            "h3" | "h4" => break,
            "table" => table(path, &sibling, method, &mut entity, errors),
            "p" | "blockquote" | "ul" => blocks.push(sibling.html()),
            _ => {}
        }
    }
    entity.doc = blocks.join("\n");
    entity
}

/// Zips the body rows with the header; a type table has `Field` (or `Parameter`), `Type`, `Description`, a method
/// table also `Required`.
fn table(
    path: &Path,
    table: &ElementRef<'_>,
    method: bool,
    entity: &mut Entity,
    errors: &mut Vec<Error>,
) {
    let mut rows = table
        .descendants()
        .filter_map(ElementRef::wrap)
        .filter(|e| e.value().name() == "tr");
    let header: Vec<String> = match rows.next() {
        Some(tr) => tr
            .child_elements()
            .map(|c| text_of(c).to_lowercase())
            .collect(),
        None => Vec::new(),
    };
    let column = |names: &[&str]| header.iter().position(|h| names.contains(&h.as_str()));
    let name = column(&["field", "parameter"]);
    let ty = column(&["type"]);
    let description = column(&["description"]);
    let required = column(&["required"]);
    let (Some(name), Some(ty), Some(description)) = (name, ty, description) else {
        let message =
            format!("table header {header:?} lacks a name, `Type` or `Description` column");
        errors.push(error(path, &entity.name, message));
        return;
    };
    if method && required.is_none() {
        errors.push(error(
            path,
            &entity.name,
            "method table has no `Required` column",
        ));
        return;
    }
    for (i, tr) in rows.enumerate() {
        let cells: Vec<ElementRef<'_>> = tr.child_elements().collect();
        let cell = |at: usize| cells.get(at);
        let (Some(n), Some(t), Some(d)) = (cell(name), cell(ty), cell(description)) else {
            errors.push(error(
                path,
                format!("{}[{i}]", entity.name),
                "row has fewer cells than the header",
            ));
            continue;
        };
        let name = text_of(*n);
        let required = match required.map(|r| cell(r).map(|c| text_of(*c)).unwrap_or_default()) {
            Some(r) if r == "Yes" => Some(true),
            Some(r) if r == "Optional" => Some(false),
            // a preview's `-name` row removes the param: it has no requiredness
            Some(r) if method && !name.starts_with('-') => {
                let message = format!("`Required` is {r:?}, expected `Yes` or `Optional`");
                errors.push(error(path, format!("{}.{name}", entity.name), message));
                continue;
            }
            _ => None,
        };
        entity.rows.push(Row {
            name,
            ty: text_of(*t),
            required,
            doc: d.inner_html(),
            path: path.to_owned(),
        });
    }
}

/// Legacy `rebuild_patch`: an entity with neither a table nor a description shares the table of the next
/// entity that has one.
fn rebuild_patch(patch: &mut [Entity]) {
    let mut pending: Vec<usize> = Vec::new();
    for i in 0..patch.len() {
        if patch[i].rows.is_empty() && plain(&patch[i].doc).is_empty() {
            pending.push(i);
        } else if !patch[i].rows.is_empty() {
            for j in pending.drain(..) {
                patch[j].rows = patch[i].rows.clone();
            }
        }
    }
}

/// Legacy `merge_docs`: an entity of both pages takes the preview's rows (changed rows replace, new rows are
/// appended in preview order, a `-name` row removes `name`); an entity only in the preview is appended.
fn merge_patch(entities: &mut Vec<Entity>, patch: Vec<Entity>) {
    // legacy keyed the patch by name: a later copy of an entity replaces an earlier one
    let mut unique: Vec<Entity> = Vec::new();
    for e in patch {
        match unique.iter_mut().find(|u| u.name == e.name) {
            Some(u) => *u = e,
            None => unique.push(e),
        }
    }
    for mut new in unique {
        match entities.iter_mut().find(|e| e.name == new.name) {
            Some(old) => {
                for row in new.rows {
                    if let Some(removed) = row.name.strip_prefix('-') {
                        old.rows.retain(|r| r.name != removed);
                    } else if let Some(existing) = old.rows.iter_mut().find(|r| r.name == row.name)
                    {
                        *existing = row;
                    } else {
                        old.rows.push(row);
                    }
                }
            }
            None => {
                new.rows.retain(|r| !r.name.starts_with('-'));
                entities.push(new);
            }
        }
    }
}

fn heuristic<T>(value: T, rule: &str) -> Fact<T> {
    Fact {
        value,
        by: Provenance::Heuristic(rule.to_owned()),
    }
}

/// The entities as IR types, unions and methods.
fn build(
    entities: &[Entity],
    pins: &BTreeMap<String, TypeRef>,
    rules: &Rules,
    errors: &mut Vec<Error>,
) -> (Vec<Type>, Vec<Union>, Vec<Method>) {
    let names: BTreeSet<&str> = entities
        .iter()
        .filter(|e| !e.is_method())
        .map(|e| e.name.as_str())
        .collect();
    let mut types = Vec::new();
    let mut unions = Vec::new();
    let mut methods = Vec::new();
    for e in entities {
        if e.is_method() {
            if let Some(method) = method(e, &names, pins, rules, errors) {
                methods.push(method);
            }
        } else if let Some(members) = members(e, &names, rules) {
            unions.push(Union {
                name: e.name.clone(),
                section: Some(e.section.clone()),
                doc: e.doc.clone(),
                members: heuristic(members, "subtypes.list"),
                other: vec![],
                discriminator: None,
                deprecated: None,
            });
        } else {
            types.push(ty(e, &names, rules, errors));
        }
    }
    direction(&mut types, &unions, &methods);
    (types, unions, methods)
}

/// `subtypes.list`: a type without fields whose description lists known types only.
fn members(e: &Entity, names: &BTreeSet<&str>, rules: &Rules) -> Option<Vec<String>> {
    if !e.rows.is_empty() {
        return None;
    }
    let text = plain(&e.doc);
    let members: Vec<String> = rules
        .subtype
        .captures_iter(&text)
        .map(|c| c[1].to_owned())
        .collect();
    let known = !members.is_empty() && members.iter().all(|m| names.contains(m.as_str()));
    known.then_some(members)
}

fn ty(e: &Entity, names: &BTreeSet<&str>, rules: &Rules, errors: &mut Vec<Error>) -> Type {
    let mut fields = Vec::new();
    for row in &e.rows {
        let at = format!("{}.{}", e.name, row.name);
        let Some(ty) = type_fact(&row.path, &at, &row.ty, names, errors) else {
            continue;
        };
        let text = plain(&row.doc);
        let usage = Usage {
            required: Fact::explicit(!text.starts_with("Optional")),
            constant: constant(&text, rules),
            default: None,
        };
        fields.push(Field {
            name: row.name.clone(),
            doc: row.doc.clone(),
            ty,
            // ponytail: both sides until `direction` knows the type's direction
            request: Some(usage.clone()),
            response: Some(usage),
            values: None,
            constraints: vec![],
            deprecated: None,
        });
    }
    Type {
        name: e.name.clone(),
        section: Some(e.section.clone()),
        doc: e.doc.clone(),
        direction: heuristic(Direction::Both, "direction.reach"),
        fields,
        deprecated: None,
    }
}

fn constant(text: &str, rules: &Rules) -> Option<Fact<Value>> {
    rules.consts.iter().enumerate().find_map(|(i, re)| {
        let value = re.captures(text)?[1].to_owned();
        Some(heuristic(
            Value::String(value),
            &format!("const.c{:02}", i + 1),
        ))
    })
}

fn method(
    e: &Entity,
    names: &BTreeSet<&str>,
    pins: &BTreeMap<String, TypeRef>,
    rules: &Rules,
    errors: &mut Vec<Error>,
) -> Option<Method> {
    let mut params = Vec::new();
    for row in &e.rows {
        let at = format!("{}.{}", e.name, row.name);
        let Some(ty) = type_fact(&row.path, &at, &row.ty, names, errors) else {
            continue;
        };
        params.push(Param {
            name: row.name.clone(),
            doc: row.doc.clone(),
            ty,
            required: Fact::explicit(row.required.unwrap_or(false)),
            constant: constant(&plain(&row.doc), rules),
            default: None,
            values: None,
            constraints: vec![],
            deprecated: None,
        });
    }
    let returns = match returns(&plain(&e.doc), names, rules) {
        Ok(returns) => returns,
        Err(message) => match pins.get(&e.name) {
            Some(pin) => Fact {
                value: pin.clone(),
                by: Provenance::Overlay {
                    file: "heuristics.toml".to_owned(),
                    key: format!("returns.{}", e.name),
                },
            },
            None => {
                errors.push(error(&e.path, &e.name, message));
                return None;
            }
        },
    };
    Some(Method {
        name: e.name.clone(),
        section: Some(e.section.clone()),
        doc: e.doc.clone(),
        params,
        returns,
        body: None,
        errors: BTreeMap::new(),
        deprecated: None,
    })
}

/// Legacy `parse_returning`: the `.`-separated parts that mention "return", then the first matching regex.
fn returns(text: &str, names: &BTreeSet<&str>, rules: &Rules) -> Result<Fact<TypeRef>, String> {
    let parts: Vec<&str> = text
        .split('.')
        .filter(|p| p.to_lowercase().contains("return"))
        .map(str::trim)
        .collect();
    let sentence = parts.join(". ");
    for (i, re) in rules.returns.iter().enumerate() {
        let Some(c) = re.captures(&sentence) else {
            continue;
        };
        let rule = format!("returns.r{:02}", i + 1);
        let mut found = c["type"].to_owned();
        if let Some(other) = c.name("other") {
            found = format!("{found} or {}", other.as_str());
        }
        if found == "Int" {
            found = "Integer".to_owned();
        }
        return match parse_type(&found) {
            Ok((value, _)) if refs_known(&value, names) => Ok(heuristic(value, &rule)),
            Ok(_) => Err(format!("unknown return type \"{found}\" (rule {rule})")),
            Err(inner) => Err(format!(
                "unsupported return type \"{found}\" (rule {rule}, {inner})"
            )),
        };
    }
    Err(format!("no return-type rule matches \"{sentence}\""))
}

/// A table cell's type string as a fact; reports `entity.field: unsupported type "…" (rule …)`.
fn type_fact(
    path: &Path,
    at: &str,
    text: &str,
    names: &BTreeSet<&str>,
    errors: &mut Vec<Error>,
) -> Option<Fact<TypeRef>> {
    match parse_type(text) {
        Ok((value, rule)) => {
            if let Some(name) = unknown_ref(&value, names) {
                errors.push(error(
                    path,
                    at,
                    format!("unknown type \"{name}\" in \"{text}\""),
                ));
                return None;
            }
            Some(match rule {
                "type.prim" => Fact::explicit(value),
                _ => heuristic(value, rule),
            })
        }
        Err(rule) => {
            errors.push(error(
                path,
                at,
                format!("unsupported type \"{text}\" (rule {rule})"),
            ));
            None
        }
    }
}

fn refs_known(value: &TypeRef, names: &BTreeSet<&str>) -> bool {
    unknown_ref(value, names).is_none()
}

fn unknown_ref<'a>(value: &'a TypeRef, names: &BTreeSet<&str>) -> Option<&'a str> {
    match value {
        TypeRef::Prim(_) => None,
        TypeRef::Ref(name) => (!names.contains(name.as_str())).then_some(name.as_str()),
        TypeRef::Array(item) => unknown_ref(item, names),
        TypeRef::Union(items) => items.iter().find_map(|i| unknown_ref(i, names)),
    }
}

/// Legacy `parse_type`, in its rule order, without its catch-alls: the type and its outermost rule, or the rule that
/// rejected it.
fn parse_type(text: &str) -> Result<(TypeRef, &'static str), &'static str> {
    // any whitespace separates words (`&nbsp;`, a `<br>` newline); every split drops its separator word, so each
    // recursive call gets fewer words
    let words: Vec<&str> = text.split_whitespace().collect();
    if words
        .first()
        .is_some_and(|w| w.eq_ignore_ascii_case("array"))
    {
        let item = match words.as_slice() {
            [_, "of", item @ ..] if !item.is_empty() => item.join(" "),
            _ => return Err("type.array"),
        };
        let (item, _) = parse_type(&item)?;
        return Ok((TypeRef::Array(Box::new(item)), "type.array"));
    }
    if words.iter().any(|w| w.eq_ignore_ascii_case("messages")) {
        let text: Vec<&str> = words
            .iter()
            .map(|w| {
                if w.eq_ignore_ascii_case("messages") {
                    "Array of Message"
                } else {
                    w
                }
            })
            .collect();
        return Ok((parse_type(&text.join(" "))?.0, "type.messages"));
    }
    if words.contains(&"or") {
        let parts: Vec<String> = words.split(|w| *w == "or").map(|p| p.join(" ")).collect();
        return union(parts.iter().map(String::as_str), "type.union");
    }
    if words.contains(&"and") {
        let parts: Vec<String> = words.split(|w| *w == "and").map(|p| p.join(" ")).collect();
        return union(parts.iter().flat_map(|p| p.split(',')), "type.list");
    }
    if words.iter().any(|w| w.eq_ignore_ascii_case("number")) {
        let text: Vec<&str> = words
            .iter()
            .copied()
            .filter(|w| !w.eq_ignore_ascii_case("number"))
            .collect();
        return Ok((parse_type(&text.join(" "))?.0, "type.number"));
    }
    let text = words.join(" ");
    let text = text.as_str();
    let prim = match text {
        "Integer" => Some(Prim::Int),
        "String" => Some(Prim::String),
        "Float" => Some(Prim::Float),
        "Boolean" => Some(Prim::Bool),
        "True" => Some(Prim::True),
        _ => None,
    };
    if let Some(prim) = prim {
        return Ok((TypeRef::Prim(prim), "type.prim"));
    }
    let is_name = text.starts_with(|c: char| c.is_ascii_uppercase())
        && text.chars().all(|c| c.is_ascii_alphanumeric());
    if is_name {
        Ok((TypeRef::Ref(text.to_owned()), "type.ref"))
    } else {
        Err("type.ref")
    }
}

fn union<'a>(
    items: impl Iterator<Item = &'a str>,
    rule: &'static str,
) -> Result<(TypeRef, &'static str), &'static str> {
    let items = items
        .map(|i| parse_type(i).map(|(t, _)| t))
        .collect::<Result<Vec<_>, _>>()?;
    Ok((TypeRef::Union(items), rule))
}

/// `direction.reach`: request if reachable from a method param, response if reachable from a return type, both if
/// both or neither. A field is used on the sides of its type.
fn direction(types: &mut [Type], unions: &[Union], methods: &[Method]) {
    let mut edges: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
    for t in types.iter() {
        let out = edges.entry(t.name.as_str()).or_default();
        for f in &t.fields {
            collect(&f.ty.value, out);
        }
    }
    for u in unions {
        edges
            .entry(u.name.as_str())
            .or_default()
            .extend(u.members.value.iter().map(String::as_str));
    }
    let mut request = Vec::new();
    let mut response = Vec::new();
    for m in methods {
        for p in &m.params {
            collect(&p.ty.value, &mut request);
        }
        collect(&m.returns.value, &mut response);
    }
    let request = reach(&edges, request);
    let response = reach(&edges, response);
    let values: Vec<Direction> = types
        .iter()
        .map(|t| {
            match (
                request.contains(t.name.as_str()),
                response.contains(t.name.as_str()),
            ) {
                (true, false) => Direction::Request,
                (false, true) => Direction::Response,
                _ => Direction::Both,
            }
        })
        .collect();
    for (t, value) in types.iter_mut().zip(values) {
        for f in &mut t.fields {
            if value == Direction::Response {
                f.request = None;
            }
            if value == Direction::Request {
                f.response = None;
            }
        }
        t.direction.value = value;
    }
}

fn collect<'a>(value: &'a TypeRef, out: &mut Vec<&'a str>) {
    match value {
        TypeRef::Prim(_) => {}
        TypeRef::Ref(name) => out.push(name),
        TypeRef::Array(item) => collect(item, out),
        TypeRef::Union(items) => items.iter().for_each(|i| collect(i, out)),
    }
}

fn reach<'a>(edges: &BTreeMap<&'a str, Vec<&'a str>>, mut todo: Vec<&'a str>) -> BTreeSet<&'a str> {
    let mut seen = BTreeSet::new();
    while let Some(name) = todo.pop() {
        if seen.insert(name) {
            todo.extend(edges.get(name).into_iter().flatten());
        }
    }
    seen
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn bad_pattern_is_an_encode_error() {
        let result = compile(&["("]);
        assert!(
            matches!(&result, Err(Error::Encode(m)) if m.starts_with("regex `(`")),
            "{result:?}"
        );
    }
}
