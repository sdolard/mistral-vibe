use ratatui::layout::Rect;

use vibe_rs::app::App;
use vibe_rs::server::StatusLineRenderResponse;
use vibe_rs::status_line::{self, Event, InFlight, MAX_LINES, MAX_LINE_CHARS};
use vibe_rs::ui::status_line::{desired_height, fit_height, MIN_TERMINAL_ROWS};

const SESSION: &str = "session-1";

fn app() -> App {
    let mut app = App::default();
    app.session.startup_config.status_line_enabled = true;
    app.session.session_id = Some(SESSION.into());
    app.status_line.session_id = Some(SESSION.into());
    app
}

fn flight(app: &mut App, request_id: u64) {
    let task = tokio::spawn(async {});
    app.status_line.in_flight = Some(InFlight {
        session_id: SESSION.into(),
        request_id,
        abort: task.abort_handle(),
    });
}

fn response(request_id: &str, lines: Vec<String>) -> StatusLineRenderResponse {
    StatusLineRenderResponse {
        request_id: request_id.into(),
        lines,
        ..Default::default()
    }
}

fn event(request_id: u64, response: Option<StatusLineRenderResponse>) -> Event {
    Event {
        session_id: SESSION.into(),
        request_id,
        response,
    }
}

#[tokio::test]
async fn stats_are_debounced_and_coalesced_while_a_render_is_in_flight() {
    let mut app = app();
    status_line::on_stats(&mut app, Some(SESSION));
    let first = app.status_line.refresh_at;
    assert!(first.is_some());
    status_line::on_stats(&mut app, Some(SESSION));
    assert_eq!(app.status_line.refresh_at, first);

    flight(&mut app, 1);
    status_line::on_stats(&mut app, Some(SESSION));
    status_line::on_stats(&mut app, Some(SESSION));
    assert!(app.status_line.queued);
}

#[tokio::test]
async fn a_stale_answer_cannot_replace_the_current_render() {
    let mut app = app();
    app.status_line.lines = vec!["old".into()];
    flight(&mut app, 2);

    status_line::apply_event(
        &mut app,
        event(1, Some(response("1", vec!["stale".into()]))),
    );
    assert_eq!(app.status_line.lines, ["old"]);
    assert!(app.status_line.in_flight.is_some());

    status_line::apply_event(&mut app, event(2, Some(response("2", vec!["new".into()]))));
    assert_eq!(app.status_line.lines, ["new"]);
    assert!(app.status_line.in_flight.is_none());
}

#[tokio::test]
async fn a_mismatched_wire_nonce_is_discarded_without_clearing_the_last_lines() {
    let mut app = app();
    app.status_line.lines = vec!["old".into()];
    flight(&mut app, 1);

    status_line::apply_event(
        &mut app,
        event(1, Some(response("another-request", vec!["new".into()]))),
    );

    assert_eq!(app.status_line.lines, ["old"]);
    assert!(app.status_line.in_flight.is_none());
}

#[tokio::test]
async fn busy_keeps_the_last_lines_and_releases_one_queued_refresh() {
    let mut app = app();
    app.status_line.lines = vec!["old".into()];
    app.status_line.queued = true;
    flight(&mut app, 1);
    let mut busy = response("1", vec!["ignored".into()]);
    busy.busy = true;

    status_line::apply_event(&mut app, event(1, Some(busy)));

    assert_eq!(app.status_line.lines, ["old"]);
    assert!(!app.status_line.queued);
    assert!(app.status_line.refresh_at.is_some());
}

#[tokio::test]
async fn a_failed_render_clears_lines_but_a_session_switch_also_invalidates_late_answers() {
    let mut app = app();
    app.status_line.lines = vec!["old".into()];
    flight(&mut app, 1);
    status_line::apply_event(&mut app, event(1, None));
    assert!(app.status_line.lines.is_empty());

    app.status_line.lines = vec!["old".into()];
    flight(&mut app, 2);
    app.set_session_id("session-2".into());
    assert!(app.status_line.lines.is_empty());
    assert!(app.status_line.in_flight.is_none());
    assert_eq!(app.status_line.session_id.as_deref(), Some("session-2"));

    status_line::apply_event(&mut app, event(2, Some(response("2", vec!["late".into()]))));
    assert!(app.status_line.lines.is_empty());
}

#[tokio::test]
async fn a_cwd_move_clears_lines_schedules_a_render_and_invalidates_late_answers() {
    let mut app = app();
    app.session.cwd = Some("/work/old".into());
    app.session.agent_config.cwd = Some("/work/old".into());
    app.status_line.lines = vec!["old".into()];
    flight(&mut app, 1);

    vibe_rs::cwd::follow(&mut app, "/work/new".into());

    assert!(app.status_line.lines.is_empty());
    assert!(app.status_line.in_flight.is_none());
    assert!(app.status_line.refresh_at.is_some());
    assert_eq!(app.status_line.session_id.as_deref(), Some(SESSION));

    status_line::apply_event(&mut app, event(1, Some(response("1", vec!["late".into()]))));
    assert!(app.status_line.lines.is_empty());
}

#[tokio::test]
async fn a_server_cwd_patch_also_clears_and_schedules_a_render() {
    let mut app = app();
    app.session.cwd = Some("/work/old".into());
    app.session.agent_config.cwd = Some("/work/old".into());
    app.status_line.lines = vec!["old".into()];
    flight(&mut app, 1);
    let patch = serde_json::json!([
        {"op": "replace", "path": "/cwd", "value": "/work/new"}
    ]);

    vibe_rs::worktree::track_patch(&mut app, &patch);

    assert!(app.status_line.lines.is_empty());
    assert!(app.status_line.in_flight.is_none());
    assert!(app.status_line.refresh_at.is_some());
}

#[tokio::test]
async fn following_the_same_cwd_keeps_the_current_render() {
    let mut app = app();
    app.session.cwd = Some("/work/repo".into());
    app.session.agent_config.cwd = Some("/work/repo".into());
    app.status_line.lines = vec!["current".into()];
    app.status_line.refresh_at = Some(vibe_rs::clock::now());
    flight(&mut app, 1);
    let deadline = app.status_line.refresh_at;

    vibe_rs::cwd::follow(&mut app, "/work/repo".into());

    assert_eq!(app.status_line.lines, ["current"]);
    assert!(app.status_line.in_flight.is_some());
    assert_eq!(app.status_line.refresh_at, deadline);
}

#[tokio::test]
async fn response_lines_are_bounded_again_in_the_client() {
    let mut app = app();
    flight(&mut app, 1);
    let long = "x".repeat(300);
    status_line::apply_event(
        &mut app,
        event(
            1,
            Some(response(
                "1",
                vec![long, "two".into(), "three".into(), "four".into()],
            )),
        ),
    );

    assert_eq!(app.status_line.lines.len(), MAX_LINES);
    assert_eq!(app.status_line.lines[0].chars().count(), MAX_LINE_CHARS);
    assert!(app.status_line.lines[0].ends_with('…'));
    assert_eq!(app.status_line.lines[2], "three");
    assert!(app.status_line.truncated);
}

#[tokio::test]
async fn embedded_line_breaks_cannot_inject_extra_rows() {
    let mut app = app();
    flight(&mut app, 1);
    status_line::apply_event(
        &mut app,
        event(
            1,
            Some(response(
                "1",
                vec!["first\r\ninjected".into(), "second\nthird".into()],
            )),
        ),
    );

    assert_eq!(app.status_line.lines, vec!["first", "second"]);
    assert!(app.status_line.truncated);
}

#[tokio::test]
async fn every_terminal_line_boundary_cannot_inject_extra_rows() {
    for boundary in [
        "\n", "\r", "\r\n", "\u{b}", "\u{c}", "\u{1c}", "\u{1d}", "\u{1e}", "\u{85}", "\u{2028}",
        "\u{2029}",
    ] {
        let mut app = app();
        flight(&mut app, 1);
        status_line::apply_event(
            &mut app,
            event(
                1,
                Some(response("1", vec![format!("first{boundary}injected")])),
            ),
        );

        assert_eq!(app.status_line.lines, ["first"], "boundary {boundary:?}");
        assert!(app.status_line.truncated, "boundary {boundary:?}");
    }
}

#[test]
fn height_is_capped_hidden_on_short_terminals_and_bounded_by_transcript_room() {
    let mut app = app();
    app.status_line.lines = vec!["one".into(), "two".into(), "three".into(), "four".into()];
    let area = Rect::new(0, 0, 80, 40);
    assert_eq!(desired_height(&app, area), 3);
    assert_eq!(fit_height(&app, area, 35), 3);
    assert_eq!(fit_height(&app, area, 36), 2);

    let short = Rect::new(0, 0, 80, MIN_TERMINAL_ROWS - 1);
    assert_eq!(desired_height(&app, short), 0);
    app.session.startup_config.status_line_enabled = false;
    assert_eq!(desired_height(&app, area), 0);
}

#[test]
fn the_default_config_never_schedules_a_render() {
    let mut app = App::default();
    app.session.session_id = Some(SESSION.into());
    status_line::on_stats(&mut app, Some(SESSION));
    assert!(app.status_line.refresh_at.is_none());
    assert!(app.status_line.lines.is_empty());
}

#[tokio::test]
async fn a_segmented_answer_stores_segments_alongside_their_projection() {
    use vibe_rs::status_line::segments::Style;

    let mut app = app();
    flight(&mut app, 1);
    let mut segmented = response("1", vec!["repomain".into()]);
    segmented.segments = Some(serde_json::json!([[
        {"text": "repo", "style": "default"},
        {"text": "main", "style": "success", "link": "https://example.com/main"},
        {"text": "bad", "style": "nope", "link": "http://x.example/"}
    ]]));

    status_line::apply_event(&mut app, event(1, Some(segmented)));

    assert_eq!(app.status_line.lines, ["repomain"]);
    assert_eq!(app.status_line.segments.len(), 1);
    let line = &app.status_line.segments[0];
    assert_eq!(line.len(), 3);
    assert_eq!(line[1].style, Style::Success);
    assert_eq!(line[1].link.as_deref(), Some("https://example.com/main"));
    assert_eq!(line[2].style, Style::Default);
    assert_eq!(line[2].link, None);

    status_line::reset(&mut app);
    assert!(app.status_line.lines.is_empty());
    assert!(app.status_line.segments.is_empty());
}

#[tokio::test]
async fn a_malformed_segments_field_never_blanks_the_lines() {
    let mut app = app();
    flight(&mut app, 1);
    let mut malformed = response("1", vec!["kept".into()]);
    malformed.segments = Some(serde_json::json!("oops"));

    status_line::apply_event(&mut app, event(1, Some(malformed)));

    assert_eq!(app.status_line.lines, ["kept"]);
    assert!(app.status_line.segments.is_empty());
}
