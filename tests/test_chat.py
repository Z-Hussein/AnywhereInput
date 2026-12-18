"""Tests for device chat: relay, limits, rate limiting and permissions."""

import asyncio
import json
from types import SimpleNamespace
from unittest import mock

import pytest

from anywhereinput._constants import MAX_CHAT_BYTES
from anywhereinput.server.server_chat import ChatAPI, ChatHub
from anywhereinput.server.server_messages import MessageHandler


def _make_handler(tokens=None, client_tokens=None):
    srv = SimpleNamespace(
        _client_tokens=client_tokens or {},
        _client_meta={},
        token_manager=SimpleNamespace(tokens=tokens or {}),
        mouse_worker=mock.MagicMock(),
        screen=mock.MagicMock(),
        broadcast=mock.MagicMock(),
    )
    srv.broadcast.broadcast_to_all = mock.AsyncMock()
    srv.chat_hub = ChatHub(srv)
    scheduled = []
    srv.spawn = lambda coro: scheduled.append(asyncio.ensure_future(coro))
    return MessageHandler(srv), srv, scheduled


def _make_ws():
    ws = mock.MagicMock()
    ws.send_json = mock.AsyncMock()
    return ws


def _last_broadcast(srv) -> dict:
    raw = srv.broadcast.broadcast_to_all.await_args.args[0]
    return json.loads(raw)


class TestChatRelay:
    @pytest.mark.asyncio
    async def test_valid_message_is_broadcast(self):
        handler, srv, scheduled = _make_handler()
        ws = _make_ws()
        srv._client_meta[ws] = {"ip": "10.0.0.5:1234"}
        handler.handle(ws, {"type": "chat_send", "name": "Phone", "text": "hello"})
        await asyncio.gather(*scheduled)

        msg = _last_broadcast(srv)
        assert msg["type"] == "chat_message"
        assert msg["text"] == "hello"
        assert msg["from"] == "Phone"
        assert msg["kind"] == "text"
        assert msg["id"]
        assert msg["timestamp"]

        # The IP is kept server-side only - never sent to other clients.
        assert "ip" not in msg
        history = srv.chat_hub.snapshot()
        assert history[-1]["ip"] == "10.0.0.5"

    @pytest.mark.asyncio
    async def test_name_is_required(self):
        handler, srv, scheduled = _make_handler()
        ws = _make_ws()
        handler.handle(ws, {"type": "chat_send", "text": "hello"})
        await asyncio.gather(*scheduled)
        srv.broadcast.broadcast_to_all.assert_not_awaited()
        msg = ws.send_json.await_args[0][0]
        assert msg["code"] == "chat_name_required"

    @pytest.mark.asyncio
    async def test_name_is_sanitized_and_truncated(self):
        handler, srv, scheduled = _make_handler()
        ws = _make_ws()
        raw_name = "  My\x00 Phone\t" + "x" * 40
        handler.handle(ws, {"type": "chat_send", "name": raw_name, "text": "hi"})
        await asyncio.gather(*scheduled)
        sender = _last_broadcast(srv)["from"]
        assert "\x00" not in sender
        assert len(sender) == MessageHandler.CHAT_NAME_MAX
        assert sender.startswith("My Phone")

    @pytest.mark.asyncio
    async def test_non_string_and_empty_are_ignored(self):
        handler, srv, scheduled = _make_handler()
        ws = _make_ws()
        handler.handle(ws, {"type": "chat_send", "name": "P", "text": 42})
        handler.handle(ws, {"type": "chat_send", "name": "P", "text": "   "})
        handler.handle(ws, {"type": "chat_send", "name": "P"})
        await asyncio.gather(*scheduled)
        srv.broadcast.broadcast_to_all.assert_not_awaited()
        ws.send_json.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_requires_chat_permission(self):
        handler, srv, scheduled = _make_handler(
            tokens={"tok": {"name": "limited", "permissions": ["move"]}},
        )
        ws = _make_ws()
        srv._client_tokens[ws] = "tok"
        handler.handle(ws, {"type": "chat_send", "name": "P", "text": "hello"})
        await asyncio.gather(*scheduled)
        srv.broadcast.broadcast_to_all.assert_not_awaited()
        msg = ws.send_json.await_args[0][0]
        assert msg["code"] == "permission_denied"


class TestChatLimits:
    @pytest.mark.asyncio
    async def test_oversized_message_is_rejected(self):
        handler, srv, _ = _make_handler()
        ws = _make_ws()
        await handler._chat_send(
            ws, {"name": "P", "text": "x" * (MAX_CHAT_BYTES + 1)}
        )
        srv.broadcast.broadcast_to_all.assert_not_awaited()
        msg = ws.send_json.await_args[0][0]
        assert msg["code"] == "chat_too_large"

    @pytest.mark.asyncio
    async def test_multibyte_text_is_capped_in_bytes(self):
        handler, srv, _ = _make_handler()
        ws = _make_ws()
        text = "€" * (MAX_CHAT_BYTES // 3 + 1)  # 3 bytes each
        await handler._chat_send(ws, {"name": "P", "text": text})
        srv.broadcast.broadcast_to_all.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_rate_limited_after_burst(self):
        handler, srv, _ = _make_handler()
        ws = _make_ws()
        for _ in range(MessageHandler.CHAT_RATE_MAX):
            await handler._chat_send(ws, {"name": "P", "text": "hi"})
        await handler._chat_send(ws, {"name": "P", "text": "hi"})
        assert srv.broadcast.broadcast_to_all.await_count == MessageHandler.CHAT_RATE_MAX
        msg = ws.send_json.await_args[0][0]
        assert msg["code"] == "chat_rate_limited"


class TestChatFile:
    @pytest.mark.asyncio
    async def test_announces_existing_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANYWHEREINPUT_RECEIVE_DIR", str(tmp_path))
        (tmp_path / "doc.pdf").write_bytes(b"12345")
        handler, srv, scheduled = _make_handler()
        ws = _make_ws()
        handler.handle(ws, {"type": "chat_file", "name": "P", "file": "doc.pdf"})
        await asyncio.gather(*scheduled)
        msg = _last_broadcast(srv)
        assert msg["kind"] == "file"
        assert msg["file"] == {"name": "doc.pdf", "size": 5}
        assert "ip" not in msg

    @pytest.mark.asyncio
    async def test_rejects_unknown_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANYWHEREINPUT_RECEIVE_DIR", str(tmp_path))
        handler, srv, scheduled = _make_handler()
        ws = _make_ws()
        handler.handle(ws, {"type": "chat_file", "name": "P", "file": "nope.pdf"})
        await asyncio.gather(*scheduled)
        srv.broadcast.broadcast_to_all.assert_not_awaited()
        assert ws.send_json.await_args[0][0]["code"] == "file_not_found"

    @pytest.mark.asyncio
    async def test_rejects_traversal(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANYWHEREINPUT_RECEIVE_DIR", str(tmp_path))
        (tmp_path.parent / "outside.txt").write_bytes(b"x")
        handler, srv, scheduled = _make_handler()
        ws = _make_ws()
        handler.handle(
            ws, {"type": "chat_file", "name": "P", "file": "../outside.txt"}
        )
        await asyncio.gather(*scheduled)
        srv.broadcast.broadcast_to_all.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_name_required(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANYWHEREINPUT_RECEIVE_DIR", str(tmp_path))
        (tmp_path / "doc.pdf").write_bytes(b"1")
        handler, srv, scheduled = _make_handler()
        ws = _make_ws()
        handler.handle(ws, {"type": "chat_file", "file": "doc.pdf"})
        await asyncio.gather(*scheduled)
        srv.broadcast.broadcast_to_all.assert_not_awaited()
        assert ws.send_json.await_args[0][0]["code"] == "chat_name_required"


class TestChatApi:
    @staticmethod
    def _make(remote="127.0.0.1"):
        srv = SimpleNamespace(
            _get_client_ip=lambda req: (remote, 1234),
            broadcast=SimpleNamespace(broadcast_to_all=mock.AsyncMock()),
        )
        srv.chat_hub = ChatHub(srv)
        return ChatAPI(srv), srv

    @staticmethod
    def _request(body=None, query=None, headers=None):
        req = mock.MagicMock()
        req.headers = headers or {}
        req.query = query or {}
        if body is not None:
            req.json = mock.AsyncMock(return_value=body)
        return req

    @pytest.mark.asyncio
    async def test_list_returns_history_with_ip(self):
        api, srv = self._make()
        await srv.chat_hub.publish("Phone", "hi", ip="10.0.0.5")
        resp = await api.list_chat(self._request())
        data = json.loads(resp.text)
        assert data["messages"][0]["text"] == "hi"
        assert data["messages"][0]["ip"] == "10.0.0.5"

    @pytest.mark.asyncio
    async def test_remote_is_rejected(self):
        api, _srv = self._make(remote="203.0.113.5")
        resp = await api.list_chat(self._request())
        assert resp.status == 403

    @pytest.mark.asyncio
    async def test_post_text_as_pc(self):
        api, srv = self._make()
        resp = await api.send_chat(self._request(body={"text": "from pc"}))
        assert resp.status == 200
        assert srv.chat_hub.snapshot()[-1]["from"] == "PC"

    @pytest.mark.asyncio
    async def test_post_file_shares_from_pc(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANYWHEREINPUT_RECEIVE_DIR", str(tmp_path / "inbox"))
        source = tmp_path / "report.pdf"
        source.write_bytes(b"%PDF-data")
        api, srv = self._make()
        resp = await api.send_chat(self._request(body={"file_path": str(source)}))
        assert resp.status == 200
        assert (tmp_path / "inbox" / "report.pdf").read_bytes() == b"%PDF-data"
        last = srv.chat_hub.snapshot()[-1]
        assert last["kind"] == "file"
        assert last["file"]["size"] == 9

    @pytest.mark.asyncio
    async def test_post_missing_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANYWHEREINPUT_RECEIVE_DIR", str(tmp_path))
        api, _srv = self._make()
        resp = await api.send_chat(
            self._request(body={"file_path": str(tmp_path / "nope.txt")})
        )
        assert resp.status == 404


class TestChatHub:
    @pytest.mark.asyncio
    async def test_history_is_bounded(self):
        srv = SimpleNamespace(broadcast=mock.MagicMock())
        srv.broadcast.broadcast_to_all = mock.AsyncMock()
        hub = ChatHub(srv)
        for i in range(250):
            await hub.publish("P", f"m{i}")
        history = hub.snapshot()
        assert len(history) == 200
        assert history[-1]["text"] == "m249"

    @pytest.mark.asyncio
    async def test_snapshot_since(self):
        srv = SimpleNamespace(broadcast=mock.MagicMock())
        srv.broadcast.broadcast_to_all = mock.AsyncMock()
        hub = ChatHub(srv)
        await hub.publish("P", "one")
        last = await hub.publish("P", "two")
        assert [m["text"] for m in hub.snapshot(last["seq"])] == []
        assert [m["text"] for m in hub.snapshot(last["seq"] - 1)] == ["two"]
