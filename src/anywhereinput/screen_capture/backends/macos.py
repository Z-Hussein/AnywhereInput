"""macOS screen capture backend using mss (CGDisplayStream via mss)."""

from ..base import ScreenCaptureBackend


class QuartzScreenCapture(ScreenCaptureBackend):
    """macOS screen capture using mss (which uses CGDisplayStream)."""

    PLATFORM_NAME = "macOS"
