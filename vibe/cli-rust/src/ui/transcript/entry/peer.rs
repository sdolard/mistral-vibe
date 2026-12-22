//! Peer-message label and marker state for user prompts.

use ratatui::text::{Line, Span};

use crate::server::MessageEntry;
use crate::transcript::FiredLoop;
use crate::ui::markdown::LinkedLines;
use crate::ui::theme;

/// Peer state passed to the text renderer, including whether its label row exists.
#[derive(Clone, Copy, Default)]
pub(super) struct PeerRender {
    pub present: bool,
    pub label_shown: bool,
}

/// The label and loop state computed once for a transcript prompt.
pub(super) struct View<'a> {
    pub label: Option<String>,
    pub render: PeerRender,
    pub fired_loop: Option<&'a FiredLoop>,
}

pub(super) fn view<'a>(message: &MessageEntry, fired_loop: Option<&'a FiredLoop>) -> View<'a> {
    let label = crate::display_content::peer_label(message.user_display_content.as_ref());
    let render = PeerRender {
        present: label.is_some(),
        label_shown: true,
    };
    // A malformed dual marker stays visibly untrusted instead of becoming a loop.
    let fired_loop = fired_loop.filter(|_| !render.present);
    View {
        label,
        render,
        fired_loop,
    }
}

pub(super) fn pinned(message: &MessageEntry) -> PeerRender {
    PeerRender {
        present: crate::display_content::peer_label(message.user_display_content.as_ref())
            .is_some(),
        label_shown: false,
    }
}

pub(super) fn push_label(lines: &mut LinkedLines, label: Option<&str>, width: u16) {
    if let Some(label) = label {
        lines.push(Line::from(Span::styled(
            crate::utils::text::ellipsize(label, usize::from(width)),
            theme::text(theme::warning()),
        )));
    }
}

#[cfg(test)]
mod tests;
