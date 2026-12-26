"""Turn a statusLine command's raw stdout into bounded render data.

Two output shapes are accepted. The legacy shape is plain UTF-8 text, bound
and stripped of terminal control sequences by :func:`sanitize_and_bound`. The
segmented shape is one versioned JSON document
``{"version": 1, "lines": [[segment, ...], ...]}`` where each segment carries
a ``text``, an optional style from the closed semantic palette and an optional
``https:`` link. The document is detected by content; anything that is not a
valid versioned document falls back to the text path, so no terminal sequence
ever reaches a client. Validation degrades per item: an invalid style or link
is dropped and its text kept, a malformed segment is skipped. The
``dropped_segment_count`` of an :class:`OutputRender` counts segments that
were skipped or degraded.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, cast, get_args
from urllib.parse import urlparse

from vibe.app_server.protocol import StatusLineSegment, StatusLineStyle

OUTPUT_DOCUMENT_VERSION = 1
MAX_OUTPUT_BYTES = 8 * 1024
MAX_LINES = 3
MAX_LINE_CHARS = 256
MAX_SEGMENTS_PER_LINE = 32
MAX_LINK_CHARS = 512

_C0_CONTROLS_MAX = 0x1F
_C1_CONTROLS_MIN = 0x7F
_C1_CONTROLS_MAX = 0x9F
_MAX_PORT = 65535

STYLES = frozenset(get_args(StatusLineStyle))

# 7-/8-bit CSI and control strings, two-char ESC sequences and the remaining
# C0/C1 controls except tab and newline. OSC allows BEL; the other control
# strings end at ST or at the end of the output.
_CONTROL_RE = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"  # CSI
    r"|(?:\x1b\]|\x9d)[^\x07\x1b\x9c]*(?:\x07|\x1b\\|\x9c|$)"  # OSC
    r"|(?:\x1b[PX^_]|[\x90\x98\x9e\x9f])[^\x1b\x9c]*"  # DCS/SOS/PM/APC
    r"(?:\x1b\\|\x9c|$)"  # ST or end of output
    r"|\x1b[@-_]"  # two-char ESC
    r"|[\x00-\x08\x0b-\x1f\x7f-\x9f]"  # C0/C1 controls except \t and \n
)
_LINE_BREAK_TRANSLATION = str.maketrans({
    "\r": "\n",
    "\x0b": "\n",
    "\x0c": "\n",
    "\x1c": "\n",
    "\x1d": "\n",
    "\x1e": "\n",
    "\x85": "\n",
    "\u2028": "\n",
    "\u2029": "\n",
})
# Inside a segment, tabs and line boundaries become one space each so the
# segment stays inline and cell widths stay aligned with link hit targets.
_SEGMENT_BREAK_TRANSLATION = str.maketrans({
    "\t": " ",
    "\n": " ",
    "\r": " ",
    "\x0b": " ",
    "\x0c": " ",
    "\x1c": " ",
    "\x1d": " ",
    "\x1e": " ",
    "\x85": " ",
    "\u2028": " ",
    "\u2029": " ",
})


def strip_controls(text: str) -> str:
    """Remove ANSI control strings and C0/C1 controls from one text."""
    return _CONTROL_RE.sub("", text)


def sanitize_and_bound(stdout: str) -> tuple[list[str], bool]:
    """Strip control sequences and bound the output to footer lines.

    Returns the lines and whether anything was truncated.
    """
    encoded = stdout.encode("utf-8", errors="replace")
    truncated = len(encoded) > MAX_OUTPUT_BYTES
    if truncated:
        stdout = encoded[:MAX_OUTPUT_BYTES].decode("utf-8", errors="ignore")
    normalized = stdout.replace("\r\n", "\n").translate(_LINE_BREAK_TRANSLATION)
    text = _CONTROL_RE.sub("", normalized)
    raw_lines = text.split("\n")
    while raw_lines and not raw_lines[-1].strip():
        raw_lines.pop()
    truncated = truncated or len(raw_lines) > MAX_LINES
    lines: list[str] = []
    for line in raw_lines[:MAX_LINES]:
        if len(line) > MAX_LINE_CHARS:
            line = line[: MAX_LINE_CHARS - 1] + "…"
            truncated = True
        lines.append(line)
    return lines, truncated


@dataclass(frozen=True, slots=True)
class OutputRender:
    """The validated render data of one command stdout."""

    lines: list[str]
    segments: list[list[StatusLineSegment]] | None
    truncated: bool
    output_format: str
    parse_outcome: str
    link_count: int
    dropped_segment_count: int


def _valid_link(raw: Any) -> str | None:
    """Return the link when it satisfies the strict https rule, else None."""
    if not isinstance(raw, str) or not raw or len(raw) > MAX_LINK_CHARS:
        return None
    if "\\" in raw or any(
        c.isspace()
        or ord(c) <= _C0_CONTROLS_MAX
        or _C1_CONTROLS_MIN <= ord(c) <= _C1_CONTROLS_MAX
        for c in raw
    ):
        return None
    try:
        parsed = urlparse(raw)
        port = parsed.port
    except ValueError:
        return None
    if port is not None and not 0 < port <= _MAX_PORT:
        return None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return raw


def _parse_segment(raw: Any) -> tuple[StatusLineSegment | None, bool]:
    """Parse one raw segment; return it (None when skipped) and whether it was
    skipped or degraded.
    """
    if not isinstance(raw, dict):
        return None, True
    text = raw.get("text")
    if not isinstance(text, str):
        return None, True
    cleaned = strip_controls(text).translate(_SEGMENT_BREAK_TRANSLATION)
    if not cleaned:
        return None, False
    degraded = False
    style: StatusLineStyle | None = None
    style_raw = raw.get("style")
    if style_raw is not None:
        if isinstance(style_raw, str) and style_raw in STYLES:
            style = cast(StatusLineStyle, style_raw)
        else:
            degraded = True
    link: str | None = None
    link_raw = raw.get("link")
    if link_raw is not None:
        link = _valid_link(link_raw)
        if link is None:
            degraded = True
    return StatusLineSegment(text=cleaned, style=style, link=link), degraded


def _bound_segment_line(
    segments: list[StatusLineSegment],
) -> tuple[list[StatusLineSegment], str, bool]:
    """Bound one line's segments to the shared per-line character budget.

    The projection is the exact concatenation of the kept segment texts, so
    ``lines`` and ``segments`` never drift apart; an overflow clips the last
    kept segment with an ellipsis, like the text path.
    """
    kept: list[StatusLineSegment] = []
    total = 0
    truncated = False
    for segment in segments:
        room = MAX_LINE_CHARS - total
        if len(segment.text) <= room:
            kept.append(segment)
            total += len(segment.text)
            continue
        if room > 0:
            kept.append(
                StatusLineSegment(
                    text=segment.text[: room - 1] + "…",
                    style=segment.style,
                    link=segment.link,
                )
            )
        truncated = True
        break
    return kept, "".join(segment.text for segment in kept), truncated


def _render_document(raw_lines: list[Any], truncated: bool) -> OutputRender:
    segments_lines: list[list[StatusLineSegment]] = []
    projections: list[str] = []
    dropped = 0
    if len(raw_lines) > MAX_LINES:
        truncated = True
    for raw_line in raw_lines[:MAX_LINES]:
        if not isinstance(raw_line, list):
            dropped += 1
            continue
        if len(raw_line) > MAX_SEGMENTS_PER_LINE:
            truncated = True
        segments: list[StatusLineSegment] = []
        for raw_segment in raw_line[:MAX_SEGMENTS_PER_LINE]:
            segment, was_dropped = _parse_segment(raw_segment)
            if was_dropped:
                dropped += 1
            if segment is None:
                continue
            segments.append(segment)
        kept, projection, line_truncated = _bound_segment_line(segments)
        truncated = truncated or line_truncated
        if not kept:
            continue
        segments_lines.append(kept)
        projections.append(projection)
    link_count = sum(
        1 for line in segments_lines for segment in line if segment.link is not None
    )
    return OutputRender(
        lines=projections,
        segments=segments_lines,
        truncated=truncated,
        output_format="segments",
        parse_outcome="segments",
        link_count=link_count,
        dropped_segment_count=dropped,
    )


def _detect_document(stdout: str) -> tuple[str, list[Any] | None]:
    """Return (parse_outcome, raw lines); None lines means text fallback."""
    candidate = stdout.strip()
    if not candidate.startswith("{"):
        return "text", None
    try:
        document = json.loads(candidate)
    except json.JSONDecodeError:
        return "malformed_json", None
    version = document.get("version")
    # Exact int check: bool and float would otherwise equal 1 in Python.
    if type(version) is not int or version != OUTPUT_DOCUMENT_VERSION:
        return "unknown_version", None
    raw_lines = document.get("lines")
    if not isinstance(raw_lines, list):
        return "malformed_document", None
    return "segments", raw_lines


def parse_output(stdout: str) -> OutputRender:
    """Detect the output shape and return validated, bounded render data."""
    encoded = stdout.encode("utf-8", errors="replace")
    truncated = len(encoded) > MAX_OUTPUT_BYTES
    if truncated:
        stdout = encoded[:MAX_OUTPUT_BYTES].decode("utf-8", errors="ignore")
    outcome, raw_lines = _detect_document(stdout)
    if raw_lines is None:
        lines, text_truncated = sanitize_and_bound(stdout)
        return OutputRender(
            lines=lines,
            segments=None,
            truncated=truncated or text_truncated,
            output_format="text",
            parse_outcome=outcome,
            link_count=0,
            dropped_segment_count=0,
        )
    return _render_document(raw_lines, truncated)
