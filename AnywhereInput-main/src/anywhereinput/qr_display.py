"""Terminal QR code display for quick mobile access."""

import io as _io_mod
import sys as _sys
from anywhereinput.logging_config import get_logger
from anywhereinput._safe_print import safe_print, safe_print_stderr

log = get_logger(__name__)


def _stdout_is_tty() -> bool:
    """QR art only makes sense on an interactive terminal."""
    try:
        return bool(_sys.stdout) and _sys.stdout.isatty()
    except Exception:
        return False


def _console_can_encode(text: str) -> bool:
    """Check whether stdout can represent *text* (legacy codepages can't)."""
    stream = _sys.stdout
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def _render_ascii_fallback(qr) -> str:
    """Render the QR matrix with plain ASCII ('##' = dark, '  ' = light).

    Used when the console codepage cannot represent the Unicode block
    characters - otherwise they are replaced with '?' and the code becomes
    unscannable.
    """
    try:
        matrix = qr.get_matrix()
    except Exception:
        return ""
    lines = []
    for row in matrix:
        lines.append("".join("##" if cell else "  " for cell in row))
    return "\n".join(lines) + "\n"


def display_qr(url: str, token: str) -> None:
    """Display a QR code in the terminal for the given URL.

    The QR encodes the full client link with the token baked in,
    so scanning auto-fills both server and token fields.
    """
    full_link = f"{url}/?token={token}"
    if not _stdout_is_tty():
        # Piped output (admin app log tab, files, CI) mangles the block art
        # beyond recognition - just print the link.
        safe_print(f"URL: {full_link}")
        return
    try:
        qrcode = __import__("qrcode")
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_H,
            box_size=1,
            # Spec quiet zone is 4 modules - a 1-module margin is often
            # unscannable from a phone camera.
            border=4,
        )
        qr.add_data(full_link)
        qr.make(fit=True)

        # Render ASCII art to a string first, then pipe through safe_print.
        # qrcode.print_ascii() writes directly to sys.stdout which bypasses
        # safe_print and can crash on Windows OEM codepages.
        ascii_buf = _io_mod.StringIO()
        # Handle both old qrcode (<9) using `out=` and newer using `target=`.
        import inspect

        sig = inspect.signature(qr.print_ascii)
        param_name = "target" if "target" in sig.parameters else "out"
        qr.print_ascii(**{param_name: ascii_buf}, invert=True)
        qr_text = ascii_buf.getvalue()

        # A legacy console would mangle the block characters into '?'.
        if qr_text and not _console_can_encode(qr_text):
            qr_text = _render_ascii_fallback(qr)

        safe_print()
        safe_print("=" * 50)
        safe_print("SCAN QR CODE TO CONNECT")
        safe_print("=" * 50)
        safe_print()
        safe_print(qr_text, end="")
        safe_print()
        safe_print("=" * 50)
        safe_print(f"URL: {full_link}")
        safe_print("=" * 50)
        safe_print()
    except Exception as e:
        log.error("[QR] Could not display QR code: %s", e)
        safe_print_stderr(f"[QR] Could not display QR code: {e}")
        safe_print(f"URL: {full_link}")


def save_qr_image(url: str, filename: str = "qr_code.png") -> None:
    """Save QR code as image file."""
    try:
        qrcode = __import__("qrcode")
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_H,
            box_size=10,
            border=4,
        )
        qr.add_data(url)
        qr.make(fit=True)

        img = qr.make_image()
        # PIL needs a known extension to pick the encoder.
        if not filename.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp")):
            filename += ".png"
        img.save(filename)
        log.info("[QR] Saved to %s", filename)
    except Exception as e:
        log.error("[QR] Could not save QR image: %s", e)
        safe_print_stderr(f"[QR] Could not save QR image: {e}")
