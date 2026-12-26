"""An invalid segment link is dropped: the text renders and a click opens nothing."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

_SEGMENTS = [
    [
        {"text": "mistral-vibe", "style": "default"},
        {"text": " · ", "style": "muted"},
        {"text": "main", "style": "success", "link": "http://insecure.example.com/"},
    ],
    [{"text": "model[high] · 42.3k/200k · $0.0123", "style": "default"}],
]
_LINE_ONE = "mistral-vibe · main"
_LINE_TWO = "model[high] · 42.3k/200k · $0.0123"

# The client drops the invalid link, so this click must not open anything.
expected_actions = []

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
