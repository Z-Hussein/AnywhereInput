"""Chat hub and HTTP bridge for device chat.

Messages live only in memory (a bounded deque) so the admin app can show the
conversation and join it; nothing is written to disk.
"""

from __future__ import annotations

import json
import secrets
from collections import deque
from datetime import datetime, timezone
from typing import TYPE_CHECKING, List, Optional

from aiohttp import web

from .._constants import MAX_CHAT_BYTES
from .._ip import is_local_origin

if TYPE_CHECKING:
    from .server_core import AnywhereInputServer

MAX_HISTORY = 200


class ChatHub:
    """Relays chat messages to every client and keeps a short in-memory log."""

    def __init__(self, server: "AnywhereInputServer") -> None:
        self.server = server
        self._history: deque = deque(maxlen=MAX_HISTORY)
        self._seq = 0

    def snapshot(self, since: int = 0) -> List[dict]:
        """Messages newer than *since* (sequence number), oldest first."""
        return [m for m in self._history if m["seq"] > since]

    async def publish(
        self,
        sender: str,
        text: str,
        ip: str = "",
        kind: str = "text",
        extra: Optional[dict] = None,
    ) -> dict:
        """Broadcast one message to all clients and remember it briefly.

        The name is shown to every client; the sender's IP stays server-side
        (visible only in the admin app).
        """
        self._seq += 1
        message = {
            "type": "chat_message",
            "id": secrets.token_hex(6),
            "seq": self._seq,
            "from": sender,
            "ip": ip,
            "text": text,
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "kind": kind,
        }
        if extra:
            message.update(extra)
        self._history.append(message)
        public = {k: v for k, v in message.items() if k != "ip"}
        await self.server.broadcast.broadcast_to_all(json.dumps(public))
        return message


class ChatAPI:
    """HTTP bridge for the admin app (loopback only)."""

    def __init__(self, server: "AnywhereInputServer") -> None:
        self._srv = server

    def _require_localhost(self, request) -> bool:
        ip, _ = self._srv._get_client_ip(request)
        if str(ip) not in ("127.0.0.1", "::1", "localhost"):
            return False
        # Browsers attach Origin to cross-origin requests: a web page must not
        # be able to read or post chat through the admin API.
        origin = request.headers.get("Origin", "")
        if origin and not is_local_origin(origin):
            return False
        return True

    async def list_chat(self, request):
        """Return recent chat messages (``?since=<seq>`` for incremental polls)."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        try:
            since = int(request.query.get("since", 0))
        except (TypeError, ValueError):
            since = 0
        return web.json_response({"messages": self._srv.chat_hub.snapshot(since)})

    async def send_chat(self, request):
        """Post a message from the admin app (shown as "PC")."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON"}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"error": "Invalid JSON body"}, status=400)
        file_path = body.get("file_path")
        if isinstance(file_path, str) and file_path:
            return await self._share_file(file_path)
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            return web.json_response({"error": "text is required"}, status=400)
        if len(text.encode("utf-8", "ignore")) > MAX_CHAT_BYTES:
            return web.json_response({"error": "text is too large"}, status=413)
        message = await self._srv.chat_hub.publish("PC", text, ip="localhost")
        return web.json_response({"ok": True, "message": message})

    async def _share_file(self, file_path: str):
        """Copy a file from the PC into the receive dir and announce it."""
        import asyncio
        from pathlib import Path

        from .server_files import max_file_bytes, save_copy

        source = Path(file_path).expanduser()
        if not source.is_file():
            return web.json_response({"error": "file not found"}, status=404)
        if source.stat().st_size > max_file_bytes():
            return web.json_response({"error": "file too large"}, status=413)
        try:
            target = await asyncio.get_running_loop().run_in_executor(
                None, save_copy, source
            )
        except OSError as e:
            return web.json_response({"error": str(e)}, status=500)
        message = await self._srv.chat_hub.publish(
            "PC",
            target.name,
            ip="localhost",
            kind="file",
            extra={"file": {"name": target.name, "size": target.stat().st_size}},
        )
        return web.json_response({"ok": True, "message": message})

    def register_routes(self, router) -> None:
        router.add_get("/api/chat", self.list_chat)
        router.add_post("/api/chat", self.send_chat)
