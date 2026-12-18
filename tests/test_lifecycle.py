"""ServerLifecycle start/stop integration tests."""

import asyncio
from contextlib import suppress
from unittest import mock

import aiohttp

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


async def _cancel(task: asyncio.Task) -> None:
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


async def _wait_for(predicate, timeout: float = 5.0) -> bool:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.02)
    return False


def test_start_then_stop_cleans_up(free_tcp_port):
    async def _run() -> None:
        server = AnywhereInputServer(host="127.0.0.1", port=free_tcp_port)
        task = asyncio.create_task(server.start(tunnel_provider=None))
        try:
            await _wait_until_listening(free_tcp_port)
            assert await _wait_for(lambda: server._capture_task is not None)
            assert server._ping_check_task is not None
            assert server._audio_task is not None
            await server.stop()
        finally:
            await _cancel(task)

        # stop() cancelled and awaited the background tasks
        assert server._capture_task is None
        assert server._ping_check_task is None
        assert server._audio_task is None
        assert server._running is False

    asyncio.run(_run())


def test_failed_tunnel_falls_back_to_local(free_tcp_port):
    async def _run() -> None:
        server = AnywhereInputServer(host="127.0.0.1", port=free_tcp_port)
        task = None
        try:
            with mock.patch.object(
                server.tunnel_manager, "start", return_value=False
            ) as start:
                task = asyncio.create_task(server.start(tunnel_provider="cloudflare"))
                await _wait_until_listening(free_tcp_port)
                # The tunnel starts after the capture-init phase.
                assert await _wait_for(lambda: start.called, timeout=5.0)
                start.assert_called_once()
            await server.stop()
        finally:
            if task:
                await _cancel(task)

    asyncio.run(_run())
