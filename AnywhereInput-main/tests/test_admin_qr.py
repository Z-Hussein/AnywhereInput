"""Tests for the admin QR dialog image rendering (offscreen Qt)."""

import os
import sys
from pathlib import Path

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


def test_qr_matrix_is_square_with_dark_finder(qapp):
    from anywhereinput.admin._qr_dialog import qr_matrix

    matrix = qr_matrix("https://example.com/?token=abc")
    assert len(matrix) > 20
    assert all(len(row) == len(matrix) for row in matrix)
    assert matrix[0][0] == 1  # finder pattern corner is dark


def test_qr_image_dimensions_and_quiet_zone(qapp):
    from anywhereinput.admin._qr_dialog import qr_image, qr_matrix

    scale, border = 4, 2
    img = qr_image("hello", scale=scale, border=border)
    assert not img.isNull()
    expected = (len(qr_matrix("hello")) + 2 * border) * scale
    assert img.width() == expected
    assert img.height() == expected
    # Quiet zone must be white.
    assert img.pixelColor(0, 0).name() == "#ffffff"


def test_connect_qr_dialog_builds(qapp):
    from anywhereinput.admin._qr_dialog import ConnectQrDialog

    dlg = ConnectQrDialog(None, "http://127.0.0.1:8008/?token=t")
    assert dlg.windowTitle() == "Scan to Connect"
    assert dlg.link_input.text().endswith("token=t")
    assert not dlg.qr_label.pixmap().isNull()
