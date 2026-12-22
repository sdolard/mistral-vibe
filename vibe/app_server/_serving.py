"""Serving a process's channels, once its services exist.

Its own module, imported whole before the app server freezes its startup heap
(see ``stdio._serve``), so that everything serving imports is frozen.
"""

from __future__ import annotations

from collections.abc import Sequence
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from vibe.app_server._channel_host import ChannelHost
from vibe.app_server._runtime import HarnessProcess, create_harness_server
from vibe.app_server.multiplex import serve_multiplexed

if TYPE_CHECKING:
    from vibe.app_server._agent_socket import AgentSocketMount
    from vibe.app_server._process_services import ProcessServices
    from vibe.app_server.transport import JsonRpcTransport

logger = logging.getLogger(__name__)


async def serve_with(
    transport: JsonRpcTransport,
    services: ProcessServices,
    *,
    multiplex: bool,
    additional_builtin_plugin_roots: Sequence[Path],
    agent_socket: AgentSocketMount | None,
    peer_registry: bool = False,
) -> None:
    if multiplex:
        async with ChannelHost(
            services, additional_builtin_plugin_roots=additional_builtin_plugin_roots
        ) as host:
            await serve_multiplexed(transport, host.create_channel)
        return
    if agent_socket is None:
        # A private interactive CLI opting into the peer registry (issue #2):
        # register in the loopback registry and answer held-session requests,
        # so a peer process reaches the sessions this one holds, and this
        # process reaches theirs. ``open_sessions`` registers the channel for
        # ``answer_held`` and derives ``turns_in_flight_peers``; park_on_close
        # stays off, as the private path has always stopped a running session
        # on close rather than park it. ``refuse_writes()`` narrows the
        # listener to peers' reads plus held requests (held requests are
        # answered before the refuses-writes check in ``_reply``), so the
        # turns-in-flight writes (interrupt, pending_callback_answer) are not
        # exposed to any local process holding the token. A registration
        # failure is logged and the CLI keeps serving.
        if peer_registry:
            services.turns_in_flight_peers.refuse_writes()
            try:
                await services.turns_in_flight_peers.start()
            except Exception:
                logger.error(
                    "Could not answer other app-server processes", exc_info=True
                )
        process = HarnessProcess(
            services=services,
            additional_builtin_plugin_roots=additional_builtin_plugin_roots,
        )
        harness = await create_harness_server(
            transport,
            transport_kind="stdio",
            process=process,
            warm_connectors=True,
            open_sessions=services.open_sessions if peer_registry else None,
            park_on_close=False if peer_registry else True,
        )
    else:
        harness = await create_harness_server(
            transport,
            transport_kind="stdio",
            process=HarnessProcess(
                services=services,
                additional_builtin_plugin_roots=additional_builtin_plugin_roots,
                agent_socket=agent_socket,
            ),
        )
    await harness.serve()
