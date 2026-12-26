"""A click on a status line link opens its validated https URL."""

from __future__ import annotations

from e2e.app_server.scenario import Action, Timeline, advance, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

_URL = "https://example.com/tree/main"
_SEGMENTS = [
    [
        {"text": "mistral-vibe", "style": "default"},
        {"text": " · ", "style": "muted"},
        {"text": "main", "style": "success", "link": _URL},
    ],
    [{"text": "model[high] · 42.3k/200k · $0.0123", "style": "default"}],
]
_LINE_ONE = "mistral-vibe · main"
_LINE_TWO = "model[high] · 42.3k/200k · $0.0123"

expected_actions = [Action("open_url", _URL)]

# "main" starts at column 16 of the first status row (1-based terminal cells).
_CLICK = "\x1b[<0;16;38M\x1b[<0;16;38m"

handshake = enabled_handshake(render(_LINE_ONE, _LINE_TWO, segments=_SEGMENTS))
request_methods = {"statusLine/render"}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    take_snapshot(),
    _CLICK,
    take_snapshot(),
]

screen_contains = (_LINE_ONE, _LINE_TWO)
screen_rows = {37: _LINE_ONE, 38: _LINE_TWO}
