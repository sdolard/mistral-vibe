from __future__ import annotations

from typing import Any

from e2e.app_server.context import stats_updated
from e2e.app_server.events import SESSION_ID, runtime_updated


def enabled_handshake(*answers: dict[str, Any], enabled: bool = True) -> dict[str, Any]:
    """Enable the client gate and pin one or more render answers."""
    handshake: dict[str, Any] = {
        "runtime/read": {"runtime": {"config": {"statusLineEnabled": enabled}}}
    }
    if answers:
        handshake["statusLine/render"] = (
            answers[0] if len(answers) == 1 else list(answers)
        )
    return handshake


def render(
    *lines: str,
    truncated: bool = False,
    busy: bool = False,
    request_id: str = "1",
    segments: list | None = None,
) -> dict[str, Any]:
    """Build a render response tagged with the client nonce the scenario expects."""
    response: dict[str, Any] = {
        "requestId": request_id,
        "lines": list(lines),
        "truncated": truncated,
        "busy": busy,
    }
    if segments is not None:
        response["segments"] = segments
    return response


def stats(session_id: str = SESSION_ID, context_tokens: int = 42_300) -> dict[str, Any]:
    """Build a stats tick for the attached session."""
    event = stats_updated(context_tokens=context_tokens)
    event["params"]["sessionId"] = session_id
    return event


def runtime_enabled(enabled: bool) -> dict[str, Any]:
    """Build the runtime update that projects the destination's opt-in bit."""
    event = runtime_updated()
    event["params"]["runtime"]["config"]["statusLineEnabled"] = enabled
    return event
