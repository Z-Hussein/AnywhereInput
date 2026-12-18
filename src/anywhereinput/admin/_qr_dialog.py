"""Scannable QR code dialog for connecting a phone to the server."""

from typing import List

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)


def qr_matrix(data: str) -> List[List[int]]:
    """Return the QR module matrix (without quiet zone) for *data*."""
    import qrcode

    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=1,
        border=0,
    )
    qr.add_data(data)
    qr.make(fit=True)
    return qr.get_matrix()


def qr_image(data: str, scale: int = 8, border: int = 3) -> QImage:
    """Render *data* as a black-on-white QImage QR code."""
    matrix = qr_matrix(data)
    modules = len(matrix)
    size = (modules + 2 * border) * scale
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(Qt.GlobalColor.black)
    for y, row in enumerate(matrix):
        for x, cell in enumerate(row):
            if cell:
                painter.drawRect(
                    (x + border) * scale, (y + border) * scale, scale, scale
                )
    painter.end()
    return image


def qr_pixmap(data: str, display_size: int = 300) -> QPixmap:
    """Render *data* as a scaled QR pixmap (null on failure)."""
    pix: QPixmap = QPixmap.fromImage(qr_image(data))
    if pix.isNull():
        return pix
    return pix.scaled(
        display_size,
        display_size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.FastTransformation,
    )


class ConnectQrDialog(QDialog):
    """Shows a scannable QR code for the server link."""

    def __init__(self, parent, link: str):
        super().__init__(parent)
        self.setWindowTitle("Scan to Connect")
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)

        self.qr_label = QLabel()
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pix: QPixmap = QPixmap()
        try:
            pix = qr_pixmap(link)
        except Exception:
            pass
        if pix.isNull():
            self.qr_label.setText("QR code could not be generated")
        else:
            self.qr_label.setPixmap(pix)
        layout.addWidget(self.qr_label)

        hint = QLabel(
            "Scan with your phone camera to open the client with the token filled in."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.link_input = QLineEdit(link)
        self.link_input.setReadOnly(True)
        layout.addWidget(self.link_input)

        buttons = QHBoxLayout()
        copy_btn = QPushButton("Copy Link")
        copy_btn.clicked.connect(self._copy_link)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(copy_btn)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

    def _copy_link(self) -> None:
        from PyQt6.QtWidgets import QApplication

        app: QApplication | None = QApplication.instance()
        if app is None:
            return
        clipboard = app.clipboard()  # type: ignore[attr-defined]
        if clipboard is not None:
            clipboard.setText(self.link_input.text())
