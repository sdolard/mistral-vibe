"""A narrow terminal ellipsizes status text instead of wrapping or covering the footer."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, resize, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

_LONG = "STATUSLINE-LONG-" + "x" * 80
_EXPECTED = _LONG[:35] + "…"

handshake = enabled_handshake(render(_LONG, "model · context · cost"))
request_methods = {"statusLine/render"}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    resize(40, 36),
    take_snapshot(),
]

screen_contains = (_EXPECTED, "model · context · cost")
screen_excludes = (_LONG,)
