//! Tolerant parsing and defensive bounding of segmented status line output.

use serde_json::Value;

use crate::external_url;
use crate::utils::text::LINE_BREAKS;

/// Segments per line the client keeps, mirroring the server bound.
pub const MAX_SEGMENTS_PER_LINE: usize = 32;

/// One validated segment of a status line.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Segment {
    pub text: String,
    pub style: Style,
    pub link: Option<String>,
}

/// The closed semantic palette; an unknown style degrades to `Default`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Style {
    Default,
    Muted,
    Success,
    Warning,
    Error,
    Info,
    Accent,
}

impl Style {
    fn parse(raw: &str) -> Style {
        match raw {
            "muted" => Style::Muted,
            "success" => Style::Success,
            "warning" => Style::Warning,
            "error" => Style::Error,
            "info" => Style::Info,
            "accent" => Style::Accent,
            _ => Style::Default,
        }
    }
}

/// Parse the raw wire value, skipping every malformed item (ADR 0014): a
/// non-array value or line yields no segments, a malformed segment is
/// skipped. Control characters are stripped (except tab and newline, which
/// flatten to spaces with the line breaks) so a skewed server cannot inject
/// terminal sequences or desynchronize cell widths from link hit rects.
pub fn parse(raw: &Value) -> Vec<Vec<Segment>> {
    let Some(lines) = raw.as_array() else {
        return Vec::new();
    };
    lines
        .iter()
        .filter_map(|line| {
            let items = line.as_array()?;
            let segments: Vec<Segment> = items
                .iter()
                .filter_map(|value| {
                    let object = value.as_object()?;
                    let raw_text = object.get("text")?.as_str()?;
                    let text: String = raw_text
                        .chars()
                        .filter(|c| !c.is_control() || *c == '\t' || *c == '\n')
                        .map(|c| {
                            if c == '\t' || LINE_BREAKS.contains(&c) {
                                ' '
                            } else {
                                c
                            }
                        })
                        .collect();
                    if text.is_empty() {
                        return None;
                    }
                    let style = object
                        .get("style")
                        .and_then(Value::as_str)
                        .map(Style::parse)
                        .unwrap_or(Style::Default);
                    let link = object
                        .get("link")
                        .and_then(Value::as_str)
                        .filter(|link| external_url::is_status_line_link_safe(link))
                        .map(str::to_owned);
                    Some(Segment { text, style, link })
                })
                .collect();
            Some(segments)
        })
        .collect()
}

/// Defensive bounds mirroring the server: line count, segments per line, and
/// the shared per-line character budget with an ellipsis on overflow.
pub fn bound(
    lines: Vec<Vec<Segment>>,
    max_lines: usize,
    max_chars: usize,
) -> (Vec<Vec<Segment>>, bool) {
    let mut truncated = lines.len() > max_lines;
    let mut out = Vec::new();
    for line in lines.into_iter().take(max_lines) {
        if line.len() > MAX_SEGMENTS_PER_LINE {
            truncated = true;
        }
        let mut kept: Vec<Segment> = Vec::new();
        let mut total = 0usize;
        for segment in line.into_iter().take(MAX_SEGMENTS_PER_LINE) {
            let len = segment.text.chars().count();
            let room = max_chars.saturating_sub(total);
            if len <= room {
                total += len;
                kept.push(segment);
                continue;
            }
            if room > 0 {
                let clipped: String = segment.text.chars().take(room - 1).collect();
                kept.push(Segment {
                    text: format!("{clipped}…"),
                    style: segment.style,
                    link: segment.link,
                });
            }
            truncated = true;
            break;
        }
        // Like the server, drop lines left empty so the client falls back to
        // the `lines` projection instead of rendering blank rows.
        if kept.is_empty() {
            continue;
        }
        out.push(kept);
    }
    (out, truncated)
}
