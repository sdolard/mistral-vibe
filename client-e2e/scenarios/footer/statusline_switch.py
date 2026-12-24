"""A session switch clears old lines immediately, then renders the new session."""

from __future__ import annotations

from e2e.app_server.events import CLEARED_SESSION_ID, cleared_state
from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.footer._statusline import enabled_handshake, render, stats

_OLD_ONE = "STATUSLINE-OLD-REPO"
_OLD_TWO = "STATUSLINE-OLD-MODEL"
_NEW_ONE = "STATUSLINE-NEW-REPO"
_NEW_TWO = "STATUSLINE-NEW-MODEL"

handshake = {
    **enabled_handshake(
        render(_OLD_ONE, _OLD_TWO),
        render(_NEW_ONE, _NEW_TWO, request_id="2"),
    ),
    "session/history/clear": {"state": cleared_state()},
}
request_methods = {"statusLine/render", "session/history/clear"}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    take_snapshot("old"),
    "/clear\r",
    take_snapshot("cleared"),
    advance(100),
    stats(CLEARED_SESSION_ID),
    advance(1000),
    take_snapshot("new"),
]

screen_contains = (_NEW_ONE, _NEW_TWO, "New conversation started.")
screen_excludes = (_OLD_ONE, _OLD_TWO)
