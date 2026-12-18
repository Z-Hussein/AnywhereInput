"""Background auto-refresh: fetches dashboard data off the GUI thread."""

import json
import urllib.request as urq
from typing import Optional

from PyQt6.QtCore import QThread, pyqtSignal

from anywhereinput.logging_config import get_logger

from ._utils import server_url

log = get_logger(__name__)

# Endpoint -> read timeout (seconds). Kept short so a hung server can't keep
# a worker busy for long.
_ENDPOINTS = {
    "tokens": ("/api/tokens", 2.0),
    "requests": ("/api/requests", 3.0),
    "clients": ("/api/clients", 2.0),
    "engine": ("/api/engine", 2.0),
    "chat": ("/api/chat", 2.0),
}


def _fetch_json(url: str, timeout: float) -> Optional[dict]:
    """GET *url* and return parsed JSON, or None on any failure."""
    try:
        req = urq.Request(url)
        with urq.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except Exception as e:
        log.debug("Auto-refresh fetch failed for %s: %s", url, e)
        return None


class AutoRefreshWorker(QThread):
    """Periodically fetches server data and emits it to the GUI thread.

    Doing the blocking HTTP calls here keeps the admin UI responsive: the
    worst case used to freeze the GUI for several seconds every tick.
    """

    data_ready = pyqtSignal(dict)  # type: ignore[call-arg]

    def __init__(
        self,
        port: int,
        interval_ms: int = 4000,
        initial_delay_ms: int = 1500,
        parent=None,
    ):
        super().__init__(parent)
        self._port = port
        self._interval_ms = max(500, int(interval_ms))
        self._initial_delay_ms = max(0, int(initial_delay_ms))
        self._stop = False

    def fetch_once(self) -> dict:
        """Fetch every endpoint once. Returns a dict of payloads (None on error)."""
        base = server_url(self._port)
        return {
            key: _fetch_json(base + path, timeout)
            for key, (path, timeout) in _ENDPOINTS.items()
        }

    def run(self) -> None:
        # Small initial delay: the server subprocess may still be starting.
        # Sleep in slices so stop() stays responsive without an event loop.
        waited = 0
        while waited < self._initial_delay_ms and not self._stop:
            self.msleep(100)
            waited += 100
        while not self._stop:
            self.data_ready.emit(self.fetch_once())
            waited = 0
            while waited < self._interval_ms and not self._stop:
                self.msleep(100)
                waited += 100

    def stop(self) -> None:
        self._stop = True
