"""File transfer: token-gated upload and download of shared files.

Files land in one directory (``~/Downloads/AnywhereInput`` by default,
override with ``ANYWHEREINPUT_RECEIVE_DIR``). Names are reduced to a safe
basename, existing files are never overwritten, uploads are capped and
streamed to disk, and downloads can only read from that directory.
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, Tuple

from aiohttp import web

from .._constants import MAX_FILE_BYTES

if TYPE_CHECKING:
    from .server_core import AnywhereInputServer

# Characters that are illegal in a filename on Windows (and path separators).
_FORBIDDEN = set('<>:"/\\|?*')
# Windows reserves these device names - a file called CON cannot be created.
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10)
}
_MAX_NAME = 120
_CHUNK = 64 * 1024


def receive_dir() -> Path:
    """Directory for received files (``ANYWHEREINPUT_RECEIVE_DIR`` or Downloads)."""
    override = os.environ.get("ANYWHEREINPUT_RECEIVE_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Downloads" / "AnywhereInput"


def max_file_bytes() -> int:
    """Per-file cap (``ANYWHEREINPUT_MAX_FILE_MB`` overrides the default)."""
    override = os.environ.get("ANYWHEREINPUT_MAX_FILE_MB")
    if override:
        try:
            return max(1, int(float(override) * 1024 * 1024))
        except ValueError:
            pass
    return MAX_FILE_BYTES


def safe_filename(raw: str) -> str:
    """Reduce an upload name to a safe basename (no dirs, no traversal).

    Keeps Unicode (so Arabic/emoji names survive) but removes control
    characters, path separators and Windows-illegal characters.
    """
    name = str(raw or "").replace("\\", "/").split("/")[-1]
    name = "".join(
        ch for ch in name if ch.isprintable() and ch not in _FORBIDDEN
    ).strip(" .")
    if not name or name in (".", ".."):
        name = f"file-{int(time.time())}"
    stem = name.rpartition(".")[0] or name
    if stem.upper() in _RESERVED:
        name = "_" + name
    if len(name) > _MAX_NAME:
        stem, dot, ext = name.rpartition(".")
        if dot and 0 < len(ext) <= 10:
            name = stem[: _MAX_NAME - len(ext) - 1] + "." + ext
        else:
            name = name[:_MAX_NAME]
    return name


def _create(directory: Path, name: str) -> Tuple[Path, BinaryIO]:
    """Create a new file without ever overwriting ('-1', '-2', ... on clash)."""
    stem, suffix = Path(name).stem, Path(name).suffix
    for i in range(0, 10_000):
        candidate = directory / (name if i == 0 else f"{stem}-{i}{suffix}")
        try:
            return candidate, open(candidate, "xb")
        except FileExistsError:
            continue
    raise FileExistsError(name)


def save_copy(source: Path) -> Path:
    """Copy *source* into the receive directory under a safe, unique name.

    Used by the admin app to share a file from the PC with the devices.
    Returns the stored path.
    """
    directory = receive_dir()
    directory.mkdir(parents=True, exist_ok=True)
    target, fh = _create(directory, safe_filename(source.name))
    try:
        with fh, open(source, "rb") as src:
            shutil.copyfileobj(src, fh)
    except Exception:
        fh.close()
        target.unlink(missing_ok=True)
        raise
    return target


class FileAPI:
    """HTTP handlers for uploading and downloading shared files."""

    def __init__(self, server: "AnywhereInputServer") -> None:
        self._srv = server

    def _authorized(self, request) -> bool:
        return self._srv.http._authorized(request, "files")

    async def upload(self, request):
        """POST /files/upload - multipart file, streamed to disk."""
        if not self._authorized(request):
            return web.json_response({"error": "unauthorized"}, status=401)

        reader = await request.multipart()
        part = await reader.next()
        while part is not None and not getattr(part, "filename", None):
            part = await reader.next()
        if part is None:
            return web.json_response({"error": "no file in request"}, status=400)

        directory = receive_dir()
        directory.mkdir(parents=True, exist_ok=True)
        target, fh = _create(directory, safe_filename(part.filename))

        limit = max_file_bytes()
        total = 0
        try:
            with fh:
                while True:
                    chunk = await part.read_chunk(_CHUNK)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        fh.close()
                        target.unlink(missing_ok=True)
                        return web.json_response(
                            {
                                "error": "file too large",
                                "max_bytes": limit,
                            },
                            status=413,
                        )
                    fh.write(chunk)
        except Exception as e:
            fh.close()
            target.unlink(missing_ok=True)
            return web.json_response({"error": str(e)}, status=500)

        return web.json_response(
            {"ok": True, "file": {"name": target.name, "size": total}}
        )

    async def download(self, request):
        """GET /files/{name} - download a previously shared file."""
        if not self._authorized(request):
            return web.json_response({"error": "unauthorized"}, status=401)

        raw = request.match_info.get("name", "")
        if not raw or safe_filename(raw) != raw:
            return web.json_response({"error": "invalid name"}, status=400)

        directory = receive_dir().resolve()
        try:
            path = (directory / raw).resolve()
            path.relative_to(directory)
        except (OSError, ValueError):
            return web.json_response({"error": "forbidden"}, status=403)
        if not path.is_file():
            return web.json_response({"error": "not found"}, status=404)

        quoted = path.name.replace("\\", "\\\\").replace('"', '\\"')
        return web.FileResponse(
            path,
            headers={
                "Content-Disposition": f'attachment; filename="{quoted}"',
            },
        )

    def register_routes(self, router) -> None:
        router.add_post("/files/upload", self.upload)
        router.add_get("/files/{name}", self.download)
