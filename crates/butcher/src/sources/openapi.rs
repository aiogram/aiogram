//! OpenAPI adapter (plan C-04): the Bot API schema (`<host>/bots/api.json`, OpenAPI 3.2) as `ir.openapi.json`.
//!
//! Every fact is explicit: it is read from a schema keyword, or computed from explicit `$ref`s (direction).
//!
//! | Source | IR |
//! |---|---|
//! | `info.version` | `header.api_version` |
//! | `components.schemas`, except request bodies, error envelopes and aliases | `types` (objects) and `unions` (`oneOf` / `anyOf` of refs), in source order |
//! | `properties` + `required` | fields; `const` is the constant (`boolean` `const: true` is [`Prim::True`]), `default` the default |
//! | `integer` `int32` / `int64` / no format, `number`, `string`, `boolean` | [`Prim`] |
//! | `string` + `contentMediaType: application/json` + `contentSchema` | the type of `contentSchema` (a JSON-serialized multipart part) |
//! | `enum`; `minLength` `maxLength` `minItems` `maxItems` `minimum` `maximum` `pattern` | `values`; `constraints` |
//! | `discriminator` (`propertyName` + `mapping`) | [`Union::discriminator`](crate::ir::Union) |
//! | path `post` | a method: params from the request body schema, `returns` from the `200` response's `result` |
//! | request body media type + `encoding` | [`Method::body`](crate::ir::Method) |
//! | other responses | [`Method::errors`](crate::ir::Method): status -> response component name |
//!
//! An **alias** is a schema without a description that is only a `oneOf` / `anyOf` (`ChatId`, `FileInput`,
//! `UploadInput`, `ReplyMarkup`). It is not an entity: every use is inlined as a [`TypeRef::Union`], and the
//! constraints of its members move to the using field (JSON Schema applies `minLength` / `pattern` only to strings,
//! `minimum` only to numbers, so the result means the same). That holds only while the constrained member is the one
//! member of its JSON type: two string members with constraints are an error. A documented union with members that are not refs
//! (`RichText`: `string`, `array`) keeps them in [`Union::other`](crate::ir::Union).
//!
//! **Direction.** Request roots: every method's request body. Response roots: every method's `200` result, the
//! request bodies of `webhooks` (Telegram sends `Update`), and the error envelopes (they reach `ResponseParameters`).
//! A webhook's response (a method call answered in the webhook reply) only repeats method bodies and is not read. A
//! type reached from neither side is `both`, with a warning.
//!
//! **Dropped facts**, one warning per kind: conditional constraints (`allOf` of `if` / `then` / `else`),
//! exactly-one-of field groups (`allOf` of `oneOf` of `required`), alternative constraints (`anyOf` of
//! constraint-only schemas), constraints of array items, `deprecated`, `multipleOf`, `contentEncoding`. The IR has
//! no slot for them.
//!
//! **Keywords.** A keyword the adapter does not know is a warning, once per keyword. A structural one ([`STRUCTURAL`])
//! in a place the adapter does not map is an error with its JSON pointer, never a warning. `tags`, `summary`,
//! `security`, `servers`, `links`, `callbacks`, `headers`, `externalDocs` and `$self` are known and carry nothing the
//! IR keeps. The `get` path of the file server is not a Bot API method and is skipped.

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::path::Path;

use serde::Deserialize;
use serde::de::{Deserializer, Error as _, MapAccess, SeqAccess, Visitor};
use serde_json::{Number, Value};

use crate::Error;
use crate::ir::{
    Body, Constraint, Direction, Discriminator, Fact, Field, Header, Ir, Method, Param, Prim,
    Source, Type, TypeRef, Union, Usage,
};

/// Keywords that change a schema's shape: in a place the adapter does not map, they are an error.
pub const STRUCTURAL: [&str; 18] = [
    "$ref",
    "type",
    "properties",
    "required",
    "items",
    "allOf",
    "anyOf",
    "oneOf",
    "discriminator",
    "if",
    "then",
    "else",
    "not",
    "enum",
    "const",
    "additionalProperties",
    "unevaluatedProperties",
    // path / operation level: params the adapter does not map
    "parameters",
];

const SCHEMAS: &str = "#/components/schemas/";
const JSON: &str = "application/json";
const MULTIPART: &str = "multipart/form-data";
const CONSTRAINTS: [&str; 7] = [
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "minimum",
    "maximum",
    "pattern",
];
/// Keywords of a schema in a type position (a field, a param, an item, a result).
const VALUE_KEYS: [&str; 22] = [
    "description",
    "type",
    "format",
    "$ref",
    "items",
    "enum",
    "const",
    "default",
    "minLength",
    "maxLength",
    "minItems",
    "maxItems",
    "minimum",
    "maximum",
    "pattern",
    "anyOf",
    "oneOf",
    "contentMediaType",
    "contentSchema",
    "contentEncoding",
    "deprecated",
    "multipleOf",
];
const OBJECT_KEYS: [&str; 6] = [
    "type",
    "description",
    "required",
    "properties",
    "allOf",
    "contentMediaType",
];
const UNION_KEYS: [&str; 5] = ["type", "description", "oneOf", "anyOf", "discriminator"];
const ROOT_KEYS: [&str; 11] = [
    "openapi",
    "$self",
    "jsonSchemaDialect",
    "info",
    "externalDocs",
    "servers",
    "security",
    "tags",
    "paths",
    "webhooks",
    "components",
];
const PATH_KEYS: [&str; 5] = ["post", "get", "servers", "summary", "description"];
const OPERATION_KEYS: [&str; 9] = [
    "operationId",
    "description",
    "summary",
    "tags",
    "requestBody",
    "responses",
    "callbacks",
    "security",
    "externalDocs",
];
const RESPONSE_KEYS: [&str; 5] = ["summary", "description", "content", "headers", "links"];

/// Parsed schema plus the warnings (unknown keywords, dropped facts, unreachable types).
pub struct Parsed {
    pub ir: Ir,
    pub warnings: Vec<String>,
}

pub fn parse(path: &Path) -> Result<Parsed, Error> {
    from_str(&crate::read(path)?, path)
}

/// `path` is only used in error messages.
pub fn from_str(text: &str, path: &Path) -> Result<Parsed, Error> {
    let node: Node = serde_json::from_str(text)
        .map_err(|e| crate::invalid(path, ("".to_owned(), e.to_string())))?;
    let mut cx = Cx {
        path,
        root: &EMPTY,
        schemas: &EMPTY,
        aliases: BTreeSet::new(),
        inlining: Vec::new(),
        warnings: BTreeMap::new(),
    };
    let root = cx.obj(&node, "")?;
    cx.root = root;
    cx.keys(root, "", &ROOT_KEYS)?;
    let ir = cx.document()?;
    let warnings = cx
        .warnings
        .iter()
        .map(|(message, at)| format!("{message} (first at `{at}`)"))
        .collect();
    Ok(Parsed { ir, warnings })
}

struct Cx<'a> {
    path: &'a Path,
    root: &'a Obj,
    schemas: &'a Obj,
    aliases: BTreeSet<&'a str>,
    /// Aliases being inlined, outermost first: a cycle guard.
    inlining: Vec<&'a str>,
    /// message -> pointer of its first occurrence
    warnings: BTreeMap<String, String>,
}

/// A schema node mapped to a type plus the facts that sit on the using field or param.
struct Mapped {
    ty: TypeRef,
    values: Option<Vec<Value>>,
    constraints: Vec<Constraint>,
    constant: Option<Value>,
    default: Option<Value>,
}

impl Mapped {
    fn of(ty: TypeRef) -> Mapped {
        Mapped {
            ty,
            values: None,
            constraints: vec![],
            constant: None,
            default: None,
        }
    }

    fn has_facts(&self) -> bool {
        self.values.is_some()
            || !self.constraints.is_empty()
            || self.constant.is_some()
            || self.default.is_some()
    }
}

struct Methods<'a> {
    methods: Vec<Method>,
    /// Schemas that are not entities: request bodies and error envelopes.
    skip: BTreeSet<&'a str>,
    /// The schema refs inside the error envelopes, aliases expanded (response roots).
    envelope_refs: Vec<String>,
    /// The schemas of the extra multipart file parts (request roots).
    request_refs: Vec<String>,
}

struct RequestBody<'a> {
    /// The body schema.
    name: &'a str,
    params: Vec<Prop>,
    body: Body,
    /// The `unevaluatedProperties` schema of a multipart body.
    extra: Option<&'a str>,
}

/// One property of an object schema or request body.
struct Prop {
    name: String,
    doc: String,
    mapped: Mapped,
    ty: TypeRef,
    required: bool,
}

impl<'a> Cx<'a> {
    fn document(&mut self) -> Result<Ir, Error> {
        let version = self.get_str(self.root, "", "openapi")?;
        if !version.starts_with("3.2.") {
            self.warn(
                format!("OpenAPI {version}, the adapter reads 3.2"),
                "/openapi",
            );
        }
        let info = self.get_obj(self.root, "", "info")?;
        let api_version = self.get_str(info, "/info", "version")?.to_owned();
        let components = self.get_obj(self.root, "", "components")?;
        self.schemas = self.get_obj(components, "/components", "schemas")?;
        let schemas = self.schemas;
        for (name, node) in schemas.iter() {
            if let Node::Object(o) = node
                && o.get("description").is_none()
                && o.get("properties").is_none()
                && (o.get("oneOf").is_some() || o.get("anyOf").is_some())
            {
                self.aliases.insert(name);
            }
        }

        let Methods {
            methods,
            skip,
            envelope_refs: mut response,
            request_refs: request,
        } = self.methods()?;
        let mut types = Vec::new();
        let mut unions = Vec::new();
        for (name, node) in schemas.iter() {
            if skip.contains(name.as_str()) || self.aliases.contains(name.as_str()) {
                continue;
            }
            let at = pointer("/components/schemas", name);
            let o = self.obj(node, &at)?;
            if o.get("oneOf").is_some() || o.get("anyOf").is_some() {
                unions.push(self.union(name, o, &at)?);
            } else {
                types.push(self.object(name, o, &at)?);
            }
        }
        response.extend(self.webhooks()?);
        let mut ir = Ir {
            header: Header {
                api_version,
                api_date: None,
                sources: vec![Source::Openapi],
                html_only: false,
                preview: false,
            },
            types,
            methods,
            enums: vec![],
            unions,
            errors: vec![],
            shortcuts: vec![],
            events: vec![],
        };
        self.check_refs(&ir, request.iter().chain(&response))?;
        self.direction(&mut ir, request, response);
        Ok(ir)
    }

    /// The methods, and what they say about `components.schemas`.
    fn methods(&mut self) -> Result<Methods<'a>, Error> {
        let paths = self.get_obj(self.root, "", "paths")?;
        let mut methods = Vec::new();
        let mut skip = BTreeSet::new();
        let mut envelope_refs = Vec::new();
        let mut request_refs = Vec::new();
        for (key, item) in paths.iter() {
            let at = pointer("/paths", key);
            let item = self.obj(item, &at)?;
            self.keys(item, &at, &PATH_KEYS)?;
            let Some(op) = item.get("post") else {
                if item.get("get").is_some() {
                    // the file server (`/{file_directory}/{file_name}`), not a Bot API method
                    continue;
                }
                return Err(self.error(&at, "path item has no `post` operation"));
            };
            let at = format!("{at}/post");
            let op = self.obj(op, &at)?;
            self.keys(op, &at, &OPERATION_KEYS)?;
            let name = self.get_str(op, &at, "operationId")?.to_owned();
            let doc = self.opt_str(op, &at, "description")?.to_owned();
            let (params, body) = match op.get("requestBody") {
                None => (vec![], None),
                Some(rb) => {
                    let rb = self.request_body(rb, &format!("{at}/requestBody"))?;
                    skip.insert(rb.name);
                    request_refs.extend(rb.extra.map(str::to_owned));
                    (rb.params, Some(rb.body))
                }
            };
            let responses_at = format!("{at}/responses");
            let responses = self.get_obj(op, &at, "responses")?;
            let mut returns = None;
            let mut errors = BTreeMap::new();
            for (status, response) in responses.iter() {
                let rat = pointer(&responses_at, status);
                if status == "200" {
                    returns = Some(self.success(response, &rat)?);
                    continue;
                }
                let (name, envelope) = self.error_response(response, &rat)?;
                errors.insert(status.to_owned(), name);
                if skip.insert(envelope) {
                    envelope_refs.extend(self.schema_refs(envelope)?);
                }
            }
            let Some(returns) = returns else {
                return Err(self.error(&responses_at, "no `200` response"));
            };
            let params = params
                .into_iter()
                .map(|p| Param {
                    name: p.name,
                    doc: p.doc,
                    ty: Fact::explicit(p.ty),
                    required: Fact::explicit(p.required),
                    constant: p.mapped.constant.map(Fact::explicit),
                    default: p.mapped.default.map(Fact::explicit),
                    values: p.mapped.values.map(Fact::explicit),
                    constraints: facts(p.mapped.constraints),
                    deprecated: None,
                })
                .collect();
            methods.push(Method {
                name,
                section: None,
                doc,
                params,
                returns: Fact::explicit(returns),
                body,
                errors,
                deprecated: None,
            });
        }
        Ok(Methods {
            methods,
            skip,
            envelope_refs: self.expand_aliases(envelope_refs)?,
            request_refs: self.expand_aliases(request_refs)?,
        })
    }

    fn request_body(&mut self, node: &'a Node, at: &str) -> Result<RequestBody<'a>, Error> {
        let rb = self.obj(node, at)?;
        self.keys(rb, at, &["required", "content", "description"])?;
        let content = self.get_obj(rb, at, "content")?;
        let cat = format!("{at}/content");
        let [(media_type, mt)] = content.0.as_slice() else {
            return Err(self.error(&cat, "expected exactly one media type"));
        };
        let mat = pointer(&cat, media_type);
        let mt = self.obj(mt, &mat)?;
        self.keys(mt, &mat, &["schema", "encoding"])?;
        let sat = format!("{mat}/schema");
        let schema = self.get_obj(mt, &mat, "schema")?;
        let mut extra = None;
        let target = match media_type.as_str() {
            JSON => {
                self.keys(schema, &sat, &["$ref"])?;
                if mt.get("encoding").is_some() {
                    return Err(self.error(&mat, "`encoding` on a JSON body"));
                }
                self.get_str(schema, &sat, "$ref")?
            }
            MULTIPART => {
                // `allOf: [{$ref: <X>Params}]` plus `unevaluatedProperties`: the extra file parts (`attach://<name>`)
                self.keys(schema, &sat, &["allOf", "unevaluatedProperties"])?;
                let all = self.get(schema, &sat, "allOf")?;
                let [one] = self.arr(all, &format!("{sat}/allOf"))? else {
                    return Err(self.error(&format!("{sat}/allOf"), "expected one `$ref`"));
                };
                let one_at = format!("{sat}/allOf/0");
                let one = self.obj(one, &one_at)?;
                self.keys(one, &one_at, &["$ref"])?;
                if let Some(parts) = schema.get("unevaluatedProperties") {
                    let eat = format!("{sat}/unevaluatedProperties");
                    let parts = self.obj(parts, &eat)?;
                    self.keys(parts, &eat, &["$ref"])?;
                    extra = Some(self.schema_ref(self.get_str(parts, &eat, "$ref")?, &eat)?);
                }
                self.get_str(one, &one_at, "$ref")?
            }
            _ => return Err(self.error(&mat, "unsupported request media type")),
        };
        let name = self.schema_ref(target, &sat)?;
        let bat = pointer("/components/schemas", name);
        let body = self.obj(self.schema(name), &bat)?;
        let params = self.props(body, &bat)?;
        let mut encoding = BTreeMap::new();
        if let Some(enc) = mt.get("encoding") {
            let eat = format!("{mat}/encoding");
            for (param, e) in self.obj(enc, &eat)?.iter() {
                let pat = pointer(&eat, param);
                if !params.iter().any(|p| p.name == *param) {
                    return Err(self.error(&pat, "not a param of the body"));
                }
                let e = self.obj(e, &pat)?;
                self.keys(e, &pat, &["contentType"])?;
                let content_type = self.get_str(e, &pat, "contentType")?;
                encoding.insert(param.clone(), content_type.to_owned());
            }
        }
        let body = Body {
            media_type: media_type.clone(),
            encoding,
        };
        Ok(RequestBody {
            name,
            params,
            body,
            extra,
        })
    }

    /// The `result` of a `200` response.
    fn success(&mut self, node: &'a Node, at: &str) -> Result<TypeRef, Error> {
        let (node, at) = self.follow(node, at)?;
        let response = self.obj(node, &at)?;
        self.keys(response, &at, &RESPONSE_KEYS)?;
        let content = self.get_obj(response, &at, "content")?;
        let jat = pointer(&format!("{at}/content"), JSON);
        let (mt, mat) = self.follow(self.get(content, &format!("{at}/content"), JSON)?, &jat)?;
        let mt = self.obj(mt, &mat)?;
        self.keys(mt, &mat, &["schema"])?;
        let sat = format!("{mat}/schema");
        let envelope = self.get_obj(mt, &mat, "schema")?;
        self.keys(envelope, &sat, &["type", "required", "properties"])?;
        let pat = format!("{sat}/properties");
        let props = self.get_obj(envelope, &sat, "properties")?;
        let rat = format!("{pat}/result");
        let mapped = self.value(self.get(props, &pat, "result")?, &rat)?;
        if mapped.has_facts() {
            return Err(self.error(&rat, "a result with constraints or values"));
        }
        Ok(mapped.ty)
    }

    /// An error response: the response component name and the envelope schema name.
    fn error_response(&mut self, node: &'a Node, at: &str) -> Result<(String, &'a str), Error> {
        let o = self.obj(node, at)?;
        self.keys(o, at, &["$ref"])?;
        let target = self.get_str(o, at, "$ref")?;
        let Some(name) = target
            .strip_prefix("#/components/responses/")
            .filter(|n| !n.contains('/'))
        else {
            return Err(self.error(
                at,
                "an error response must be a `$ref` to a response component",
            ));
        };
        let (response, rat) = self.follow(node, at)?;
        let response = self.obj(response, &rat)?;
        self.keys(response, &rat, &RESPONSE_KEYS)?;
        let cat = format!("{rat}/content");
        let jat = pointer(&cat, JSON);
        let content = self.get_obj(response, &rat, "content")?;
        let (mt, jat) = self.follow(self.get(content, &cat, JSON)?, &jat)?;
        let mt = self.obj(mt, &jat)?;
        self.keys(mt, &jat, &["schema"])?;
        let sat = format!("{jat}/schema");
        let schema = self.get_obj(mt, &jat, "schema")?;
        self.keys(schema, &sat, &["$ref"])?;
        let envelope = self.schema_ref(self.get_str(schema, &sat, "$ref")?, &sat)?;
        Ok((unescape(name), envelope))
    }

    /// The request bodies of `webhooks`: incoming, so response roots.
    fn webhooks(&mut self) -> Result<Vec<String>, Error> {
        let mut roots = Vec::new();
        let Some(hooks) = self.root.get("webhooks") else {
            return Ok(roots);
        };
        for (name, item) in self.obj(hooks, "/webhooks")?.iter() {
            let (item, at) = self.follow(item, &pointer("/webhooks", name))?;
            let item = self.obj(item, &at)?;
            self.keys(item, &at, &PATH_KEYS)?;
            let op = self.get_obj(item, &at, "post")?;
            let at = format!("{at}/post");
            self.keys(op, &at, &OPERATION_KEYS)?;
            let rat = format!("{at}/requestBody");
            let rb = self.get_obj(op, &at, "requestBody")?;
            self.keys(rb, &rat, &["required", "content", "description"])?;
            let cat = format!("{rat}/content");
            for (media_type, mt) in self.get_obj(rb, &rat, "content")?.iter() {
                let mat = pointer(&cat, media_type);
                let mt = self.obj(mt, &mat)?;
                self.keys(mt, &mat, &["schema"])?;
                let sat = format!("{mat}/schema");
                let mapped = self.value(self.get(mt, &mat, "schema")?, &sat)?;
                let mut out = Vec::new();
                collect(&mapped.ty, &mut out);
                roots.extend(out.into_iter().map(str::to_owned));
            }
        }
        Ok(roots)
    }

    fn object(&mut self, name: &str, o: &'a Obj, at: &str) -> Result<Type, Error> {
        if o.get("type").is_none() && o.get("contentMediaType").is_none() {
            return Err(self.error(at, "a schema that is neither an object nor a union"));
        }
        let doc = self.opt_str(o, at, "description")?.to_owned();
        let fields = self
            .props(o, at)?
            .into_iter()
            .map(|p| {
                let usage = Usage {
                    required: Fact::explicit(p.required),
                    constant: p.mapped.constant.map(Fact::explicit),
                    default: p.mapped.default.map(Fact::explicit),
                };
                Field {
                    name: p.name,
                    doc: p.doc,
                    ty: Fact::explicit(p.ty),
                    request: Some(usage.clone()),
                    response: Some(usage),
                    values: p.mapped.values.map(Fact::explicit),
                    constraints: facts(p.mapped.constraints),
                    deprecated: None,
                }
            })
            .collect();
        Ok(Type {
            name: name.to_owned(),
            section: None,
            doc,
            direction: Fact::explicit(Direction::Both),
            fields,
            deprecated: None,
        })
    }

    /// The properties of an object schema (a type or a request body), in source order.
    fn props(&mut self, o: &'a Obj, at: &str) -> Result<Vec<Prop>, Error> {
        self.keys(o, at, &OBJECT_KEYS)?;
        if let Some(t) = o.get("type")
            && t.as_str() != Some("object")
        {
            return Err(self.error(&format!("{at}/type"), "expected `object`"));
        }
        if let Some(all) = o.get("allOf") {
            let aat = format!("{at}/allOf");
            for (i, item) in self.arr(all, &aat)?.iter().enumerate() {
                let iat = format!("{aat}/{i}");
                let item = self.obj(item, &iat)?;
                if item.get("if").is_some()
                    && item.keys().all(|k| ["if", "then", "else"].contains(&k))
                {
                    self.dropped("conditional constraints (`if` / `then` / `else`)", &iat);
                } else if self.one_of_group(item, &iat)? {
                    self.dropped("exactly-one-of field groups (`oneOf` of `required`)", &iat);
                } else {
                    return Err(self.error(&iat, "unsupported `allOf` shape"));
                }
            }
        }
        let mut required = BTreeSet::new();
        if let Some(r) = o.get("required") {
            let rat = format!("{at}/required");
            for (i, name) in self.arr(r, &rat)?.iter().enumerate() {
                let name = self.str(name, &format!("{rat}/{i}"))?;
                if o.get("properties")
                    .and_then(|p| p.as_obj()?.get(name))
                    .is_none()
                {
                    return Err(self.error(&rat, format!("`{name}` is not a property")));
                }
                required.insert(name);
            }
        }
        let mut out = Vec::new();
        if let Some(props) = o.get("properties") {
            let pat = format!("{at}/properties");
            for (name, node) in self.obj(props, &pat)?.iter() {
                let fat = pointer(&pat, name);
                let mapped = self.value(node, &fat)?;
                let doc = self.opt_str(self.obj(node, &fat)?, &fat, "description")?;
                out.push(Prop {
                    name: name.clone(),
                    doc: doc.to_owned(),
                    ty: mapped.ty.clone(),
                    mapped,
                    required: required.contains(name.as_str()),
                });
            }
        }
        Ok(out)
    }

    /// `{oneOf: [{required: [...]}, ...]}`, optionally with per-member `properties` refinements.
    fn one_of_group(&mut self, item: &Obj, at: &str) -> Result<bool, Error> {
        let Some(one_of) = item.get("oneOf") else {
            return Ok(false);
        };
        if item.len() != 1 {
            return Ok(false);
        }
        let members = self.arr(one_of, &format!("{at}/oneOf"))?;
        Ok(members.iter().all(|m| {
            m.as_obj().is_some_and(|m| {
                m.get("required").is_some()
                    && m.keys().all(|k| k == "required" || k == "properties")
            })
        }))
    }

    fn union(&mut self, name: &str, o: &'a Obj, at: &str) -> Result<Union, Error> {
        self.keys(o, at, &UNION_KEYS)?;
        if let Some(t) = o.get("type")
            && t.as_str() != Some("object")
        {
            return Err(self.error(&format!("{at}/type"), "expected `object`"));
        }
        let (key, list) = match (o.get("oneOf"), o.get("anyOf")) {
            (Some(_), Some(_)) => return Err(self.error(at, "both `oneOf` and `anyOf`")),
            (Some(list), _) => ("oneOf", list),
            (_, list) => ("anyOf", list.unwrap_or(&Node::Null)),
        };
        let lat = format!("{at}/{key}");
        let mut members = Vec::new();
        let mut other = Vec::new();
        for (i, item) in self.arr(list, &lat)?.iter().enumerate() {
            let iat = format!("{lat}/{i}");
            let io = self.obj(item, &iat)?;
            if let Some(target) = io.get("$ref") {
                self.keys(io, &iat, &["$ref"])?;
                if !other.is_empty() {
                    return Err(self.error(&iat, "a named member after an unnamed one"));
                }
                let member = self.schema_ref(self.str(target, &format!("{iat}/$ref"))?, &iat)?;
                members.push(member.to_owned());
            } else {
                let mapped = self.value(item, &iat)?;
                if mapped.has_facts() {
                    return Err(self.error(&iat, "an unnamed member with constraints or values"));
                }
                other.push(mapped.ty);
            }
        }
        let discriminator = match o.get("discriminator") {
            None => None,
            Some(d) => Some(self.discriminator(d, &format!("{at}/discriminator"), &members)?),
        };
        Ok(Union {
            name: name.to_owned(),
            section: None,
            doc: self.opt_str(o, at, "description")?.to_owned(),
            members: Fact::explicit(members),
            other,
            discriminator: discriminator.map(Fact::explicit),
            deprecated: None,
        })
    }

    fn discriminator(
        &mut self,
        node: &'a Node,
        at: &str,
        members: &[String],
    ) -> Result<Discriminator, Error> {
        let d = self.obj(node, at)?;
        self.keys(d, at, &["propertyName", "mapping"])?;
        let field = self.get_str(d, at, "propertyName")?.to_owned();
        let mat = format!("{at}/mapping");
        let mut mapping = BTreeMap::new();
        for (tag, target) in self.get_obj(d, at, "mapping")?.iter() {
            let tat = pointer(&mat, tag);
            let member = self.schema_ref(self.str(target, &tat)?, &tat)?;
            if !members.iter().any(|m| m == member) {
                return Err(self.error(&tat, format!("`{member}` is not a member")));
            }
            let tag_const = self.schema(member).as_obj().and_then(|o| {
                o.get("properties")?
                    .as_obj()?
                    .get(&field)?
                    .as_obj()?
                    .get("const")
            });
            if tag_const.and_then(Node::as_str) != Some(tag.as_str()) {
                return Err(self.error(
                    &tat,
                    format!("`{member}.{field}` is not `const: \"{tag}\"`"),
                ));
            }
            mapping.insert(tag.clone(), member.to_owned());
        }
        Ok(Discriminator { field, mapping })
    }

    /// A schema in a type position.
    fn value(&mut self, node: &'a Node, at: &str) -> Result<Mapped, Error> {
        let o = self.obj(node, at)?;
        self.keys(o, at, &VALUE_KEYS)?;
        for key in ["deprecated", "multipleOf", "contentEncoding"] {
            if o.get(key).is_some() {
                self.dropped(&format!("`{key}`"), &pointer(at, key));
            }
        }
        let default = o.get("default").map(Node::to_value);
        if let Some(target) = o.get("$ref") {
            if let Some(key) = o
                .keys()
                .find(|k| !["$ref", "description", "default", "deprecated"].contains(k))
            {
                return Err(self.error(at, format!("`$ref` with `{key}`")));
            }
            let target = self.str(target, &format!("{at}/$ref"))?;
            let name = self.schema_ref(target, at)?;
            let mut mapped = if self.aliases.contains(name) {
                if self.inlining.contains(&name) {
                    return Err(self.error(at, format!("alias cycle through `{name}`")));
                }
                self.inlining.push(name);
                let mapped = self.value(self.schema(name), &pointer("/components/schemas", name));
                self.inlining.pop();
                mapped?
            } else {
                Mapped::of(TypeRef::Ref(name.to_owned()))
            };
            mapped.default = default.or(mapped.default);
            return Ok(mapped);
        }
        let union = match (o.get("oneOf"), o.get("anyOf")) {
            (Some(_), Some(_)) => return Err(self.error(at, "both `oneOf` and `anyOf`")),
            (Some(list), None) => Some(("oneOf", list)),
            (None, Some(list)) => Some(("anyOf", list)),
            (None, None) => None,
        };
        if let Some((key, list)) = union {
            let lat = format!("{at}/{key}");
            let items = self.arr(list, &lat)?;
            if !items.is_empty() && items.iter().all(constraint_only) {
                self.dropped(
                    "alternative constraints (`anyOf` of constraint-only schemas)",
                    &lat,
                );
            } else {
                return self.inline_union(o, items, at, &lat, default);
            }
        }
        let ty = match o
            .get("type")
            .map(|t| self.str(t, &format!("{at}/type")))
            .transpose()?
        {
            None => return Err(self.error(at, "a schema without `type`, `$ref` or `anyOf`")),
            Some("string") if o.get("contentSchema").is_some() => {
                return self.content_schema(o, at, default);
            }
            Some(t) => self.prim(o, t, at)?,
        };
        let mut mapped = Mapped::of(ty);
        if let Some(e) = o.get("enum") {
            let values = self.arr(e, &format!("{at}/enum"))?;
            mapped.values = Some(values.iter().map(Node::to_value).collect());
        }
        match o.get("const") {
            Some(Node::Bool(true)) if mapped.ty == TypeRef::Prim(Prim::Bool) => {
                mapped.ty = TypeRef::Prim(Prim::True);
            }
            Some(c) => mapped.constant = Some(c.to_value()),
            None => {}
        }
        mapped.constraints = self.constraints(o, at)?;
        mapped.default = default;
        Ok(mapped)
    }

    fn prim(&mut self, o: &'a Obj, t: &str, at: &str) -> Result<TypeRef, Error> {
        if o.get("contentSchema").is_some() {
            return Err(self.error(at, format!("`contentSchema` on `{t}`")));
        }
        if o.get("contentMediaType").is_some() {
            return Err(self.error(at, "`contentMediaType` without `contentSchema`"));
        }
        let format = o
            .get("format")
            .map(|f| self.str(f, &format!("{at}/format")))
            .transpose()?;
        let prim = match (t, format) {
            ("integer", None) => Prim::Int,
            ("integer", Some("int32")) => Prim::Int32,
            ("integer", Some("int64")) => Prim::Int64,
            ("number", None | Some("double")) => Prim::Float,
            ("string", None) => Prim::String,
            ("boolean", None) => Prim::Bool,
            ("array", None) => {
                let iat = format!("{at}/items");
                let item = self.value(self.get(o, at, "items")?, &iat)?;
                if item.has_facts() {
                    self.dropped("constraints of array items", &iat);
                }
                return Ok(TypeRef::Array(Box::new(item.ty)));
            }
            ("object", None) => return Err(self.error(at, "an inline object schema")),
            (_, None) => {
                return Err(self.error(&format!("{at}/type"), format!("unknown type `{t}`")));
            }
            (_, Some(f)) => {
                return Err(self.error(&format!("{at}/format"), format!("`{f}` on `{t}`")));
            }
        };
        Ok(TypeRef::Prim(prim))
    }

    /// A JSON-serialized value: `string` + `contentMediaType: application/json` + `contentSchema`.
    fn content_schema(
        &mut self,
        o: &'a Obj,
        at: &str,
        default: Option<Value>,
    ) -> Result<Mapped, Error> {
        if let Some(key) = o.keys().find(|k| {
            ![
                "type",
                "description",
                "default",
                "contentMediaType",
                "contentSchema",
                "deprecated",
            ]
            .contains(k)
        }) {
            return Err(self.error(at, format!("`contentSchema` with `{key}`")));
        }
        if o.get("contentMediaType").and_then(Node::as_str) != Some(JSON) {
            return Err(self.error(
                at,
                "`contentSchema` needs `contentMediaType: application/json`",
            ));
        }
        let mut mapped = self.value(
            self.get(o, at, "contentSchema")?,
            &format!("{at}/contentSchema"),
        )?;
        mapped.default = default.or(mapped.default);
        Ok(mapped)
    }

    /// An inline `anyOf` / `oneOf` of types; member constraints move to the field.
    fn inline_union(
        &mut self,
        o: &'a Obj,
        items: &'a [Node],
        at: &str,
        lat: &str,
        default: Option<Value>,
    ) -> Result<Mapped, Error> {
        if let Some(key) = o.keys().find(|k| {
            ![
                "anyOf",
                "oneOf",
                "description",
                "default",
                "type",
                "deprecated",
            ]
            .contains(k)
        }) {
            return Err(self.error(at, format!("a union with `{key}`")));
        }
        if let Some(t) = o.get("type")
            && t.as_str() != Some("object")
        {
            return Err(self.error(&format!("{at}/type"), "a union with a primitive `type`"));
        }
        if items.is_empty() {
            return Err(self.error(lat, "an empty union"));
        }
        let mut members = Vec::new();
        for (i, item) in items.iter().enumerate() {
            let iat = format!("{lat}/{i}");
            let m = self.value(item, &iat)?;
            if m.values.is_some() || m.constant.is_some() || m.default.is_some() {
                return Err(self.error(&iat, "`enum`, `const` or `default` in a union member"));
            }
            members.push((iat, m));
        }
        // A constraint keyword applies to one JSON type, so a member's constraints mean the same on the field only
        // when no other member has that type.
        let mut constraints = Vec::new();
        for (iat, m) in &members {
            if m.constraints.is_empty() {
                continue;
            }
            let Some(kind) = json_kind(&m.ty) else {
                return Err(self.error(iat, "constraints on a member they cannot apply to"));
            };
            if members
                .iter()
                .filter(|(_, other)| json_kind(&other.ty) == Some(kind))
                .count()
                > 1
            {
                return Err(self.error(
                    iat,
                    format!("constraints on one of several `{kind}` members"),
                ));
            }
            constraints.extend(m.constraints.iter().cloned());
        }
        Ok(Mapped {
            ty: TypeRef::Union(members.into_iter().map(|(_, m)| m.ty).collect()),
            values: None,
            constraints,
            constant: None,
            default,
        })
    }

    fn constraints(&mut self, o: &Obj, at: &str) -> Result<Vec<Constraint>, Error> {
        let mut out = Vec::new();
        for key in CONSTRAINTS {
            let Some(v) = o.get(key) else { continue };
            let kat = pointer(at, key);
            let count = || match v {
                Node::Number(n) => n.as_u64(),
                _ => None,
            };
            let number = || match v {
                Node::Number(n) => Some(n.clone()),
                _ => None,
            };
            let c = match key {
                "minLength" => count().map(Constraint::MinLength),
                "maxLength" => count().map(Constraint::MaxLength),
                "minItems" => count().map(Constraint::MinItems),
                "maxItems" => count().map(Constraint::MaxItems),
                "minimum" => number().map(Constraint::Minimum),
                "maximum" => number().map(Constraint::Maximum),
                _ => v.as_str().map(|p| Constraint::Pattern(p.to_owned())),
            };
            out.push(c.ok_or_else(|| self.error(&kat, "a value of the wrong kind"))?);
        }
        Ok(out)
    }

    /// Replaces each alias among raw schema names with the names its members refer to.
    fn expand_aliases(&self, names: Vec<String>) -> Result<Vec<String>, Error> {
        let mut out = Vec::new();
        let mut seen = BTreeSet::new();
        let mut todo = names;
        while let Some(name) = todo.pop() {
            if !self.aliases.contains(name.as_str()) {
                out.push(name);
            } else if seen.insert(name.clone()) {
                todo.extend(self.schema_refs(&name)?);
            }
        }
        Ok(out)
    }

    /// The schema names of every `$ref` under a schema, each resolved like any other schema ref.
    fn schema_refs(&self, name: &str) -> Result<Vec<String>, Error> {
        let at = pointer("/components/schemas", name);
        let mut targets = Vec::new();
        raw_refs(self.schema(name), &mut targets);
        targets
            .into_iter()
            .map(|t| self.schema_ref(t, &at).map(str::to_owned))
            .collect()
    }

    /// Every ref in the IR names a type or a union (not a body, envelope or alias).
    fn check_refs<'r>(
        &self,
        ir: &Ir,
        roots: impl Iterator<Item = &'r String>,
    ) -> Result<(), Error> {
        let names: BTreeSet<&str> = ir
            .types
            .iter()
            .map(|t| t.name.as_str())
            .chain(ir.unions.iter().map(|u| u.name.as_str()))
            .collect();
        let mut refs: Vec<&str> = roots.map(String::as_str).collect();
        for t in &ir.types {
            t.fields
                .iter()
                .for_each(|f| collect(&f.ty.value, &mut refs));
        }
        for m in &ir.methods {
            m.params
                .iter()
                .for_each(|p| collect(&p.ty.value, &mut refs));
            collect(&m.returns.value, &mut refs);
        }
        for u in &ir.unions {
            refs.extend(u.members.value.iter().map(String::as_str));
            u.other.iter().for_each(|t| collect(t, &mut refs));
        }
        match refs.into_iter().find(|r| !names.contains(r)) {
            Some(r) => Err(self.error(
                &pointer("/components/schemas", r),
                "referenced as a type, but it is a request body, an error envelope or an alias",
            )),
            None => Ok(()),
        }
    }

    fn direction(&mut self, ir: &mut Ir, request_roots: Vec<String>, response_roots: Vec<String>) {
        let mut edges: BTreeMap<&str, Vec<&str>> = BTreeMap::new();
        for t in &ir.types {
            let out = edges.entry(t.name.as_str()).or_default();
            t.fields.iter().for_each(|f| collect(&f.ty.value, out));
        }
        for u in &ir.unions {
            let out = edges.entry(u.name.as_str()).or_default();
            out.extend(u.members.value.iter().map(String::as_str));
            u.other.iter().for_each(|t| collect(t, out));
        }
        let mut request: Vec<&str> = request_roots.iter().map(String::as_str).collect();
        let mut response: Vec<&str> = response_roots.iter().map(String::as_str).collect();
        for m in &ir.methods {
            m.params
                .iter()
                .for_each(|p| collect(&p.ty.value, &mut request));
            collect(&m.returns.value, &mut response);
        }
        let request = reach(&edges, request);
        let response = reach(&edges, response);
        let mut unreached = Vec::new();
        let values: Vec<Direction> = ir
            .types
            .iter()
            .map(|t| {
                let name = t.name.as_str();
                match (request.contains(name), response.contains(name)) {
                    (true, false) => Direction::Request,
                    (false, true) => Direction::Response,
                    (true, true) => Direction::Both,
                    (false, false) => {
                        unreached.push(name.to_owned());
                        Direction::Both
                    }
                }
            })
            .collect();
        for name in unreached {
            let at = pointer("/components/schemas", &name);
            self.warn(
                format!("`{name}` is reached by no method, webhook or error response"),
                &at,
            );
        }
        for (t, value) in ir.types.iter_mut().zip(values) {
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

    /// Follows a `$ref` (if any) to its target and the target's pointer.
    fn follow(&self, node: &'a Node, at: &str) -> Result<(&'a Node, String), Error> {
        match node.as_obj().and_then(|o| o.get("$ref")) {
            None => Ok((node, at.to_owned())),
            Some(target) => {
                let target = self.str(target, &format!("{at}/$ref"))?;
                Ok((self.resolve(target, at)?, target[1..].to_owned()))
            }
        }
    }

    fn resolve(&self, target: &str, at: &str) -> Result<&'a Node, Error> {
        let Some(path) = target.strip_prefix("#/") else {
            return Err(self.error(at, format!("external `$ref` `{target}`")));
        };
        let mut obj = self.root;
        let mut found = None;
        for seg in path.split('/') {
            let node = obj.get(&unescape(seg));
            obj = node.and_then(Node::as_obj).unwrap_or(&EMPTY);
            found = node;
            if found.is_none() {
                break;
            }
        }
        found.ok_or_else(|| self.error(at, format!("unresolved `$ref` `{target}`")))
    }

    /// The name of a `#/components/schemas/<name>` ref; the schema must exist.
    fn schema_ref(&self, target: &str, at: &str) -> Result<&'a str, Error> {
        let name = match target.strip_prefix(SCHEMAS) {
            Some(name) if !name.contains('/') => unescape(name),
            _ => {
                self.resolve(target, at)?;
                return Err(self.error(at, format!("`$ref` `{target}` is not a schema")));
            }
        };
        self.schemas
            .iter()
            .find(|(k, _)| **k == name)
            .map(|(k, _)| k.as_str())
            .ok_or_else(|| self.error(at, format!("unresolved `$ref` `{target}`")))
    }

    fn schema(&self, name: &str) -> &'a Node {
        self.schemas.get(name).unwrap_or(&Node::Null)
    }

    fn keys(&mut self, o: &Obj, at: &str, known: &[&str]) -> Result<(), Error> {
        for key in o.keys() {
            if known.contains(&key) {
                continue;
            }
            if STRUCTURAL.contains(&key) {
                return Err(self.error(&pointer(at, key), format!("unsupported `{key}` here")));
            }
            self.warn(
                format!("unknown keyword `{key}` ignored"),
                &pointer(at, key),
            );
        }
        Ok(())
    }

    fn dropped(&mut self, what: &str, at: &str) {
        self.warn(format!("{what} dropped: the IR has no slot"), at);
    }

    fn warn(&mut self, message: String, at: &str) {
        self.warnings
            .entry(message)
            .or_insert_with(|| at.to_owned());
    }

    fn error(&self, at: &str, message: impl Into<String>) -> Error {
        crate::invalid(self.path, (at.to_owned(), message.into()))
    }

    fn get(&self, o: &'a Obj, at: &str, key: &str) -> Result<&'a Node, Error> {
        o.get(key)
            .ok_or_else(|| self.error(at, format!("missing `{key}`")))
    }

    fn get_obj(&self, o: &'a Obj, at: &str, key: &str) -> Result<&'a Obj, Error> {
        self.obj(self.get(o, at, key)?, &pointer(at, key))
    }

    fn get_str(&self, o: &'a Obj, at: &str, key: &str) -> Result<&'a str, Error> {
        self.str(self.get(o, at, key)?, &pointer(at, key))
    }

    fn opt_str(&self, o: &'a Obj, at: &str, key: &str) -> Result<&'a str, Error> {
        o.get(key)
            .map_or(Ok(""), |v| self.str(v, &pointer(at, key)))
    }

    fn obj(&self, node: &'a Node, at: &str) -> Result<&'a Obj, Error> {
        node.as_obj()
            .ok_or_else(|| self.error(at, "expected an object"))
    }

    fn arr(&self, node: &'a Node, at: &str) -> Result<&'a [Node], Error> {
        match node {
            Node::Array(items) => Ok(items),
            _ => Err(self.error(at, "expected an array")),
        }
    }

    fn str(&self, node: &'a Node, at: &str) -> Result<&'a str, Error> {
        node.as_str()
            .ok_or_else(|| self.error(at, "expected a string"))
    }
}

/// The JSON type the constraint keywords of a value of `ty` apply to; `None` for refs, booleans and unions.
fn json_kind(ty: &TypeRef) -> Option<&'static str> {
    match ty {
        TypeRef::Prim(Prim::String) => Some("string"),
        TypeRef::Prim(Prim::Int | Prim::Int32 | Prim::Int64 | Prim::Float) => Some("number"),
        TypeRef::Array(_) => Some("array"),
        _ => None,
    }
}

/// A schema with no type of its own (`{minimum: 60, maximum: 86400}`, `{enum: [0]}`).
fn constraint_only(node: &Node) -> bool {
    node.as_obj().is_some_and(|o| {
        o.len() > 0
            && o.keys()
                .all(|k| k == "enum" || k == "const" || CONSTRAINTS.contains(&k))
    })
}

fn facts(constraints: Vec<Constraint>) -> Vec<Fact<Constraint>> {
    constraints.into_iter().map(Fact::explicit).collect()
}

/// Decodes one JSON pointer segment.
fn unescape(segment: &str) -> String {
    segment.replace("~1", "/").replace("~0", "~")
}

/// Appends a JSON pointer segment.
fn pointer(at: &str, key: &str) -> String {
    format!("{at}/{}", key.replace('~', "~0").replace('/', "~1"))
}

/// Every `$ref` target under `node`.
fn raw_refs<'n>(node: &'n Node, out: &mut Vec<&'n str>) {
    match node {
        Node::Object(o) => {
            for (key, value) in o.iter() {
                match (key.as_str(), value.as_str()) {
                    ("$ref", Some(target)) => out.push(target),
                    _ => raw_refs(value, out),
                }
            }
        }
        Node::Array(items) => items.iter().for_each(|i| raw_refs(i, out)),
        _ => {}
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

/// A JSON value that keeps object key order: the workspace `serde_json` has no `preserve_order`, and enabling it
/// would change `Value` everywhere it is unified.
#[derive(Debug, Clone, PartialEq)]
enum Node {
    Null,
    Bool(bool),
    Number(Number),
    String(String),
    Array(Vec<Node>),
    Object(Obj),
}

#[derive(Debug, Clone, PartialEq, Default)]
struct Obj(Vec<(String, Node)>);

static EMPTY: Obj = Obj(Vec::new());

impl Obj {
    fn get(&self, key: &str) -> Option<&Node> {
        self.0.iter().find(|(k, _)| k == key).map(|(_, v)| v)
    }

    fn keys(&self) -> impl Iterator<Item = &str> {
        self.0.iter().map(|(k, _)| k.as_str())
    }

    fn iter(&self) -> impl Iterator<Item = (&String, &Node)> {
        self.0.iter().map(|(k, v)| (k, v))
    }

    fn len(&self) -> usize {
        self.0.len()
    }
}

impl Node {
    fn as_obj(&self) -> Option<&Obj> {
        match self {
            Node::Object(o) => Some(o),
            _ => None,
        }
    }

    fn as_str(&self) -> Option<&str> {
        match self {
            Node::String(s) => Some(s),
            _ => None,
        }
    }

    fn to_value(&self) -> Value {
        match self {
            Node::Null => Value::Null,
            Node::Bool(b) => Value::Bool(*b),
            Node::Number(n) => Value::Number(n.clone()),
            Node::String(s) => Value::String(s.clone()),
            Node::Array(items) => Value::Array(items.iter().map(Node::to_value).collect()),
            Node::Object(o) => {
                Value::Object(o.iter().map(|(k, v)| (k.clone(), v.to_value())).collect())
            }
        }
    }
}

impl<'de> Deserialize<'de> for Node {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Node, D::Error> {
        deserializer.deserialize_any(NodeVisitor)
    }
}

struct NodeVisitor;

impl<'de> Visitor<'de> for NodeVisitor {
    type Value = Node;

    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("a JSON value")
    }

    fn visit_unit<E>(self) -> Result<Node, E> {
        Ok(Node::Null)
    }

    fn visit_bool<E>(self, v: bool) -> Result<Node, E> {
        Ok(Node::Bool(v))
    }

    fn visit_i64<E>(self, v: i64) -> Result<Node, E> {
        Ok(Node::Number(v.into()))
    }

    fn visit_u64<E>(self, v: u64) -> Result<Node, E> {
        Ok(Node::Number(v.into()))
    }

    fn visit_f64<E: serde::de::Error>(self, v: f64) -> Result<Node, E> {
        Number::from_f64(v)
            .map(Node::Number)
            .ok_or_else(|| E::custom("a non-finite number"))
    }

    fn visit_str<E>(self, v: &str) -> Result<Node, E> {
        Ok(Node::String(v.to_owned()))
    }

    fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Node, A::Error> {
        let mut items = Vec::new();
        while let Some(item) = seq.next_element()? {
            items.push(item);
        }
        Ok(Node::Array(items))
    }

    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Node, A::Error> {
        let mut entries: Vec<(String, Node)> = Vec::new();
        let mut seen = BTreeSet::new();
        while let Some((key, value)) = map.next_entry::<String, Node>()? {
            if !seen.insert(key.clone()) {
                return Err(A::Error::custom(format!("duplicate key `{key}`")));
            }
            entries.push((key, value));
        }
        Ok(Node::Object(Obj(entries)))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn node_rejects_non_json_input() {
        let bytes = serde::de::value::BytesDeserializer::<serde::de::value::Error>::new(b"x");
        let error = Node::deserialize(bytes).unwrap_err().to_string();
        assert!(error.contains("expected a JSON value"), "{error}");
    }
}
