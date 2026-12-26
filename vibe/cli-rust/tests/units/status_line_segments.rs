//! Segmented status line output: tolerant parsing, defensive bounds, cell-aware fitting.

use ratatui::layout::Rect;
use ratatui::style::Style as RatatuiStyle;
use ratatui::text::Span;
use vibe_rs::app::App;
use vibe_rs::external_url::is_status_line_link_safe;
use vibe_rs::status_line::segments::{self, Segment, Style, MAX_SEGMENTS_PER_LINE};
use vibe_rs::ui::bottom_bar::{BarLink, BarLinkAction};
use vibe_rs::ui::status_line::{fit_spans, link_at, owns};

fn seg(text: &str, style: Style, link: Option<&str>) -> Segment {
    Segment {
        text: text.into(),
        style,
        link: link.map(str::to_owned),
    }
}

fn span(text: &str) -> Span<'static> {
    Span::styled(text.to_owned(), RatatuiStyle::default())
}

fn text_of(spans: &[Span]) -> String {
    spans.iter().map(|span| span.content.as_ref()).collect()
}

#[test]
fn parse_keeps_valid_segments_with_styles_and_links() {
    let raw = serde_json::json!([
        [
            {"text": "repo", "style": "default"},
            {"text": "main", "style": "success", "link": "https://example.com/main"}
        ]
    ]);
    assert_eq!(
        segments::parse(&raw),
        vec![vec![
            seg("repo", Style::Default, None),
            seg("main", Style::Success, Some("https://example.com/main")),
        ]]
    );
}

#[test]
fn parse_degrades_unknown_styles_and_drops_invalid_links() {
    let raw = serde_json::json!([[
        {"text": "a", "style": "rainbow"},
        {"text": "b", "link": "http://example.com/"},
        {"text": "c", "link": "https://user@example.com/"}
    ]]);
    assert_eq!(
        segments::parse(&raw),
        vec![vec![
            seg("a", Style::Default, None),
            seg("b", Style::Default, None),
            seg("c", Style::Default, None),
        ]]
    );
}

#[test]
fn parse_skips_malformed_items_and_flattens_tabs_and_line_breaks() {
    let raw = serde_json::json!([[
        "not-an-object",
        {"style": "muted"},
        {"text": 42},
        {"text": ""},
        {"text": "a\nb\tc"}
    ]]);
    assert_eq!(
        segments::parse(&raw),
        vec![vec![seg("a b c", Style::Default, None)]]
    );
}

#[test]
fn parse_tolerates_malformed_shapes_without_failing() {
    assert_eq!(
        segments::parse(&serde_json::json!("oops")),
        Vec::<Vec<Segment>>::new()
    );
    assert_eq!(
        segments::parse(&serde_json::json!(42)),
        Vec::<Vec<Segment>>::new()
    );
    // A non-array line is skipped, the valid line still parses.
    let raw = serde_json::json!(["bad-line", [{"text": "ok"}]]);
    assert_eq!(
        segments::parse(&raw),
        vec![vec![seg("ok", Style::Default, None)]]
    );
}

#[test]
fn parse_strips_control_characters() {
    let raw = serde_json::json!([[{"text": "a\u{1b}b\u{8}c"}]]);
    assert_eq!(
        segments::parse(&raw),
        vec![vec![seg("abc", Style::Default, None)]]
    );
}

#[test]
fn bound_truncates_lines_segments_and_characters() {
    let many_lines: Vec<Vec<Segment>> = (0..5)
        .map(|index| vec![seg(&format!("l{index}"), Style::Default, None)])
        .collect();
    let (out, truncated) = segments::bound(many_lines, 3, 256);
    assert!(truncated);
    assert_eq!(out.len(), 3);

    let many_segments = vec![vec![
        seg("x", Style::Default, None);
        MAX_SEGMENTS_PER_LINE + 2
    ]];
    let (out, truncated) = segments::bound(many_segments, 3, 256);
    assert!(truncated);
    assert_eq!(out[0].len(), MAX_SEGMENTS_PER_LINE);

    let long = vec![vec![seg(
        &"a".repeat(300),
        Style::Warning,
        Some("https://example.com"),
    )]];
    let (out, truncated) = segments::bound(long, 3, 256);
    assert!(truncated);
    assert_eq!(out[0].len(), 1);
    assert_eq!(out[0][0].text.chars().count(), 256);
    assert!(out[0][0].text.ends_with('…'));
    assert_eq!(out[0][0].style, Style::Warning);
    assert_eq!(out[0][0].link.as_deref(), Some("https://example.com"));
}

#[test]
fn bound_drops_lines_left_empty() {
    let (out, truncated) =
        segments::bound(vec![vec![], vec![seg("ok", Style::Default, None)]], 3, 256);
    assert!(!truncated);
    assert_eq!(out, vec![vec![seg("ok", Style::Default, None)]]);
}

#[test]
fn bound_keeps_within_limits_without_truncation() {
    let lines = vec![vec![seg("ok", Style::Default, None)]];
    let (out, truncated) = segments::bound(lines, 3, 256);
    assert!(!truncated);
    assert_eq!(out, vec![vec![seg("ok", Style::Default, None)]]);
}

#[test]
fn fit_spans_keeps_short_lines_whole() {
    let (out, truncated) = fit_spans(vec![span("abc"), span("def")], 10);
    assert!(!truncated);
    assert_eq!(text_of(&out), "abcdef");
}

#[test]
fn fit_spans_clips_overflow_with_an_ellipsis_across_spans() {
    let (out, truncated) = fit_spans(vec![span("aaaaa"), span("bbbbb"), span("ccccc")], 8);
    assert!(truncated);
    assert_eq!(text_of(&out), "aaaaabb…");
    assert_eq!(out.len(), 2);
}

#[test]
fn fit_spans_counts_cells_not_characters() {
    let (out, truncated) = fit_spans(vec![span("你好世界")], 5);
    assert!(truncated);
    assert_eq!(text_of(&out), "你好…");
}

#[test]
fn fit_spans_handles_zero_width() {
    let (out, truncated) = fit_spans(vec![span("abc")], 0);
    assert!(truncated);
    assert!(out.is_empty());
}

#[test]
fn status_line_links_accept_strict_https_only() {
    assert!(is_status_line_link_safe("https://example.com/path?q=1#f"));
    assert!(is_status_line_link_safe("https://example.com:8443/"));
    assert!(is_status_line_link_safe("HTTPS://example.com/"));
    assert!(!is_status_line_link_safe("http://example.com/"));
    assert!(!is_status_line_link_safe("file:///etc/passwd"));
    assert!(!is_status_line_link_safe("javascript:alert(1)"));
    assert!(!is_status_line_link_safe("https://user@example.com/"));
    assert!(!is_status_line_link_safe("https://user:pw@example.com/"));
    assert!(!is_status_line_link_safe("https://@example.com/"));
    assert!(!is_status_line_link_safe("https:///path"));
    assert!(!is_status_line_link_safe("https://example.com:abc/"));
    assert!(!is_status_line_link_safe("https://example.com:0/"));
    assert!(!is_status_line_link_safe("https://exa mple.com/"));
    assert!(!is_status_line_link_safe("https://example.com/\n"));
    assert!(!is_status_line_link_safe("https://evil.com\\@good.com/"));
    assert!(!is_status_line_link_safe("https://exa\\mple.com/"));
    assert!(!is_status_line_link_safe(&format!(
        "https://example.com/{}",
        "a".repeat(512)
    )));
}

#[test]
fn owns_and_link_at_match_only_the_painted_rows_and_links() {
    let mut app = App::default();
    app.view.status_line_area = Rect::new(0, 37, 120, 2);
    app.view.status_line_links = vec![BarLink {
        area: Rect::new(0, 37, 4, 1),
        action: BarLinkAction::OpenUrl("https://example.com/main".into()),
    }];

    assert!(owns(&app, (5, 37)));
    assert!(owns(&app, (5, 38)));
    assert!(!owns(&app, (5, 36)), "above the painted rows");
    assert!(!owns(&app, (5, 39)), "below the painted rows");
    assert!(!owns(&app, (200, 37)), "beyond the row width");

    let link = link_at(&app, (2, 37)).expect("link under the cell");
    assert!(
        matches!(&link.action, BarLinkAction::OpenUrl(url) if url == "https://example.com/main")
    );
    assert!(link_at(&app, (10, 37)).is_none(), "outside the link rect");
    assert!(
        link_at(&app, (2, 38)).is_none(),
        "link is only on the first row"
    );

    // An empty area owns nothing, so a stale frame cannot route clicks.
    app.view.status_line_area = Rect::default();
    assert!(!owns(&app, (5, 37)));
}
