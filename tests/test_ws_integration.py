"""Full WebSocket integration tests against an in-process server.

Exercises the real handler chain: Origin check, token auth, message
dispatch to the MouseWorker, and malformed-message recovery.
"""

import asyncio
from contextlib import suppress
from unittest import mock

import aiohttp
import pytest

from anywhereinput.server import AnywhereInputServer


async def _wait_until_listening(port: int, timeout: float = 5.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                async with session.get(f"http://127.0.0.1:{port}/health") as resp:
                    if resp.status == 200:
                        return
            except aiohttp.ClientError:
                pass
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError(f"Server did not start on port {port}")
            await asyncio.sleep(0.05)


async def _cleanup_server(server: AnywhereInputServer, task: asyncio.Task) -> None:
    server._running = False
    server.audio.stop()
    for attr in ("_audio_task", "_capture_task", "_ping_check_task"):
        t = getattr(server, attr, None)
        if t:
            t.cancel()
            with suppress(asyncio.CancelledError):
                await t
            setattr(server, attr, None)
    server.mouse_worker.stop()
    server.tunnel_manager.stop()
    async with server.clients_lock:
        for ws in list(server.clients):
            with suppress(Exception):
                await ws.close()
        server.clients.clear()
    if server.runner:
        with suppress(Exception):
            await server.runner.cleanup()
    server.screen.close()
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


def test_full_ws_input_flow(free_tcp_port):
    async def _run() -> None:
        server = AnywhereInputServer(host="127.0.0.1", port=free_tcp_port)
        task = asyncio.create_task(server.start(tunnel_provider=None))
        try:
            await _wait_until_listening(free_tcp_port)
            token = next(iter(server.token_manager.tokens))
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(
                    f"ws://127.0.0.1:{free_tcp_port}/ws"
                ) as ws:
                    await ws.send_json({"type": "auth", "token": token})
                    ok = await ws.receive_json(timeout=2)
                    assert ok["type"] == "auth_ok"
                    assert "server_os" in ok
                    assert ok["audio"] is False  # audio disabled in this server

                    for msg in (
                        {"type": "ping"},
                        {"type": "move", "mode": "relative", "dx": 5, "dy": -3},
                        {"type": "move", "mode": "absolute", "x": 0.5, "y": 0.5},
                        {"type": "click", "button": "left", "clicks": 1},
                        {"type": "click", "mode": "absolute", "x": 0.1, "y": 0.1},
                        {"type": "double_click"},
                        {"type": "mouse_down", "button": "left"},
                        {"type": "mouse_up", "button": "left"},
                        {"type": "scroll", "amount": 10},
                        {"type": "key", "key": "enter"},
                        {"type": "type", "text": "hi"},
                        {"type": "hotkey", "keys": ["ctrl", "c"]},
                        {"type": "screen_toggle", "enabled": False},
                        {"type": "screen_toggle", "enabled": True},
                    ):
                        await ws.send_json(msg)
                    await asyncio.sleep(0.2)

                    # Malformed payloads must be rejected, not kill the socket.
                    await ws.send_str("not json")
                    err = await ws.receive_json(timeout=2)
                    assert err["type"] == "error"
                    assert err["code"] == "invalid_json"

                    await ws.send_json([1, 2, 3])
                    err = await ws.receive_json(timeout=2)
                    assert err["type"] == "error"
                    assert err["code"] == "invalid_message"

                    # Missing required fields are ignored without raising.
                    await ws.send_json({"type": "key"})

                    # Clipboard round trip (explicit request only)
                    with mock.patch(
                        "anywhereinput.server.server_messages._read_host_clipboard",
                        return_value="pc-clip",
                    ), mock.patch(
                        "anywhereinput.server.server_messages._write_host_clipboard",
                        return_value=True,
                    ):
                        await ws.send_json({"type": "clipboard_get"})
                        clip = await ws.receive_json(timeout=2)
                        assert clip == {"type": "clipboard", "text": "pc-clip"}
                        await ws.send_json(
                            {"type": "clipboard_set", "text": "phone-clip"}
                        )
                        await asyncio.sleep(0.1)

                    await ws.send_json({"type": "ping"})
                    await asyncio.sleep(0.1)
                    assert not ws.closed
                    await ws.close()
        finally:
            await _cleanup_server(server, task)

    asyncio.run(_run())


def test_ws_rejects_foreign_origin(free_tcp_port):
    async def _run() -> None:
        server = AnywhereInputServer(host="127.0.0.1", port=free_tcp_port)
        task = asyncio.create_task(server.start(tunnel_provider=None))
        try:
            await _wait_until_listening(free_tcp_port)
            async with aiohttp.ClientSession() as session:
                with pytest.raises(aiohttp.WSServerHandshakeError) as exc:
                    await session.ws_connect(
                        f"ws://127.0.0.1:{free_tcp_port}/ws",
                        headers={"Origin": "https://evil.example.com"},
                    )
                assert exc.value.status == 403
        finally:
            await _cleanup_server(server, task)

    asyncio.run(_run())


def test_ws_rejects_invalid_token(free_tcp_port):
    async def _run() -> None:
        server = AnywhereInputServer(host="127.0.0.1", port=free_tcp_port)
        task = asyncio.create_task(server.start(tunnel_provider=None))
        try:
            await _wait_until_listening(free_tcp_port)
            async with aiohttp.ClientSession() as session:
                async with session.ws_connect(
                    f"ws://127.0.0.1:{free_tcp_port}/ws"
                ) as ws:
                    await ws.send_json({"type": "auth", "token": "wrong"})
                    msg = await ws.receive_json(timeout=2)
                    assert msg["type"] == "error"
                    assert msg["code"] == "invalid_token"
                    assert "Invalid token" in msg["message"]
        finally:
            await _cleanup_server(server, task)

    asyncio.run(_run())
