"""Tests for system-audio capture and the /ws/audio endpoint."""

import asyncio
import struct
import time
import types
from contextlib import suppress

import aiohttp

from anywhereinput import audio_capture
from anywhereinput.audio_capture import (
    AudioCapture,
    float_to_s16le,
    list_capture_devices,
)

# ─── Helpers ─────────────────────────────────────────────────────────────


def _fake_soundcard(record_fn):
    """Build a minimal stand-in for the soundcard module."""

    class _Recorder:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def record(self, numframes):
            time.sleep(0.002)  # avoid a hot loop
            return record_fn(numframes)

    class _Mic:
        def recorder(self, **kwargs):
            return _Recorder()

        def __str__(self):
            return "Fake Loopback"

    return types.SimpleNamespace(
        default_speaker=lambda: types.SimpleNamespace(name="Speakers"),
        get_microphone=lambda id, include_loopback: _Mic(),
        all_microphones=lambda include_loopback: [_Mic()],
    )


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


async def _cleanup_server(server, task) -> None:
    server._running = False
    server.audio.stop()
    for attr in ("_audio_task", "_capture_task"):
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


# ─── PCM conversion ─────────────────────────────────────────────────────


class TestFloatToS16le:
    def test_mono_samples(self):
        out = float_to_s16le([0.0, 0.5, -1.0, 1.0])
        assert struct.unpack("<4h", out) == (0, 16383, -32767, 32767)

    def test_stereo_interleaved(self):
        out = float_to_s16le([[0.5, -0.5], [1.0, -1.0]])
        assert struct.unpack("<4h", out) == (16383, -16383, 32767, -32767)

    def test_clipping(self):
        out = float_to_s16le([2.0, -2.0])
        assert struct.unpack("<2h", out) == (32767, -32767)

    def test_empty(self):
        assert float_to_s16le([]) == b""


# ─── AudioCapture ───────────────────────────────────────────────────────


class TestAudioCapture:
    def test_disabled_does_not_start(self):
        cap = AudioCapture(enabled=False)
        assert cap.available is False
        assert cap.start() is False
        assert cap.get_chunk(timeout=0.01) is None

    def test_available_false_without_soundcard(self, monkeypatch):
        def _boom():
            raise ImportError("no soundcard")

        monkeypatch.setattr(audio_capture, "_load_soundcard", _boom)
        cap = AudioCapture(enabled=True)
        assert cap.available is False

    def test_streams_pcm_chunks(self, monkeypatch):
        monkeypatch.setattr(
            audio_capture,
            "_load_soundcard",
            lambda: _fake_soundcard(lambda n: [[0.5, -0.5]] * n),
        )
        cap = AudioCapture(enabled=True, sample_rate=8000, channels=2, chunk_ms=10)
        try:
            assert cap.start() is True
            chunk = cap.get_chunk(timeout=2.0)
            assert chunk is not None
            # 10 ms @ 8 kHz = 80 frames, 2 channels, 2 bytes per sample
            assert len(chunk) == 80 * 2 * 2
        finally:
            cap.stop()

    def test_chunk_queue_drops_oldest_when_full(self, monkeypatch):
        monkeypatch.setattr(
            audio_capture,
            "_load_soundcard",
            lambda: _fake_soundcard(lambda n: [[0.1]] * n),
        )
        cap = AudioCapture(enabled=True, sample_rate=8000, channels=1, chunk_ms=10)
        try:
            cap.start()
            # Let the bounded queue overflow, then drain: it must never grow.
            for _ in range(200):
                cap.get_chunk(timeout=0.001)
                time.sleep(0.001)
            assert cap._queue.qsize() <= cap._queue.maxsize
        finally:
            cap.stop()

    def test_list_capture_devices_without_backend(self, monkeypatch):
        monkeypatch.setattr(
            audio_capture,
            "_load_soundcard",
            lambda: (_ for _ in ()).throw(ImportError()),
        )
        assert list_capture_devices() == []

    def test_list_capture_devices(self, monkeypatch):
        monkeypatch.setattr(
            audio_capture, "_load_soundcard", lambda: _fake_soundcard(lambda n: [])
        )
        assert list_capture_devices() == ["Fake Loopback"]


# ─── /ws/audio endpoint ────────────────────────────────────────────────


class TestAudioWebSocket:
    def _run_server(self, port, **kwargs):
        from anywhereinput.server import AnywhereInputServer

        server = AnywhereInputServer(host="127.0.0.1", port=port, **kwargs)
        task = asyncio.create_task(server.start(tunnel_provider=None))
        return server, task

    def test_rejects_invalid_token(self, free_tcp_port, monkeypatch):
        monkeypatch.setattr(
            audio_capture,
            "_load_soundcard",
            lambda: _fake_soundcard(lambda n: [[0.0, 0.0]] * n),
        )

        async def _run():
            server, task = self._run_server(free_tcp_port, audio=True)
            try:
                await _wait_until_listening(free_tcp_port)
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(
                        f"ws://127.0.0.1:{free_tcp_port}/ws/audio"
                    ) as ws:
                        await ws.send_json({"type": "auth", "token": "nope"})
                        msg = await ws.receive_json(timeout=2)
                        assert msg["type"] == "audio_error"
                        assert "Invalid token" in msg["message"]
            finally:
                await _cleanup_server(server, task)

        asyncio.run(_run())

    def test_rejects_token_without_audio_permission(self, free_tcp_port, monkeypatch):
        monkeypatch.setattr(
            audio_capture,
            "_load_soundcard",
            lambda: _fake_soundcard(lambda n: [[0.0, 0.0]] * n),
        )

        async def _run():
            server, task = self._run_server(free_tcp_port, audio=True)
            try:
                await _wait_until_listening(free_tcp_port)
                limited = server.token_manager.generate_token(name="no-audio")
                server.token_manager.tokens[limited]["permissions"] = ["move"]
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(
                        f"ws://127.0.0.1:{free_tcp_port}/ws/audio"
                    ) as ws:
                        await ws.send_json({"type": "auth", "token": limited})
                        msg = await ws.receive_json(timeout=2)
                        assert msg["type"] == "audio_error"
            finally:
                await _cleanup_server(server, task)

        asyncio.run(_run())

    def test_audio_disabled_on_server(self, free_tcp_port):
        async def _run():
            server, task = self._run_server(free_tcp_port)  # audio=False
            try:
                await _wait_until_listening(free_tcp_port)
                token = next(iter(server.token_manager.tokens))
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(
                        f"ws://127.0.0.1:{free_tcp_port}/ws/audio"
                    ) as ws:
                        await ws.send_json({"type": "auth", "token": token})
                        msg = await ws.receive_json(timeout=2)
                        assert msg["type"] == "audio_error"
                        assert "--audio" in msg["message"]
            finally:
                await _cleanup_server(server, task)

        asyncio.run(_run())

    def test_streams_pcm_to_authorized_client(self, free_tcp_port, monkeypatch):
        monkeypatch.setattr(
            audio_capture,
            "_load_soundcard",
            lambda: _fake_soundcard(lambda n: [[0.5, -0.5]] * n),
        )

        async def _run():
            server, task = self._run_server(
                free_tcp_port, audio=True, audio_rate=8000, audio_channels=2
            )
            try:
                await _wait_until_listening(free_tcp_port)
                token = next(iter(server.token_manager.tokens))
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(
                        f"ws://127.0.0.1:{free_tcp_port}/ws/audio"
                    ) as ws:
                        await ws.send_json({"type": "auth", "token": token})
                        msg = await ws.receive_json(timeout=2)
                        assert msg["type"] == "audio_ok"
                        assert msg["sample_rate"] == 8000
                        assert msg["channels"] == 2
                        frame = await ws.receive(timeout=2)
                        assert frame.type == aiohttp.WSMsgType.BINARY
                        assert len(frame.data) == 320 * 2 * 2
            finally:
                await _cleanup_server(server, task)

        asyncio.run(_run())
