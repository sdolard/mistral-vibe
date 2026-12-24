"""The Rust renderer defensively caps a response at three lines."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

handshake = enabled_handshake(
    render(
        "STATUSLINE-ONE",
        "STATUSLINE-TWO",
        "STATUSLINE-THREE",
        "STATUSLINE-FOUR",
        truncated=True,
    )
)
request_methods = {"statusLine/render"}

timeline: Timeline = [advance(100), stats(), advance(1000), take_snapshot()]

screen_contains = ("STATUSLINE-ONE", "STATUSLINE-TWO", "STATUSLINE-THREE")
screen_excludes = ("STATUSLINE-FOUR",)
