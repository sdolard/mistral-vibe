"""A same-session `/cd` clears old lines, then renders the destination."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.cd._dirs import (
    CLIENT_ARGS,
    REQUEST_METHODS,
    handshake as cd_handshake,
    moved,
)
from scenarios.footer._statusline import (
    enabled_handshake,
    render,
    runtime_enabled,
    stats,
)

_OLD_ONE = "STATUSLINE-OLD-REPO"
_OLD_TWO = "STATUSLINE-OLD-MODEL"
_NEW_ONE = "STATUSLINE-NEW-REPO"
_NEW_TWO = "STATUSLINE-NEW-MODEL"

handshake = {
    **enabled_handshake(
        render(_OLD_ONE, _OLD_TWO), render(_NEW_ONE, _NEW_TWO, request_id="2")
    ),
    **cd_handshake("alpha"),
}
client_args = CLIENT_ARGS
request_methods = REQUEST_METHODS | {"statusLine/render"}
on_request = {"session/relocate": [*moved()["session/relocate"], runtime_enabled(True)]}

timeline: Timeline = [
    advance(100),
    stats(),
    advance(1000),
    take_snapshot("old"),
    "/cd alpha\r",
    take_snapshot("cleared"),
    advance(1000),
    take_snapshot("new"),
]

screen_contains = (_NEW_ONE, _NEW_TWO)
screen_excludes = (_OLD_ONE, _OLD_TWO)
