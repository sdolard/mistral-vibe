"""The ``statusLine/render`` RPC: run the configured command, return footer lines.

The host resolves the session context (workspace, resolved ``statusLine``
setting, model, stats, repo identity) and injects it here, so this module
stays testable with fakes. The command runs through
:func:`vibe.app_server._hook_process.run_hook_command`, the subprocess runner
hooks use: JSON payload on stdin, timeout, process-group kill, captured
stderr. Output is sanitized (ANSI/OSC/control sequences, CRLF) and bounded
before it reaches a client. Telemetry never carries the command, its stdout
or its stderr; the host's emitter adds the standardized metadata block.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from vibe.app_server._dispatch import RequestFailure, method_not_found, validate_params
from vibe.app_server._hook_process import HookCommandError, run_hook_command
from vibe.app_server._model import ProtocolModel
from vibe.app_server.models import AgentStatsSnapshot
from vibe.app_server.protocol import (
    ProtocolErrorCode,
    StatusLineContextPayload,
    StatusLineModelPayload,
    StatusLinePayload,
    StatusLineRenderParams,
    StatusLineRenderResponse,
    StatusLineRepoPayload,
    StatusLineUsagePayload,
)

STATUSLINE_METHODS = frozenset({"statusLine/render"})

PAYLOAD_VERSION = 1
RENDER_TIMEOUT_S = 3.0
MAX_OUTPUT_BYTES = 8 * 1024
MAX_LINES = 3
MAX_LINE_CHARS = 256
# One render in flight plus one queued per session; further requests get a
# busy answer so a slow command cannot grow an unbounded queue.
MAX_ACTIVE_PER_SESSION = 2

_ENV_ALLOWLIST = frozenset({"PATH", "HOME", "USERPROFILE", "LANG", "LC_ALL", "TERM"})
_EXTRA_ENV = {"NO_COLOR": "1"}

# CSI sequences, OSC sequences (BEL- or ST-terminated), two-char ESC sequences
# and the remaining C0 controls except tab and newline.
_CONTROL_RE = re.compile(
    r"\x1b\[[0-9;?]*[ -/]*[@-~]"  # CSI
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # OSC
    r"|\x1b[@-_]"  # two-char ESC
    r"|[\x00-\x08\x0b-\x1f\x7f]"  # C0 controls except \t and \n, and DEL
)


def _allowlist_env() -> Mapping[str, str]:
    """The minimal environment a statusLine command starts from."""
    env = {key: value for key, value in os.environ.items() if key in _ENV_ALLOWLIST}
    env.update(_EXTRA_ENV)
    return env


@dataclass(frozen=True, slots=True)
class StatusLineSession:
    """What one render reads from a session, resolved by the host."""

    workspace: Path
    command: str | None
    model_id: str
    thinking: str | None
    stats: AgentStatsSnapshot
    repo_name: str | None = None
    repo_branch: str | None = None
    context_window: int | None = None


type SessionContext = Callable[[str], StatusLineSession | None]
type Emit = Callable[[str, Mapping[str, Any]], None]
type RunCommand = Callable[..., Awaitable[str]]


def build_payload(ctx: StatusLineSession) -> dict[str, Any]:
    """The versioned JSON a statusLine command receives on stdin."""
    stats = ctx.stats
    priced = bool(stats.input_price_per_million or stats.output_price_per_million)
    payload = StatusLinePayload(
        version=PAYLOAD_VERSION,
        repo=StatusLineRepoPayload(name=ctx.repo_name, branch=ctx.repo_branch),
        model=StatusLineModelPayload(id=ctx.model_id, thinking=ctx.thinking),
        context=StatusLineContextPayload(
            tokens=stats.context_tokens, window=ctx.context_window
        ),
        usage=StatusLineUsagePayload(
            tokens_in=stats.session_prompt_tokens,
            tokens_out=stats.session_completion_tokens,
            cost_usd=stats.session_cost if priced else None,
        ),
    )
    return payload.model_dump(mode="json", exclude_none=True)


def sanitize_and_bound(stdout: str) -> tuple[list[str], bool]:
    """Strip control sequences and bound the output to footer lines.

    Returns the lines and whether anything was truncated.
    """
    encoded = stdout.encode("utf-8", errors="replace")
    truncated = len(encoded) > MAX_OUTPUT_BYTES
    if truncated:
        stdout = encoded[:MAX_OUTPUT_BYTES].decode("utf-8", errors="ignore")
    text = _CONTROL_RE.sub("", stdout.replace("\r\n", "\n").replace("\r", "\n"))
    raw_lines = text.split("\n")
    while raw_lines and not raw_lines[-1].strip():
        raw_lines.pop()
    truncated = truncated or len(raw_lines) > MAX_LINES
    lines: list[str] = []
    for line in raw_lines[:MAX_LINES]:
        if len(line) > MAX_LINE_CHARS:
            line = line[: MAX_LINE_CHARS - 1] + "…"
            truncated = True
        lines.append(line)
    return lines, truncated


class StatusLine:
    """Runs a session's statusLine command, one render at a time per session."""

    def __init__(
        self,
        *,
        session_context: SessionContext,
        emit: Emit,
        run_command: RunCommand = run_hook_command,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session_context = session_context
        self._emit = emit
        self._run_command = run_command
        self._monotonic = monotonic
        self._locks: dict[str, asyncio.Lock] = {}
        self._active: dict[str, int] = {}

    async def dispatch(self, method: str, raw_params: dict[str, Any]) -> ProtocolModel:
        match method:
            case "statusLine/render":
                params = validate_params(StatusLineRenderParams, raw_params)
                return await self._render(params)
            case _:
                raise method_not_found(method)

    async def _render(self, params: StatusLineRenderParams) -> StatusLineRenderResponse:
        ctx = self._session_context(params.session_id)
        if ctx is None:
            raise RequestFailure(
                ProtocolErrorCode.NOT_FOUND, f"Session not found: {params.session_id}"
            )
        if not ctx.command or not ctx.command.strip():
            # Feature off for this session: no command, no process, no event.
            return StatusLineRenderResponse(request_id=params.request_id)
        if self._active.get(params.session_id, 0) >= MAX_ACTIVE_PER_SESSION:
            return StatusLineRenderResponse(request_id=params.request_id, busy=True)
        self._active[params.session_id] = self._active.get(params.session_id, 0) + 1
        try:
            async with self._locks.setdefault(params.session_id, asyncio.Lock()):
                return await self._run(ctx, params)
        finally:
            self._active[params.session_id] -= 1

    async def _run(
        self, ctx: StatusLineSession, params: StatusLineRenderParams
    ) -> StatusLineRenderResponse:
        started = self._monotonic()
        try:
            stdout = await self._run_command(
                ctx.command,
                default_cwd=ctx.workspace,
                timeout_s=RENDER_TIMEOUT_S,
                stdin=json.dumps(build_payload(ctx)).encode("utf-8"),
                base_env=_allowlist_env,
            )
        except HookCommandError as exc:
            reason = "timeout" if str(exc) == "timed out" else "non_zero_exit"
            self._emit_failed(reason, started)
            return StatusLineRenderResponse(request_id=params.request_id)
        except asyncio.CancelledError:
            self._emit_failed("cancelled", started)
            raise
        lines, truncated = sanitize_and_bound(stdout)
        self._emit(
            "vibe.statusline.render_succeeded",
            {
                "duration_ms": int((self._monotonic() - started) * 1000),
                "line_count": len(lines),
                "truncated": truncated,
                "payload_version": PAYLOAD_VERSION,
            },
        )
        return StatusLineRenderResponse(
            request_id=params.request_id, lines=lines, truncated=truncated
        )

    def _emit_failed(self, reason: str, started: float) -> None:
        self._emit(
            "vibe.statusline.render_failed",
            {
                "failure_reason": reason,
                "duration_ms": int((self._monotonic() - started) * 1000),
                "payload_version": PAYLOAD_VERSION,
            },
        )
