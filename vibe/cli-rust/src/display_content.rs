//! Sent-prompt display markers and peer-message labels.

use std::sync::Arc;

use serde_json::{json, Value};
use unicode_segmentation::UnicodeSegmentation;

use crate::collapsed_pastes::{mark, Collapsed, CollapsedPastes};

/// The queued entry annotation the app server stores as the message's display content.
pub const ANNOTATION: &str = "vibe.userDisplayContent";
const SESSION_MESSAGE_MARKER: &str = "vibe.session_message";

/// Remove terminal escapes and flatten untrusted marker text to one row.
fn marker_text(value: &str) -> String {
    crate::utils::text::single_line(&crate::utils::clean::clean_output(value))
}

/// A visible warning for a message received from another session.
pub fn peer_label(display: Option<&Value>) -> Option<String> {
    let marker = display?.get("content")?.as_array()?.iter().find(|marker| {
        marker.get("type").and_then(Value::as_str) == Some(SESSION_MESSAGE_MARKER)
    })?;
    let kind = match marker.get("kind").and_then(Value::as_str) {
        Some("reply") => "reply",
        Some("question") => "question",
        Some("report") => "report",
        _ => "message",
    };
    let short_id = marker
        .get("sessionId")
        .and_then(Value::as_str)
        .map(marker_text)
        .filter(|id| !id.is_empty())
        .map(|id| id.graphemes(true).take(8).collect::<String>())
        .unwrap_or_else(|| "unknown session".to_owned());
    let title = marker
        .get("title")
        .and_then(Value::as_str)
        .map(marker_text)
        .filter(|title| !title.is_empty());
    let sender = match title {
        Some(title) => format!("{title} ({short_id})"),
        None => short_id,
    };
    Some(format!("⚠ untrusted peer input · {kind} from {sender}"))
}

/// The display content of `text`: its remembered pastes, then the plugins its chips named.
pub fn build(pastes: &CollapsedPastes, text: &str, plugins: &[Arc<str>]) -> Option<Value> {
    let mut markers = pastes.markers(text);
    markers.extend(crate::plugin_mention::markers(plugins));
    wrap(markers)
}

/// `markers` as display content, or `None` when there are none.
pub fn wrap(markers: Vec<Value>) -> Option<Value> {
    (!markers.is_empty()).then(|| json!({"version": "1", "host": "vibe", "content": markers}))
}

/// A sent message's text with its pastes collapsed, those `open` sets in full, its placeholders and plugin mentions marked.
pub fn render(text: &str, display: Option<&Value>, open: u64) -> Collapsed {
    let mut collapsed = mark(text, display, open);
    // A placeholder holds no `@`, and an `@name` inside a paste shown in full is pasted text, not a mention.
    let mentions = crate::plugin_mention::ranges(&collapsed.text, display)
        .into_iter()
        .filter(|mention| {
            !collapsed
                .pastes
                .iter()
                .any(|paste| paste.contains(&mention.start))
        });
    collapsed.marks.extend(mentions);
    collapsed.marks.sort_unstable_by_key(|range| range.start);
    collapsed
}
