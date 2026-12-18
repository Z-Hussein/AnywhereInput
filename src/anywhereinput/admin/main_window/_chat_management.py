"""Chat tab: show relayed messages (with sender IP) and post as the PC."""

import html
import json
import urllib.request as urq

from PyQt6.QtWidgets import QMessageBox

from anywhereinput.logging_config import get_logger

from .._utils import server_url

log = get_logger(__name__)


def _format_size(size) -> str:
    try:
        n = float(size)
    except (TypeError, ValueError):
        return "?"
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.1f} KB"
    return f"{int(n)} B"


def open_receive_folder(window) -> None:
    """Open the folder where received files are stored in the file manager."""
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QDesktopServices

    from anywhereinput.server.server_files import receive_dir

    directory = receive_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        QMessageBox.warning(window, "Files", f"Could not create {directory}: {e}")
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))


def render_chat(window, messages) -> None:
    """Append new messages from the ``/api/chat`` payload (called on refresh)."""
    view = getattr(window, "chat_view", None)
    if view is None or not messages:
        return
    last = getattr(window, "_last_chat_seq", 0)
    for m in messages:
        try:
            seq = int(m.get("seq") or 0)
        except (TypeError, ValueError):
            seq = 0
        if seq <= last:
            continue
        last = seq
        sender = html.escape(str(m.get("from") or "guest"))
        ip = html.escape(str(m.get("ip") or "unknown"))
        when = html.escape(str(m.get("timestamp") or "")[11:16])
        if m.get("kind") == "file":
            info = m.get("file") or {}
            label = html.escape(str(info.get("name") or m.get("text") or "file"))
            text = f"📎 {label} ({_format_size(info.get('size'))})"
        else:
            text = html.escape(str(m.get("text") or "")).replace("\n", "<br>")
        view.append(
            f'<span style="color:#64748b">{when}</span> '
            f'<span style="color:#93c5fd;font-weight:bold">{sender}</span> '
            f'<span style="color:#475569">({ip})</span>: {text}'
        )
    window._last_chat_seq = last


def send_file_from_pc(window) -> None:
    """Pick any file on the PC and share it with the connected devices."""
    from PyQt6.QtWidgets import QFileDialog

    path, _filter = QFileDialog.getOpenFileName(
        window, "Send a file to the connected devices"
    )
    if not path:
        return
    port = window.settings_panel.get_params()["port"]
    req = urq.Request(
        server_url(port, "/api/chat"),
        data=json.dumps({"file_path": path}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urq.urlopen(req, timeout=10) as resp:
            resp.read()
    except Exception as e:
        log.warning("File share failed: %s", e)
        QMessageBox.warning(window, "Chat", f"Could not send file: {e}")


def send_chat(window) -> None:
    """POST the input text to ``/api/chat`` (shown as "PC" to every client)."""
    input_widget = getattr(window, "chat_input", None)
    if input_widget is None:
        return
    text = input_widget.text().strip()
    if not text:
        return
    port = window.settings_panel.get_params()["port"]
    req = urq.Request(
        server_url(port, "/api/chat"),
        data=json.dumps({"text": text}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urq.urlopen(req, timeout=3) as resp:
            resp.read()
    except Exception as e:
        log.warning("Chat send failed: %s", e)
        QMessageBox.warning(window, "Chat", f"Could not send message: {e}")
        return
    input_widget.clear()
