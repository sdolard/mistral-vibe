"""A narrow status line ellipsizes segments and keeps the surviving link clickable."""

from __future__ import annotations

from e2e.app_server.scenario import Action, Timeline, advance, resize, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

_URL = "https://example.com/tree/main"
_LONG_RUN = "x" * 100
_SEGMENTS = [
    [
        {"text": "main", "style": "success", "link": _URL},
        {"text": " · ", "style": "muted"},
        {"text": _LONG_RUN, "style": "muted"},
    ],
    [{"text": "model[high] · 42.3k/200k · $0.0123", "style": "default"}],
]
# At 36 columns: 7 cells of prefix, 28 of the run, then the ellipsis.
_CLIPPED = f"main · {'x' * 28}…"
_LINE_TWO = "model[high] · 42.3k/200k · $0.0123"

expected_actions = [Action("open_url", _URL)]

# The link survives the ellipsis at columns 1-4 of the first status row.
_CLICK = "\x1b[<0;2;38M\x1b[<0;2;38m"

handshake = enabled_handshake(render(_CLIPPED, _LINE_TWO, segments=_SEGMENTS))
request_methods = {"statusLine/render"}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    resize(40, 36),
    take_snapshot(),
    _CLICK,
    take_snapshot(),
]

screen_contains = (_CLIPPED, _LINE_TWO)
screen_excludes = ("x" * 29,)
