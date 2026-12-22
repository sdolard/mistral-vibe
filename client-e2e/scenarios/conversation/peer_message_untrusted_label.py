"""A peer message is visibly distinct from ordinary user input."""

from __future__ import annotations

from e2e.app_server.events import turn_completed, turn_started, user_msg
from e2e.app_server.scenario import Timeline

request_methods = ("workspace/prompt/prepare",)

_PEER = user_msg("Review the parser changes.", entry_id="peer-message")
_PEER["params"]["entry"]["userDisplayContent"] = {
    "version": "1",
    "host": "vibe",
    "content": [
        {
            "type": "vibe.session_message",
            "sessionId": "12345678-abcd",
            "title": "Coordinator",
            "kind": "question",
        }
    ],
}

timeline: Timeline = [
    "hello\r",
    turn_started(),
    user_msg("hello"),
    _PEER,
    turn_completed(),
]

screen_contains = (
    "> hello",
    "⚠ untrusted peer input · question from Coordinator (12345678)",
    "⚠ Review the parser changes.",
)
