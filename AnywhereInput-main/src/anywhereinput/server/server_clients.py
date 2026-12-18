"""Client tracking and ping check management for AnywhereInput server."""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .server_core import AnywhereInputServer

from .._constants import WS_PONG_TIMEOUT, WS_CLOSE_GOING_AWAY
from anywhereinput.logging_config import get_logger

log = get_logger(__name__)


class ClientManager:
    """Manages WebSocket client lifecycle, ping checks, and pruning."""

    def __init__(self, server: AnywhereInputServer):
        self.server = server

    async def ping_check_loop(self) -> None:
        """Periodically check all connected clients for dead connections.

        Closes WebSocket connections that haven't sent a pong within timeout.
        Runs every 15 seconds.
        """
        while True:
            await asyncio.sleep(15)
            pruned = await self.prune_stale_clients()
            if pruned:
                log.info("[WS] Pruned %d stale client(s) (no pong / closed)", pruned)

    async def prune_stale_clients(self) -> int:
        """Prune stale clients - union of conditions from HTTP and ping check.

        Conditions: closed OR no-token OR stale-pong (>60s).
        Closes the underlying socket as well, otherwise a pruned client
        stays connected forever (its pong timestamp is gone, so the ping
        check could never close it later).

        Returns the number of pruned clients.
        """
        now = time.time()
        stale_threshold = float(WS_PONG_TIMEOUT)
        async with self.server.clients_lock:
            stale = []
            for ws in list(self.server.clients):
                if ws.closed or ws not in self.server._client_tokens:
                    stale.append(ws)
                elif (now - self.server._pong_timestamps.get(ws, 0)) > stale_threshold:
                    stale.append(ws)

        for ws in stale:
            try:
                if not ws.closed:
                    await ws.close(
                        code=WS_CLOSE_GOING_AWAY, message=b"Stale connection"
                    )
            except Exception as e:
                log.debug("close stale client failed: %s", e)
            await self.unregister(ws)
        return len(stale)

    async def unregister(self, ws) -> None:
        """Immediate cleanup for WS disconnect - called from websocket_handler finally block."""
        self.server._client_tokens.pop(ws, None)
        self.server._client_meta.pop(ws, None)
        self.server._pong_timestamps.pop(ws, None)
        async with self.server.clients_lock:
            self.server.clients.discard(ws)
