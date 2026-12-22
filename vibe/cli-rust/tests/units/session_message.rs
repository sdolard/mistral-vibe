//! Peer display markers produce visible untrusted-input labels.

use serde_json::{json, Value};
use vibe_rs::display_content::peer_label;

fn display(marker: Value) -> Value {
    json!({"version": "1", "host": "vibe", "content": [marker]})
}

#[test]
fn peer_label_names_the_sender_and_kind() {
    for kind in ["reply", "question", "report"] {
        let display = display(json!({
            "type": "vibe.session_message",
            "sessionId": "12345678-abcd",
            "title": "Coordinator",
            "kind": kind,
        }));
        assert_eq!(
            peer_label(Some(&display)).as_deref(),
            Some(format!("⚠ untrusted peer input · {kind} from Coordinator (12345678)").as_str())
        );
    }
}

#[test]
fn peer_label_flattens_titles_and_uses_a_short_id() {
    let display = display(json!({
        "type": "vibe.session_message",
        "sessionId": "abcdefghij",
        "title": "  Coordination\nTeam  ",
    }));
    assert_eq!(
        peer_label(Some(&display)).as_deref(),
        Some("⚠ untrusted peer input · message from Coordination Team (abcdefgh)")
    );
}

#[test]
fn peer_label_warns_even_when_the_marker_is_malformed() {
    let display = display(json!({"type": "vibe.session_message"}));
    assert_eq!(
        peer_label(Some(&display)).as_deref(),
        Some("⚠ untrusted peer input · message from unknown session")
    );
}

#[test]
fn peer_label_strips_escapes_before_shortening_the_id() {
    let display = display(json!({
        "type": "vibe.session_message",
        "sessionId": "\u{1b}[31mabcdefghij",
        "title": "\u{1b}[31mCoordinator\u{1b}[0m\u{9b}0m",
    }));
    assert_eq!(
        peer_label(Some(&display)).as_deref(),
        Some("⚠ untrusted peer input · message from Coordinator (abcdefgh)")
    );
}

#[test]
fn peer_label_falls_back_when_sanitizing_leaves_no_id_or_title() {
    let display = display(json!({
        "type": "vibe.session_message",
        "sessionId": " \n\t\u{85}",
        "title": "\u{1b}[31m\u{1b}[0m",
    }));
    assert_eq!(
        peer_label(Some(&display)).as_deref(),
        Some("⚠ untrusted peer input · message from unknown session")
    );
}

#[test]
fn peer_label_shortens_the_id_without_splitting_a_grapheme() {
    let display = display(json!({
        "type": "vibe.session_message",
        "sessionId": "12345678\u{301}9",
    }));
    assert_eq!(
        peer_label(Some(&display)).as_deref(),
        Some("⚠ untrusted peer input · message from 12345678\u{301}")
    );
}

#[test]
fn peer_label_ignores_other_display_markers() {
    assert_eq!(peer_label(None), None);
    let display = display(json!({"type": "vibe.scheduled_loop"}));
    assert_eq!(peer_label(Some(&display)), None);
}
