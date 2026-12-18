"""BroadcastManager capture loop tests with fake WebSocket clients."""

import asyncio
from types import SimpleNamespace

import pytest

from anywhereinput.screen_capture import CaptureEngineState
from anywhereinput.server.server_broadcast import BroadcastManager


class _FakeWs:
    def __init__(self, fail: bool = False, delay: float = 0.0):
        self.frames = []
        self.closed = False
        self.fail = fail
        self.delay = delay
        self._send_pending = False

    async def send_bytes(self, data):
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("socket gone")
        self.frames.append(data)

    async def send_str(self, msg):
        if self.fail:
            raise RuntimeError("socket gone")
        self.frames.append(msg)

    async def close(self, code=1000, message=b""):
        self.closed = True


class _FakeScreen:
    def __init__(self, frame=b"frame-bytes"):
        self.enabled = True
        self.fps = 120
        self.quality = 40
        self.state = CaptureEngineState.HEALTHY
        self._frame = frame

    def capture(self):
        return self._frame


def _make_server(clients, frame=b"frame-bytes"):
    client_set = set(clients)
    return SimpleNamespace(
        _running=True,
        screen=_FakeScreen(frame),
        clients=client_set,
        _clients=client_set,
        clients_lock=asyncio.Lock(),
        _client_tokens={ws: "tok" for ws in clients},
        _client_meta={ws: {} for ws in clients},
        _pong_timestamps={ws: 1.0 for ws in clients},
        _adaptive_delay_count=0,
        _adaptive_skip_ratio=0,
        _adaptive_last_reduce=0.0,
        _bw_bytes_window=[],
    )


@pytest.mark.asyncio
async def test_broadcast_sends_frames_and_tracks_bandwidth():
    good = _FakeWs()
    dead = _FakeWs(fail=True)
    srv = _make_server([good, dead])
    bm = BroadcastManager(srv)

    sent = {"n": 0}
    original_send = good.send_bytes

    async def counting_send(data):
        await original_send(data)
        sent["n"] += 1
        if sent["n"] >= 3:
            srv._running = False

    good.send_bytes = counting_send

    await asyncio.wait_for(bm.run(), timeout=5)

    assert len(good.frames) >= 3
    assert dead not in srv._clients  # dead client pruned
    assert dead.closed
    assert dead not in srv._pong_timestamps
    assert srv._bw_bytes_window  # bandwidth tracked


@pytest.mark.asyncio
async def test_bandwidth_window_is_bounded():
    good = _FakeWs()
    srv = _make_server([good])
    srv._bw_bytes_window = [(0.0, 1)] * 10000
    bm = BroadcastManager(srv)

    original_send = good.send_bytes

    async def stop_after_one(data):
        await original_send(data)
        srv._running = False

    good.send_bytes = stop_after_one

    await asyncio.wait_for(bm.run(), timeout=5)
    # Never grows past the cap, even when the estimate is never read.
    assert len(srv._bw_bytes_window) <= 10000


@pytest.mark.asyncio
async def test_broadcast_skips_when_screen_disabled():
    good = _FakeWs()
    srv = _make_server([good])
    srv.screen.enabled = False
    bm = BroadcastManager(srv)

    async def stop_soon():
        await asyncio.sleep(0.05)
        srv._running = False

    await asyncio.gather(bm.run(), stop_soon())
    assert good.frames == []


@pytest.mark.asyncio
async def test_adaptive_fps_reduces_on_slow_sends():
    slow = _FakeWs(delay=0.03)
    srv = _make_server([slow])
    bm = BroadcastManager(srv)
    bm.ADAPTIVE_REDUCE_INTERVAL = 0  # don't wait 2s between reductions in tests

    async def stopper():
        deadline = asyncio.get_running_loop().time() + 8
        while (
            srv._adaptive_skip_ratio == 0
            and asyncio.get_running_loop().time() < deadline
        ):
            await asyncio.sleep(0.01)
        srv._running = False

    await asyncio.gather(bm.run(), stopper())
    # Quality is sacrificed before the frame rate.
    assert srv.screen.quality < 40
    assert srv._adaptive_skip_ratio >= 1


class TestAdaptStream:
    def _manager(self):
        srv = _make_server([])
        bm = BroadcastManager(srv)
        bm._base_quality = 40
        bm.ADAPTIVE_REDUCE_INTERVAL = 0
        bm.ADAPTIVE_RECOVER_INTERVAL = 0
        return bm, srv

    def test_lowers_quality_first(self):
        bm, srv = self._manager()
        for _ in range(5):
            bm._adapt_stream(1.0, 0.01, skipped=0)
        assert srv.screen.quality == 32
        assert srv._adaptive_skip_ratio == 0

    def test_drops_fps_at_quality_floor(self):
        bm, srv = self._manager()
        srv.screen.quality = BroadcastManager.ADAPTIVE_MIN_QUALITY
        for _ in range(5):
            bm._adapt_stream(1.0, 0.01, skipped=0)
        assert srv._adaptive_skip_ratio == 1
        assert srv.screen.quality == BroadcastManager.ADAPTIVE_MIN_QUALITY

    def test_recovers_quality(self):
        bm, srv = self._manager()
        srv.screen.quality = 25
        srv._adaptive_last_reduce = 0.0
        bm._adapt_stream(0.001, 0.01, skipped=0)
        assert srv.screen.quality == 30

    def test_recovers_fps_when_quality_is_restored(self):
        bm, srv = self._manager()
        srv.screen.quality = 40
        srv._adaptive_skip_ratio = 2
        srv._adaptive_last_reduce = 0.0
        bm._adapt_stream(0.001, 0.01, skipped=0)
        assert srv._adaptive_skip_ratio == 1


@pytest.mark.asyncio
async def test_broadcast_to_all_handles_dead_clients():
    good = _FakeWs()
    dead = _FakeWs(fail=True)
    srv = _make_server([good, dead])
    bm = BroadcastManager(srv)

    await bm.broadcast_to_all('{"type":"test"}')

    assert good.frames == ['{"type":"test"}']
    assert dead not in srv._clients
    assert dead.closed
    assert dead not in srv._pong_timestamps


@pytest.mark.asyncio
async def test_broadcast_to_all_bytes():
    good = _FakeWs()
    srv = _make_server([good])
    bm = BroadcastManager(srv)

    await bm.broadcast_to_all_bytes(b"\x01\x02")
    assert good.frames == [b"\x01\x02"]


def test_bandwidth_estimate():
    srv = _make_server([])
    bm = BroadcastManager(srv)
    assert bm.get_bandwidth_bytes_per_sec() == 0.0

    import time

    now = time.time()
    srv._bw_bytes_window = [(now - 1.0, 1000), (now, 1000)]
    estimate = bm.get_bandwidth_bytes_per_sec()
    assert estimate > 0


def test_on_screen_state_change_without_clients_is_noop():
    srv = _make_server([])
    bm = BroadcastManager(srv)
    bm.on_screen_state_change(CaptureEngineState.DEGRADED)  # must not raise
