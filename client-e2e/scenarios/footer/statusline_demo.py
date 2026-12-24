"""A generic two-line status script renders above the existing footer."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

_LINE_ONE = "mistral-vibe · feat/statusline-demo"
_LINE_TWO = "mistral-medium-3.5[medium] · 42.3k/200k · $0.0123"

handshake = enabled_handshake(render(_LINE_ONE, _LINE_TWO))
request_methods = {"statusLine/render"}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    take_snapshot(),
]

screen_contains = (_LINE_ONE, _LINE_TWO, "← sessions")
screen_rows = {37: _LINE_ONE, 38: _LINE_TWO}
