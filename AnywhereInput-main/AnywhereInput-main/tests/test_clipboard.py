"""Tests for clipboard sync: host helpers, message dispatch, size limits."""

import asyncio
from types import SimpleNamespace
from unittest import mock

import pytest

from anywhereinput._constants import MAX_CLIPBOARD_BYTES
from anywhereinput.server import server_messages as sm
from anywhereinput.server.server_messages import MessageHandler


def _make_handler():
    srv = SimpleNamespace(
        _client_tokens={},
        token_manager=SimpleNamespace(tokens={}),
        mouse_worker=mock.MagicMock(),
        screen=mock.MagicMock(),
        broadcast=mock.MagicMock(),
    )
    scheduled = []
    srv.spawn = lambda coro: scheduled.append(asyncio.ensure_future(coro))
    return MessageHandler(srv), srv, scheduled


# ─── Host clipboard helpers ─────────────────────────────────────────────


class TestHostClipboardHelpers:
    def test_read_and_write(self):
        with mock.patch("pyperclip.copy") as copy, mock.patch(
            "pyperclip.paste", return_value="abc"
        ):
            assert sm._write_host_clipboard("hello") is True
            copy.assert_called_once_with("hello")
            assert sm._read_host_clipboard() == "abc"

    def test_failures_are_graceful(self):
        with mock.patch("pyperclip.copy", side_effect=RuntimeError("no clipboard")):
            assert sm._write_host_clipboard("x") is False
        with mock.patch("pyperclip.paste", side_effect=RuntimeError("no clipboard")):
            assert sm._read_host_clipboard() is None


# ─── Message dispatch ───────────────────────────────────────────────────


class TestClipboardDispatch:
    @pytest.mark.asyncio
    async def test_set_dispatch(self):
        handler, _srv, scheduled = _make_handler()
        ws = mock.MagicMock()
        ws.send_json = mock.AsyncMock()
        with mock.patch.object(sm, "_write_host_clipboard", return_value=True) as w:
            handler.handle(ws, {"type": "clipboard_set", "text": "hello"})
            await asyncio.gather(*scheduled)
        w.assert_called_once_with("hello")

    @pytest.mark.asyncio
    async def test_get_dispatch(self):
        handler, _srv, scheduled = _make_handler()
        ws = mock.MagicMock()
        ws.send_json = mock.AsyncMock()
        with mock.patch.object(sm, "_read_host_clipboard", return_value="from-pc"):
            handler.handle(ws, {"type": "clipboard_get"})
            await asyncio.gather(*scheduled)
        ws.send_json.assert_awaited_with({"type": "clipboard", "text": "from-pc"})

    @pytest.mark.asyncio
    async def test_requires_clipboard_permission(self):
        """A token without the clipboard permission must be refused."""
        handler, srv, scheduled = _make_handler()
        ws = mock.MagicMock()
        ws.send_json = mock.AsyncMock()
        srv._client_tokens[ws] = "tok"
        srv.token_manager.tokens["tok"] = {
            "permissions": ["move"],
            "name": "limited",
        }
        with mock.patch.object(sm, "_read_host_clipboard") as reader:
            handler.handle(ws, {"type": "clipboard_get"})
            await asyncio.gather(*scheduled)
        reader.assert_not_called()
        msg = ws.send_json.await_args[0][0]
        assert msg["code"] == "permission_denied"


# ─── Size limits and errors ─────────────────────────────────────────────


class TestClipboardLimits:
    @pytest.mark.asyncio
    async def test_set_too_large(self):
        handler, _srv, _ = _make_handler()
        ws = mock.MagicMock()
        ws.send_json = mock.AsyncMock()
        big = "x" * (MAX_CLIPBOARD_BYTES + 1)
        await handler._set_host_clipboard(ws, big)
        msg = ws.send_json.await_args[0][0]
        assert msg["code"] == "clipboard_too_large"

    @pytest.mark.asyncio
    async def test_set_write_error(self):
        handler, _srv, _ = _make_handler()
        ws = mock.MagicMock()
        ws.send_json = mock.AsyncMock()
        with mock.patch.object(sm, "_write_host_clipboard", return_value=False):
            await handler._set_host_clipboard(ws, "hello")
        msg = ws.send_json.await_args[0][0]
        assert msg["code"] == "clipboard_error"

    @pytest.mark.asyncio
    async def test_get_unreadable(self):
        handler, _srv, _ = _make_handler()
        ws = mock.MagicMock()
        ws.send_json = mock.AsyncMock()
        with mock.patch.object(sm, "_read_host_clipboard", return_value=None):
            await handler._send_host_clipboard(ws)
        msg = ws.send_json.await_args[0][0]
        assert msg["code"] == "clipboard_error"

    @pytest.mark.asyncio
    async def test_get_too_large(self):
        handler, _srv, _ = _make_handler()
        ws = mock.MagicMock()
        ws.send_json = mock.AsyncMock()
        big = "x" * (MAX_CLIPBOARD_BYTES + 1)
        with mock.patch.object(sm, "_read_host_clipboard", return_value=big):
            await handler._send_host_clipboard(ws)
        msg = ws.send_json.await_args[0][0]
        assert msg["code"] == "clipboard_too_large"
