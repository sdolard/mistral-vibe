"""The default config sends no statusLine render request and paints no extra rows."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.footer._statusline import enabled_handshake, stats

handshake = enabled_handshake(enabled=False)
request_methods = {"statusLine/render"}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    take_snapshot(),
]

screen_excludes = ("STATUSLINE-DISABLED",)
