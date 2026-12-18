"""Offscreen PyQt6 tests for the admin GUI.

These run against the real MainWindow/dialogs with ``QT_QPA_PLATFORM=offscreen``
and mocked HTTP, so they work headless on every CI OS.
"""

import json
import os
import sys
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

src = Path(__file__).parent.parent / "src"
if str(src) not in sys.path:
    sys.path.insert(0, str(src))

import pytest

pytest.importorskip("PyQt6")


# ─── Fixtures / helpers ──────────────────────────────────────────────────


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _json_response(payload):
    """Mock for urllib.request.urlopen(...) used as a context manager."""
    resp = mock.MagicMock()
    resp.read.return_value = json.dumps(payload).encode()
    cm = mock.MagicMock()
    cm.__enter__ = mock.Mock(return_value=resp)
    cm.__exit__ = mock.Mock(return_value=False)
    return cm


def _patch_urlopen(payload=None, side_effect=None):
    if side_effect is not None:
        return mock.patch("urllib.request.urlopen", side_effect=side_effect)
    return mock.patch("urllib.request.urlopen", return_value=_json_response(payload))


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    from PyQt6.QtCore import QTimer

    import anywhereinput.admin._capture_modes as modes_mod
    import anywhereinput.admin._token_store as token_store_mod
    import anywhereinput.config_loader as config_mod

    # Sandbox all files the GUI would write.
    monkeypatch.setattr(token_store_mod, "_PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(modes_mod, "_MODES_FILE", tmp_path / "capture_modes.json")
    monkeypatch.setattr(
        config_mod, "LOCAL_SETTINGS_YAML", tmp_path / "local_settings.yaml"
    )

    from anywhereinput.admin._main_window import MainWindow

    w = MainWindow()
    for timer in w.findChildren(QTimer):
        timer.stop()
    yield w
    for timer in w.findChildren(QTimer):
        timer.stop()
    w.close()
    w.deleteLater()
    qapp.processEvents()


TOKENS = {
    "tokens": [
        {
            "token": "abc123...",
            "full_token": "abc123full",
            "name": "phone",
            "created": "",
            "permissions": ["move", "audio"],
            "allowed_ips": ["10.0.0.1"],
        },
        {
            "token": "def456...",
            "full_token": "def456full",
            "name": "laptop",
            "created": "",
            "permissions": ["click"],
            "allowed_ips": [],
        },
    ]
}

REQUESTS = {
    "requests": [
        {
            "request_id": "rid1",
            "client_name": "phone",
            "ip": "1.2.3.4",
            "status": "pending",
            "age_seconds": 10,
            "token": None,
            "token_preview": "abc...",
            "created_at": "",
        },
        {
            "request_id": "rid2",
            "client_name": "tablet",
            "ip": "5.6.7.8",
            "status": "approved",
            "age_seconds": 100,
            "token": "tok2",
            "created_at": "",
        },
    ]
}

CLIENTS = {
    "clients": [
        {
            "id": "cid1",
            "ip": "1.2.3.4:555",
            "token": "abc...",
            "full_token": "abc123",
            "connected": True,
        }
    ]
}


# ─── Token tab ─────────────────────────────────────────────────────────


class TestTokenTab:
    def test_refresh_populates_table(self, window):
        with _patch_urlopen(TOKENS):
            window._refresh_tokens()
        table = window.token_table
        assert table.rowCount() == 2
        assert table.item(0, 1).text() == "phone"
        assert table.item(0, 4).text() == "10.0.0.1"
        assert table.item(1, 4).text() == "Allow All"

    def test_refresh_falls_back_to_local_store(self, window):
        window._store.create(name="local-only")
        with _patch_urlopen(side_effect=OSError("server down")):
            window._refresh_tokens()
        names = [
            window.token_table.item(row, 1).text()
            for row in range(window.token_table.rowCount())
        ]
        assert "local-only" in names

    def test_filter_preserves_table(self, window):
        from anywhereinput.admin.main_window._token_management import (
            filter_token_table,
        )

        with _patch_urlopen(TOKENS):
            window._refresh_tokens()
        filter_token_table(window, "phone")
        assert window.token_table.rowCount() == 1
        filter_token_table(window, "")
        assert window.token_table.rowCount() == 2

    def test_checkbox_selection_survives_refresh(self, window):
        from PyQt6.QtCore import Qt

        with _patch_urlopen(TOKENS):
            window._refresh_tokens()
        window.token_table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        with _patch_urlopen(TOKENS):
            window._refresh_tokens()
        assert window.token_table.item(0, 0).checkState() == Qt.CheckState.Checked

    def test_revoke_token(self, window):
        from PyQt6.QtWidgets import QMessageBox

        from anywhereinput.admin.main_window._token_management import revoke_token

        with _patch_urlopen(TOKENS):
            window._refresh_tokens()
        with mock.patch(
            "PyQt6.QtWidgets.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            with _patch_urlopen({"ok": True}):
                revoke_token(window, "abc123full")

    def test_remove_selected_multi(self, window):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QMessageBox

        from anywhereinput.admin.main_window._token_management import (
            remove_selected_multi,
        )

        with _patch_urlopen(TOKENS):
            window._refresh_tokens()
        window.token_table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        with mock.patch(
            "PyQt6.QtWidgets.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            with mock.patch("PyQt6.QtWidgets.QMessageBox.information") as info:
                with _patch_urlopen({"ok": True}):
                    remove_selected_multi(window)
        info.assert_called_once()

    def test_new_edit_duplicate_dialogs(self, window):
        from anywhereinput.admin.main_window import _token_management as tm

        with _patch_urlopen(TOKENS):
            window._refresh_tokens()

        with mock.patch.object(tm, "TokenManagerDialog") as dialog_cls:
            dialog_cls.return_value.exec.return_value = 1
            dialog_cls.return_value.name_input.text.return_value = "new-token"
            # Keep the follow-up refreshes off the network and never open a
            # real modal dialog - either would block the run forever.
            with _patch_urlopen(TOKENS), mock.patch(
                "PyQt6.QtWidgets.QMessageBox.information"
            ), mock.patch("PyQt6.QtWidgets.QMessageBox.warning"):
                tm.new_token(window)
                tm.edit_token_by_row(window, 0)
                tm.duplicate_token(window, 0)
        assert dialog_cls.call_count == 3


# ─── Chat tab ─────────────────────────────────────────────────────────


class TestChatTab:
    def test_render_appends_new_messages_only(self, window):
        from anywhereinput.admin.main_window._chat_management import render_chat

        msgs = [
            {
                "seq": 1,
                "from": "Phone",
                "ip": "10.0.0.5",
                "text": "hi",
                "timestamp": "2026-12-15T10:00:00+00:00",
            },
            {
                "seq": 2,
                "from": "Laptop",
                "ip": "10.0.0.6",
                "text": "yo",
                "timestamp": "2026-12-15T10:01:00+00:00",
            },
        ]
        render_chat(window, msgs)
        text = window.chat_view.toPlainText()
        assert "Phone" in text and "10.0.0.5" in text and "hi" in text
        assert "Laptop" in text and "10.0.0.6" in text
        assert window._last_chat_seq == 2

        # The same payload again must not duplicate anything.
        render_chat(window, msgs)
        assert window.chat_view.toPlainText().count("hi") == 1

    def test_render_file_message_with_size(self, window):
        from anywhereinput.admin.main_window._chat_management import render_chat

        render_chat(
            window,
            [
                {
                    "seq": 1,
                    "from": "Phone",
                    "ip": "10.0.0.5",
                    "kind": "file",
                    "text": "doc.pdf",
                    "file": {"name": "doc.pdf", "size": 2048},
                    "timestamp": "2026-12-15T10:00:00+00:00",
                }
            ],
        )
        text = window.chat_view.toPlainText()
        assert "doc.pdf" in text
        assert "2.0 KB" in text

    def test_open_receive_folder(self, window, tmp_path, monkeypatch):
        from anywhereinput.admin.main_window._chat_management import (
            open_receive_folder,
        )

        monkeypatch.setenv("ANYWHEREINPUT_RECEIVE_DIR", str(tmp_path / "received"))
        with mock.patch("PyQt6.QtGui.QDesktopServices.openUrl") as open_url:
            open_receive_folder(window)
        open_url.assert_called_once()
        opened = open_url.call_args[0][0].toLocalFile()
        # QUrl normalizes to forward slashes on Windows - compare paths.
        from pathlib import Path

        assert Path(opened) == tmp_path / "received"
        assert (tmp_path / "received").is_dir()

    def test_send_file_from_pc(self, window, tmp_path):
        from anywhereinput.admin.main_window._chat_management import (
            send_file_from_pc,
        )

        source = tmp_path / "report.pdf"
        source.write_bytes(b"%PDF")
        with mock.patch(
            "PyQt6.QtWidgets.QFileDialog.getOpenFileName",
            return_value=(str(source), ""),
        ), mock.patch("urllib.request.urlopen") as urlopen:
            urlopen.return_value = _json_response({"ok": True})
            send_file_from_pc(window)
        req = urlopen.call_args[0][0]
        assert req.full_url.endswith("/api/chat")

    def test_send_file_from_pc_cancelled(self, window):
        from anywhereinput.admin.main_window._chat_management import (
            send_file_from_pc,
        )

        with mock.patch(
            "PyQt6.QtWidgets.QFileDialog.getOpenFileName",
            return_value=("", ""),
        ), mock.patch("urllib.request.urlopen") as urlopen:
            send_file_from_pc(window)
        urlopen.assert_not_called()

    def test_send_chat_posts_and_clears(self, window):
        from anywhereinput.admin.main_window._chat_management import send_chat

        window.chat_input.setText("hello")
        with _patch_urlopen({"ok": True}):
            send_chat(window)
        assert window.chat_input.text() == ""

    def test_send_chat_empty_is_noop(self, window):
        from anywhereinput.admin.main_window._chat_management import send_chat

        window.chat_input.setText("   ")
        send_chat(window)  # must not raise or touch the network


# ─── Requests tab ─────────────────────────────────────────────────────


class TestRequestTab:
    def test_refresh_populates_cards(self, window):
        from anywhereinput.admin.main_window._request_management import (
            refresh_requests,
        )

        with _patch_urlopen(REQUESTS):
            refresh_requests(window)
        assert window._pending_count == 1
        assert window.pending_count_lbl.text() == "1"
        assert window.pending_layout.count() >= 2  # card(s) + stretch

    def test_filter_pending(self, window):
        from anywhereinput.admin.main_window._request_management import (
            filter_pending,
            refresh_requests,
        )

        with _patch_urlopen(REQUESTS):
            refresh_requests(window)
        filter_pending(window, "tablet")
        # one matching card + stretch
        assert window.pending_layout.count() == 2
        filter_pending(window, "")

    def test_approve_request_by_id(self, window):
        from anywhereinput.admin.main_window import _request_management as rm

        window._current_requests = REQUESTS["requests"]
        with mock.patch.object(rm, "ApprovalDialog") as dialog_cls:
            dialog_cls.return_value.exec.return_value = 1
            dialog_cls.return_value.get_custom_token.return_value = "manual-tok"
            dialog_cls.return_value.get_permissions.return_value = ["move"]
            with mock.patch("PyQt6.QtWidgets.QMessageBox.information"):
                with _patch_urlopen({"ok": True, "token": "manual-tok"}):
                    rm.approve_request(window, "rid1")

    def test_approve_unknown_request_warns(self, window):
        from anywhereinput.admin.main_window._request_management import (
            approve_request,
        )

        window._current_requests = []
        with mock.patch("PyQt6.QtWidgets.QMessageBox.warning") as warn:
            approve_request(window, "missing")
        warn.assert_called_once()

    def test_decline_request(self, window):
        from PyQt6.QtWidgets import QMessageBox

        from anywhereinput.admin.main_window._request_management import (
            decline_request,
        )

        window._current_requests = REQUESTS["requests"]
        with mock.patch(
            "PyQt6.QtWidgets.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            with _patch_urlopen({"ok": True}):
                decline_request(window, "rid1")


# ─── Clients tab ─────────────────────────────────────────────────────


class TestClientTab:
    def test_refresh_populates(self, window):
        from anywhereinput.admin.main_window._client_management import (
            refresh_clients,
        )

        with _patch_urlopen(CLIENTS):
            refresh_clients(window)
        assert window._current_clients == CLIENTS["clients"]

    def test_refresh_error_shows_message(self, window):
        from anywhereinput.admin.main_window._client_management import (
            refresh_clients,
        )

        with _patch_urlopen(side_effect=OSError("down")):
            refresh_clients(window)
        assert window._current_clients == []

    def test_kick_and_block(self, window):
        from PyQt6.QtWidgets import QMessageBox

        from anywhereinput.admin.main_window._client_management import (
            block_client_ip,
            kick_client,
        )

        client = CLIENTS["clients"][0]
        with mock.patch(
            "PyQt6.QtWidgets.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            with _patch_urlopen(CLIENTS):
                kick_client(window, client)
                block_client_ip(window, client)


# ─── Logs ────────────────────────────────────────────────────────────


class TestLogs:
    def test_log_capture_and_filter(self, window):
        from anywhereinput.admin.main_window._log_management import (
            clear_logs,
            filter_logs,
            on_log,
        )

        on_log(window, "[INFO] hello world")
        on_log(window, "[ERR] boom happened")
        assert len(window._log_lines) == 2
        window.log_filter_input.setText("boom")
        filter_logs(window)
        window.log_filter_input.setText("")
        filter_logs(window)
        clear_logs(window)
        assert window._log_lines == []

    def test_log_buffer_is_capped(self, window):
        from anywhereinput.admin.main_window import _log_management as lm
        from anywhereinput.admin.main_window._log_management import on_log

        for i in range(lm.MAX_LOG_LINES + 50):
            on_log(window, f"line {i}")
        assert len(window._log_lines) == lm.MAX_LOG_LINES

    def test_log_detects_urls_and_token(self, window):
        from anywhereinput.admin.main_window._log_management import on_log

        on_log(window, "  Tunnel URL: https://abc.trycloudflare.com")
        assert window._tunnel_url == "https://abc.trycloudflare.com"
        on_log(window, "  Token: session-token-xyz")
        assert window._session_token == "session-token-xyz"

    def test_export_logs(self, window, tmp_path):
        from anywhereinput.admin.main_window._log_management import (
            export_logs,
            on_log,
        )

        on_log(window, "export me")
        target = tmp_path / "logs.txt"
        with mock.patch(
            "PyQt6.QtWidgets.QFileDialog.getSaveFileName",
            return_value=(str(target), ""),
        ):
            with mock.patch("PyQt6.QtWidgets.QMessageBox.information"):
                export_logs(window)
        assert "export me" in target.read_text(encoding="utf-8")


# ─── Dashboard / status ──────────────────────────────────────────────


class TestDashboard:
    def test_status_changed_running_then_stopped(self, window):
        from anywhereinput.admin.main_window._metrics import on_status_changed

        on_status_changed(window, "running")
        assert window._server_start_time is not None
        on_status_changed(window, "stopped")
        assert window._server_start_time is None

    def test_update_dashboard(self, window):
        from anywhereinput.admin.main_window._metrics import update_dashboard

        window._server_thread = mock.MagicMock()
        window._server_thread.isRunning.return_value = True
        engine = {"state": "healthy", "fps": 30, "bandwidth_bytes_sec": 2 * 1024 * 1024}
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=[
                _json_response(engine),
                _json_response(CLIENTS),
            ],
        ):
            update_dashboard(window)
        assert window.dash_fps_lbl.text() == "30 fps"
        assert window.dash_clients_lbl.text() == "1"
        assert window.dash_bw_lbl.text() == "2.0 MB/s"


# ─── Server control ──────────────────────────────────────────────────


class TestServerControl:
    def test_copy_server_url(self, window):
        from anywhereinput.admin.main_window._server_control import copy_server_url

        window.url_lbl.setText("http://127.0.0.1:8008")
        copy_server_url(window)
        assert window.copy_url_btn.text() == "Copied!"

    def test_open_in_browser(self, window):
        from anywhereinput.admin.main_window._server_control import open_in_browser

        window.url_lbl.setText("http://127.0.0.1:8008")
        with mock.patch("webbrowser.open") as opener:
            open_in_browser(window)
        opener.assert_called_once_with("http://127.0.0.1:8008")

    def test_show_qr(self, window):
        from anywhereinput.admin.main_window._server_control import show_qr

        window._tunnel_url = "https://abc.trycloudflare.com"
        with mock.patch(
            "anywhereinput.admin._qr_dialog.ConnectQrDialog.exec"
        ) as exec_qr:
            show_qr(window)
        exec_qr.assert_called_once()

    def test_start_stop_server(self, window):
        from PyQt6.QtWidgets import QMessageBox

        from anywhereinput.admin.main_window import _server_control as sc

        with mock.patch.object(sc, "start_auto_refresh"), mock.patch.object(
            sc, "stop_auto_refresh"
        ), mock.patch(
            "anywhereinput.admin._server_worker.ServerProcessWorker"
        ) as worker_cls, mock.patch(
            "PyQt6.QtWidgets.QMessageBox.question",
            return_value=QMessageBox.StandardButton.No,
        ):
            worker = worker_cls.return_value
            worker.isRunning.return_value = True
            sc.start_server(window)
            worker.start.assert_called_once()
            sc.stop_server(window)
            worker.stop.assert_called_once()
        assert window._server_thread is None

    def test_start_server_https_choice(self, window):
        from PyQt6.QtWidgets import QMessageBox

        from anywhereinput.admin._utils import server_url, set_server_scheme
        from anywhereinput.admin.main_window import _server_control as sc

        params = {
            "port": 8008,
            "tunnel": "local",
            "fps": 120,
            "quality": 40,
            "scale": 0.7,
            "audio": True,
            "audio_rate": 48000,
            "audio_channels": 2,
            "audio_device": None,
        }
        try:
            with mock.patch.object(sc, "start_auto_refresh"), mock.patch(
                "anywhereinput.admin._server_worker.ServerProcessWorker"
            ) as worker_cls, mock.patch(
                "PyQt6.QtWidgets.QMessageBox.question",
                return_value=QMessageBox.StandardButton.Yes,
            ), mock.patch.object(
                window.settings_panel, "get_params", return_value=params
            ):
                worker_cls.return_value.isRunning.return_value = False
                sc.start_server(window)
                assert worker_cls.call_args.kwargs["https"] is True
            assert server_url(8008).startswith("https://")
        finally:
            set_server_scheme(False)
            window._server_thread = None


# ─── Settings panel ─────────────────────────────────────────────────


class TestSettingsPanel:
    def test_params_include_audio(self, window):
        params = window.settings_panel.get_params()
        assert {
            "port",
            "fps",
            "quality",
            "scale",
            "tunnel",
            "audio",
            "audio_rate",
            "audio_channels",
            "audio_device",
        } <= set(params)

    def test_changes_persist_to_local_settings(self, window, tmp_path):
        window.settings_panel.port_spin.setValue(9999)
        text = (tmp_path / "local_settings.yaml").read_text(encoding="utf-8")
        assert "9999" in text

    def test_save_and_delete_capture_mode(self, window):
        panel = window.settings_panel
        with mock.patch(
            "PyQt6.QtWidgets.QInputDialog.getText", return_value=("MyMode", True)
        ):
            panel._on_save_mode()
        assert panel._mode_mgr.get("MyMode") is not None

        from PyQt6.QtWidgets import QMessageBox

        idx = panel.mode_combo.findData("MyMode")
        panel.mode_combo.setCurrentIndex(idx)
        with mock.patch(
            "PyQt6.QtWidgets.QMessageBox.question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            panel._on_delete_mode()
        assert panel._mode_mgr.get("MyMode") is None


# ─── Dialogs ────────────────────────────────────────────────────────


class TestDialogs:
    def test_token_dialog_create(self, qapp, tmp_path):
        from anywhereinput.admin._token_dialog import TokenManagerDialog
        from anywhereinput.admin._token_store import TokenStore

        store = TokenStore(path=str(tmp_path / "tokens.json"))
        dialog = TokenManagerDialog(store, port=8008)
        dialog.name_input.setText("from-dialog")
        dialog.expiry_spin.setValue(30)  # minutes
        with _patch_urlopen({"token": "new-token-value"}) as urlopen_mock:
            with mock.patch("PyQt6.QtWidgets.QMessageBox.information"):
                dialog._on_ok()
        assert dialog.result() == 1
        request = urlopen_mock.call_args[0][0]
        assert b'"expires_in": 1800' in request.data

    def test_approval_dialog(self, qapp):
        from anywhereinput.admin._approval_dialog import ApprovalDialog

        dialog = ApprovalDialog(None, "phone", 8008, "rid1", "auto-token")
        dialog._on_ok()
        assert dialog.get_permissions() is not None


# ─── Main window extras ─────────────────────────────────────────────


class TestMainWindowExtras:
    def test_filter_slots(self, window):
        window._filter_pending("x")
        window._filter_logs()
        window._clear_logs()
        window._filter_clients("x")

    def test_show_info_dialog_opens_once(self, window):
        window._show_info()
        first = window._info_dialog
        assert first is not None
        window._show_info()  # reuses the existing dialog
        assert window._info_dialog is first
