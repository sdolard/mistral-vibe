from __future__ import annotations

from pathlib import Path
import shlex
import sys
from typing import Any, cast

import pytest
import tomli_w

from tests.app_server._session_api_harness import api_host, use_answering_model
from vibe.app_server._dispatch import RequestFailure
from vibe.app_server._process_services import ProcessServices
from vibe.app_server._statusline import RepoIdentityCache
from vibe.app_server._unified_harness_backend_adapter import (
    UnifiedHarnessBackendAdapter,
)
from vibe.app_server.protocol import (
    ProtocolErrorCode,
    SessionOptions,
    SessionStartParams,
    StatusLineRenderResponse,
)


@pytest.mark.asyncio
@pytest.mark.timeout(60)
async def test_statusline_render_uses_the_live_session_context(
    tmp_path: Path,
    config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    process_services: ProcessServices,
) -> None:
    script = tmp_path / "statusline.py"
    script.write_text(
        "import json, sys\n"
        "payload = json.load(sys.stdin)\n"
        "print(payload['repo']['name'] + '@' + payload['repo']['branch'])\n"
        "print(payload['model']['id'] + ' ' + payload['model']['thinking'] + ' ' "
        "+ str(payload['context']['window']) + ' ' "
        "+ str(payload['context']['compactionThreshold']))\n"
        "print(payload['session']['id'])\n",
        encoding="utf-8",
    )
    command = f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"
    (config_dir / "config.toml").write_text(
        tomli_w.dumps({
            "active_model": "fake-model",
            "include_project_context": False,
            "statusLine": command,
            "experiments": {"enable": False},
            "enable_telemetry": False,
            "providers": [
                {
                    "name": "fake",
                    "api_base": "http://127.0.0.1:1/v1",
                    "api_key_env_var": "TEST_FAKE_API_KEY",
                    "api_style": "openai",
                }
            ],
            "models": [
                {
                    "name": "fake-model",
                    "provider": "fake",
                    "alias": "fake-model",
                    "thinking": "high",
                    "max_context_length": 1_000_000,
                    "auto_compact_threshold": 800_000,
                }
            ],
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("TEST_FAKE_API_KEY", "test")
    use_answering_model(monkeypatch)
    options = SessionOptions(cwd=str(tmp_path), auto_approve=True, trust_workspace=True)
    host = await api_host(
        tmp_path, options, process_services=process_services, sources=("user",)
    )
    try:
        started = await host.start(SessionStartParams(agent_config=options))
        adapter = cast(UnifiedHarnessBackendAdapter, started.backend)

        async def repo_probe(_workspace: Path) -> tuple[str | None, str | None]:
            return "repo", "main"

        monkeypatch.setattr(
            adapter, "_statusline_repo", RepoIdentityCache(probe=repo_probe)
        )
        events: list[tuple[str, dict[str, Any]]] = []

        def record_event(name: str, properties: dict[str, Any], **_kwargs: Any) -> None:
            events.append((name, properties))

        monkeypatch.setattr(adapter._telemetry, "send_telemetry_event", record_event)

        result = await adapter.dispatch_extension(
            "statusLine/render",
            {"sessionId": adapter.session_id, "requestId": "request-1"},
        )

        response = result.response
        assert isinstance(response, StatusLineRenderResponse)
        assert response.request_id == "request-1"
        assert response.lines == [
            "repo@main",
            "fake-model high 1000000 800000",
            adapter.session_id,
        ]
        assert response.truncated is False
        assert [name for name, _ in events] == ["vibe.statusline.render_succeeded"]
        properties = events[0][1]
        assert properties["line_count"] == 3
        assert properties["payload_version"] == 1
        assert command not in str(properties)
        assert "repo@main" not in str(properties)
        assert adapter.session_id not in str(properties)

        with pytest.raises(RequestFailure) as refused:
            await adapter.dispatch_extension(
                "statusLine/render",
                {"sessionId": "another-session", "requestId": "request-2"},
            )
        assert refused.value.code == ProtocolErrorCode.NOT_FOUND
    finally:
        await host.shutdown()
