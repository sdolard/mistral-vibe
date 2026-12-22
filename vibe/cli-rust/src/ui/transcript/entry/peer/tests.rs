use ratatui::style::Modifier;
use serde_json::json;

use super::super::user::{push_user, UserView};
use crate::server::MessageEntry;
use crate::transcript::FiredLoop;
use crate::ui::markdown::LinkedLines;

fn peer_prompt(text: &str, title: &str) -> MessageEntry {
    let mut message: MessageEntry = serde_json::from_value(json!({
        "role": "user",
        "content": [{"type": "text", "text": text}],
    }))
    .expect("a user message");
    message.user_display_content = Some(json!({
        "content": [{
            "type": "vibe.session_message",
            "sessionId": "12345678-abcd",
            "title": title,
        }]
    }));
    message
}

fn render(message: &MessageEntry, width: u16, view: UserView<'_>) -> LinkedLines {
    let mut lines = LinkedLines::default();
    push_user(&mut lines, message, width, view);
    lines
}

fn rows(lines: &LinkedLines) -> Vec<String> {
    lines
        .lines()
        .iter()
        .map(|line| line.to_string().trim_end().to_owned())
        .collect()
}

#[test]
fn a_peer_label_is_not_duplicated_and_a_steer_keeps_its_marker() {
    let lines = render(
        &peer_prompt("peer text", "Coordinator"),
        40,
        UserView {
            steer: true,
            ..UserView::default()
        },
    );
    let rows = rows(&lines);
    assert_eq!(
        rows.iter()
            .filter(|row| row.contains("untrusted peer input"))
            .count(),
        1,
        "{rows:?}"
    );
    assert!(
        rows.iter().any(|row| row.starts_with("↳ peer text")),
        "{rows:?}"
    );
}

#[test]
fn a_peer_marker_takes_precedence_over_a_loop_in_the_transcript() {
    let fired = FiredLoop {
        loop_id: "loop-1".into(),
        fired_at: None,
    };
    let lines = render(
        &peer_prompt("peer text", "Coordinator"),
        40,
        UserView {
            fired_loop: Some(&fired),
            ..UserView::default()
        },
    );
    let rows = rows(&lines);
    assert!(!rows.iter().any(|row| row.contains('⏵')), "{rows:?}");
    assert!(
        rows.iter().any(|row| row.starts_with("⚠ peer text")),
        "{rows:?}"
    );
}

#[test]
fn a_selected_peer_prompt_keeps_its_selection_style() {
    let lines = render(
        &peer_prompt("peer text", "Coordinator"),
        40,
        UserView {
            selected: true,
            ..UserView::default()
        },
    );
    let prompt = lines
        .lines()
        .iter()
        .find(|line| line.to_string().contains("peer text"))
        .expect("the peer prompt renders");
    assert!(prompt
        .spans
        .iter()
        .any(|span| span.style.add_modifier.contains(Modifier::REVERSED)));
}

#[test]
fn a_long_peer_title_is_ellipsized_at_a_narrow_width() {
    let title = "Coordinator with a very long title ".repeat(4);
    let lines = render(&peer_prompt("peer text", &title), 24, UserView::default());
    let rows = rows(&lines);
    assert!(
        lines.lines().iter().all(|line| line.width() <= 24),
        "{rows:?}"
    );
    assert!(lines
        .lines()
        .iter()
        .any(|line| line.to_string().ends_with('…')));
}
