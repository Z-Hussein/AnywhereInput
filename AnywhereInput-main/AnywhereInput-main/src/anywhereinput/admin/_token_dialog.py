"""TokenManagerDialog - create/edit token dialog."""

import json
import threading
import urllib.request as urq
from typing import Dict, Optional

from anywhereinput._constants import DEFAULT_PORT
from anywhereinput.logging_config import get_logger
from ._utils import server_url
from PyQt6.QtCore import QMetaObject, Q_ARG, Qt, pyqtSlot
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
)
from PyQt6.QtGui import QFont

log = get_logger(__name__)


class TokenManagerDialog(QDialog):
    """Create / edit a token with IP allowlist and input permissions."""

    def __init__(
        self,
        store,
        port: int = DEFAULT_PORT,
        existing_token: Optional[str] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._port = port
        self._existing = existing_token
        self._cached_data = {}

        if existing_token:
            self._cached_data = self._fetch_existing_data()

        self.setWindowTitle("Token Manager" if not existing_token else "Edit Token")
        self.setFixedWidth(420)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        name_layout = QHBoxLayout()
        name_layout.addWidget(QLabel("Name:"))
        self.name_input = QLineEdit(
            self._cached_data.get("name", "") if self._existing else ""
        )
        name_layout.addWidget(self.name_input)
        layout.addLayout(name_layout)

        perm_group = QGroupBox("Permissions")
        perm_layout = QVBoxLayout(perm_group)
        default_perms = [
            "move",
            "click",
            "scroll",
            "keyboard",
            "screen_toggle",
            "audio",
            "clipboard",
            "chat",
            "files",
        ]
        self.perm_checks: Dict[str, QCheckBox] = {}
        for p in default_perms:
            cb = QCheckBox(p)
            if self._existing and p in self._cached_data.get("permissions", []):
                cb.setChecked(True)
            else:
                cb.setChecked(True)
            self.perm_checks[p] = cb
            perm_layout.addWidget(cb)

        btns = QHBoxLayout()
        btns.addWidget(QPushButton("All", clicked=self._check_all))
        btns.addWidget(QPushButton("None", clicked=self._uncheck_all))
        btns.addStretch()
        perm_layout.addLayout(btns)
        layout.addWidget(perm_group)

        ip_group = QGroupBox("IP Allowlist (leave empty = allow all)")
        ip_layout = QVBoxLayout(ip_group)
        self.ip_input = QTextEdit()
        self.ip_input.setPlaceholderText("192.168.1.0/24\n10.0.0.1")
        if self._existing:
            self.ip_input.setText("\n".join(self._cached_data.get("allowed_ips", [])))
        ip_layout.addWidget(self.ip_input)
        layout.addWidget(ip_group)

        expiry_group = QGroupBox("Expiry")
        expiry_layout = QHBoxLayout(expiry_group)
        self.expiry_spin = QSpinBox()
        self.expiry_spin.setRange(0, 60 * 24 * 365)
        self.expiry_spin.setSpecialValueText("Never")
        self.expiry_spin.setSuffix(" min")
        expiry_layout.addWidget(self.expiry_spin)
        expiry_layout.addStretch()
        layout.addWidget(expiry_group)

        if self._existing and self._cached_data.get("expires_at"):
            from datetime import datetime, timezone

            from anywhereinput.auth import parse_expiry

            expiry = parse_expiry(self._cached_data["expires_at"])
            if expiry is not None:
                remaining = int(
                    (expiry - datetime.now(timezone.utc)).total_seconds() // 60
                )
                self.expiry_spin.setValue(max(0, remaining))

        if self._existing:
            show_box = QGroupBox("Token Value")
            show_layout = QVBoxLayout(show_box)
            self.token_display = QLineEdit(self._existing)
            self.token_display.setReadOnly(True)
            self.token_display.setFont(QFont("Monospace", 9))
            show_layout.addWidget(self.token_display)
            layout.addWidget(show_box)

        if self._existing:
            blocked_group = QGroupBox("Blocked IPs (kicked clients)")
            blocked_layout = QVBoxLayout(blocked_group)
            self.blocked_table = QTableWidget()
            self.blocked_table.setColumnCount(2)
            self.blocked_table.setHorizontalHeaderLabels(["Blocked IP", "Action"])
            self.blocked_table.horizontalHeader().setSectionResizeMode(
                0, QHeaderView.ResizeMode.Stretch
            )
            self.blocked_table.setSelectionBehavior(
                QTableWidget.SelectionBehavior.SelectRows
            )
            self.blocked_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            blocked_layout.addWidget(self.blocked_table)
            blocked_btn_layout = QHBoxLayout()
            refresh_blocked = QPushButton("Refresh", clicked=self._refresh_blocked)
            blocked_btn_layout.addWidget(refresh_blocked)
            blocked_btn_layout.addStretch()
            blocked_layout.addLayout(blocked_btn_layout)
            layout.addWidget(blocked_group)

        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            parent=self,
        )
        btn_box.accepted.connect(self._on_ok)
        btn_box.rejected.connect(self.reject)
        layout.addWidget(btn_box)

    def _check_all(self):
        for cb in self.perm_checks.values():
            cb.setChecked(True)

    def _uncheck_all(self):
        for cb in self.perm_checks.values():
            cb.setChecked(False)

    @pyqtSlot()
    def _refresh_blocked(self):
        """Fetch and display blocked IPs for this token."""
        if not self._existing:
            return
        threading.Thread(target=self._fetch_blocked, daemon=True).start()

    def _fetch_blocked(self):
        try:
            req = urq.Request(
                server_url(self._port, f"/api/tokens/{self._existing}/blocked-ips")
            )
            with urq.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read())
            blocked_ips = data.get("blocked_ips", [])
            QMetaObject.invokeMethod(
                self,
                "_update_blocked_table",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(list, blocked_ips),
            )
        except Exception as e:
            log.error("Error fetching blocked IPs: %s", e)
            QMetaObject.invokeMethod(
                self,
                "_show_blocked_error",
                Qt.ConnectionType.QueuedConnection,
                Q_ARG(str, f"Failed to fetch blocked IPs: {e}"),
            )

    @pyqtSlot(str)
    def _show_blocked_error(self, error_msg):
        QMessageBox.warning(self, "Blocked IPs Error", error_msg)

    @pyqtSlot(list)
    def _update_blocked_table(self, blocked_ips):
        """Update the blocked IPs table - must be called on main thread."""
        self.blocked_table.setRowCount(len(blocked_ips))
        for row, ip in enumerate(blocked_ips):
            ip_item = QTableWidgetItem(ip)
            self.blocked_table.setItem(row, 0, ip_item)

            unblock_btn = QPushButton("Unblock")
            unblock_btn.setFixedWidth(80)
            unblock_btn.clicked.connect(lambda _, i=ip: self._unblock_ip(i))
            self.blocked_table.setCellWidget(row, 1, unblock_btn)

    def _unblock_ip(self, ip):
        """Remove an IP from the token's blocked list."""

        def do_unblock():
            try:
                req = urq.Request(
                    server_url(
                        self._port, f"/api/tokens/{self._existing}/blocked-ips/{ip}"
                    ),
                    method="DELETE",
                )
                with urq.urlopen(req, timeout=5) as resp:
                    json.loads(resp.read())

                # HTTP succeeded - refresh the blocked IPs table on the main thread
                success = QMetaObject.invokeMethod(
                    self,
                    "_refresh_blocked",
                    Qt.ConnectionType.QueuedConnection,
                )
                if not success:
                    log.error("Failed to dispatch _refresh_blocked")
                    QMetaObject.invokeMethod(
                        self,
                        "_show_unblock_error",
                        Qt.ConnectionType.QueuedConnection,
                        Q_ARG(
                            str,
                            f"Failed to refresh blocked IPs list after unblock: {ip}",
                        ),
                    )
            except Exception as e:
                log.error("Error unblocking IP: %s", e)
                QMetaObject.invokeMethod(
                    self,
                    "_show_unblock_error",
                    Qt.ConnectionType.QueuedConnection,
                    Q_ARG(str, f"Failed to unblock IP {ip}: {e}"),
                )

        threading.Thread(target=do_unblock, daemon=True).start()

    @pyqtSlot(str)
    def _show_unblock_error(self, error_msg):
        QMessageBox.warning(self, "Unblock Failed", error_msg)

    def _fetch_existing_data(self) -> dict:
        """Fetch existing token data from server."""
        if not self._existing:
            return {}
        try:
            req = urq.Request(server_url(self._port, "/api/tokens"))
            with urq.urlopen(req, timeout=2) as resp:
                data = json.loads(resp.read())
            for t in data.get("tokens", []):
                if t.get("full_token") == self._existing:
                    return t
        except Exception as e:
            log.debug("Fetch existing token failed: %s", e)
        return {}

    @property
    def _existing_data(self) -> dict:
        return self._cached_data

    def _on_ok(self):
        name = self.name_input.text().strip() or "unnamed"
        perms = [p for p, cb in self.perm_checks.items() if cb.isChecked()]
        allowed_ips = [
            line.strip()
            for line in self.ip_input.toPlainText().splitlines()
            if line.strip()
        ]
        expiry_minutes = self.expiry_spin.value()

        if self._existing:
            try:
                payload = {
                    "name": name,
                    "permissions": perms,
                    "allowed_ips": allowed_ips,
                }
                if expiry_minutes > 0:
                    payload["expires_in"] = expiry_minutes * 60
                elif self._cached_data.get("expires_at"):
                    payload["expires_at"] = None  # clear a previous expiry
                data = json.dumps(payload).encode()
                req = urq.Request(
                    server_url(self._port, f"/api/tokens/{self._existing}"),
                    data=data,
                    headers={"Content-Type": "application/json"},
                    method="PATCH",
                )
                with urq.urlopen(req, timeout=5) as resp:
                    json.loads(resp.read())
            except Exception as e:
                QMessageBox.warning(self, "Error", f"Failed to update token: {e}")
                return
        else:
            try:
                payload = {
                    "name": name,
                    "permissions": perms,
                    "allowed_ips": allowed_ips,
                }
                if expiry_minutes > 0:
                    payload["expires_in"] = expiry_minutes * 60
                data = json.dumps(payload).encode()
                req = urq.Request(
                    server_url(self._port, "/api/tokens"),
                    data=data,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urq.urlopen(req, timeout=5) as resp:
                    result = json.loads(resp.read())

                new_token_val = result.get("token", "")
                QMessageBox.information(
                    self,
                    "New Token Created on Server",
                    f"Token created:\n\n{new_token_val}\n\n"
                    "Copy and save it now - it won't be shown again!",
                )
            except Exception as e:
                QMessageBox.warning(self, "Error", f"Failed to create token: {e}")
                return

        self.accept()
