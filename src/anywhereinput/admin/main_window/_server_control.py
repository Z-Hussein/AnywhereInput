"""Server start/stop, reconnect, URL copy, browser open."""

import logging

from PyQt6.QtWidgets import QApplication, QMessageBox
from .._utils import server_url
from PyQt6.QtCore import QTimer

log = logging.getLogger("anywhereinput.admin")


def start_server(window) -> None:
    from .._server_worker import ServerProcessWorker
    from .._utils import install_server_ssl_context, set_server_scheme

    params = window.settings_panel.get_params()

    if window._server_thread and window._server_thread.isRunning():
        if window._last_params and window._last_params != params:
            reply = QMessageBox.question(
                window,
                "Restart Server?",
                "Settings have changed. Restart server with new settings?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                stop_server(window)
            else:
                return
        else:
            QMessageBox.warning(window, "Warning", "Server is already running!")
            return

    # Local mode can serve HTTPS (secure context for clipboard / wake lock on
    # a LAN IP). Ask each time and make the admin app use the same scheme.
    https = False
    if params["tunnel"] == "local":
        reply = QMessageBox.question(
            window,
            "HTTPS or HTTP?",
            "Serve HTTPS with a self-signed certificate?\n\n"
            "Needed for clipboard, wake lock and microphone on a LAN IP. "
            "Browsers will warn about the certificate.\n\n"
            "Choose No for plain HTTP.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        https = reply == QMessageBox.StandardButton.Yes
    params["https"] = https
    set_server_scheme(https)
    install_server_ssl_context()

    window._last_params = params.copy()
    window.start_btn.setEnabled(False)
    window.stop_btn.setEnabled(True)
    tunnel = params["tunnel"]
    window.status_bar.set_server_state(
        "recovering",
        message=f"Starting on port {params['port']}",
    )

    if tunnel != "local":
        window.status_bar.set_tunnel_provider(tunnel)
        window.status_bar.set_tunnel_connecting()
    else:
        window.status_bar.set_tunnel_hidden()

    window._server_thread = ServerProcessWorker(
        port=params["port"],
        tunnel=params["tunnel"],
        fps=params["fps"],
        quality=params["quality"],
        scale=params["scale"],
        audio=params.get("audio", True),
        audio_rate=params.get("audio_rate", 48000),
        audio_channels=params.get("audio_channels", 2),
        audio_device=params.get("audio_device"),
        https=https,
    )
    window._server_thread.log_signal.connect(window._on_log)
    window._server_thread.status_signal.connect(window._on_status_changed)
    window._server_thread.start()
    start_auto_refresh(window)
    window.activity_log.log_server_start(params["port"], tunnel)


def stop_server(window) -> None:
    thread = window._server_thread
    if thread is not None and thread.isRunning():
        thread.stop()
        thread.quit()
        if not thread.wait(5000):
            # Dropping the reference to a running QThread makes Qt abort the
            # process ("QThread: Destroyed while thread is still running").
            log.warning("Server thread did not stop within 5s - keeping reference")
            return
        window._server_thread = None

    stop_auto_refresh(window)
    from .._utils import set_server_scheme

    set_server_scheme(False)
    window.status_bar.set_server_state("offline", message="Stopped")
    window.status_bar.set_tunnel_hidden()
    window.status_bar.clear_metrics()
    window._status_indicator.setText("Offline")
    window._status_indicator.setStyleSheet(
        "color: #ef4444; background: transparent; border: none; padding: 0 4px;"
    )
    window._overview_tunnel_lbl.setText("-")
    window._overview_tunnel_lbl.setStyleSheet(
        "color: #64748b; background: transparent; border: none;"
    )
    window.start_btn.setEnabled(True)
    window.stop_btn.setEnabled(False)
    window.url_lbl.setText("-")
    window.copy_url_btn.setEnabled(False)
    window._server_start_time = None
    window._tunnel_url = None
    window.uptime_lbl.setText("-")
    window.dash_clients_lbl.setText("0")
    window.dash_pending_lbl.setText("0")
    window.dash_fps_lbl.setText("-")
    window.dash_bw_lbl.setText("-")
    window.log_text.append("[INFO] Server stopped manually.")
    window.activity_log.log_server_stop()
    window._last_params = None


def reconnect_tunnel(window) -> None:
    """Restart the server to reconnect the tunnel."""
    if window._server_thread and window._server_thread.isRunning():
        stop_server(window)
    start_server(window)


def copy_server_url(window) -> None:
    url = window.url_lbl.text()
    if url and url != "-":
        qapp: QApplication | None = QApplication.instance()
        if qapp is None:
            return
        cb = qapp.clipboard()  # type: ignore[attr-defined]
        if cb is None:
            return
        cb.setText(url)
        window.copy_url_btn.setText("Copied!")
        window.statusBar().showMessage("URL copied to clipboard", 2000)
        QTimer.singleShot(2000, lambda: reset_copy_button(window))


def reset_copy_button(window) -> None:
    window.copy_url_btn.setText("Copy")
    if window._server_thread and window._server_thread.isRunning():
        window.copy_url_btn.setEnabled(True)


def open_in_browser(window) -> None:
    url = window.url_lbl.text()
    if url and url != "-":
        import webbrowser

        webbrowser.open(url)
    else:
        QMessageBox.information(
            window, "No URL", "Server is not running. Start the server first."
        )


def show_qr(window) -> None:
    """Open a scannable QR code for the current server link."""
    from .._qr_dialog import ConnectQrDialog

    url = (getattr(window, "_tunnel_url", None) or window.url_lbl.text() or "").strip()
    if not url or url == "-":
        port = window.settings_panel.get_params()["port"]
        url = server_url(port)
    token = getattr(window, "_session_token", "") or ""
    link = f"{url.rstrip('/')}/?token={token}" if token else url
    ConnectQrDialog(window, link).exec()


def start_auto_refresh(window) -> None:
    """Start periodic auto-refresh of tabs (runs off the GUI thread)."""
    existing = getattr(window, "_auto_refresh_worker", None)
    if existing is not None:
        if existing.isRunning():
            return
        window._auto_refresh_worker = None

    try:
        port = window.settings_panel.get_params()["port"]
    except Exception as e:
        log.warning("Cannot start auto-refresh: %s", e)
        return

    from .._refresh_worker import AutoRefreshWorker

    worker = AutoRefreshWorker(port, parent=window)
    worker.data_ready.connect(lambda payload: on_auto_refresh_data(window, payload))
    worker.start()
    window._auto_refresh_worker = worker


def stop_auto_refresh(window) -> None:
    """Stop periodic auto-refresh."""
    worker = getattr(window, "_auto_refresh_worker", None)
    if worker is None:
        return
    worker.stop()
    if worker.wait(5000):
        window._auto_refresh_worker = None
    else:
        # Never drop the reference to a running QThread - Qt aborts the process.
        log.warning("Auto-refresh worker did not stop in time")


def on_auto_refresh_data(window, payload: dict) -> None:
    """Apply data fetched by the background worker (runs on the GUI thread)."""
    if not (window._server_thread and window._server_thread.isRunning()):
        return

    from ._token_management import apply_tokens
    from ._request_management import apply_requests, apply_requests_error
    from ._client_management import apply_clients, populate_client_cards_error
    from ._metrics import apply_dashboard
    from ._chat_management import render_chat

    clients_payload = payload.get("clients")
    requests_payload = payload.get("requests")
    tokens_payload = payload.get("tokens")
    chat_payload = payload.get("chat")

    if chat_payload is not None:
        render_chat(window, chat_payload.get("messages", []))

    apply_dashboard(window, payload.get("engine"), clients_payload)

    if clients_payload is not None:
        apply_clients(window, clients_payload.get("clients", []))
    else:
        window._current_clients = []
        populate_client_cards_error(window, "server not reachable")

    if requests_payload is not None:
        apply_requests(window, requests_payload.get("requests", []))
    else:
        apply_requests_error(window, "server not reachable")

    apply_tokens(
        window,
        tokens_payload.get("tokens") if tokens_payload is not None else None,
    )


def auto_refresh_tick(window) -> None:
    """Refresh all data tabs and dashboard synchronously (manual/legacy use)."""
    from ._token_management import refresh_tokens
    from ._request_management import refresh_requests
    from ._client_management import refresh_clients
    from ._metrics import update_dashboard

    refresh_tokens(window)
    refresh_requests(window)
    refresh_clients(window)
    update_dashboard(window)
