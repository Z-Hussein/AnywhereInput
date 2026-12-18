"""Regression tests for bugs found during the reliability audit.

Each test pins a concrete defect that was fixed, so it cannot silently
come back. They are written to pass on Windows, macOS and Linux.
"""

import io
import json
import time
from types import SimpleNamespace
from unittest import mock

import pytest

from anywhereinput._ip import resolve_client_ip
from anywhereinput.auth import TokenManager
from anywhereinput.logging_config import AuditLogger
from anywhereinput.screen_capture.models import CaptureStats, MonitorInfo
from anywhereinput.screen_capture.base import ScreenCaptureBackend

# ─── Token persistence ───────────────────────────────────────────────────────


class TestTokenPersistence:
    def test_save_tokens_is_atomic_and_utf8(self, tmp_path):
        """_save_tokens leaves a complete file and no temp leftovers."""
        tm = TokenManager(token_file=str(tmp_path / "tokens.json"))
        token = tm.generate_token(name="café-token")  # non-ASCII name

        data = json.loads((tmp_path / "tokens.json").read_text(encoding="utf-8"))
        assert token in data
        assert data[token]["name"] == "café-token"
        assert not (tmp_path / "tokens.json.tmp").exists()

    def test_save_tokens_failure_does_not_raise(self, tmp_path):
        """A write failure is logged, not raised into the caller."""
        tm = TokenManager(token_file=str(tmp_path / "tokens.json"))
        with mock.patch("builtins.open", side_effect=OSError("disk full")):
            tm.generate_token()  # must not raise
        assert tm._last_save_error is not None


# ─── Forwarded-for trust ────────────────────────────────────────────────────


class TestIpParsing:
    def test_bare_ipv6_is_not_split_into_host_and_port(self):
        from anywhereinput._ip import parse_ip_str

        assert parse_ip_str("::1") == ("::1", 0)
        assert parse_ip_str("2003:abc::1") == ("2003:abc::1", 0)
        assert parse_ip_str("2003:abc::1:8080") == ("2003:abc::1:8080", 0)

    def test_host_port_still_parsed(self):
        from anywhereinput._ip import parse_ip_str

        assert parse_ip_str("192.168.1.5:8008") == ("192.168.1.5", 8008)
        assert parse_ip_str("[::1]:8008") == ("::1", 8008)
        assert parse_ip_str("192.168.1.5") == ("192.168.1.5", 0)


class TestForwardedForTrust:
    def test_forwarded_for_trusted_from_loopback(self):
        assert resolve_client_ip("127.0.0.1", "203.0.113.9") == "203.0.113.9"
        assert resolve_client_ip("::1", "203.0.113.9, 10.0.0.1") == "203.0.113.9"

    def test_forwarded_for_ignored_from_public_peer(self):
        """A LAN/internet peer must not be able to spoof its IP."""
        assert resolve_client_ip("192.168.1.50", "203.0.113.9") == "192.168.1.50"

    def test_no_header_returns_peer(self):
        assert resolve_client_ip("10.0.0.5", None) == "10.0.0.5"
        assert resolve_client_ip("10.0.0.5", "") == "10.0.0.5"

    def test_local_origin_detection(self):
        from anywhereinput._ip import is_local_origin

        assert is_local_origin("http://127.0.0.1:8008")
        assert is_local_origin("http://localhost:8008")
        assert is_local_origin("http://[::1]:8008")
        assert not is_local_origin("https://evil.example.com")
        assert not is_local_origin("null")
        assert not is_local_origin("")


# ─── Capture stats ─────────────────────────────────────────────────────────


class TestCaptureStats:
    def test_estimate_fps_does_not_record(self):
        stats = CaptureStats()
        assert stats.estimate_fps(1000.0) == 0.0
        assert stats._fps_frame_times is None  # untouched

        stats.record_frame_time(1000.0)
        stats.record_frame_time(1000.5)
        before = list(stats._fps_frame_times)
        stats.estimate_fps(1000.5)
        stats.estimate_fps(1000.5)
        assert stats._fps_frame_times == before
        assert stats.estimate_fps(1000.5) == pytest.approx(2 / 0.5)


# ─── Input message handling ────────────────────────────────────────────────


class _FakeMouseWorker:
    def __init__(self):
        self.items = []
        import queue

        self._slow_queue = queue.Queue(maxsize=50)

    def enqueue(self, item):
        self.items.append(item)

    def get_engine_state(self):
        return "healthy"


def _make_message_handler():
    from anywhereinput.server.server_messages import MessageHandler

    srv = SimpleNamespace(
        _client_tokens={},
        token_manager=SimpleNamespace(tokens={}),
        mouse_worker=_FakeMouseWorker(),
        screen=SimpleNamespace(
            _get_active_monitor=lambda: MonitorInfo(1, 100, 50, 1000, 500),
            dimensions=(1000, 500),
        ),
        broadcast=SimpleNamespace(broadcast_to_all=mock.AsyncMock()),
    )
    srv.spawn = lambda coro: (coro.close(), None)[1]
    return MessageHandler(srv), srv


class TestMessageHandling:
    def test_absolute_move_accepts_x_y(self):
        handler, srv = _make_message_handler()
        handler.handle(
            object(), {"type": "move", "mode": "absolute", "x": 0.5, "y": 0.5}
        )
        item = srv.mouse_worker.items[0]
        assert item["type"] == "move_absolute"
        assert item["x"] == 100 + int(0.5 * 999)
        assert item["y"] == 50 + int(0.5 * 499)

    def test_absolute_move_legacy_dx_dy(self):
        handler, srv = _make_message_handler()
        handler.handle(
            object(), {"type": "move", "mode": "absolute", "dx": 0.0, "dy": 0.0}
        )
        item = srv.mouse_worker.items[0]
        assert (item["x"], item["y"]) == (100, 50)

    def test_absolute_click_moves_then_clicks(self):
        handler, srv = _make_message_handler()
        handler.handle(
            object(),
            {
                "type": "click",
                "mode": "absolute",
                "x": 0.25,
                "y": 0.75,
                "button": "left",
            },
        )
        types = [i["type"] for i in srv.mouse_worker.items]
        assert types == ["move_absolute", "click"]

    def test_relative_move_unchanged(self):
        handler, srv = _make_message_handler()
        handler.handle(object(), {"type": "move", "dx": 10, "dy": -5})
        assert srv.mouse_worker.items[0] == {
            "type": "move_relative",
            "dx": 10,
            "dy": -5,
        }

    def test_missing_key_does_not_raise(self):
        handler, srv = _make_message_handler()
        handler.handle(object(), {"type": "key"})  # no "key" field
        handler.handle(object(), {"type": "type"})  # no "text" field
        handler.handle(object(), {"type": "hotkey"})  # no "keys" field
        assert srv.mouse_worker.items == []


# ─── Rate limiter memory ───────────────────────────────────────────────────


class TestRateLimiterMemory:
    @pytest.mark.asyncio
    async def test_expired_buckets_are_swept(self):
        from anywhereinput.server._rate_limiter import RateLimiter

        rl = RateLimiter(max_requests=10, window_seconds=60)
        now = time.monotonic()
        # Force the periodic sweep: _last_cleanup starts at 0.0, and on a
        # freshly booted machine (CI runner) monotonic() may still be < 60.
        rl._last_cleanup = now - 61
        rl._buckets = {f"ip{i}": (now - 400, 3) for i in range(50)}

        req = mock.MagicMock()
        req.remote = "1.2.3.4"
        req.headers = {}
        await rl.check_rate_limit(req)
        assert len(rl._buckets) == 1

    @pytest.mark.asyncio
    async def test_bucket_table_is_capped(self):
        from anywhereinput.server._rate_limiter import RateLimiter

        rl = RateLimiter(max_requests=10, window_seconds=60)
        rl._max_buckets = 10
        now = time.monotonic()
        rl._buckets = {f"ip{i}": (now - 5, 1) for i in range(100)}

        req = mock.MagicMock()
        req.remote = "1.2.3.4"
        req.headers = {}
        await rl.check_rate_limit(req)
        assert len(rl._buckets) <= rl._max_buckets


# ─── HTTP handlers ─────────────────────────────────────────────────────────


class TestHttpHandlers:
    @pytest.mark.asyncio
    async def test_engine_info_reports_bandwidth(self):
        from anywhereinput.server.server_http import HTTPHandlers
        from anywhereinput.screen_capture import CaptureEngineState

        srv = mock.MagicMock()
        srv.mouse_worker.get_engine_status.return_value = {}
        srv.screen.fps = 120
        srv.screen.fps_estimate = 42
        srv.screen.enabled = True
        srv.screen.quality = 40
        srv.screen.state = CaptureEngineState.HEALTHY
        srv._adaptive_skip_ratio = 0
        srv.broadcast.get_bandwidth_bytes_per_sec.return_value = 1234.5

        resp = await HTTPHandlers(srv).engine_info(mock.MagicMock())
        body = json.loads(resp.body)
        assert body["bandwidth_bytes_sec"] == 1234.5
        assert body["fps"] == 42

    @pytest.mark.asyncio
    async def test_screen_info_returns_503_when_unavailable(self):
        from anywhereinput.server.server_http import HTTPHandlers

        class _FailingScreen:
            @property
            def dimensions(self):
                raise RuntimeError("no display")

        srv = mock.MagicMock()
        srv.screen = _FailingScreen()
        resp = await HTTPHandlers(srv).screen_info(mock.MagicMock())
        assert resp.status == 503


# ─── Token API access control ─────────────────────────────────────────────


class TestTokenApiAccess:
    @pytest.mark.asyncio
    async def test_add_blocked_ip_requires_localhost(self):
        from anywhereinput.server._token_handlers import TokenAPI

        srv = mock.MagicMock()
        srv._get_client_ip.return_value = ("203.0.113.7", 4444)
        api = TokenAPI(srv)
        req = mock.MagicMock()
        req.json = mock.AsyncMock(return_value={"ip": "10.0.0.1"})

        resp = await api.add_blocked_ip(req)
        assert resp.status == 403
        srv.token_manager.blocked_ips.append.assert_not_called()

    @pytest.mark.asyncio
    async def test_admin_api_rejects_cross_origin_browser_request(self):
        """A malicious web page on the same machine must not drive the admin API."""
        from anywhereinput.server._token_handlers import TokenAPI

        srv = mock.MagicMock()
        srv._get_client_ip.return_value = ("127.0.0.1", 4444)
        api = TokenAPI(srv)
        req = mock.MagicMock()
        req.headers = {"Origin": "https://evil.example.com"}
        req.json = mock.AsyncMock(return_value={"ip": "10.0.0.1"})

        resp = await api.add_blocked_ip(req)
        assert resp.status == 403

    @pytest.mark.asyncio
    async def test_admin_api_allows_local_origin(self):
        from anywhereinput.server._token_handlers import TokenAPI

        srv = mock.MagicMock()
        srv._get_client_ip.return_value = ("127.0.0.1", 4444)
        srv.token_manager.blocked_ips = []
        api = TokenAPI(srv)
        req = mock.MagicMock()
        req.headers = {"Origin": "http://127.0.0.1:8008"}
        req.json = mock.AsyncMock(return_value={"ip": "10.0.0.1"})

        resp = await api.add_blocked_ip(req)
        assert resp.status == 200


# ─── Connection requests ──────────────────────────────────────────────────


class TestConnectionRequests:
    def _request(self, body=None):
        req = mock.MagicMock()
        req.match_info = {}
        req.headers = {}
        req.json = mock.AsyncMock(return_value=body if body is not None else {})
        return req

    @pytest.mark.asyncio
    async def test_pending_requests_are_capped(self):
        from anywhereinput.server import _request_handlers as rh

        saved = dict(rh._connection_requests)
        rh._connection_requests.clear()
        try:
            now = time.monotonic()
            for i in range(rh._MAX_PENDING_REQUESTS):
                rh._connection_requests[f"req{i}"] = {
                    "status": "pending",
                    "timestamp": now,
                    "token": "",
                }
            srv = mock.MagicMock()
            srv._get_client_ip.return_value = ("127.0.0.1", 1)
            resp = await rh.RequestAPI(srv).request_connect(
                self._request({"name": "phone"})
            )
            assert resp.status == 429
        finally:
            rh._connection_requests.clear()
            rh._connection_requests.update(saved)

    @pytest.mark.asyncio
    async def test_expired_requests_are_pruned(self):
        from anywhereinput.server import _request_handlers as rh

        saved = dict(rh._connection_requests)
        rh._connection_requests.clear()
        try:
            rh._connection_requests["old"] = {
                "status": "pending",
                "timestamp": time.monotonic() - rh._REQUEST_TTL_SECONDS - 10,
                "token": "stale-token",
            }
            srv = mock.MagicMock()
            srv._get_client_ip.return_value = ("127.0.0.1", 1)
            api = rh.RequestAPI(srv)
            api._prune_requests()
            assert "old" not in rh._connection_requests
            srv.token_manager.revoke.assert_called_once_with("stale-token")
        finally:
            rh._connection_requests.clear()
            rh._connection_requests.update(saved)

    @pytest.mark.asyncio
    async def test_approve_custom_token_is_propagated_to_pollers(self):
        from anywhereinput.server import _request_handlers as rh

        saved = dict(rh._connection_requests)
        rh._connection_requests.clear()
        try:
            info = {
                "client_name": "phone",
                "ip": "203.0.113.7:5000",
                "token": "auto-token",
                "status": "pending",
                "timestamp": time.monotonic(),
                "created_at": "",
            }
            rh._connection_requests["rid"] = info
            srv = mock.MagicMock()
            srv._get_client_ip.return_value = ("127.0.0.1", 1)
            srv.token_manager.tokens = {}
            srv.token_manager.DEFAULT_PERMISSIONS.return_value = ["move"]
            api = rh.RequestAPI(srv)

            req = self._request({"token": "manual-token-123", "permissions": ["move"]})
            req.match_info = {"request_id": "rid"}
            resp = await api.approve_request(req)

            assert resp.status == 200
            # Polling clients (check_request_status) get info["token"] -
            # it must be the manually chosen token, not the auto one.
            assert info["token"] == "manual-token-123"
            srv.token_manager.revoke.assert_called_once_with("auto-token")
        finally:
            rh._connection_requests.clear()
            rh._connection_requests.update(saved)

    @pytest.mark.asyncio
    async def test_decline_revokes_unused_token(self):
        from anywhereinput.server import _request_handlers as rh

        saved = dict(rh._connection_requests)
        rh._connection_requests.clear()
        try:
            rh._connection_requests["rid2"] = {
                "client_name": "phone",
                "ip": "203.0.113.7:5000",
                "token": "auto-token-2",
                "status": "pending",
                "timestamp": time.monotonic(),
                "created_at": "",
            }
            srv = mock.MagicMock()
            srv._get_client_ip.return_value = ("127.0.0.1", 1)
            api = rh.RequestAPI(srv)
            req = self._request()
            req.match_info = {"request_id": "rid2"}
            resp = await api.decline_request(req)
            assert resp.status == 200
            srv.token_manager.revoke.assert_called_once_with("auto-token-2")
        finally:
            rh._connection_requests.clear()
            rh._connection_requests.update(saved)


# ─── WebSocket helpers ────────────────────────────────────────────────────


class TestWsOriginHelpers:
    def test_origin_host_parsing(self):
        from anywhereinput.server.server_ws import _origin_host

        assert _origin_host("https://abc.trycloudflare.com") == "abc.trycloudflare.com"
        assert _origin_host("http://[::1]:8008") == "::1"
        assert _origin_host("http://192.168.1.5:8008") == "192.168.1.5"
        assert _origin_host("https://zrok.example.com/path") == "zrok.example.com"


# ─── Audit logging ────────────────────────────────────────────────────────


def test_audit_log_handles_non_json_values(tmp_path):
    """An exception object in details must not break the audit write."""
    audit = AuditLogger(log_dir=tmp_path)
    audit.client_disconnected("1.2.3.4", "token-123", "cid", reason=ValueError("boom"))
    lines = (tmp_path / "audit.log").read_text(encoding="utf-8").strip().splitlines()
    entry = json.loads(lines[-1])
    assert entry["event"] == "client.disconnected"
    assert entry["details"]["reason"] == "boom"


# ─── Tunnel manager ──────────────────────────────────────────────────────


class TestTunnelManager:
    def test_tailscale_url_includes_scheme(self):
        from anywhereinput.tunnel_manager import TailscaleTunnel

        urls = []
        fake = mock.Mock(
            returncode=0,
            stdout=json.dumps(
                {"Self": {"TailscaleIPs": ["100.64.0.5", "fd7a:115c::1"]}}
            ),
        )
        with mock.patch(
            "anywhereinput.tunnel_manager.subprocess.run", return_value=fake
        ):
            TailscaleTunnel().start("0.0.0.0", 8008, urls.append)

        assert urls == ["http://100.64.0.5:8008"]

    def test_zrok_share_uses_resolved_binary(self):
        """When only `zrok` is installed the share command must use it, not zrok2."""
        from anywhereinput.tunnel_manager import Zrok2Tunnel

        cmds = []

        class _FakeProc:
            stdout = io.StringIO("")

            def poll(self):
                return 0

        def _fake_popen(cmd, **kwargs):
            cmds.append(cmd)
            return _FakeProc()

        with mock.patch(
            "anywhereinput.tunnel_manager.shutil.which",
            side_effect=lambda n: "/usr/bin/zrok" if n == "zrok" else None,
        ):
            zt = Zrok2Tunnel()
        with mock.patch("anywhereinput.tunnel_manager._fcntl", None), mock.patch(
            "anywhereinput.tunnel_manager.subprocess.run",
            return_value=mock.Mock(returncode=0, stdout="", stderr=""),
        ), mock.patch(
            "anywhereinput.tunnel_manager.subprocess.Popen", side_effect=_fake_popen
        ):
            zt.start("127.0.0.1", 8008, lambda u: None)
            time.sleep(0.05)

        assert cmds and cmds[0][0] == "/usr/bin/zrok"

    def test_unavailable_provider_returns_false_instead_of_raising(self):
        from anywhereinput.tunnel_manager import TunnelManager

        tm = TunnelManager()
        orig = TunnelManager.PROVIDERS["cloudflare"]

        class _BrokenProvider:
            def __init__(self):
                raise FileNotFoundError("cloudflared missing")

        TunnelManager.PROVIDERS["cloudflare"] = _BrokenProvider
        try:
            assert tm.start("cloudflare", "127.0.0.1", 8008, lambda u: None) is False
        finally:
            TunnelManager.PROVIDERS["cloudflare"] = orig


# ─── Screen capture base ─────────────────────────────────────────────────


class TestScreenCaptureEstimate:
    def test_fps_estimate_property_does_not_record(self):
        class _Dummy(ScreenCaptureBackend):
            def _build_engine(self):
                return True

            def _teardown(self):
                pass

            def _validate_engine(self):
                return True

            def _capture_frame(self):
                return None

            def _get_active_monitor(self):
                return MonitorInfo(0, 0, 0, 1920, 1080)

            def get_monitor_info(self):
                return []

            def set_monitor(self, index=0):
                return True

        backend = _Dummy()
        assert backend.fps_estimate == 0.0
        assert backend._stats._fps_frame_times is None
