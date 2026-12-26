"""A segmented status document renders styled spans and a link above the footer."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

_SEGMENTS = [
    [
        {"text": "mistral-vibe", "style": "default"},
        {"text": " · ", "style": "muted"},
        {"text": "main", "style": "success", "link": "https://example.com/tree/main"},
    ],
    [
        {"text": "model[high]", "style": "default"},
        {"text": " · ", "style": "muted"},
        {"text": "42.3k/200k", "style": "info"},
        {"text": " · ", "style": "muted"},
        {"text": "$0.0123", "style": "accent"},
    ],
]
_LINE_ONE = "mistral-vibe · main"
_LINE_TWO = "model[high] · 42.3k/200k · $0.0123"

handshake = enabled_handshake(render(_LINE_ONE, _LINE_TWO, segments=_SEGMENTS))
request_methods = {"statusLine/render"}

timeline: Timeline = [advance(100), stats(), advance(1000), take_snapshot()]

screen_contains = (_LINE_ONE, _LINE_TWO, "← sessions")
screen_rows = {37: _LINE_ONE, 38: _LINE_TWO}
