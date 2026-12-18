"""Tests for file sharing: name sanitizing, upload limits, download safety."""

import json
from unittest import mock

import pytest

from anywhereinput.server import server_files
from anywhereinput.server.server_files import FileAPI, safe_filename
from anywhereinput.server.server_http import HTTPHandlers


class _Part:
    def __init__(self, filename, chunks):
        self.filename = filename
        self._chunks = list(chunks)

    async def read_chunk(self, n=8192):
        return self._chunks.pop(0) if self._chunks else b""


class _Reader:
    def __init__(self, parts):
        self._parts = list(parts)

    async def next(self):
        return self._parts.pop(0) if self._parts else None


def _make_server(remote="127.0.0.1", token_ok=True):
    srv = mock.MagicMock()
    srv._get_client_ip.return_value = (remote, 1234)
    srv.token_manager.validate.return_value = token_ok
    srv.http = HTTPHandlers(srv)
    return srv


def _request(parts=None, headers=None, match_info=None):
    req = mock.MagicMock()
    req.headers = headers or {}
    req.query = {}
    req.match_info = match_info or {}
    if parts is not None:
        req.multipart = mock.AsyncMock(return_value=_Reader(parts))
    return req


# ─── Filename sanitizing ────────────────────────────────────────────────


class TestSafeFilename:
    def test_strips_directories_and_traversal(self):
        assert safe_filename("C:\\evil\\..\\secret.txt") == "secret.txt"
        assert safe_filename("../../etc/passwd") == "passwd"

    def test_keeps_normal_names(self):
        assert safe_filename("holiday photo (2).jpg") == "holiday photo (2).jpg"

    def test_strips_windows_illegal_characters(self):
        assert safe_filename("naïve<file>.txt") == "naïvefile.txt"

    def test_keeps_unicode_names(self):
        assert safe_filename("مرحبا.png") == "مرحبا.png"
        assert safe_filename("café ☕.txt") == "café ☕.txt"

    def test_reserved_windows_names_are_prefixed(self):
        assert safe_filename("CON") == "_CON"
        assert safe_filename("nul.txt") == "_nul.txt"

    def test_empty_name_gets_a_fallback(self):
        assert safe_filename("..").startswith("file-")
        assert safe_filename("").startswith("file-")

    def test_long_names_keep_the_extension(self):
        name = safe_filename("a" * 300 + ".pdf")
        assert len(name) <= 120
        assert name.endswith(".pdf")

    def test_max_file_bytes_is_configurable(self, monkeypatch):
        assert server_files.max_file_bytes() == server_files.MAX_FILE_BYTES
        monkeypatch.setenv("ANYWHEREINPUT_MAX_FILE_MB", "2")
        assert server_files.max_file_bytes() == 2 * 1024 * 1024
        monkeypatch.setenv("ANYWHEREINPUT_MAX_FILE_MB", "not-a-number")
        assert server_files.max_file_bytes() == server_files.MAX_FILE_BYTES


# ─── Upload ────────────────────────────────────────────────────────────


class TestUpload:
    @pytest.fixture(autouse=True)
    def _dir(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANYWHEREINPUT_RECEIVE_DIR", str(tmp_path))
        self.dir = tmp_path

    @pytest.mark.asyncio
    async def test_upload_writes_file(self):
        api = FileAPI(_make_server())
        req = _request(parts=[_Part("hello.txt", [b"hello ", b"world"])])
        resp = await api.upload(req)
        assert resp.status == 200
        payload = json.loads(resp.text)
        assert payload["file"] == {"name": "hello.txt", "size": 11}
        assert (self.dir / "hello.txt").read_bytes() == b"hello world"

    @pytest.mark.asyncio
    async def test_upload_never_overwrites(self):
        api = FileAPI(_make_server())
        (self.dir / "x.txt").write_bytes(b"original")
        req = _request(parts=[_Part("x.txt", [b"new"])])
        resp = await api.upload(req)
        assert json.loads(resp.text)["file"]["name"] == "x-1.txt"
        assert (self.dir / "x.txt").read_bytes() == b"original"
        assert (self.dir / "x-1.txt").read_bytes() == b"new"

    @pytest.mark.asyncio
    async def test_upload_enforces_size_cap(self, monkeypatch):
        monkeypatch.setattr(server_files, "MAX_FILE_BYTES", 10)
        api = FileAPI(_make_server())
        req = _request(parts=[_Part("big.bin", [b"123456", b"789012"])])
        resp = await api.upload(req)
        assert resp.status == 413
        assert not any(self.dir.iterdir())  # partial file removed

    @pytest.mark.asyncio
    async def test_upload_requires_token_from_remote(self):
        api = FileAPI(_make_server(remote="203.0.113.5", token_ok=False))
        req = _request(parts=[_Part("a.txt", [b"x"])])
        resp = await api.upload(req)
        assert resp.status == 401

    @pytest.mark.asyncio
    async def test_upload_without_file_part(self):
        api = FileAPI(_make_server())
        resp = await api.upload(_request(parts=[]))
        assert resp.status == 400


# ─── Download ──────────────────────────────────────────────────────────


class TestDownload:
    @pytest.fixture(autouse=True)
    def _dir(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANYWHEREINPUT_RECEIVE_DIR", str(tmp_path))
        self.dir = tmp_path

    @pytest.mark.asyncio
    async def test_download_existing_file(self):
        (self.dir / "doc.pdf").write_bytes(b"%PDF")
        api = FileAPI(_make_server())
        resp = await api.download(_request(match_info={"name": "doc.pdf"}))
        assert resp.status == 200
        assert "attachment" in resp.headers["Content-Disposition"]

    @pytest.mark.asyncio
    async def test_download_rejects_traversal(self):
        (self.dir.parent / "outside.txt").write_bytes(b"secret")
        api = FileAPI(_make_server())
        resp = await api.download(_request(match_info={"name": "../outside.txt"}))
        assert resp.status == 400

    @pytest.mark.asyncio
    async def test_download_missing_file(self):
        api = FileAPI(_make_server())
        resp = await api.download(_request(match_info={"name": "nope.txt"}))
        assert resp.status == 404

    @pytest.mark.asyncio
    async def test_download_requires_token_from_remote(self):
        (self.dir / "doc.pdf").write_bytes(b"%PDF")
        api = FileAPI(_make_server(remote="203.0.113.5", token_ok=False))
        resp = await api.download(_request(match_info={"name": "doc.pdf"}))
        assert resp.status == 401
