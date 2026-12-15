"""Dashboard, status changes, auto-refresh."""

import json
import logging

from .._utils import server_url
import time as _time

log = logging.getLogger("anywhereinput.admin")


def format_uptime(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    return f"{hours}h {minutes}m"


def on_status_changed(window, status: str) -> None:
    # Ignore stale signals from a worker that was already replaced (e.g. the
    # old worker's queued "stopped" arriving after a restart).
    try:
        sender = window.sender()
    except Exception:
        sender = None
    current = getattr(window, "_server_thread", None)
    if sender is not None and current is not None and sender is not current:
        return

    if status == "running":
        window.status_bar.set_server_state("healthy")
        window._status_indicator.setText("Running")
        window._status_indicator.setStyleSheet(
            "color: #22c55e; background: transparent; border: none; padding: 0 4px;"
        )
        window.start_btn.setEnabled(False)
        window.stop_btn.setEnabled(True)
        window._server_start_time = _time.time()
        window.copy_url_btn.setEnabled(True)
        # Update overview tunnel card
        if hasattr(window, "_overview_tunnel_lbl") and window._tunnel_url:
            window._overview_tunnel_lbl.setText(window._tunnel_url)
    elif status == "stopped":
        # The process exited on its own (crash/quit): stop polling and drop the
        # finished thread. Keep the reference until it has really finished -
        # destroying a running QThread aborts the process.
        if current is not None and current.wait(500):
            window._server_thread = None
            window._last_params = None
        from ._server_control import stop_auto_refresh

        stop_auto_refresh(window)
        window.status_bar.set_server_state("offline", message="Process exited")
        window.status_bar.set_tunnel_disconnected("Offline")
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
        window._server_start_time = None
        window._tunnel_url = None
        window.url_lbl.setText("-")
        window.copy_url_btn.setEnabled(False)
        window.uptime_lbl.setText("-")
        window.dash_clients_lbl.setText("0")
        window.dash_pending_lbl.setText("0")
        window.dash_fps_lbl.setText("-")
        window.dash_bw_lbl.setText("-")


def apply_dashboard(window, engine=None, clients=None) -> None:
    """Update dashboard widgets from already-fetched payloads.

    Args:
        engine: Parsed ``/api/engine`` response, or None if the fetch failed.
        clients: Parsed ``/api/clients`` response, or None if the fetch failed.
    """
    if engine is not None:
        state = (engine.get("state") or "unknown").lower()
        window.status_bar.set_server_state(state, message=engine.get("message") or "")

        # FPS: try top-level "fps" first (real-time estimate), then fall back
        fps = engine.get("fps")
        if fps is None:
            fps = (engine.get("screen_engine") or {}).get("fps")
        window.status_bar.set_fps(fps)
        if fps is not None and fps > 0:
            window.dash_fps_lbl.setText(f"{fps} fps")
        else:
            window.dash_fps_lbl.setText("-")

        bandwidth = engine.get("bandwidth_bytes_sec")
        if bandwidth is not None:
            mb = bandwidth / (1024 * 1024)
            window.dash_bw_lbl.setText(f"{mb:.1f} MB/s")
        else:
            window.dash_bw_lbl.setText("-")
    else:
        window.dash_fps_lbl.setText("-")
        window.dash_bw_lbl.setText("-")

    if clients is not None:
        count = len(clients.get("clients", []))
        window.status_bar.set_clients(count)
        window.dash_clients_lbl.setText(str(count))
    else:
        window.dash_clients_lbl.setText("?")

    # Pending requests count comes from the request refresh.
    window.dash_pending_lbl.setText(str(window._pending_count))

    # Uptime
    if window._server_start_time:
        elapsed = _time.time() - window._server_start_time
        window.status_bar.set_uptime(elapsed)
        window.uptime_lbl.setText(format_uptime(elapsed))


def update_dashboard(window) -> None:
    """Fetch engine + client data and update dashboard labels (synchronous)."""
    if not (window._server_thread and window._server_thread.isRunning()):
        return
    try:
        import urllib.request as urq

        port = window.settings_panel.get_params()["port"]

        engine = None
        clients = None
        try:
            eng_req = urq.Request(server_url(port, "/api/engine"))
            with urq.urlopen(eng_req, timeout=2) as resp:
                engine = json.loads(resp.read())
        except Exception:
            engine = None
        try:
            cli_req = urq.Request(server_url(port, "/api/clients"))
            with urq.urlopen(cli_req, timeout=2) as resp:
                clients = json.loads(resp.read())
        except Exception:
            clients = None

        apply_dashboard(window, engine, clients)
    except Exception:
        window.status_bar.set_server_state("error", message="Connection lost")
