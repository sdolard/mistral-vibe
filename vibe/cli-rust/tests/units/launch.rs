//! `resolve_launch` precedence: replay -> CMD (full command) -> BIN (single
//! binary) -> the binary's own checkout -> the `uv run` default.

use std::path::PathBuf;

use vibe_rs::server::{
    Launch, DEFAULT_APP_SERVER_ARGS, NO_TARGET_PRELOAD_ARG, PEER_REGISTRY_ARG, UV_PYTHON_REQUEST,
};
use vibe_rs::startup::resolve_launch;

fn cwd() -> Option<PathBuf> {
    Some(PathBuf::from("/work"))
}

fn checkout() -> Option<Launch> {
    Some(Launch {
        program: "/checkout/.venv/bin/vibe-app-server".into(),
        args: DEFAULT_APP_SERVER_ARGS
            .iter()
            .map(|s| (*s).to_owned())
            .collect(),
        cwd: None,
        from_cmd: false,
    })
}

#[test]
fn cmd_is_split_into_program_and_args_without_default_args() {
    let launch = resolve_launch(
        Some("uv run --with-editable ../harness vibe-app-server".into()),
        None,
        None,
        false,
        cwd(),
        None,
    );
    assert_eq!(launch.program, "uv");
    assert_eq!(
        launch.args,
        vec!["run", "--with-editable", "../harness", "vibe-app-server",]
    );
    assert_eq!(launch.cwd, cwd());
}

#[test]
fn bin_is_trimmed_with_default_args() {
    let launch = resolve_launch(
        None,
        Some("  /venv/bin/vibe-app-server  ".into()),
        None,
        false,
        cwd(),
        None,
    );
    assert_eq!(launch.program, "/venv/bin/vibe-app-server");
    assert_eq!(launch.args, DEFAULT_APP_SERVER_ARGS);
}

#[test]
fn cmd_preserves_quoted_paths_with_spaces() {
    let launch = resolve_launch(
        Some(r#"uv run --with-editable "/a b/harness" vibe-app-server"#.into()),
        None,
        None,
        false,
        cwd(),
        None,
    );
    assert_eq!(launch.program, "uv");
    assert_eq!(
        launch.args,
        vec!["run", "--with-editable", "/a b/harness", "vibe-app-server",]
    );
}

#[test]
fn cmd_unbalanced_quotes_fall_back_to_whitespace_split() {
    // shlex returns None on an unterminated quote; the launcher must degrade to
    // a whitespace split instead of panicking or dropping the command.
    let launch = resolve_launch(
        Some(r#"uv run "unterminated"#.into()),
        None,
        None,
        false,
        cwd(),
        None,
    );
    assert_eq!(launch.program, "uv");
    assert_eq!(launch.args, vec!["run", "\"unterminated"]);
}

#[test]
fn cmd_wins_over_bin() {
    let launch = resolve_launch(
        Some("uv run vibe-app-server".into()),
        Some("/venv/bin/vibe-app-server".into()),
        None,
        false,
        cwd(),
        None,
    );
    assert_eq!(launch.program, "uv");
    assert_eq!(launch.args.first().map(String::as_str), Some("run"));
}

#[test]
fn blank_cmd_and_bin_fall_back_to_default() {
    let launch = resolve_launch(
        Some("   ".into()),
        Some("".into()),
        None,
        false,
        cwd(),
        None,
    );
    assert_eq!(launch.program, "uv");
    assert_eq!(
        launch.args,
        vec![
            "run",
            "--quiet",
            "--python",
            UV_PYTHON_REQUEST,
            "vibe-app-server",
            "--cli-plugins",
        ]
    );
    assert_eq!(launch.cwd, cwd());
}

#[test]
fn default_launch_pins_a_gil_build_of_a_supported_python() {
    // uv selects free-threaded Python builds without an explicit request,
    // and the locked dependencies ship no free-threaded wheels.
    let launch = resolve_launch(None, None, None, false, cwd(), None);
    let python = launch
        .args
        .windows(2)
        .find(|pair| pair[0] == "--python")
        .map(|pair| pair[1].clone());
    assert_eq!(python.as_deref(), Some(UV_PYTHON_REQUEST));
    assert!(UV_PYTHON_REQUEST.ends_with("+gil"));
    assert!(UV_PYTHON_REQUEST.contains(">=3.12"));
}

#[test]
fn replay_bin_wins_when_replaying() {
    let launch = resolve_launch(
        Some("uv run vibe-app-server".into()),
        Some("/venv/bin/vibe-app-server".into()),
        Some("/tmp/replay-bin".into()),
        true,
        cwd(),
        checkout(),
    );
    assert_eq!(launch.program, "/tmp/replay-bin");
    assert!(launch.args.is_empty());
}

#[test]
fn a_launch_without_target_preload_keeps_its_command_and_adds_the_flag_last() {
    let launch = resolve_launch(
        None,
        Some("/venv/bin/vibe-app-server".into()),
        None,
        false,
        cwd(),
        None,
    )
    .without_target_preload();
    assert_eq!(launch.program, "/venv/bin/vibe-app-server");
    assert_eq!(launch.args, ["--cli-plugins", NO_TARGET_PRELOAD_ARG]);
    assert_eq!(launch.cwd, cwd());
}

#[test]
fn replay_bin_ignored_when_not_replaying() {
    let launch = resolve_launch(
        None,
        None,
        Some("/tmp/replay-bin".into()),
        false,
        cwd(),
        None,
    );
    assert_eq!(launch.program, "uv");
}

#[test]
fn the_checkout_beats_the_uv_default_and_keeps_the_resolved_cwd() {
    let launch = resolve_launch(None, None, None, false, cwd(), checkout());
    assert_eq!(launch.program, "/checkout/.venv/bin/vibe-app-server");
    assert_eq!(launch.args, DEFAULT_APP_SERVER_ARGS);
    assert_eq!(launch.cwd, cwd());
}

#[test]
fn cmd_beats_the_checkout() {
    let launch = resolve_launch(
        Some("uv run vibe-app-server".into()),
        None,
        None,
        false,
        cwd(),
        checkout(),
    );
    assert_eq!(launch.program, "uv");
}

#[test]
fn bin_beats_the_checkout() {
    let launch = resolve_launch(
        None,
        Some("/venv/bin/vibe-app-server".into()),
        None,
        false,
        cwd(),
        checkout(),
    );
    assert_eq!(launch.program, "/venv/bin/vibe-app-server");
}

#[test]
fn only_a_cmd_launch_is_marked_from_cmd() {
    assert!(resolve_launch(Some("sh x".into()), None, None, false, cwd(), None).from_cmd);
    assert!(!resolve_launch(None, None, None, false, cwd(), None).from_cmd);
    assert!(!resolve_launch(None, Some("/b".into()), None, false, cwd(), None).from_cmd);
}

#[test]
fn a_cmd_launch_never_gets_the_peer_registry_flag() {
    // The isolated fake servers are libtest binaries: an appended flag they
    // do not know kills them before the handshake (issue #4 class).
    let launch = resolve_launch(
        Some("sh fake-server".into()),
        None,
        None,
        false,
        cwd(),
        None,
    )
    .with_peer_registry();
    assert!(!launch.args.iter().any(|a| a == PEER_REGISTRY_ARG));
}

#[test]
fn default_and_bin_launches_get_the_peer_registry_flag() {
    for launch in [
        resolve_launch(None, None, None, false, cwd(), None),
        resolve_launch(
            None,
            Some("/venv/bin/vibe-app-server".into()),
            None,
            false,
            cwd(),
            None,
        ),
        resolve_launch(None, None, None, false, cwd(), checkout()),
    ] {
        let launch = launch.with_peer_registry();
        assert_eq!(
            launch.args.last().map(String::as_str),
            Some(PEER_REGISTRY_ARG)
        );
    }
}
