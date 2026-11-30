//! A `*_ext.rs` member named like a generated one fails compilation (B-10, D11).
//!
//! `views/types/user_ext.rs` holds a `#[cfg(aiogram_ext_collision)]` block with a
//! `first_name` getter; this test builds the crate with that cfg and expects E0592.
#![allow(clippy::unwrap_used)]

use std::path::PathBuf;
use std::process::Command;

#[test]
fn ext_member_named_like_a_generated_getter_does_not_compile() {
    // its own target dir: a different RUSTFLAGS would rebuild the main one from scratch
    let target = PathBuf::from(env!("CARGO_TARGET_TMPDIR")).join("ext-collision");
    let out = Command::new(env!("CARGO"))
        .args([
            "check",
            "-p",
            "aiogram-core",
            "--lib",
            "--message-format=short",
            // CI sets CARGO_TERM_COLOR=always, and ANSI codes would split the matched message
            "--color",
            "never",
        ])
        .current_dir(env!("CARGO_MANIFEST_DIR"))
        .env("CARGO_TARGET_DIR", &target)
        // under cargo-llvm-cov the instrumentation flags come in these; the probe needs only the cfg
        .env_remove("CARGO_ENCODED_RUSTFLAGS")
        .env_remove("RUSTC_WORKSPACE_WRAPPER")
        .env("RUSTFLAGS", "--cfg aiogram_ext_collision")
        .output()
        .unwrap();
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(!out.status.success(), "{stderr}");
    assert!(
        stderr.contains("error[E0592]: duplicate definitions with name `first_name`"),
        "{stderr}"
    );
}
