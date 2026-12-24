"""A render failure leaves the existing footer usable and paints no status rows."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.footer._statusline import enabled_handshake, stats

handshake = enabled_handshake(
    {"error": {"code": "internal_error", "message": "status command timed out"}}
)
request_methods = {"statusLine/render"}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    take_snapshot(),
]

screen_contains = ("← sessions",)
screen_excludes = ("status command timed out", "STATUSLINE-TIMEOUT")
