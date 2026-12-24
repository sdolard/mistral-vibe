"""Moving to a project with `statusLine` opts in through the runtime update."""

from __future__ import annotations

from e2e.app_server.scenario import Timeline, advance, take_snapshot
from scenarios.cd._dirs import (
    CLIENT_ARGS,
    REQUEST_METHODS,
    handshake as cd_handshake,
    moved,
)
from scenarios.footer._statusline import enabled_handshake, render, runtime_enabled

_NEW_ONE = "STATUSLINE-NEW-REPO"
_NEW_TWO = "STATUSLINE-NEW-MODEL"

handshake = {
    **enabled_handshake(render(_NEW_ONE, _NEW_TWO), enabled=False),
    **cd_handshake("alpha"),
}
client_args = CLIENT_ARGS
request_methods = REQUEST_METHODS | {"statusLine/render"}
on_request = {"session/relocate": [*moved()["session/relocate"], runtime_enabled(True)]}

timeline: Timeline = [
    take_snapshot("disabled"),
    "/cd alpha\r",
    take_snapshot("cleared"),
    advance(1000),
    take_snapshot("enabled"),
]

screen_contains = (_NEW_ONE, _NEW_TWO)
