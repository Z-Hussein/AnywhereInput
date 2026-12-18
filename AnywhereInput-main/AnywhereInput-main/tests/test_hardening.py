"""Tests for the Phase 2 hardening work.

Covers HTTP API access control, credential file permissions and tunnel
supervision.
"""

import asyncio
from types import SimpleNamespace
from unittest import mock

import pytest

from anywhereinput.auth import TokenManager
from anywhereinput.server.server_http import HTTPHandlers
from anywhereinput.server.server_lifecycle import ServerLifecycle


def _make_request(remote="127.0.0.1", headers=None, query=None):
    req = mock.MagicMock()
    req.remote = remote
    req.headers = headers or {}
    req.query = query or {}
    req.match_info = {"index": "1"}
    return req


# ─── HTTP API access control ─────────────────────────────────────────────


class TestHttpApiAccess:
    def _handler(self, remote):
        srv = mock.MagicMock()
        srv._get_client_ip.return_value = (remote, 1234)
        srv.screen.dimensions = (1920, 1080)
        return HTTPHandlers(srv), srv

    @pytest.mark.asyncio
    async def test_loopback_allowed_without_token(self):
        handler, srv = self._handler("127.0.0.1")
        resp = await handler.screen_info(_make_request())
        assert resp.status == 200
        srv.token_manager.validate.assert_not_called()

    @pytest.mark.asyncio
    async def test_remote_without_token_is_401(self):
        handler, srv = self._handler("203.0.113.5")
        resp = await handler.screen_info(_make_request())
        assert resp.status == 401

    @pytest.mark.asyncio
    async def test_remote_with_bearer_token(self):
        handler, srv = self._handler("203.0.113.5")
        srv.token_manager.validate.return_value = True
        req = _make_request(headers={"Authorization": "Bearer good-token"})
        resp = await handler.screen_info(req)
        assert resp.status == 200
        srv.token_manager.validate.assert_called_once_with(
            "good-token", permission=None, client_ip="203.0.113.5"
        )

    @pytest.mark.asyncio
    async def test_remote_with_query_token(self):
        handler, srv = self._handler("203.0.113.5")
        srv.token_manager.validate.return_value = True
        req = _make_request(query={"token": "qtoken"})
        resp = await handler.screen_info(req)
        assert resp.status == 200
        srv.token_manager.validate.assert_called_once_with(
            "qtoken", permission=None, client_ip="203.0.113.5"
        )

    @pytest.mark.asyncio
    async def test_remote_invalid_token_is_401(self):
        handler, srv = self._handler("203.0.113.5")
        srv.token_manager.validate.return_value = False
        req = _make_request(headers={"Authorization": "Bearer bad"})
        resp = await handler.screen_info(req)
        assert resp.status == 401

    @pytest.mark.asyncio
    async def test_monitor_switch_is_protected(self):
        handler, _srv = self._handler("203.0.113.5")
        resp = await handler.set_monitor(_make_request())
        assert resp.status == 401


# ─── Credential file permissions ─────────────────────────────────────────


def test_token_file_is_chmod_600(tmp_path):
    tm = TokenManager(token_file=str(tmp_path / "tokens.json"))
    with mock.patch("anywhereinput.auth.os.chmod") as chmod:
        tm.generate_token()
    chmod.assert_called_once()
    _path, mode = chmod.call_args[0]
    assert mode == 0o600


# ─── Tunnel supervision ─────────────────────────────────────────────────


class _Proc:
    def __init__(self, alive):
        self._alive = alive
        self.returncode = None if alive else 1

    def poll(self):
        return None if self._alive else self.returncode


class _FakeTunnelManager:
    def __init__(self, alive_after_restart=False):
        self.active_tunnel = _Proc(alive=False)
        self.start_calls = []
        self.stop_calls = 0
        self._alive_after_restart = alive_after_restart

    def stop(self):
        self.stop_calls += 1
        self.active_tunnel = None

    def start(self, provider, host, port, on_url):
        self.start_calls.append((provider, host, port))
        self.active_tunnel = _Proc(alive=self._alive_after_restart)
        return True


def _make_lifecycle(alive_after_restart=False, running=True):
    srv = SimpleNamespace(
        _running=running,
        tunnel_manager=_FakeTunnelManager(alive_after_restart),
        port=8008,
    )
    svc = ServerLifecycle(srv)
    svc._tunnel_provider = "cloudflare"
    svc._tunnel_bind_host = "127.0.0.1"
    svc._tunnel_on_url = lambda url: None
    return svc, srv


class TestTunnelWatchdog:
    @pytest.mark.asyncio
    async def test_restarts_dead_tunnel_once(self):
        svc, srv = _make_lifecycle(alive_after_restart=False)
        await asyncio.wait_for(svc._watch_tunnel(interval=0.001), timeout=2)
        assert srv.tunnel_manager.start_calls == [("cloudflare", "127.0.0.1", 8008)]
        assert srv.tunnel_manager.stop_calls == 2  # initial cleanup + give-up

    @pytest.mark.asyncio
    async def test_no_process_provider_is_ignored(self):
        svc, srv = _make_lifecycle()
        srv.tunnel_manager.active_tunnel = None
        await asyncio.wait_for(svc._watch_tunnel(interval=0.001), timeout=2)
        assert srv.tunnel_manager.start_calls == []

    @pytest.mark.asyncio
    async def test_stops_with_server(self):
        svc, srv = _make_lifecycle(running=False)
        await asyncio.wait_for(svc._watch_tunnel(interval=0.001), timeout=2)
        assert srv.tunnel_manager.start_calls == []


# ─── Client management ─────────────────────────────────────────────────


class _Ws:
    def __init__(self, closed=False):
        self.closed = closed

    async def close(self, code=1000, message=b""):
        self.closed = True


def _make_client_manager():
    import time

    from anywhereinput.server.server_clients import ClientManager

    live = _Ws()
    dead = _Ws()
    srv = SimpleNamespace(
        clients={live, dead},
        clients_lock=asyncio.Lock(),
        _client_tokens={live: "tok"},
        _client_meta={live: {}, dead: {}},
        _pong_timestamps={live: time.time()},
    )
    return ClientManager(srv), srv, live, dead


class TestClientManager:
    @pytest.mark.asyncio
    async def test_prune_closes_sockets_without_token(self):
        mgr, srv, live, dead = _make_client_manager()
        pruned = await mgr.prune_stale_clients()
        assert pruned == 1
        assert dead.closed
        assert dead not in srv.clients
        assert live in srv.clients

    @pytest.mark.asyncio
    async def test_prune_closes_stale_pong(self):
        import time

        mgr, srv, live, dead = _make_client_manager()
        srv.clients = {live}
        srv._pong_timestamps[live] = time.time() - 10_000
        pruned = await mgr.prune_stale_clients()
        assert pruned == 1
        assert live.closed
        assert live not in srv.clients

    @pytest.mark.asyncio
    async def test_unregister_cleans_state(self):
        mgr, srv, live, _dead = _make_client_manager()
        await mgr.unregister(live)
        assert live not in srv.clients
        assert live not in srv._client_tokens
        assert live not in srv._client_meta
        assert live not in srv._pong_timestamps


# ─── IP matching ───────────────────────────────────────────────────────


class TestIpMatching:
    def test_allow_and_block(self):
        from anywhereinput._ip import ip_allowed, ip_blocked

        assert ip_allowed("192.168.1.5:1234", ["192.168.1.0/24"])
        assert not ip_allowed("10.0.0.1", ["192.168.1.0/24"])
        assert ip_allowed("::1", ["::1/128"])
        assert ip_blocked("10.0.0.5", ["10.0.0.0/8"])
        assert not ip_blocked("10.0.0.5", ["not-an-ip"])

    def test_invalid_client_ip(self):
        from anywhereinput._ip import ip_allowed, ip_blocked

        assert not ip_allowed("not-an-ip", ["0.0.0.0/0"])
        assert not ip_blocked("not-an-ip", ["0.0.0.0/0"])


# ─── Privilege warning ────────────────────────────────────────────────


class TestElevationWarning:
    def test_warns_when_elevated(self, caplog):
        from anywhereinput.server import server_lifecycle as sl

        with mock.patch.object(sl, "_is_elevated", return_value=True):
            with caplog.at_level("WARNING"):
                sl._warn_if_elevated()
        assert "elevated" in caplog.text

    def test_silent_when_not_elevated(self, caplog):
        from anywhereinput.server import server_lifecycle as sl

        with mock.patch.object(sl, "_is_elevated", return_value=False):
            with caplog.at_level("WARNING"):
                sl._warn_if_elevated()
        assert "elevated" not in caplog.text


# ─── Token expiry ─────────────────────────────────────────────────────


class TestTokenExpiry:
    def _manager(self, tmp_path):
        from anywhereinput.auth import TokenManager

        return TokenManager(token_file=str(tmp_path / "tokens.json"))

    def test_expired_token_is_invalid(self, tmp_path):
        tm = self._manager(tmp_path)
        tok = tm.generate_token()
        tm.tokens[tok]["expires_at"] = "2000-01-01T00:00:00+00:00"
        assert tm.validate(tok) is False

    def test_future_expiry_is_valid(self, tmp_path):
        from datetime import datetime, timedelta, timezone

        tm = self._manager(tmp_path)
        tok = tm.generate_token()
        tm.tokens[tok]["expires_at"] = (
            datetime.now(timezone.utc) + timedelta(hours=1)
        ).isoformat()
        assert tm.validate(tok) is True

    def test_naive_expiry_is_treated_as_utc(self, tmp_path):
        tm = self._manager(tmp_path)
        tok = tm.generate_token()
        tm.tokens[tok]["expires_at"] = "2000-01-01T00:00:00"
        assert tm.validate(tok) is False

    def test_malformed_expiry_fails_closed(self, tmp_path):
        tm = self._manager(tmp_path)
        tok = tm.generate_token()
        tm.tokens[tok]["expires_at"] = "not-a-date"
        assert tm.validate(tok) is False

    def test_purge_expired(self, tmp_path):
        tm = self._manager(tmp_path)
        expired = tm.generate_token(name="expired")
        valid = tm.generate_token(name="valid")
        tm.tokens[expired]["expires_at"] = "2000-01-01T00:00:00+00:00"

        assert tm.purge_expired() == 1
        assert expired not in tm.tokens
        assert valid in tm.tokens

    @pytest.mark.asyncio
    async def test_api_create_and_clear_expiry(self, tmp_path):
        import json

        from anywhereinput.auth import TokenManager
        from anywhereinput.server._token_handlers import TokenAPI

        tm = self._manager(tmp_path)
        srv = mock.MagicMock()
        srv.token_manager = tm
        srv._get_client_ip.return_value = ("127.0.0.1", 1)
        api = TokenAPI(srv)

        create_req = mock.MagicMock()
        create_req.headers = {}
        create_req.json = mock.AsyncMock(
            return_value={"name": "guest", "expires_in": 3600}
        )
        resp = await api.create_token(create_req)
        assert resp.status == 201
        body = json.loads(resp.body)
        assert body["expires_at"]
        tok = body["token"]
        assert tm.validate(tok) is True

        update_req = mock.MagicMock()
        update_req.headers = {}
        update_req.match_info = {"token_id": tok}
        update_req.json = mock.AsyncMock(return_value={"expires_at": None})
        resp = await api.update_token(update_req)
        assert resp.status == 200
        assert "expires_at" not in tm.tokens[tok]
