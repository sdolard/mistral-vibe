use ratatui::layout::Rect;
use ratatui::text::Line;
use ratatui::widgets::Paragraph;
use ratatui::Frame;

use super::theme;
use crate::app::App;

pub const MIN_TERMINAL_ROWS: u16 = 15;

pub fn desired_height(app: &App, area: Rect) -> u16 {
    if area.height < MIN_TERMINAL_ROWS || !crate::status_line::enabled(app) {
        return 0;
    }
    app.status_line
        .lines
        .len()
        .min(crate::status_line::MAX_LINES) as u16
}

pub fn fit_height(app: &App, area: Rect, reserved: u16) -> u16 {
    let available = area
        .height
        .saturating_sub(reserved)
        .saturating_sub(super::MIN_TRANSCRIPT_ROWS);
    desired_height(app, area).min(available)
}

pub fn draw(app: &App, f: &mut Frame, area: Rect) {
    let rows = area.height.min(crate::status_line::MAX_LINES as u16);
    for (index, raw) in app.status_line.lines.iter().take(rows as usize).enumerate() {
        let row = Rect {
            y: area.y.saturating_add(index as u16),
            height: 1,
            ..area
        };
        let text = crate::utils::text::ellipsize(raw, area.width as usize);
        f.render_widget(
            Paragraph::new(Line::from(text)).style(theme::muted_style()),
            row,
        );
    }
}
