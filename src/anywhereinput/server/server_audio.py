"""Audio WebSocket endpoint - streams host system audio to browser clients."""

import asyncio
from typing import TYPE_CHECKING

import aiohttp
from aiohttp import web

if TYPE_CHECKING:
    from .server_core import AnywhereInputServer

from anywhereinput.logging_config import get_logger
from .._constants import WS_CLOSE_AUTH_FAILED
from .server_ws import origin_allowed

log = get_logger(__name__)


class AudioWebSocketHandler:
    """Handles ``/ws/audio``: token auth (``audio`` permission), then PCM.

    The capture itself happens on a background thread (see
    ``anywhereinput.audio_capture``); a single broadcast loop fans the chunks
    out to every connected client.
    """

    def __init__(self, server: "AnywhereInputServer") -> None:
        self.server = server
        self._clients: set = set()

    def client_count(self) -> int:
        return len(self._clients)

    async def handle(self, request) -> web.WebSocketResponse:
        origin = request.headers.get("Origin", "")
        host_header = request.headers.get("Host", "")
        if not origin_allowed(origin, host_header, request.scheme):
            return web.Response(status=403, text="Origin not allowed")  # type: ignore[return-value]

        client_ip, _ = self.server._get_client_ip(request)
        ws = web.WebSocketResponse(heartbeat=30.0)
        await ws.prepare(request)

        token = ""
        try:
            msg = await ws.receive_json(timeout=10)
            if isinstance(msg, dict):
                token = msg.get("token", "")
        except Exception as e:
            log.debug("[Audio] Handshake failed: %s", e)

        if not token or not self.server.token_manager.validate(
            token, permission="audio", client_ip=client_ip
        ):
            log.warning("[Audio] Rejected connection from %s (bad token)", client_ip)
            try:
                await ws.send_json(
                    {
                        "type": "audio_error",
                        "code": "invalid_token",
                        "message": "Invalid token or missing 'audio' permission",
                    }
                )
                await ws.close(code=WS_CLOSE_AUTH_FAILED, message=b"Invalid token")
            except Exception as e:
                log.debug("[Audio] close failed: %s", e)
            return ws

        audio = self.server.audio
        if not audio.available:
            message = (
                audio.error
                or "Audio streaming is not enabled on the server (start with --audio)"
            )
            try:
                await ws.send_json(
                    {
                        "type": "audio_error",
                        "code": "audio_unavailable",
                        "message": message,
                    }
                )
                await ws.close(code=1000, message=b"Audio unavailable")
            except Exception as e:
                log.debug("[Audio] close failed: %s", e)
            return ws

        try:
            await ws.send_json(
                {
                    "type": "audio_ok",
                    "sample_rate": audio.sample_rate,
                    "channels": audio.channels,
                    "format": "s16le",
                }
            )
        except Exception:
            return ws

        self._clients.add(ws)
        log.info(
            "[Audio] Client connected from %s (total: %d)",
            client_ip,
            len(self._clients),
        )
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.ERROR:
                    break
        finally:
            self._clients.discard(ws)
            log.info(
                "[Audio] Client disconnected from %s (total: %d)",
                client_ip,
                len(self._clients),
            )
        return ws

    async def broadcast_loop(self) -> None:
        """Fan out captured PCM chunks to every connected audio client."""
        loop = asyncio.get_running_loop()
        while True:  # cancelled on shutdown
            if not self._clients:
                await asyncio.sleep(0.2)
                continue
            chunk = await loop.run_in_executor(None, self.server.audio.get_chunk, 0.25)
            if chunk is None:
                continue
            for ws in list(self._clients):
                if ws.closed:
                    self._clients.discard(ws)
                    continue
                try:
                    await ws.send_bytes(chunk)
                except Exception as e:
                    log.debug("[Audio] send failed: %s", e)
                    self._clients.discard(ws)
