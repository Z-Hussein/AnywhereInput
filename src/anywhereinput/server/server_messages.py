"""Input message processing for AnywhereInput server."""

import asyncio
import queue
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from aiohttp import web
    from .server_core import AnywhereInputServer

from .._permissions import MESSAGE_PERMISSION_MAP, get_default_permissions
from .._constants import MAX_CHAT_BYTES, MAX_CLIPBOARD_BYTES
from anywhereinput.logging_config import get_logger

log = get_logger(__name__)


# ─── Host clipboard helpers ────────────────────────────────────────────
# Text-only and explicit: the host clipboard is read only when a client
# asks, and written only with text a client deliberately sent.


def _read_host_clipboard():
    """Read the host clipboard as text. Returns None on failure/empty."""
    try:
        import pyperclip
    except ImportError:
        return None
    try:
        return pyperclip.paste()
    except Exception as e:
        log.debug("[Clipboard] Read failed: %s", e)
        return None


def _write_host_clipboard(text: str) -> bool:
    """Copy text to the host clipboard. Returns True on success."""
    try:
        import pyperclip
    except ImportError:
        return False
    try:
        pyperclip.copy(text)
        return True
    except Exception as e:
        log.debug("[Clipboard] Write failed: %s", e)
        return False


class MessageHandler:
    """Processes WebSocket messages - validates permissions and dispatches input."""

    def __init__(self, server: "AnywhereInputServer") -> None:
        self.server = server

    def handle(self, ws: "web.WebSocketResponse", data: dict) -> None:
        """Process a single WebSocket message from client.

        Validates permissions and engine state, then dispatches input
        commands to MouseWorker or toggles screen capture.

        Args:
            ws: The WebSocket connection.
            data: Parsed JSON message with "type" and payload.
        """
        t = data.get("type")

        guarded_input_types = {
            "move",
            "click",
            "double_click",
            "mouse_down",
            "mouse_up",
            "scroll",
            "key",
            "type",
            "hotkey",
            "clipboard_set",
            "clipboard_get",
        }
        # Permission-guarded messages that don't touch the input engine.
        guarded_no_engine_types = {
            "screen_toggle",
            "screen_restart",
            "chat_send",
            "chat_file",
        }

        allowed_perms = get_default_permissions()
        if ws in self.server._client_tokens:
            token_val = self.server._client_tokens[ws]
            if token_val in self.server.token_manager.tokens:
                allowed_perms = self.server.token_manager.tokens[token_val].get(
                    "permissions", get_default_permissions()
                )

        perm_map = MESSAGE_PERMISSION_MAP

        if t in guarded_input_types:
            required_perm = perm_map.get(t, t)
            if required_perm not in allowed_perms:
                self.server.spawn(
                    ws.send_json(
                        {
                            "error": "permission_denied",
                            "code": "permission_denied",
                            "message": f"Token lacks '{required_perm}' permission.",
                        }
                    )
                )
                return

            engine_state = self.server.mouse_worker.get_engine_state()
            if engine_state == "offline":
                self.server.spawn(
                    ws.send_json(
                        {
                            "error": "capture_engine_offline",
                            "code": "capture_engine_offline",
                            "message": "Input engine is offline. Retry shortly.",
                        }
                    )
                )
                return
            if engine_state in {"recovering", "degraded"}:
                self.server.spawn(
                    ws.send_json(
                        {
                            "error": "capture_error",
                            "code": "capture_error",
                            "message": "Input engine is recovering.",
                            "recovering": engine_state == "recovering",
                        }
                    )
                )
                return

        if t in guarded_no_engine_types:
            required_perm = perm_map.get(t, t)
            if required_perm not in allowed_perms:
                self.server.spawn(
                    ws.send_json(
                        {
                            "error": "permission_denied",
                            "code": "permission_denied",
                            "message": f"Token lacks '{required_perm}' permission.",
                        }
                    )
                )
                return

        # --- Non-blocking input dispatch ---
        if t == "ping":
            pass
        elif t == "move":
            mode = data.get("mode", "relative")
            if mode == "relative":
                self.server.mouse_worker.enqueue(
                    {
                        "type": "move_relative",
                        "dx": data.get("dx", 0),
                        "dy": data.get("dy", 0),
                    }
                )
            else:
                self._enqueue_absolute_move(data)
        elif t == "click":
            if data.get("mode") == "absolute" and ("x" in data or "y" in data):
                # Compound move + click so the click lands where the user tapped.
                self._enqueue_absolute_move(data)
            self.server.mouse_worker.enqueue(
                {
                    "type": "click",
                    "button": data.get("button", "left"),
                    "clicks": data.get("clicks", 1),
                }
            )
        elif t == "double_click":
            self.server.mouse_worker.enqueue(
                {"type": "click", "button": "left", "clicks": 2}
            )
        elif t == "mouse_down":
            self.server.mouse_worker.enqueue(
                {"type": "mouse_down", "button": data.get("button", "left")}
            )
        elif t == "mouse_up":
            self.server.mouse_worker.enqueue(
                {"type": "mouse_up", "button": data.get("button", "left")}
            )
        elif t == "scroll":
            self.server.mouse_worker.enqueue(
                {"type": "scroll", "amount": data.get("amount", 0)}
            )
        elif t == "key":
            key = data.get("key")
            if key:
                self.server.mouse_worker.enqueue({"type": "key", "key": key})
        elif t == "type":
            text = data.get("text")
            if isinstance(text, str) and text:
                self._enqueue_slow_op("type", text)
        elif t == "hotkey":
            keys = data.get("keys", [])
            if keys:
                self._enqueue_slow_op("hotkey", keys)
        elif t == "clipboard_set":
            text = data.get("text")
            if isinstance(text, str):
                self.server.spawn(self._set_host_clipboard(ws, text))
        elif t == "clipboard_get":
            self.server.spawn(self._send_host_clipboard(ws))
        elif t == "chat_send":
            self.server.spawn(self._chat_send(ws, data))
        elif t == "chat_file":
            self.server.spawn(self._chat_file(ws, data))
        elif t == "screen_toggle":
            self.server.screen.enabled = data.get("enabled", True)  # type: ignore[attr-defined]
        elif t == "screen_restart":
            log.info("[Screen] Manual restart triggered by client")
            if (
                hasattr(self.server, "_event_loop")
                and self.server._event_loop is not None
            ):
                self.server._event_loop.call_soon_threadsafe(
                    self._manual_screen_restart
                )
            self.server.spawn(
                self.server.broadcast.broadcast_to_all(
                    '{"type":"screen_status","status":"rebuilding","message":"Restarting stream..."}'
                )
            )

    def _monitor_rect(self) -> tuple:
        """Return (left, top, width, height) of the captured monitor.

        Falls back to the plain capture dimensions when monitor info is
        unavailable. Coordinates are in the capture backend's pixel space.
        """
        screen = self.server.screen
        try:
            mon = screen._get_active_monitor()  # type: ignore[attr-defined]
            return mon.left, mon.top, mon.width, mon.height
        except Exception:
            try:
                w, h = screen.dimensions  # type: ignore[attr-defined]
                return 0, 0, w, h
            except Exception:
                return 0, 0, 0, 0

    def _enqueue_absolute_move(self, data: dict) -> None:
        """Translate normalized (0..1) client coordinates into a pixel move.

        The browser sends ``x``/``y`` fractions of the streamed image;
        ``dx``/``dy`` is accepted as a legacy alias. The captured monitor's
        offset is added so multi-monitor setups land on the right screen.
        """
        left, top, width, height = self._monitor_rect()
        if width <= 0 or height <= 0:
            return
        try:
            fx = float(data.get("x", data.get("dx", 0.5)))
            fy = float(data.get("y", data.get("dy", 0.5)))
        except (TypeError, ValueError):
            return
        fx = min(max(fx, 0.0), 1.0)
        fy = min(max(fy, 0.0), 1.0)
        self.server.mouse_worker.enqueue(
            {
                "type": "move_absolute",
                "x": int(left + fx * (width - 1)),
                "y": int(top + fy * (height - 1)),
            }
        )

    def _manual_screen_restart(self) -> None:
        """Force a full teardown and rebuild of the capture engine.

        Called when client requests stream restart. The rebuild runs in the
        executor because it performs a blocking test capture.
        """
        screen = self.server.screen
        screen.enabled = False  # type: ignore[attr-defined]
        screen.enabled = True  # type: ignore[attr-defined]
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is not None:
            running.run_in_executor(None, screen.force_rebuild)  # type: ignore[attr-defined]
        else:
            screen.force_rebuild()  # type: ignore[attr-defined]

    def _enqueue_slow_op(self, op_type: str, data) -> None:
        """Enqueue slow operations (typewrite/hotkey) that must not block.

        Args:
            op_type: "type" or "hotkey".
            data: Text string for typing, or list of keys for hotkey.
        """
        try:
            self.server.mouse_worker._slow_queue.put_nowait((op_type, data))
        except queue.Full:
            pass

    # ─── Clipboard sync (explicit user action only) ───────────────────

    @staticmethod
    async def _set_host_clipboard(ws, text: str) -> None:
        """Copy client-provided text to the host clipboard."""
        if len(text.encode("utf-8", "ignore")) > MAX_CLIPBOARD_BYTES:
            await ws.send_json(
                {
                    "error": "clipboard_too_large",
                    "code": "clipboard_too_large",
                    "message": "Clipboard text is too large.",
                }
            )
            return
        loop = asyncio.get_running_loop()
        ok = await loop.run_in_executor(None, _write_host_clipboard, text)
        if ok:
            log.info("[Clipboard] %d chars sent to host clipboard", len(text))
        else:
            await ws.send_json(
                {
                    "error": "clipboard_error",
                    "code": "clipboard_error",
                    "message": "Could not write to the host clipboard.",
                }
            )

    @staticmethod
    async def _send_host_clipboard(ws) -> None:
        """Send the host clipboard text - only when a client explicitly asks."""
        loop = asyncio.get_running_loop()
        text = await loop.run_in_executor(None, _read_host_clipboard)
        if text is None:
            await ws.send_json(
                {
                    "error": "clipboard_error",
                    "code": "clipboard_error",
                    "message": "Could not read the host clipboard.",
                }
            )
            return
        if len(text.encode("utf-8", "ignore")) > MAX_CLIPBOARD_BYTES:
            await ws.send_json(
                {
                    "error": "clipboard_too_large",
                    "code": "clipboard_too_large",
                    "message": "Host clipboard text is too large.",
                }
            )
            return
        await ws.send_json({"type": "clipboard", "text": text})

    # ─── Device chat ──────────────────────────────────────────────────
    # Ephemeral text relay between connected devices: nothing is stored on
    # disk, and every message is capped and rate-limited per connection.

    CHAT_RATE_MAX = 10  # messages per window per client
    CHAT_RATE_WINDOW = 5.0  # seconds
    CHAT_NAME_MAX = 32

    def _clean_chat_name(self, raw) -> str:
        """Participant-chosen display name: printable, single-spaced, short."""
        if not isinstance(raw, str):
            return ""
        printable = "".join(ch for ch in raw if ch.isprintable())
        return " ".join(printable.split())[: self.CHAT_NAME_MAX]

    @staticmethod
    def _chat_client_ip(server, ws) -> str:
        """Peer address for the admin view (never sent to other clients)."""
        meta = getattr(server, "_client_meta", {}) or {}
        ip = str((meta.get(ws) or {}).get("ip", "") or "")
        if ip.startswith("["):  # [IPv6]:port
            end = ip.find("]")
            return ip[1:end] if end > 0 else ip
        if ip.count(":") == 1:  # IPv4:port
            return ip.split(":")[0]
        return ip or "unknown"

    async def _chat_send(self, ws, data: dict) -> None:
        """Relay a chat message to every connected device."""
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            return
        name = self._clean_chat_name(data.get("name"))
        if not name:
            await ws.send_json(
                {
                    "error": "chat_name_required",
                    "code": "chat_name_required",
                    "message": "Enter a name before sending.",
                }
            )
            return
        if len(text.encode("utf-8", "ignore")) > MAX_CHAT_BYTES:
            await ws.send_json(
                {
                    "error": "chat_too_large",
                    "code": "chat_too_large",
                    "message": f"Messages are limited to {MAX_CHAT_BYTES // 1024} KiB.",
                }
            )
            return
        now = time.monotonic()
        times = [
            t
            for t in getattr(ws, "_chat_times", [])
            if now - t < self.CHAT_RATE_WINDOW
        ]
        if len(times) >= self.CHAT_RATE_MAX:
            await ws.send_json(
                {
                    "error": "chat_rate_limited",
                    "code": "chat_rate_limited",
                    "message": "Slow down - too many messages.",
                }
            )
            return
        times.append(now)
        ws._chat_times = times  # type: ignore[attr-defined]
        await self.server.chat_hub.publish(
            name, text, ip=self._chat_client_ip(self.server, ws)
        )

    async def _chat_file(self, ws, data: dict) -> None:
        """Announce an already-uploaded file to every connected device."""
        name = self._clean_chat_name(data.get("name"))
        if not name:
            await ws.send_json(
                {
                    "error": "chat_name_required",
                    "code": "chat_name_required",
                    "message": "Enter a name before sending.",
                }
            )
            return
        file_name = data.get("file")
        if not isinstance(file_name, str) or not file_name:
            return

        from .server_files import receive_dir

        directory = receive_dir().resolve()
        try:
            path = (directory / file_name).resolve()
            path.relative_to(directory)
        except (OSError, ValueError):
            path = None
        if path is None or not path.is_file():
            await ws.send_json(
                {
                    "error": "file_not_found",
                    "code": "file_not_found",
                    "message": "Upload the file before sharing it.",
                }
            )
            return
        await self.server.chat_hub.publish(
            name,
            path.name,
            ip=self._chat_client_ip(self.server, ws),
            kind="file",
            extra={"file": {"name": path.name, "size": path.stat().st_size}},
        )
