"""Issue #2: a private interactive CLI (stdio, non-multiplexed) that opts into
``peer_registry`` registers in the loopback peer registry and answers
held-session requests, so two independent interactive CLI processes reach each
other's sessions. Without the opt-in, a private server stays unregistered and
unreachable, as before.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from pathlib import Path
import time
from typing import Any

import httpx
import pytest

from tests.app_server.test_parked_sessions import _sse
from tests.constants import (
    CHAT_COMPLETIONS_PATH,
    CONNECTORS_BOOTSTRAP_PATH,
    MISTRAL_BASE_URL,
)
from tests.stubs.local_sandbox import build_trusted_project
from vibe.app_server._process_services import ProcessServices
from vibe.app_server._serving import serve_with
from vibe.app_server._session_peer_routing import answer_held_session
from vibe.app_server._turns_in_flight import answer_for_process
from vibe.app_server._turns_in_flight_peers import (
    APP_SERVERS,
    ProcessUnreachable,
    TurnsInFlightPeers,
)
from vibe.app_server.protocol import (
    PendingCallbackAnswerParams,
    PendingCallbacksReadResponse,
    UnansweredProcess,
)
from vibe.app_server.transport import JsonRpcTransport, memory_transport_pair

_WAIT_S = 10
_OWNER = ("cli", "org", "ws", "alice")


class _StdioClient:
    """A minimal JSON-RPC client of a private stdio server over a memory transport."""

    def __init__(self, transport: JsonRpcTransport) -> None:
        self._transport = transport
        self._next_id = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._notifications: list[dict[str, Any]] = []
        self._notified = asyncio.Condition()
        self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        async for message in self._transport.messages():
            if "method" not in message:
                future = self._pending.pop(message["id"], None)
                if future is not None and not future.done():
                    future.set_result(message)
            elif "id" not in message:
                async with self._notified:
                    self._notifications.append(message)
                    self._notified.notify_all()

    async def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        await self._transport.send({
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params,
        })
        message = await future
        assert "error" not in message, message
        return message["result"]

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        await self._transport.send({
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        })

    async def wait_for(self, method: str) -> None:
        async with self._notified:
            await self._notified.wait_for(
                lambda: any(m["method"] == method for m in self._notifications)
            )

    async def close(self) -> None:
        await self._transport.close()
        self._reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._reader


def _make_peers(
    services: ProcessServices, config_dir: Path, process_id: int
) -> TurnsInFlightPeers:
    """The peer listener of a private instance, wired to its services."""
    peers = TurnsInFlightPeers(
        answer_for_process(
            services.open_sessions,
            services.left_turns,
            services.session_hosts,
            services.session_states.tell_here,
        ),
        config_dir / APP_SERVERS,
        services.open_sessions.answer_held,
        process_id=process_id,
    )
    object.__setattr__(services, "turns_in_flight_peers", peers)
    return peers


async def _start_private_instance(
    config_dir: Path, *, process_id: int, peer_registry: bool = True
) -> tuple[JsonRpcTransport, ProcessServices, asyncio.Task[None], TurnsInFlightPeers]:
    """A private (non-multiplexed) app server over a memory transport, playing
    a separate OS process (``process_id``) with an isolated registry dir shared
    by the instances of a test.
    """
    services = ProcessServices.create()
    peers = _make_peers(services, config_dir, process_id)
    peer, transport = memory_transport_pair()
    serving = asyncio.create_task(
        serve_with(
            transport,
            services,
            multiplex=False,
            additional_builtin_plugin_roots=(),
            agent_socket=None,
            peer_registry=peer_registry,
        )
    )
    if peer_registry:
        deadline = time.monotonic() + _WAIT_S
        while peers._server is None:
            if time.monotonic() > deadline:
                raise AssertionError("Private instance did not start peer listener")
            await asyncio.sleep(0.01)
    return peer, services, serving, peers


async def _stop_private_instance(
    peer: JsonRpcTransport, services: ProcessServices, serving: asyncio.Task[None]
) -> None:
    await peer.close()
    await serving
    await services.close()


@pytest.mark.asyncio
async def test_private_instance_registers_and_wires_peer_routing(
    config_dir: Path,
) -> None:
    """*Prepare*: a private stdio app server started with ``peer_registry``.
    *Do*: start it and let it serve.
    *Assert*: it wrote a live registration naming its process id, and registered
    its channel in ``open_sessions`` so ``answer_held`` reaches it (the
    receiving side); the registry listener is up (the sending side).
    """
    peer, services, serving, peers = await _start_private_instance(
        config_dir, process_id=7001
    )
    try:
        registrations = list((config_dir / APP_SERVERS).glob("*.json"))
        assert registrations, "no peer registration written"
        named = {json.loads(path.read_text())["process_id"] for path in registrations}
        assert 7001 in named
        # Receiving side: the channel is registered for answer_held.
        assert services.open_sessions.tracks_channels
        assert services.open_sessions.channels()
        # Sending side: the registry listener is up.
        assert peers._server is not None
    finally:
        await _stop_private_instance(peer, services, serving)


@pytest.mark.asyncio
async def test_private_instances_reach_each_other_through_the_registry(
    config_dir: Path,
) -> None:
    """*Prepare*: two private stdio app servers with ``peer_registry``, sharing
    one registry dir, playing two OS processes (7001 and 7002).
    *Do*: B asks process 7001 to answer a held-session request.
    *Assert*: the request reaches A through the loopback registry — A answers
    (it holds no such session, so the answer is None) rather than raising
    ``ProcessUnreachable``. A process with no registration still raises it.
    """
    peer_a, services_a, serving_a, _peers_a = await _start_private_instance(
        config_dir, process_id=7001
    )
    peer_b, services_b, serving_b, peers_b = await _start_private_instance(
        config_dir, process_id=7002
    )
    try:
        answer = await peers_b.answer_held(
            7001, "some-session", "session/read", {"sessionId": "some-session"}
        )
        assert answer is None  # reached A; A holds no such session

        with pytest.raises(ProcessUnreachable):
            await peers_b.answer_held(
                9999, "some-session", "session/read", {"sessionId": "some-session"}
            )
    finally:
        await _stop_private_instance(peer_b, services_b, serving_b)
        await _stop_private_instance(peer_a, services_a, serving_a)


@pytest.mark.asyncio
async def test_a_private_instance_without_the_opt_in_stays_unreachable(
    config_dir: Path,
) -> None:
    """*Prepare*: A private server WITHOUT ``peer_registry`` (headless, ACP) and
    a peer B with it.
    *Do*: B asks for A's process.
    *Assert*: ``ProcessUnreachable`` — the opt-in gate keeps non-interactive
    private servers out of the registry (acceptance criterion: the capability
    gate is unchanged for them).
    """
    peer_a, services_a, serving_a, _peers_a = await _start_private_instance(
        config_dir, process_id=7001, peer_registry=False
    )
    peer_b, services_b, serving_b, peers_b = await _start_private_instance(
        config_dir, process_id=7002, peer_registry=True
    )
    try:
        with pytest.raises(ProcessUnreachable):
            await peers_b.answer_held(
                7001, "some-session", "session/read", {"sessionId": "some-session"}
            )
    finally:
        await _stop_private_instance(peer_b, services_b, serving_b)
        await _stop_private_instance(peer_a, services_a, serving_a)


@pytest.mark.asyncio
async def test_a_real_session_runs_on_a_private_opt_in_instance(
    config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, respx_mock: Any
) -> None:
    """*Prepare*: a private stdio app server with ``peer_registry`` (which passes
    ``open_sessions`` to the server, activating the held-session branches on the
    single-channel path), a trusted project and a scripted model.
    *Do*: initialize, open a session and run a turn on it.
    *Assert*: the turn completes and the session is held on a registered channel
    — the ``open_sessions`` wiring does not break basic session operation on the
    private path.
    """
    pytest.importorskip("mistralai_vibe_local_harness.vibe")
    respx_mock.get(f"{MISTRAL_BASE_URL}{CONNECTORS_BOOTSTRAP_PATH}").mock(
        return_value=httpx.Response(200, json={"connectors": []})
    )
    respx_mock.get(f"{MISTRAL_BASE_URL}/v1/users/me").mock(
        return_value=httpx.Response(401)
    )
    respx_mock.get("https://console.mistral.ai/api/vibe/whoami").mock(
        return_value=httpx.Response(401)
    )
    respx_mock.post(f"{MISTRAL_BASE_URL}{CHAT_COMPLETIONS_PATH}").mock(
        side_effect=lambda _request: _sse("Got it")
    )
    project = build_trusted_project(tmp_path / "project", monkeypatch)

    peer, services, serving, _peers = await _start_private_instance(
        config_dir, process_id=7001
    )
    client = _StdioClient(peer)
    try:
        await client.request(
            "initialize", {"clientInfo": {"name": "peer-registry-test", "version": "1"}}
        )
        await client.notify("initialized", {})
        started = await client.request(
            "session/start",
            {
                "agentConfig": {
                    "cwd": str(project),
                    "trustWorkspace": True,
                    "headless": True,
                }
            },
        )
        session_id = started["state"]["session"]["id"]
        await client.request(
            "turn/start",
            {"sessionId": session_id, "message": [{"type": "text", "text": "hello"}]},
        )
        await client.wait_for("turn/completed")
        # The session is held on a channel registered for answer_held.
        assert services.open_sessions.tracks_channels
        assert services.open_sessions.channels()
        assert services.open_sessions.open_session_ids()
    finally:
        await client.close()
        await serving
        await services.close()


@pytest.mark.asyncio
async def test_cross_process_held_write_reaches_a_live_session(
    config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, respx_mock: Any
) -> None:
    """*Prepare*: two private opt-in app servers. A holds a live session; B holds
    none. The lease sweep is stubbed so B's routing names A's process (7001) as
    the holder, as a real second OS process would appear.
    *Do*: B answers a held-session write for A's session through
    ``answer_held_session`` — the routing chain that returned ``session_busy``
    before the fix (issue #2). The lease holder is stubbed (both instances
    share one OS process in-test); the registry hop and A's application are real.
    *Assert*: the write travels B → loopback registry → A's ``open_sessions`` →
    A's holding channel, and A applies it to its live session.
    """
    pytest.importorskip("mistralai_vibe_local_harness.vibe")
    respx_mock.get(f"{MISTRAL_BASE_URL}{CONNECTORS_BOOTSTRAP_PATH}").mock(
        return_value=httpx.Response(200, json={"connectors": []})
    )
    respx_mock.get(f"{MISTRAL_BASE_URL}/v1/users/me").mock(
        return_value=httpx.Response(401)
    )
    respx_mock.get("https://console.mistral.ai/api/vibe/whoami").mock(
        return_value=httpx.Response(401)
    )
    respx_mock.post(f"{MISTRAL_BASE_URL}{CHAT_COMPLETIONS_PATH}").mock(
        side_effect=lambda _request: _sse("Got it")
    )
    project = build_trusted_project(tmp_path / "project", monkeypatch)

    peer_a, services_a, serving_a, _peers_a = await _start_private_instance(
        config_dir, process_id=7001
    )
    client_a = _StdioClient(peer_a)
    peer_b, services_b, serving_b, peers_b = await _start_private_instance(
        config_dir, process_id=7002
    )
    try:
        await client_a.request(
            "initialize", {"clientInfo": {"name": "peer-e2e-a", "version": "1"}}
        )
        await client_a.notify("initialized", {})
        started = await client_a.request(
            "session/start",
            {
                "agentConfig": {
                    "cwd": str(project),
                    "trustWorkspace": True,
                    "headless": True,
                }
            },
        )
        session_id = started["state"]["session"]["id"]
        assert session_id in services_a.open_sessions.open_session_ids()

        async def lease_holder(_session_id: str) -> tuple[bool, int | None]:
            return (True, 7001)

        result = await answer_held_session(
            session_id,
            "session/rename",
            {"sessionId": session_id, "title": "From B"},
            open_sessions=services_b.open_sessions,
            process_peers=peers_b,
            lease_holder=lease_holder,
        )
        assert result is not None, "the held write did not reach A"
        assert result.get("title") == "From B", result

        read = await client_a.request("session/read", {"sessionId": session_id})
        assert read["state"]["session"]["title"] == "From B", read
    finally:
        await client_a.close()
        await serving_a
        await services_a.close()
        await peer_b.close()
        await serving_b
        await services_b.close()


@pytest.mark.asyncio
async def test_cross_process_peer_message_is_delivered_exactly_once(
    config_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, respx_mock: Any
) -> None:
    """*Prepare*: A holds a live session; B routes a peer `session/turn/enqueue`
    (the method `send_to_session` uses) to it through the registry.
    *Do*: route the same message twice with one idempotency key.
    *Assert*: A received the peer message exactly once — the idempotency key
    deduplicates, so a retry never applies a message twice (issue #2,
    acceptance criterion: delivered exactly once).
    """
    pytest.importorskip("mistralai_vibe_local_harness.vibe")
    respx_mock.get(f"{MISTRAL_BASE_URL}{CONNECTORS_BOOTSTRAP_PATH}").mock(
        return_value=httpx.Response(200, json={"connectors": []})
    )
    respx_mock.get(f"{MISTRAL_BASE_URL}/v1/users/me").mock(
        return_value=httpx.Response(401)
    )
    respx_mock.get("https://console.mistral.ai/api/vibe/whoami").mock(
        return_value=httpx.Response(401)
    )
    respx_mock.post(f"{MISTRAL_BASE_URL}{CHAT_COMPLETIONS_PATH}").mock(
        side_effect=lambda _request: _sse("Got it")
    )
    project = build_trusted_project(tmp_path / "project", monkeypatch)

    peer_a, services_a, serving_a, _peers_a = await _start_private_instance(
        config_dir, process_id=7001
    )
    client_a = _StdioClient(peer_a)
    peer_b, services_b, serving_b, peers_b = await _start_private_instance(
        config_dir, process_id=7002
    )
    try:
        await client_a.request(
            "initialize", {"clientInfo": {"name": "peer-e2e-a", "version": "1"}}
        )
        await client_a.notify("initialized", {})
        started = await client_a.request(
            "session/start",
            {
                "agentConfig": {
                    "cwd": str(project),
                    "trustWorkspace": True,
                    "headless": True,
                }
            },
        )
        session_id = started["state"]["session"]["id"]

        async def lease_holder(_session_id: str) -> tuple[bool, int | None]:
            return (True, 7001)

        enqueue = {
            "sessionId": session_id,
            "idempotencyKey": "msg-1",
            "sentBySession": True,
            "sender": {"sessionId": "b-caller", "title": "B"},
            "delivery": "queue",
            "entries": [
                {
                    "role": "user",
                    "entryId": "entry-1",
                    "content": [{"type": "text", "text": "hello from B"}],
                }
            ],
        }
        queue_item_ids = []
        for _attempt in range(2):  # same idempotency key twice
            result = await answer_held_session(
                session_id,
                "session/turn/enqueue",
                enqueue,
                open_sessions=services_b.open_sessions,
                process_peers=peers_b,
                lease_holder=lease_holder,
            )
            assert result is not None, "the peer message did not reach A"
            queue_item_ids.append(result.get("queueItemId"))

        # The idempotency key deduplicates: a retry returns the same queue item,
        # so the message is applied once, not twice.
        assert queue_item_ids == ["entry-1", "entry-1"], queue_item_ids

        read = await client_a.request(
            "session/read", {"sessionId": session_id, "history": {"limit": 50}}
        )
        history = read["state"].get("history") or []
        delivered = [e for e in history if "hello from B" in json.dumps(e)]
        assert len(delivered) == 1, f"expected exactly one delivery: {history}"
        # It is rendered in A as a peer message, with the sender marker.
        marker = json.dumps(delivered[0])
        assert "vibe.session_message" in marker and "b-caller" in marker, marker
    finally:
        await client_a.close()
        await serving_a
        await services_a.close()
        await peer_b.close()
        await serving_b
        await services_b.close()


def test_peer_registry_flag_plumbing() -> None:
    """The `--peer-registry` flag parses and defaults off (flag plumbing, so a
    typo in the flag string cannot pass the suite silently).
    """
    from vibe.app_server.stdio import parse_arguments

    assert parse_arguments(["--peer-registry"]).peer_registry is True
    assert parse_arguments([]).peer_registry is False


@pytest.mark.asyncio
async def test_opted_in_private_server_refuses_peer_writes(config_dir: Path) -> None:
    """*Prepare*: two private opt-in servers, A (7001) and B (7002); serving
    with ``peer_registry`` narrows A's listener with ``refuse_writes()``.
    *Do*: B asks A for a read, the open callbacks, an interrupt, a callback
    answer and a held-session request.
    *Assert*: the reads and the held request are answered, the turns-in-flight
    writes are closed unanswered — the registry token exposes no write on an
    opted-in private server, and issue #2's held routing still works.
    """
    peer_a, services_a, serving_a, _peers_a = await _start_private_instance(
        config_dir, process_id=7001
    )
    peer_b, services_b, serving_b, peers_b = await _start_private_instance(
        config_dir, process_id=7002
    )
    try:
        answer = PendingCallbackAnswerParams.model_validate({
            "sessionId": "held",
            "callbackId": "c-1",
            "kind": "approval",
            "output": {"type": "approval", "decision": {"type": "approve"}},
        })

        turns, turns_unanswered = await peers_b.read(_OWNER, True)
        callbacks, callbacks_unanswered = await peers_b.read_pending_callbacks(
            _OWNER, True
        )
        interrupted, interrupt_unanswered = await peers_b.interrupt(_OWNER, True)
        answered, answer_unanswered = await peers_b.answer_pending_callback(
            _OWNER, True, answer
        )
        held = await peers_b.answer_held(
            7001, "some-session", "session/read", {"sessionId": "some-session"}
        )

        # A answered the reads (no open callbacks: a peer holds none of A's
        # sessions), refused the writes, and still answers held requests.
        assert len(turns) == 1 and turns_unanswered == []
        assert callbacks == [PendingCallbacksReadResponse()]
        assert callbacks_unanswered == []
        refused = [UnansweredProcess(process_id=7001, reason="failed")]
        assert interrupted == [] and interrupt_unanswered == refused
        assert answered == [] and answer_unanswered == refused
        assert held is None  # reached A; A holds no such session
    finally:
        await _stop_private_instance(peer_b, services_b, serving_b)
        await _stop_private_instance(peer_a, services_a, serving_a)


@pytest.mark.asyncio
async def test_registration_failure_is_logged_and_serving_continues(
    config_dir: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """*Prepare*: a private opt-in server whose peer listener cannot start
    (``start()`` raises, e.g. no loopback port available).
    *Do*: serve with ``peer_registry``.
    *Assert*: the failure is logged and the server keeps serving — the CLI does
    not crash when it cannot join the registry, and no registration is written.
    """
    services = ProcessServices.create()
    peers = _make_peers(services, config_dir, process_id=7001)

    async def _unstartable() -> None:
        raise OSError("no loopback port")

    monkeypatch.setattr(peers, "start", _unstartable)
    peer, transport = memory_transport_pair()
    with caplog.at_level(logging.ERROR, logger="vibe.app_server._serving"):
        serving = asyncio.create_task(
            serve_with(
                transport,
                services,
                multiplex=False,
                additional_builtin_plugin_roots=(),
                agent_socket=None,
                peer_registry=True,
            )
        )
        try:
            deadline = time.monotonic() + _WAIT_S
            while time.monotonic() < deadline and not any(
                "Could not answer other app-server processes" in record.getMessage()
                for record in caplog.records
            ):
                await asyncio.sleep(0.01)
            assert any(
                "Could not answer other app-server processes" in record.getMessage()
                for record in caplog.records
            ), "the registration failure was not logged"
            assert not serving.done(), "serve_with crashed on a registration failure"
            assert not list((config_dir / APP_SERVERS).glob("*.json"))
        finally:
            await peer.close()
            await serving
            await services.close()
