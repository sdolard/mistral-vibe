//! The external status lines above the bottom bar: styled segments and links.
use ratatui::layout::Rect;
use ratatui::style::{Modifier, Style};
use ratatui::text::{Line, Span};
use ratatui::widgets::Paragraph;
use ratatui::Frame;
use unicode_segmentation::UnicodeSegmentation;
use unicode_width::UnicodeWidthStr;

use super::bottom_bar::{BarLink, BarLinkAction};
use super::theme;
use crate::app::App;
use crate::status_line::segments::{Segment, Style as SegmentStyle};

pub const MIN_TERMINAL_ROWS: u16 = 15;

/// The rows the status lines painted last frame; the footer mouse routes there first.
pub fn owns(app: &App, at: (u16, u16)) -> bool {
    !app.view.status_line_area.is_empty() && app.view.status_line_area.contains(at.into())
}

/// The painted status line link at `at`, unless an overlay drawn over it blocks it.
pub fn link_at(app: &App, at: (u16, u16)) -> Option<&BarLink> {
    use crate::focus::Focus;
    if matches!(app.focus(), Focus::Config | Focus::ReleaseNotes) {
        return None;
    }
    app.view
        .status_line_links
        .iter()
        .find(|link| link.area.contains(at.into()))
}

pub fn desired_height(app: &App, area: Rect) -> u16 {
    if area.height < MIN_TERMINAL_ROWS || !crate::status_line::enabled(app) {
        return 0;
    }
    rendered_lines(app).min(crate::status_line::MAX_LINES) as u16
}

fn rendered_lines(app: &App) -> usize {
    if app.status_line.segments.is_empty() {
        app.status_line.lines.len()
    } else {
        app.status_line.segments.len()
    }
}

pub fn fit_height(app: &App, area: Rect, reserved: u16) -> u16 {
    let available = area
        .height
        .saturating_sub(reserved)
        .saturating_sub(super::MIN_TRANSCRIPT_ROWS);
    desired_height(app, area).min(available)
}

/// The theme style of one palette role; `theme::text` removes the DIM the
/// paragraph-level muted base adds on ANSI themes.
fn span_style(style: SegmentStyle) -> Style {
    match style {
        SegmentStyle::Default => theme::text(theme::text_primary()),
        SegmentStyle::Muted => theme::muted_style(),
        SegmentStyle::Success => theme::text(theme::text_success()),
        SegmentStyle::Warning => theme::text(theme::text_warning()),
        SegmentStyle::Error => theme::text(theme::text_error()),
        SegmentStyle::Info => theme::text(theme::text_secondary()),
        SegmentStyle::Accent => theme::text(theme::text_accent()),
    }
}

/// One line's spans and the `(span index, url)` of its links.
fn line_spans(line: &[Segment]) -> (Vec<Span<'static>>, Vec<(usize, String)>) {
    let mut spans = Vec::with_capacity(line.len());
    let mut links = Vec::new();
    for segment in line {
        let mut style = span_style(segment.style);
        if let Some(url) = &segment.link {
            style = style.add_modifier(Modifier::UNDERLINED);
            links.push((spans.len(), url.clone()));
        }
        spans.push(Span::styled(segment.text.clone(), style));
    }
    (spans, links)
}

/// Clip spans to `width` cells, marking an overflow with an ellipsis, so painted cells and hit rects stay aligned.
pub fn fit_spans(spans: Vec<Span<'static>>, width: usize) -> (Vec<Span<'static>>, bool) {
    let total: usize = spans.iter().map(Span::width).sum();
    if total <= width {
        return (spans, false);
    }
    if width == 0 {
        return (Vec::new(), true);
    }
    let mut out: Vec<Span<'static>> = Vec::new();
    let mut used = 0usize;
    for span in spans {
        let span_width = span.width();
        if used + span_width < width {
            out.push(span);
            used += span_width;
            continue;
        }
        let room = (width - 1).saturating_sub(used);
        let mut text = String::new();
        let mut cells = 0usize;
        for grapheme in span.content.graphemes(true) {
            let cell = grapheme.width();
            if cells + cell > room {
                break;
            }
            text.push_str(grapheme);
            cells += cell;
        }
        text.push('…');
        out.push(Span::styled(text, span.style));
        return (out, true);
    }
    (out, true)
}

/// Each link's screen area in the final (clipped) spans of a row.
fn link_areas(spans: &[Span], links: &[(usize, String)], row: Rect) -> Vec<BarLink> {
    links
        .iter()
        .filter_map(|(index, url)| {
            let span = spans.get(*index)?;
            let x = row.x + spans[..*index].iter().map(Span::width).sum::<usize>() as u16;
            let width = (span.width() as u16).min(row.right().saturating_sub(x));
            (width > 0).then(|| BarLink {
                area: Rect {
                    x,
                    width,
                    height: 1,
                    ..row
                },
                action: BarLinkAction::OpenUrl(url.clone()),
            })
        })
        .collect()
}

pub fn draw(app: &mut App, f: &mut Frame, area: Rect) {
    let rows = area.height.min(crate::status_line::MAX_LINES as u16);
    let segmented = !app.status_line.segments.is_empty();
    let mut painted: Option<Rect> = None;
    let mut links = Vec::new();
    for index in 0..rows as usize {
        let row = Rect {
            y: area.y.saturating_add(index as u16),
            height: 1,
            ..area
        };
        let (spans, row_links) = if segmented {
            app.status_line
                .segments
                .get(index)
                .map(|line| line_spans(line))
                .unwrap_or_default()
        } else {
            let spans = app
                .status_line
                .lines
                .get(index)
                .map(|raw| vec![Span::raw(raw.clone())])
                .unwrap_or_default();
            (spans, Vec::new())
        };
        let (spans, _) = fit_spans(spans, area.width as usize);
        links.extend(link_areas(&spans, &row_links, row));
        crate::mouse::register_region(app, row, crate::mouse::MouseTarget::BottomBar);
        // The paragraph-level muted base keeps the plain-text look (trailing
        // cells included); segment spans override it on their own cells.
        f.render_widget(
            Paragraph::new(Line::from(spans)).style(theme::muted_style()),
            row,
        );
        painted = Some(match painted {
            Some(current) => current.union(row),
            None => row,
        });
    }
    app.view.status_line_area = painted.unwrap_or_default();
    app.view.status_line_links = links;
}
