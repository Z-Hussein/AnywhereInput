"""Tests for the admin background auto-refresh (offscreen Qt)."""

import os
import sys
import time
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

src = Path(__file__).parent.parent / "src"
if str(src) not in sys.path:
    sys.path.insert(0, str(src))

import pytest

pytest.importorskip("PyQt6")


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def test_worker_emits_payload(qapp):
    from anywhereinput.admin._refresh_worker import AutoRefreshWorker

    payloads = []
    worker = AutoRefreshWorker(1234, interval_ms=60_000, initial_delay_ms=0)
    try:
        with mock.patch(
            "anywhereinput.admin._refresh_worker._fetch_json",
            side_effect=lambda url, timeout: {"url": url},
        ) as fetch:
            worker.data_ready.connect(payloads.append)
            worker.start()

            deadline = time.time() + 5
            while not payloads and time.time() < deadline:
                qapp.processEvents()
                time.sleep(0.01)
    finally:
        worker.stop()
        assert worker.wait(5000)

    assert payloads, "worker never emitted data"
    payload = payloads[0]
    assert set(payload) == {"tokens", "requests", "clients", "engine", "chat"}
    assert payload["engine"] == {"url": "http://127.0.0.1:1234/api/engine"}
    assert fetch.call_count >= 5


def test_worker_fetch_returns_none_on_failure(qapp):
    from anywhereinput.admin._refresh_worker import AutoRefreshWorker

    worker = AutoRefreshWorker(1234)
    with mock.patch(
        "anywhereinput.admin._refresh_worker._fetch_json", return_value=None
    ):
        payload = worker.fetch_once()
    assert payload == {
        "tokens": None,
        "requests": None,
        "clients": None,
        "engine": None,
        "chat": None,
    }


def test_worker_stops_promptly(qapp):
    from anywhereinput.admin._refresh_worker import AutoRefreshWorker

    worker = AutoRefreshWorker(1234, interval_ms=60_000, initial_delay_ms=0)
    with mock.patch(
        "anywhereinput.admin._refresh_worker._fetch_json", return_value=None
    ):
        worker.start()
        time.sleep(0.2)
        worker.stop()
        assert worker.wait(5000) is True


class _FakeThread:
    def __init__(self, running=True):
        self._running = running

    def isRunning(self):
        return self._running


def test_on_auto_refresh_data_dispatches():
    from anywhereinput.admin.main_window import _server_control as sc

    window = mock.MagicMock()
    window._server_thread = _FakeThread(running=True)

    payload = {
        "engine": {"state": "healthy"},
        "clients": {"clients": [{"ip": "1.2.3.4"}]},
        "requests": {"requests": []},
        "tokens": {"tokens": []},
    }
    with mock.patch.object(sc, "on_auto_refresh_data", wraps=sc.on_auto_refresh_data):
        with mock.patch(
            "anywhereinput.admin.main_window._metrics.apply_dashboard"
        ) as apply_dash:
            with mock.patch(
                "anywhereinput.admin.main_window._client_management.apply_clients"
            ) as apply_clients:
                with mock.patch(
                    "anywhereinput.admin.main_window._request_management.apply_requests"
                ) as apply_requests:
                    with mock.patch(
                        "anywhereinput.admin.main_window._token_management.apply_tokens"
                    ) as apply_tokens:
                        sc.on_auto_refresh_data(window, payload)

    apply_dash.assert_called_once()
    apply_clients.assert_called_once_with(window, [{"ip": "1.2.3.4"}])
    apply_requests.assert_called_once_with(window, [])
    apply_tokens.assert_called_once_with(window, [])


def test_on_auto_refresh_data_ignores_stopped_server():
    from anywhereinput.admin.main_window import _server_control as sc

    window = mock.MagicMock()
    window._server_thread = _FakeThread(running=False)

    with mock.patch(
        "anywhereinput.admin.main_window._metrics.apply_dashboard"
    ) as apply_dash:
        sc.on_auto_refresh_data(window, {"engine": {}})
    apply_dash.assert_not_called()


def test_apply_dashboard_updates_labels():
    from anywhereinput.admin.main_window._metrics import apply_dashboard

    window = mock.MagicMock()
    window._server_start_time = None

    apply_dashboard(
        window,
        engine={"state": "healthy", "fps": 60, "bandwidth_bytes_sec": 2 * 1024 * 1024},
        clients={"clients": [{}, {}]},
    )

    window.dash_fps_lbl.setText.assert_called_with("60 fps")
    window.dash_bw_lbl.setText.assert_called_with("2.0 MB/s")
    window.dash_clients_lbl.setText.assert_called_with("2")
    window.status_bar.set_server_state.assert_called_once()


def test_apply_dashboard_failed_fetch_shows_placeholders():
    from anywhereinput.admin.main_window._metrics import apply_dashboard

    window = mock.MagicMock()
    window._server_start_time = None

    apply_dashboard(window, engine=None, clients=None)

    window.dash_fps_lbl.setText.assert_called_with("-")
    window.dash_bw_lbl.setText.assert_called_with("-")
    window.dash_clients_lbl.setText.assert_called_with("?")
