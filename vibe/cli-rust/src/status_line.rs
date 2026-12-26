pub mod segments;

use std::sync::Arc;
use std::time::Duration;

use tokio::task::AbortHandle;

use crate::app::App;
use crate::clock::{self, UiInstant};
use crate::server::{method, Client, StatusLineRenderParams, StatusLineRenderResponse};
use crate::utils::text::LINE_BREAKS;

pub const DEBOUNCE: Duration = Duration::from_millis(1_000);
pub const RPC_TIMEOUT: Duration = Duration::from_secs(4);
pub const MAX_LINES: usize = 3;
pub const MAX_LINE_CHARS: usize = 256;

#[derive(Default)]
pub struct State {
    pub lines: Vec<String>,
    pub segments: Vec<Vec<segments::Segment>>,
    pub truncated: bool,
    pub session_id: Option<String>,
    pub cwd: Option<String>,
    pub next_request_id: u64,
    pub in_flight: Option<InFlight>,
    pub queued: bool,
    pub refresh_at: Option<UiInstant>,
}

pub struct InFlight {
    pub session_id: String,
    pub request_id: u64,
    pub abort: AbortHandle,
}

pub struct Event {
    pub session_id: String,
    pub request_id: u64,
    pub response: Option<StatusLineRenderResponse>,
}

pub fn enabled(app: &App) -> bool {
    app.session.startup_config.status_line_enabled
}

fn set_context(app: &mut App) {
    app.status_line.session_id = app.session.session_id.clone();
    app.status_line.cwd = app.session.cwd.clone();
}

fn context_changed(app: &App) -> bool {
    app.status_line.session_id.as_deref() != app.session.session_id.as_deref()
        || app.status_line.cwd.as_deref() != app.session.cwd.as_deref()
}

pub fn reset(app: &mut App) {
    if let Some(in_flight) = app.status_line.in_flight.take() {
        in_flight.abort.abort();
    }
    app.status_line.lines.clear();
    app.status_line.segments.clear();
    app.status_line.truncated = false;
    app.status_line.session_id = None;
    app.status_line.cwd = None;
    app.status_line.queued = false;
    app.status_line.refresh_at = None;
}

pub fn follow_config(app: &mut App) {
    if enabled(app) {
        schedule(app);
    } else {
        reset(app);
    }
}

pub fn follow_session(app: &mut App) {
    if !enabled(app) {
        reset(app);
        return;
    }
    set_context(app);
    schedule(app);
}

pub fn follow_cwd(app: &mut App) {
    if !context_changed(app) {
        return;
    }
    reset(app);
    follow_session(app);
}

pub fn on_stats(app: &mut App, session_id: Option<&str>) {
    if session_id.is_some_and(|id| app.session.session_id.as_deref() != Some(id)) {
        return;
    }
    if !enabled(app) {
        reset(app);
        return;
    }
    if context_changed(app) {
        reset(app);
        set_context(app);
    }
    schedule(app);
}

pub fn deadline(app: &App) -> Option<UiInstant> {
    app.status_line.refresh_at
}

pub fn fire_due(app: &mut App, client: &Arc<Client>) {
    app.status_line.refresh_at = None;
    if !enabled(app) {
        reset(app);
        return;
    }
    if context_changed(app) {
        reset(app);
        set_context(app);
    }
    if app.status_line.in_flight.is_some() {
        app.status_line.queued = true;
        return;
    }
    spawn_render(app, client);
}

pub fn apply_event(app: &mut App, event: Event) {
    let current = app.status_line.in_flight.as_ref().is_some_and(|in_flight| {
        in_flight.session_id == event.session_id && in_flight.request_id == event.request_id
    }) && app.session.session_id.as_deref() == Some(event.session_id.as_str())
        && app.status_line.session_id.as_deref() == Some(event.session_id.as_str());
    if !current {
        return;
    }
    app.status_line.in_flight = None;
    if let Some(response) = event.response {
        let expected = event.request_id.to_string();
        let tagged = response.request_id.is_empty() || response.request_id == expected;
        if tagged && !response.busy {
            let response_truncated = response.truncated;
            let (lines, bounded_truncated) = bound_lines(response.lines);
            let (parsed, segments_truncated) = match response.segments {
                Some(raw) => segments::bound(segments::parse(&raw), MAX_LINES, MAX_LINE_CHARS),
                None => (Vec::new(), false),
            };
            app.status_line.lines = lines;
            app.status_line.segments = parsed;
            app.status_line.truncated =
                response_truncated || bounded_truncated || segments_truncated;
        }
    } else {
        app.status_line.lines.clear();
        app.status_line.segments.clear();
        app.status_line.truncated = false;
    }
    if app.status_line.queued {
        app.status_line.queued = false;
        schedule(app);
    }
}

fn schedule(app: &mut App) {
    if !enabled(app) || app.session.session_id.is_none() {
        reset(app);
        return;
    }
    if app.status_line.in_flight.is_some() {
        app.status_line.queued = true;
        return;
    }
    if app.status_line.refresh_at.is_none() {
        app.status_line.refresh_at = Some(clock::now() + DEBOUNCE);
    }
}

fn spawn_render(app: &mut App, client: &Arc<Client>) {
    let Some(session_id) = app.session.session_id.clone() else {
        return;
    };
    let Some(tx) = app.events.clone() else {
        return;
    };
    let request_id = app.status_line.next_request_id.wrapping_add(1);
    app.status_line.next_request_id = request_id;
    let params = StatusLineRenderParams {
        session_id: session_id.clone(),
        request_id: request_id.to_string(),
    };
    let Ok(params) = serde_json::to_value(params) else {
        return;
    };
    app.status_line.session_id = Some(session_id.clone());
    let flight_session_id = session_id.clone();
    let client = client.clone();
    let handle = crate::work::spawn(async move {
        let answer = tokio::time::timeout(
            RPC_TIMEOUT,
            client.request(method::STATUS_LINE_RENDER, params),
        )
        .await;
        let response = match answer {
            Ok(Ok(value)) => serde_json::from_value::<StatusLineRenderResponse>(value).ok(),
            Ok(Err(_)) | Err(_) => None,
        };
        crate::input::deliver(
            Some(tx),
            Event {
                session_id,
                request_id,
                response,
            },
        )
        .await;
    });
    app.status_line.in_flight = Some(InFlight {
        session_id: flight_session_id,
        request_id,
        abort: handle.abort_handle(),
    });
}

fn bound_lines(lines: Vec<String>) -> (Vec<String>, bool) {
    let mut truncated = lines.len() > MAX_LINES;
    let bounded = lines
        .into_iter()
        .take(MAX_LINES)
        .map(|line| {
            // The server normalizes line breaks, but never let a malformed response
            // inject an additional terminal row.
            let mut parts = line.split(LINE_BREAKS);
            let first = parts.next().unwrap_or_default();
            if parts.next().is_some() {
                truncated = true;
            }
            let mut chars = first.chars();
            let prefix: String = chars.by_ref().take(MAX_LINE_CHARS).collect();
            if chars.next().is_some() {
                truncated = true;
                let shortened: String = prefix.chars().take(MAX_LINE_CHARS - 1).collect();
                format!("{shortened}…")
            } else {
                prefix
            }
        })
        .collect();
    (bounded, truncated)
}
