//! `cargo xtask butcher <cmd>`. Every command is a stub until the plan that owns it fills it in.

use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::process::ExitCode;

use clap::{Args, Parser, Subcommand};

use crate::ir::Ir;
use crate::manifest::{Manifest, SourceRecord};
use crate::merge::{self, Previous, Report};
use crate::overlay::{self, Overlay};
use crate::sources::{errors, html, openapi};
use crate::{Error, bundle, dsl, fetch, resolve};

#[derive(Debug, Parser)]
#[command(name = "butcher", about = "Reproducible Bot API code generator")]
pub struct Cli {
    #[command(subcommand)]
    pub command: Command,
}

#[derive(Debug, Clone, PartialEq, Eq, Subcommand)]
pub enum Command {
    /// Download the Bot API sources into the cache (C-02)
    Fetch(FetchArgs),
    /// Sources -> per-adapter IR + merged IR + manifest (C-03..C-08)
    Build(BuildArgs),
    /// Write generated files from the IR (C-12+)
    Emit,
    /// Structured change list between two snapshots (C-10)
    Diff,
    /// Offline CI gate (C-23)
    Check,
    /// One-off `.butcher/**` migration (C-11)
    ImportLegacy,
}

#[derive(Debug, Clone, PartialEq, Eq, Args)]
pub struct FetchArgs {
    /// The Bot API page
    #[arg(long, default_value = fetch::HTML_URL)]
    pub html: String,
    /// An optional preview page (e.g. https://corefork.telegram.org/bots/api)
    #[arg(long)]
    pub preview: Option<String>,
    /// The machine-readable schema; HTML served here counts as unreachable
    #[arg(long, default_value = fetch::OPENAPI_URL)]
    pub openapi: String,
    #[arg(long, default_value = fetch::ERRORS_URL)]
    pub errors: String,
    #[arg(long, default_value = fetch::DEFAULT_CACHE)]
    pub cache: PathBuf,
    /// After fetching, pack the cached sources and manifest.toml into this tar.gz
    #[arg(long, value_name = "FILE")]
    pub bundle: Option<PathBuf>,
}

#[derive(Debug, Clone, PartialEq, Eq, Args)]
pub struct BuildArgs {
    #[arg(long, default_value = fetch::DEFAULT_CACHE)]
    pub cache: PathBuf,
    /// Read the sources from a bundle made by `fetch --bundle` instead of the cache
    #[arg(long, value_name = "BUNDLE")]
    pub offline: Option<PathBuf>,
    #[arg(long, default_value = "butcher/overlay")]
    pub overlay: PathBuf,
    /// The snapshot goes to `<SNAPSHOTS>/<api_version>/`; every other version directory there is deleted
    #[arg(long, default_value = "butcher/snapshots")]
    pub snapshots: PathBuf,
    /// The previous snapshot [default: the one directory under --snapshots]
    #[arg(long, value_name = "DIR")]
    pub previous: Option<PathBuf>,
    /// The disagreement report, written by every build that gets as far as comparing
    #[arg(long, default_value = "target/butcher/report.json")]
    pub report: PathBuf,
}

/// Runs a command; `Err` is the message for stderr.
pub fn run(command: Command) -> Result<(), String> {
    let (name, owner) = match command {
        Command::Fetch(args) => return run_fetch(args).map_err(|e| e.to_string()),
        Command::Build(args) => return run_build(&args).map_err(|e| e.to_string()),
        Command::Emit => ("emit", "C-12+"),
        Command::Diff => ("diff", "C-10"),
        Command::Check => ("check", "C-23"),
        Command::ImportLegacy => ("import-legacy", "C-11"),
    };
    // ponytail: stubs exit 1 so a CI step wired to one cannot pass silently
    Err(format!(
        "butcher {name}: not implemented (owned by {owner})"
    ))
}

fn run_fetch(args: FetchArgs) -> Result<(), crate::Error> {
    let opts = fetch::Options {
        html: args.html,
        preview: args.preview,
        openapi: args.openapi,
        errors: args.errors,
        cache: args.cache,
        ..fetch::Options::default()
    };
    let fetched = fetch::fetch(&opts)?;
    for (name, record) in fetched.records() {
        println!("{name}: {:?} {}", record.status, record.url);
    }
    if let Some(out) = args.bundle {
        bundle::pack(&opts.cache, &out)?;
        println!("bundle: {}", out.display());
    }
    Ok(())
}

const SNAPSHOT_FILES: [&str; 5] = [
    "ir.html.json",
    "ir.openapi.json",
    "ir.errors.json",
    "ir.json",
    "manifest.toml",
];

fn run_build(args: &BuildArgs) -> Result<(), Error> {
    // the sources come from the cache or a bundle, never the network (D118)
    let fetched = match &args.offline {
        Some(bundle) => bundle::unpack(bundle, &args.cache)?,
        None => fetch::Fetched::load(&args.cache)?,
    };
    let blob = |record: &SourceRecord| record.sha256.as_ref().map(|sha| args.cache.join(sha));
    let sources = &fetched.sources;
    let overlay = Overlay::load(&args.overlay)?;
    let pins = &overlay.heuristics.resolve;

    let page = blob(&sources.html)
        .ok_or_else(|| Error::Build("the HTML page is unreachable".to_owned()))?;
    let text = crate::read(&page)?;
    let preview = match sources.preview.as_ref().and_then(blob) {
        Some(path) => Some((crate::read(&path)?, path)),
        None => None,
    };
    let html = html::parse(
        html::Page {
            path: &page,
            text: &text,
        },
        preview
            .as_ref()
            .map(|(text, path)| html::Page { path, text }),
        &overlay.heuristics.returns,
    )
    .map_err(|errors| {
        let lines: Vec<String> = errors.iter().map(Error::to_string).collect();
        Error::Build(lines.join("\n"))
    })?;
    let schema = match sources.openapi.as_ref().and_then(blob) {
        Some(path) => {
            let parsed = openapi::parse(&path)?;
            warn("openapi", &parsed.warnings);
            Some(parsed.ir)
        }
        None => None,
    };

    let previous_dir = match &args.previous {
        Some(dir) => Some(dir.clone()),
        None => current_snapshot(&args.snapshots)?,
    };
    let (errors_ir, errors_reused) = match sources.errors.as_ref().and_then(blob) {
        Some(path) => {
            let parsed = errors::parse(&path)?;
            warn("errors", &parsed.warnings);
            (Some(parsed.ir), false)
        }
        None => {
            let reused = match &previous_dir {
                Some(dir) => load_if_exists(&dir.join("ir.errors.json"))?,
                None => None,
            };
            let found = reused.is_some();
            (reused, found)
        }
    };

    let same = schema
        .as_ref()
        .filter(|s| s.header.api_version == html.header.api_version);
    let result = match same {
        Some(schema) => merge::merge(&html, schema, errors_ir.as_ref(), pins),
        None => {
            let previous = match &previous_dir {
                Some(dir) => Some(Previous {
                    html: Ir::load(&dir.join("ir.html.json"))?,
                    openapi: load_if_exists(&dir.join("ir.openapi.json"))?,
                    merged: Ir::load(&dir.join("ir.json"))?,
                }),
                None => None,
            };
            if let Some(prev) = &previous {
                let merged = !prev.merged.header.html_only;
                // R24 re-merges a merged snapshot from its schema IR: never skip that silently
                if merged && prev.openapi.is_none() {
                    return Err(Error::Build(format!(
                        "the previous snapshot of {} was merged but has no ir.openapi.json",
                        prev.merged.header.api_version
                    )));
                }
                // a failed or lagging schema fetch must not turn a merged snapshot of this version html-only
                if merged && prev.merged.header.api_version == html.header.api_version {
                    return Err(Error::Build(format!(
                        "no schema of {} (unreachable or another version), but the previous snapshot of it was \
                         merged with one; fetch again",
                        html.header.api_version
                    )));
                }
            }
            merge::html_only(&html, errors_ir.as_ref(), previous.as_ref(), pins)
        }
    };
    let report = match &result {
        Ok((_, report)) => report,
        Err(report) => &**report,
    };
    create_dir(args.report.parent().unwrap_or(Path::new("")))?;
    crate::write(&args.report, &report.to_json()?)?;
    let (ir, report) = result.map_err(|report| failure(&report, &args.report))?;
    // the emit IR is not written (emitters recompute it): resolving it checks the overlay against the merged IR
    let emit = resolve::resolve(&ir, &html, &overlay, &dsl::Helpers::new()).map_err(|errors| {
        // every resolve error is an `Error::Build`: keep one `build:` prefix
        let lines: Vec<String> = errors
            .iter()
            .map(|e| e.to_string().trim_start_matches("build: ").to_owned())
            .collect();
        Error::Build(lines.join("\n"))
    })?;
    warn("resolve", &emit.warnings);

    let version = ir.header.api_version.clone();
    let dir = args.snapshots.join(&version);
    create_dir(&dir)?;
    for name in SNAPSHOT_FILES {
        let path = dir.join(name);
        if path.exists() {
            std::fs::remove_file(&path).map_err(|source| Error::Io { path, source })?;
        }
    }
    html.write(&dir.join("ir.html.json"))?;
    if let Some(schema) = same {
        schema.write(&dir.join("ir.openapi.json"))?;
    }
    if let Some(e) = &errors_ir {
        e.write(&dir.join("ir.errors.json"))?;
    }
    ir.write(&dir.join("ir.json"))?;
    let manifest = Manifest {
        api_version: version.clone(),
        butcher: env!("CARGO_PKG_VERSION").to_owned(),
        html_only: ir.header.html_only,
        errors_reused,
        overlay_sha256: Some(overlay::digest(&args.overlay)?),
        ledger_sha256: None,
        sources: fetched.sources.clone(),
    };
    manifest.write(&dir.join("manifest.toml"))?;
    // current version only: git history is the archive
    for old in snapshot_dirs(&args.snapshots)? {
        if old.file_name().is_some_and(|n| n != version.as_str()) {
            std::fs::remove_dir_all(&old).map_err(|source| Error::Io { path: old, source })?;
        }
    }

    let kind = if ir.header.html_only {
        "html-only"
    } else {
        "merged"
    };
    let docs = report
        .disagreements
        .iter()
        .filter(|d| d.class == merge::Class::Doc)
        .count();
    println!("build: {} ({kind}, {docs} doc warnings)", dir.display());
    Ok(())
}

/// What an adapter dropped, on stderr: the build still passes.
fn warn(source: &str, warnings: &[String]) {
    for warning in warnings {
        eprintln!("{source}: warning: {warning}");
    }
}

fn failure(report: &Report, path: &Path) -> Error {
    let open = report
        .disagreements
        .iter()
        .filter(|d| d.class != merge::Class::Doc && d.resolved.is_none())
        .count();
    Error::Build(format!(
        "{open} unresolved disagreements, {} stale pins, {} dangling references; see {}",
        report.stale_pins.len(),
        report.dangling.len(),
        path.display()
    ))
}

fn create_dir(dir: &Path) -> Result<(), Error> {
    std::fs::create_dir_all(dir).map_err(|source| Error::Io {
        path: dir.to_owned(),
        source,
    })
}

fn load_if_exists(path: &Path) -> Result<Option<Ir>, Error> {
    if path.exists() {
        Ir::load(path).map(Some)
    } else {
        Ok(None)
    }
}

/// Snapshot directories under `dir` (those holding a `manifest.toml`), sorted; none when `dir` is missing. Nothing
/// else there is read or deleted.
fn snapshot_dirs(dir: &Path) -> Result<Vec<PathBuf>, Error> {
    if !dir.exists() {
        return Ok(Vec::new());
    }
    let io = |source| Error::Io {
        path: dir.to_owned(),
        source,
    };
    let mut out = Vec::new();
    for entry in std::fs::read_dir(dir).map_err(io)? {
        let path = entry.map_err(io)?.path();
        if path.join("manifest.toml").is_file() {
            out.push(path);
        }
    }
    out.sort();
    Ok(out)
}

/// The one snapshot directory under `snapshots` (D118 keeps only the current version).
fn current_snapshot(snapshots: &Path) -> Result<Option<PathBuf>, Error> {
    let mut dirs = snapshot_dirs(snapshots)?;
    if dirs.len() > 1 {
        return Err(Error::Build(format!(
            "{}: {} snapshot directories, expected at most one (pass --previous)",
            snapshots.display(),
            dirs.len()
        )));
    }
    Ok(dirs.pop())
}

pub fn exit(result: Result<(), String>) -> ExitCode {
    match result {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("{message}");
            ExitCode::FAILURE
        }
    }
}

pub fn main(args: impl IntoIterator<Item = OsString>) -> ExitCode {
    exit(run(Cli::parse_from(args).command))
}
