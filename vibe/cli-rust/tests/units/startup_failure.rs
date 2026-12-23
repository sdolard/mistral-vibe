//! Startup failures reach Sentry only as client bugs, grouped by category.

use vibe_rs::server::{RequestFailure, RpcError};
use vibe_rs::startup::failure::{
    message, server_closed, skew_hint, startup_fingerprint, ServerFailure,
};

fn fingerprint(category: &str) -> Option<[String; 2]> {
    Some(["vibe-rs-startup".to_owned(), category.to_owned()])
}

#[test]
fn server_errors_are_left_to_the_server() {
    let refused = RpcError::synthetic("internal_error", "MCP server 'gh-alice' failed to start");
    let error = anyhow::Error::new(RequestFailure::Rpc(refused)).context("session/start failed");
    assert_eq!(startup_fingerprint(&error), None);
}

#[test]
fn a_worktree_the_server_could_not_prepare_is_not_reported() {
    let failure = ServerFailure("fatal: '/Users/bob/proj' is not a git repository".to_owned());
    assert_eq!(startup_fingerprint(&anyhow::Error::new(failure)), None);
}

#[test]
fn a_dead_app_server_groups_into_one_issue() {
    let error = anyhow::Error::new(RequestFailure::AppServerClosed).context("session/ready/wait");
    assert_eq!(
        startup_fingerprint(&error),
        fingerprint("app_server_closed")
    );
}

#[test]
fn a_client_bug_never_carries_its_message_into_the_fingerprint() {
    let error = anyhow::anyhow!("missing field `id`").context("session 42 state is malformed");
    assert_eq!(startup_fingerprint(&error), fingerprint("unclassified"));
}

#[test]
fn a_broken_environment_is_not_reported() {
    for kind in [
        std::io::ErrorKind::BrokenPipe,
        std::io::ErrorKind::WouldBlock,
    ] {
        let error = anyhow::Error::new(std::io::Error::from(kind)).context("spawn app-server");
        assert_eq!(startup_fingerprint(&error), None, "{kind:?}");
    }
}

#[test]
fn a_closed_server_message_carries_the_skew_hint() {
    let error = anyhow::Error::new(RequestFailure::AppServerClosed).context("initialize failed");
    assert!(server_closed(&error));
    let text = message(&error);
    assert!(text.contains("initialize failed: app-server closed"));
    assert!(text.contains("VIBE_APP_SERVER_BIN"));
    assert!(text.contains(env!("CARGO_PKG_VERSION")));
}

#[test]
fn an_rpc_error_message_stays_plain() {
    let refused = RpcError::synthetic("invalid_params", "Unknown model: nope");
    let error = anyhow::Error::new(RequestFailure::Rpc(refused)).context("session/start failed");
    assert!(!server_closed(&error));
    let text = message(&error);
    assert!(text.contains("session/start failed"));
    assert!(!text.contains("VIBE_APP_SERVER_BIN"));
}

#[test]
fn the_skew_hint_names_the_version_and_the_overrides() {
    let hint = skew_hint();
    assert!(hint.contains(env!("CARGO_PKG_VERSION")));
    assert!(hint.contains("VIBE_APP_SERVER_BIN"));
    assert!(hint.contains("VIBE_APP_SERVER_CMD"));
    assert!(hint.contains("source checkout"));
}
