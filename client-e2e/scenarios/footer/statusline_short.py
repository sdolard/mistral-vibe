"""Status rows yield to the transcript and disappear on a short terminal."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, resize, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

handshake = enabled_handshake(render("STATUSLINE-SHORT-ONE", "STATUSLINE-SHORT-TWO"))
request_methods = {"statusLine/render"}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    resize(15, 80),
    take_snapshot("fifteen"),
    resize(14, 80),
    take_snapshot("fourteen"),
]

screen_contains = ("← sessions",)
screen_excludes = ("STATUSLINE-SHORT-ONE", "STATUSLINE-SHORT-TWO")
