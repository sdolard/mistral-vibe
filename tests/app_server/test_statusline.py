from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
import json
from pathlib import Path
import shlex
import sys
from typing import Any

import pytest

from vibe.app_server._dispatch import RequestFailure
from vibe.app_server._hook_process import HookCommandError
from vibe.app_server._statusline import (
    PAYLOAD_VERSION,
    RepoIdentityCache,
    SessionContext,
    StatusLine,
    StatusLineSession,
    build_payload,
)
from vibe.app_server._statusline_output import (
    MAX_LINE_CHARS,
    MAX_LINES,
    sanitize_and_bound,
)
from vibe.app_server.models import AgentStatsSnapshot
from vibe.app_server.protocol import ProtocolErrorCode, StatusLineRenderResponse
from vibe.core.config.vibe_schema import VibeConfigSchema


class _Recorder:
    def __init__(self) -> None:
        self.events: list[tuple[str, Mapping[str, Any]]] = []

    def __call__(self, name: str, properties: Mapping[str, Any]) -> None:
        self.events.append((name, properties))


def _session(command: str | None = "cmd", **overrides: Any) -> StatusLineSession:
    fields: dict[str, Any] = {
        "workspace": Path("/workspace"),
        "command": command,
        "model_id": "mistral-large-4",
        "thinking": "high",
        "stats": AgentStatsSnapshot(
            session_prompt_tokens=100,
            session_completion_tokens=50,
            context_tokens=1234,
            input_price_per_million=1.0,
            output_price_per_million=2.0,
        ),
        "repo_name": "mistral-vibe",
        "repo_branch": "main",
        "context_window": 1_000_000,
    }
    fields.update(overrides)
    return StatusLineSession(**fields)


def _context(resolve: Callable[[str], StatusLineSession | None]) -> SessionContext:
    async def async_resolve(session_id: str) -> StatusLineSession | None:
        return resolve(session_id)

    return async_resolve


def _params(session_id: str = "s1", request_id: str = "r1") -> dict[str, Any]:
    # The wire is strict camelCase (ProtocolModel aliases), like every RPC.
    return {"sessionId": session_id, "requestId": request_id}


async def _render(line: StatusLine, params: dict[str, Any]) -> StatusLineRenderResponse:
    response = await line.dispatch("statusLine/render", params)
    assert isinstance(response, StatusLineRenderResponse)
    return response


def test_payload_carries_the_versioned_contract() -> None:
    ctx = _session()
    payload = build_payload(ctx)
    assert payload["version"] == PAYLOAD_VERSION == 1
    assert "session" not in payload
    assert payload["repo"] == {"name": "mistral-vibe", "branch": "main"}
    assert payload["model"] == {"id": "mistral-large-4", "thinking": "high"}
    assert payload["context"] == {"tokens": 1234, "window": 1_000_000}
    assert payload["usage"]["tokensIn"] == 100
    assert payload["usage"]["tokensOut"] == 50
    assert payload["usage"]["costUsd"] == pytest.approx(ctx.stats.session_cost)


def test_payload_adds_session_id_and_compaction_threshold() -> None:
    payload = build_payload(
        _session(session_id="session-123", compaction_threshold=800_000)
    )
    assert payload["session"] == {"id": "session-123"}
    assert payload["context"] == {
        "tokens": 1234,
        "window": 1_000_000,
        "compactionThreshold": 800_000,
    }


def test_payload_omits_none_fields_and_unpriced_cost() -> None:
    ctx = StatusLineSession(
        workspace=Path("/workspace"),
        command="cmd",
        model_id="mistral-large-4",
        thinking=None,
        stats=AgentStatsSnapshot(
            session_prompt_tokens=100, session_completion_tokens=50
        ),
        repo_name=None,
        repo_branch=None,
        context_window=None,
    )
    payload = build_payload(ctx)
    assert "session" not in payload
    assert payload["repo"] == {}
    assert payload["model"] == {"id": "mistral-large-4"}
    assert payload["context"] == {"tokens": 0}
    assert "costUsd" not in payload["usage"]


def test_sanitize_strips_ansi_osc_and_controls() -> None:
    stdout = (
        "\x1b[31mred\x1b[0m\n\x1b]8;;https://example.com\x07link\x1b]8;;\x07\nb\x00d\n"
    )
    lines, truncated = sanitize_and_bound(stdout)
    assert lines == ["red", "link", "bd"]
    assert truncated is False


def test_sanitize_strips_c1_csi_osc_and_controls() -> None:
    stdout = "\x9b31mred\x9b0m\n\x9d0;title\x07link\x9d0;title\x9c\n\x80b\x8fd"
    lines, truncated = sanitize_and_bound(stdout)
    assert lines == ["red", "link", "bd"]
    assert truncated is False


_CONTROL_STRING_INTRODUCERS = (
    "\x1bP",  # DCS
    "\x1bX",  # SOS
    "\x1b^",  # PM
    "\x1b_",  # APC
    "\x90",  # C1 DCS
    "\x98",  # C1 SOS
    "\x9e",  # C1 PM
    "\x9f",  # C1 APC
)


@pytest.mark.parametrize("introducer", _CONTROL_STRING_INTRODUCERS)
@pytest.mark.parametrize("terminator", ["\x1b\\", "\x9c"])
def test_sanitize_strips_terminated_control_strings(
    introducer: str, terminator: str
) -> None:
    lines, truncated = sanitize_and_bound(
        f"before{introducer}pay\x07load{terminator}after"
    )
    assert lines == ["beforeafter"]
    assert truncated is False


@pytest.mark.parametrize("introducer", _CONTROL_STRING_INTRODUCERS)
def test_sanitize_strips_unterminated_control_strings(introducer: str) -> None:
    lines, truncated = sanitize_and_bound(f"before{introducer}hidden\nalso-hidden")
    assert lines == ["before"]
    assert truncated is False


def test_sanitize_normalizes_crlf_and_drops_trailing_blanks() -> None:
    lines, truncated = sanitize_and_bound("a\r\nb\rc\n\n\n")
    assert lines == ["a", "b", "c"]
    assert truncated is False


@pytest.mark.parametrize(
    "boundary",
    [
        "\n",
        "\r",
        "\r\n",
        "\x0b",
        "\x0c",
        "\x1c",
        "\x1d",
        "\x1e",
        "\x85",
        "\u2028",
        "\u2029",
    ],
)
def test_sanitize_normalizes_every_terminal_line_boundary(boundary: str) -> None:
    lines, truncated = sanitize_and_bound(f"a{boundary}b")
    assert lines == ["a", "b"]
    assert truncated is False


def test_sanitize_bounds_line_count_and_line_length() -> None:
    many = "\n".join(f"line{i}" for i in range(MAX_LINES + 2))
    lines, truncated = sanitize_and_bound(many)
    assert lines == [f"line{i}" for i in range(MAX_LINES)]
    assert truncated is True

    lines, truncated = sanitize_and_bound("x" * (MAX_LINE_CHARS + 50))
    assert lines == ["x" * (MAX_LINE_CHARS - 1) + "…"]
    assert truncated is True


def test_sanitize_bounds_total_bytes() -> None:
    lines, truncated = sanitize_and_bound("y" * (9 * 1024))
    assert truncated is True
    assert sum(len(line) for line in lines) <= 8 * 1024


@pytest.mark.asyncio
async def test_render_success_returns_lines_and_emits() -> None:
    recorder = _Recorder()
    captured: dict[str, Any] = {}

    async def fake_run(command: str, **kwargs: Any) -> str:
        captured["command"] = command
        captured["stdin"] = kwargs["stdin"]
        captured["timeout_s"] = kwargs["timeout_s"]
        return "l1\nl2\n"

    line = StatusLine(
        session_context=_context(lambda session_id: _session()),
        emit=recorder,
        run_command=fake_run,
    )
    response = await _render(line, _params(request_id="r7"))

    assert response.request_id == "r7"
    assert response.lines == ["l1", "l2"]
    assert response.truncated is False
    assert response.busy is False
    assert captured["command"] == "cmd"
    assert captured["timeout_s"] == 3.0
    assert json.loads(captured["stdin"])["version"] == 1
    assert [name for name, _ in recorder.events] == ["vibe.statusline.render_succeeded"]
    properties = recorder.events[0][1]
    assert properties["line_count"] == 2
    assert properties["truncated"] is False
    assert properties["payload_version"] == 1
    assert "duration_ms" in properties


@pytest.mark.asyncio
async def test_render_feature_off_runs_nothing() -> None:
    recorder = _Recorder()
    called = False

    async def fake_run(command: str, **kwargs: Any) -> str:
        nonlocal called
        called = True
        return "x"

    for command in (None, "   "):
        line = StatusLine(
            session_context=_context(lambda session_id, c=command: _session(command=c)),
            emit=recorder,
            run_command=fake_run,
        )
        response = await _render(line, _params())
        assert response.lines == []
        assert response.busy is False
    assert called is False
    assert recorder.events == []


@pytest.mark.asyncio
async def test_render_unknown_session_is_not_found() -> None:
    line = StatusLine(
        session_context=_context(lambda session_id: None), emit=_Recorder()
    )
    with pytest.raises(RequestFailure) as exc_info:
        await line.dispatch("statusLine/render", _params(session_id="nope"))
    assert exc_info.value.code == ProtocolErrorCode.NOT_FOUND


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (HookCommandError("timed out"), "timeout"),
        (HookCommandError("exited with code 3"), "non_zero_exit"),
    ],
)
async def test_render_failure_emits_reason(
    error: HookCommandError, reason: str
) -> None:
    recorder = _Recorder()

    async def fake_run(command: str, **kwargs: Any) -> str:
        raise error

    line = StatusLine(
        session_context=_context(lambda session_id: _session()),
        emit=recorder,
        run_command=fake_run,
    )
    response = await _render(line, _params())
    assert response.lines == []
    assert recorder.events[0][0] == "vibe.statusline.render_failed"
    assert recorder.events[0][1]["failure_reason"] == reason
    # The error text (which can carry command output) never reaches telemetry.
    assert "exited" not in str(recorder.events[0][1])
    assert "timed out" not in str(recorder.events[0][1])


@pytest.mark.asyncio
async def test_render_cancellation_emits_and_propagates() -> None:
    recorder = _Recorder()

    async def fake_run(command: str, **kwargs: Any) -> str:
        raise asyncio.CancelledError

    line = StatusLine(
        session_context=_context(lambda session_id: _session()),
        emit=recorder,
        run_command=fake_run,
    )
    with pytest.raises(asyncio.CancelledError):
        await line.dispatch("statusLine/render", _params())
    assert recorder.events[0][0] == "vibe.statusline.render_failed"
    assert recorder.events[0][1]["failure_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_render_busy_when_a_render_is_in_flight_and_one_queued() -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def blocking_run(command: str, **kwargs: Any) -> str:
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return "line\n"

    line = StatusLine(
        session_context=_context(lambda session_id: _session()),
        emit=_Recorder(),
        run_command=blocking_run,
    )
    first = asyncio.create_task(
        line.dispatch("statusLine/render", _params(request_id="r1"))
    )
    await entered.wait()
    second = asyncio.create_task(
        line.dispatch("statusLine/render", _params(request_id="r2"))
    )
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    third = await _render(line, _params(request_id="r3"))
    assert third.busy is True
    assert third.lines == []

    release.set()
    first_response = await first
    second_response = await second
    assert isinstance(first_response, StatusLineRenderResponse)
    assert isinstance(second_response, StatusLineRenderResponse)
    assert calls == 2
    assert first_response.request_id == "r1"
    assert second_response.request_id == "r2"
    assert first_response.lines == ["line"]
    assert second_response.lines == ["line"]


@pytest.mark.asyncio
async def test_render_serializes_renders_of_one_session() -> None:
    in_flight = 0
    max_in_flight = 0

    async def fake_run(command: str, **kwargs: Any) -> str:
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return "line\n"

    line = StatusLine(
        session_context=_context(lambda session_id: _session()),
        emit=_Recorder(),
        run_command=fake_run,
    )
    await asyncio.gather(
        *(
            line.dispatch("statusLine/render", _params(request_id=f"r{i}"))
            for i in range(2)
        )
    )
    assert max_in_flight == 1


@pytest.mark.asyncio
async def test_repo_identity_cache_reuses_the_probe_until_its_ttl() -> None:
    now = 0.0
    calls = 0

    async def probe(_workspace: Path) -> tuple[str | None, str | None]:
        nonlocal calls
        calls += 1
        return "repo", "main"

    cache = RepoIdentityCache(probe=probe, ttl_s=5.0, monotonic=lambda: now)
    workspace = Path("/workspace")
    assert await cache.get(workspace) == ("repo", "main")
    assert await cache.get(workspace) == ("repo", "main")
    assert calls == 1

    now = 6.0
    assert await cache.get(workspace) == ("repo", "main")
    assert calls == 2


@pytest.mark.asyncio
async def test_repo_identity_cache_keeps_the_last_identity_on_probe_failure() -> None:
    now = 0.0
    calls = 0

    async def probe(_workspace: Path) -> tuple[str | None, str | None]:
        nonlocal calls
        calls += 1
        if calls > 1:
            raise TimeoutError
        return "repo", "main"

    cache = RepoIdentityCache(probe=probe, ttl_s=5.0, monotonic=lambda: now)
    workspace = Path("/workspace")
    assert await cache.get(workspace) == ("repo", "main")
    now = 6.0
    assert await cache.get(workspace) == ("repo", "main")
    assert calls == 2


def test_statusline_config_field_defaults_off() -> None:
    assert VibeConfigSchema.model_validate({}).statusLine is None


def test_statusline_config_field_accepts_a_command() -> None:
    config = VibeConfigSchema.model_validate({"statusLine": "echo hi"})
    assert config.statusLine == "echo hi"


@pytest.mark.skipif(sys.platform == "win32", reason="shell quoting differs on Windows")
@pytest.mark.asyncio
async def test_render_runs_the_real_command_with_the_payload_on_stdin(
    tmp_path: Path,
) -> None:
    script = tmp_path / "statusline.py"
    script.write_text(
        "import json, sys\n"
        "payload = json.load(sys.stdin)\n"
        "print('repo=' + str(payload['repo']['name']) + ' branch=' + str(payload['repo']['branch']))\n"
        "print('model=' + payload['model']['id'])\n"
        "print('\\x1b[31mred\\x1b[0m')\n"
    )
    command = f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"
    line = StatusLine(
        session_context=_context(
            lambda session_id: _session(command=command, workspace=tmp_path)
        ),
        emit=_Recorder(),
    )
    response = await _render(line, _params())
    assert response.lines == [
        "repo=mistral-vibe branch=main",
        "model=mistral-large-4",
        "red",
    ]
    assert response.truncated is False


@pytest.mark.skipif(sys.platform == "win32", reason="shell quoting differs on Windows")
@pytest.mark.asyncio
async def test_render_kills_a_real_command_that_exceeds_its_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vibe.app_server import _statusline as statusline_module

    monkeypatch.setattr(statusline_module, "RENDER_TIMEOUT_S", 0.05)
    command = f"{shlex.quote(sys.executable)} -c " + shlex.quote(
        "import time; time.sleep(5)"
    )
    recorder = _Recorder()
    line = StatusLine(
        session_context=_context(
            lambda session_id: _session(command=command, workspace=tmp_path)
        ),
        emit=recorder,
    )

    response = await _render(line, _params())

    assert response.lines == []
    assert recorder.events[0][0] == "vibe.statusline.render_failed"
    assert recorder.events[0][1]["failure_reason"] == "timeout"


@pytest.mark.asyncio
async def test_render_segment_document_returns_segments_and_emits_counters() -> None:
    recorder = _Recorder()
    document = json.dumps({
        "version": 1,
        "lines": [
            [
                {"text": "repo", "style": "default"},
                {
                    "text": "main",
                    "style": "success",
                    "link": "https://example.com/main",
                },
            ],
            [{"text": "ctx", "style": "muted"}, {"text": "bad", "style": "nope"}],
        ],
    })

    async def fake_run(command: str, **kwargs: Any) -> str:
        return document

    line = StatusLine(
        session_context=_context(lambda session_id: _session()),
        emit=recorder,
        run_command=fake_run,
    )
    response = await _render(line, _params())

    assert response.lines == ["repomain", "ctxbad"]
    assert response.segments is not None
    assert response.segments[0][1].link == "https://example.com/main"
    assert response.segments[1][1].style is None
    properties = recorder.events[0][1]
    assert properties["output_format"] == "segments"
    assert properties["parse_outcome"] == "segments"
    assert properties["link_count"] == 1
    assert properties["dropped_segment_count"] == 1
    wire = response.model_dump(mode="json", by_alias=True)
    assert wire["segments"][0][0] == {"text": "repo", "style": "default"}
    assert wire["segments"][0][1] == {
        "text": "main",
        "style": "success",
        "link": "https://example.com/main",
    }
    assert wire["segments"][1][1] == {"text": "bad"}


@pytest.mark.asyncio
async def test_render_text_output_keeps_the_legacy_wire_shape() -> None:
    recorder = _Recorder()

    async def fake_run(command: str, **kwargs: Any) -> str:
        return "l1\n"

    line = StatusLine(
        session_context=_context(lambda session_id: _session()),
        emit=recorder,
        run_command=fake_run,
    )
    response = await _render(line, _params())

    wire = response.model_dump(mode="json", by_alias=True)
    assert wire == {
        "requestId": "r1",
        "lines": ["l1"],
        "truncated": False,
        "busy": False,
    }
    properties = recorder.events[0][1]
    assert properties["output_format"] == "text"
    assert properties["parse_outcome"] == "text"
    assert properties["link_count"] == 0


@pytest.mark.asyncio
async def test_render_payload_version_stays_v1_when_document_version_is_unknown() -> (
    None
):
    recorder = _Recorder()
    captured: dict[str, Any] = {}

    async def fake_run(command: str, **kwargs: Any) -> str:
        captured["stdin"] = kwargs["stdin"]
        return json.dumps({"version": 2, "lines": [[{"text": "x"}]]})

    line = StatusLine(
        session_context=_context(lambda session_id: _session()),
        emit=recorder,
        run_command=fake_run,
    )
    response = await _render(line, _params())

    assert json.loads(captured["stdin"])["version"] == 1
    assert response.segments is None
    assert recorder.events[0][1]["parse_outcome"] == "unknown_version"
    assert recorder.events[0][1]["output_format"] == "text"
