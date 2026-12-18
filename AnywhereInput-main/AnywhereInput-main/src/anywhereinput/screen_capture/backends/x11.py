"""Linux/X11 screen capture backend using mss."""

from ..base import ScreenCaptureBackend


class X11ScreenCapture(ScreenCaptureBackend):
    """Linux/X11 screen capture using mss (X11 backend)."""

    PLATFORM_NAME = "X11"
