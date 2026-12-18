"""Windows screen capture backend using mss."""

from ..base import ScreenCaptureBackend
from ..models import MonitorInfo
from ..utils import _windows_dpi_scale


class PyGetWindowScreenCapture(ScreenCaptureBackend):
    """Windows screen capture using mss with pygetwindow for monitor info."""

    PLATFORM_NAME = "Windows"

    def _cursor_relative_to(
        self, mon: MonitorInfo, cpx: int, cpy: int
    ) -> tuple[int, int]:
        # pyautogui returns physical pixels while monitor geometry is DPI-scaled.
        return (
            int((cpx - mon.left) / _windows_dpi_scale),
            int((cpy - mon.top) / _windows_dpi_scale),
        )

    def _cursor_for_monitor_match(self, x: int, y: int) -> tuple[int, int]:
        if _windows_dpi_scale != 1.0:
            return int(x / _windows_dpi_scale), int(y / _windows_dpi_scale)
        return x, y
