"""Status rows stay above the footer when a bottom app replaces the composer."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

_LINE_ONE = "STATUSLINE-BOTTOM-APP-REPO"
_LINE_TWO = "STATUSLINE-BOTTOM-APP-MODEL"

handshake = enabled_handshake(render(_LINE_ONE, _LINE_TWO))
request_methods = {"statusLine/render"}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    "/model\r",
    take_snapshot(),
]

screen_contains = (_LINE_ONE, _LINE_TWO, "mistral-medium-3.5")
