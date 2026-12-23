//! Filesystem tests for the checkout-aware launch default.

use std::fs;
use std::path::PathBuf;

use super::{checkout_root, checkout_server};

fn fake_checkout() -> (tempfile::TempDir, PathBuf) {
    let dir = tempfile::tempdir().unwrap();
    let root = dir.path().to_path_buf();
    fs::create_dir_all(root.join("vibe/cli-rust")).unwrap();
    fs::write(root.join("vibe/cli-rust/Cargo.toml"), "[package]").unwrap();
    (dir, root)
}

#[test]
fn a_nested_path_resolves_its_checkout_root() {
    let (_dir, root) = fake_checkout();
    let nested = root.join("vibe/cli-rust/src");
    fs::create_dir_all(&nested).unwrap();
    assert_eq!(checkout_root(&nested).as_deref(), Some(root.as_path()));
}

#[test]
fn the_checkout_root_itself_resolves() {
    let (_dir, root) = fake_checkout();
    assert_eq!(checkout_root(&root).as_deref(), Some(root.as_path()));
}

#[test]
fn a_path_outside_any_checkout_has_no_root() {
    let dir = tempfile::tempdir().unwrap();
    let nested = dir.path().join("a/b");
    fs::create_dir_all(&nested).unwrap();
    assert_eq!(checkout_root(&nested), None);
}

#[test]
fn a_directory_without_the_marker_is_not_a_root() {
    let dir = tempfile::tempdir().unwrap();
    fs::create_dir_all(dir.path().join("vibe/cli-rust")).unwrap();
    assert_eq!(checkout_root(dir.path()), None);
}

#[test]
fn a_checkout_with_a_venv_server_yields_its_path() {
    let (_dir, root) = fake_checkout();
    let server = root.join(".venv/bin/vibe-app-server");
    fs::create_dir_all(server.parent().unwrap()).unwrap();
    fs::write(&server, "#!/usr/bin/env python").unwrap();
    assert_eq!(checkout_server(&root).as_deref(), Some(server.as_path()));
}

#[test]
fn a_checkout_without_a_venv_server_yields_none() {
    let (_dir, root) = fake_checkout();
    assert_eq!(checkout_server(&root), None);
}

#[test]
fn the_marker_must_be_a_file() {
    let dir = tempfile::tempdir().unwrap();
    fs::create_dir_all(dir.path().join("vibe/cli-rust/Cargo.toml")).unwrap();
    assert_eq!(checkout_root(dir.path()), None);
}
