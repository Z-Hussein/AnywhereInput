"""Base screen capture backend with shared fault-tolerance logic."""

import io
import logging
import os
import threading
import time
from abc import ABC
from typing import Any, Callable, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import Image, ImageDraw
    import pyautogui  # type: ignore[import-untyped]
else:
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        Image = None  # type: ignore[assignment]
        ImageDraw = None  # type: ignore[assignment]
    try:
        import pyautogui  # type: ignore[import-untyped]
    except ImportError:
        pyautogui = None

try:
    import mss
except ImportError:
    mss = None  # type: ignore[assignment]

from .models import CaptureEngineState, CaptureStats, MonitorInfo
from .utils import _draw_cursor

logger = logging.getLogger(__name__)


class ScreenCaptureBackend(ABC):
    """
    Base class for platform-specific screen capture backends.

    All backends share the full capture implementation:
    - State machine (HEALTHY/DEGRADED/REBUILDING/FAILED/OFFLINE)
    - Auto-rebuild with exponential backoff
    - PIL ImageGrab fallback when primary backend fails
    - Cursor overlay drawing
    - Monitor tracking with auto-switching

    Platform subclasses only override the small coordinate hooks below.
    """

    # Shown in log messages ("Windows ScreenCapture rebuilt OK").
    PLATFORM_NAME = "Screen"

    # Capture resources (set by _build_engine/_teardown)
    _sct: Any
    _sct_thread_id: Optional[int]
    _monitors: List[MonitorInfo]

    # Rebuild thresholds
    MAX_CONSECUTIVE_FAILURES = 3
    REBUILD_BACKOFF_BASE = 0.5  # seconds
    REBUILD_BACKOFF_MAX = 4.0
    BLACK_FRAME_THRESHOLD = 0.95  # % of pixels identical = likely black frame

    _HEADLESS_MODE = os.environ.get("ANYWHEREINPUT_HEADLESS", "").lower() in (
        "1",
        "true",
        "yes",
    )

    def __init__(
        self,
        fps: int = 60,
        quality: int = 95,
        scale: float = 0.9,
        monitor_index: Optional[int] = None,
        on_state_change: Optional[Callable[[CaptureEngineState], None]] = None,
    ) -> None:
        self.fps = max(1, min(120, fps))
        self.quality = max(1, min(95, quality))
        self.scale = max(0.1, min(1.0, scale))
        self.enabled = True
        self._monitor_index = monitor_index
        self._on_state_change = on_state_change

        # Engine state
        self._state = CaptureEngineState.HEALTHY
        self._state_lock = threading.Lock()
        self._stats = CaptureStats()
        self._rebuild_backoff = self.REBUILD_BACKOFF_BASE
        self._last_rebuild_time = 0.0

        # Capture resources
        self._current_monitor = 1
        self._fallback_mode = False
        self._handle_cross_thread_verified = False
        self._pyautogui_lock: Optional[threading.Lock] = None

        # Platform-specific init
        self._build_engine()

    # ─── Platform Hooks (override in subclasses) ────────────────────────

    def _cursor_relative_to(
        self, mon: MonitorInfo, cpx: int, cpy: int
    ) -> tuple[int, int]:
        """Cursor position relative to *mon* in monitor coordinate space."""
        return cpx - mon.left, cpy - mon.top

    def _cursor_for_monitor_match(self, x: int, y: int) -> tuple[int, int]:
        """Normalize pyautogui cursor coordinates before monitor hit-testing."""
        return x, y

    # ─── Engine Lifecycle (shared implementation) ───────────────────────

    def _build_engine(self) -> bool:
        """Build or rebuild the capture pipeline. Return True on success."""
        self.state = CaptureEngineState.REBUILDING
        self._stats.rebuilds_attempted += 1
        try:
            self._teardown()
            # mss >= 10 deprecates the lowercase factory in favor of MSS.
            self._sct = (getattr(mss, "MSS", mss.mss))()
            self._sct_thread_id = threading.get_ident()
            raw_monitors = list(self._sct.monitors)

            # Validate and normalize monitors
            valid = []
            for m in raw_monitors:
                left, top, w, h = (
                    m.get("left"),
                    m.get("top"),
                    m.get("width"),
                    m.get("height"),
                )
                if any(v is None for v in (left, top, w, h)):
                    continue
                if not isinstance(w, (int, float)) or not isinstance(h, (int, float)):
                    continue
                if w <= 0 or h <= 0:
                    continue
                assert (
                    left is not None
                    and top is not None
                    and w is not None
                    and h is not None
                )
                m["left"], m["top"], m["width"], m["height"] = (
                    int(left),
                    int(top),
                    int(w),
                    int(h),
                )
                valid.append(m)

            # Deduplicate
            seen = set()
            unique = []
            for m in valid:
                key = (m["left"], m["top"], m["width"], m["height"])
                if key not in seen and m["width"] >= 100 and m["height"] >= 100:
                    seen.add(key)
                    unique.append(m)

            self._monitors = [
                MonitorInfo(
                    i, m["left"], m["top"], m["width"], m["height"], primary=(i == 1)
                )
                for i, m in enumerate(unique)
                if unique
            ] or [MonitorInfo(0, 0, 0, 1920, 1080, primary=True)]
            self._current_monitor = 1 if len(self._monitors) > 1 else 0

            if not self._validate_engine():
                raise RuntimeError("Engine validation failed")

            self._stats.consecutive_failures = 0
            self._stats.rebuilds_succeeded += 1
            self._rebuild_backoff = self.REBUILD_BACKOFF_BASE
            self._fallback_mode = False
            self._handle_cross_thread_verified = False
            self._sct_thread_id = threading.get_ident()
            self.state = CaptureEngineState.HEALTHY
            logger.info(
                f"{self.PLATFORM_NAME} ScreenCapture rebuilt OK: "
                f"{self.monitor_count} monitor(s)"
            )
            return True
        except Exception as e:
            self._stats.last_error = f"{type(e).__name__}: {e}"
            self._stats.consecutive_failures += 1
            self._rebuild_backoff = min(
                self._rebuild_backoff * 2, self.REBUILD_BACKOFF_MAX
            )
            if self._stats.consecutive_failures >= self.MAX_CONSECUTIVE_FAILURES:
                self.state = CaptureEngineState.FAILED
            else:
                self.state = CaptureEngineState.DEGRADED
            return False

    def _teardown(self) -> None:
        """Release all capture resources."""
        if hasattr(self, "_sct") and self._sct:
            try:
                self._sct.close()
            except Exception as e:
                logger.debug("mss close failed: %s", e)
            self._sct = None
        self._sct_thread_id = None
        self._monitors = []
        self._fallback_mode = False
        self._handle_cross_thread_verified = False

    def _validate_engine(self) -> bool:
        """Run a test capture to verify the engine works."""
        if not self._sct or not self._monitors:
            return False
        try:
            test_mon = (
                self._monitors[1] if len(self._monitors) > 1 else self._monitors[0]
            )
            screenshot = self._sct.grab(
                {
                    "left": test_mon.left,
                    "top": test_mon.top,
                    "width": test_mon.width,
                    "height": test_mon.height,
                }
            )
            raw = getattr(screenshot, "raw", None)
            if raw is not None and len(raw) > 0:
                # Count zeros in-place over a sample - no 4KB copy per frame.
                sample_len = min(4000, len(raw))
                if (
                    raw.count(b"\x00", 0, sample_len) / sample_len
                    > self.BLACK_FRAME_THRESHOLD
                ):
                    logger.warning("Validation detected black frame")
                    return False
            if pyautogui is not None:
                try:
                    if self._pyautogui_lock is not None:
                        with self._pyautogui_lock:
                            pyautogui.position()
                    else:
                        pyautogui.position()
                    return True
                except Exception as e:
                    logger.debug("pyautogui position check failed: %s", e)
                    return False
            return True
        except Exception as e:
            logger.debug(f"Validation failed: {e}")
            return False

    def _capture_frame(self) -> Optional[bytes]:
        """Capture a single frame. Return JPEG bytes or None on failure."""
        if not self._sct:
            return None
        current_tid = threading.get_ident()
        if self._sct_thread_id is None:
            if not self._attempt_rebuild():
                return None
        elif (
            not self._handle_cross_thread_verified
            and self._sct_thread_id != current_tid
        ):
            if not self._attempt_rebuild():
                return None
            if self._sct is None:
                return None

        try:
            mon = self._get_active_monitor()
            if not mon.width or not mon.height:
                logger.warning("Capture target has invalid geometry")
                if not self._attempt_rebuild():
                    return self._fallback_capture()
                return None

            screenshot = self._sct.grab(
                {
                    "left": mon.left,
                    "top": mon.top,
                    "width": mon.width,
                    "height": mon.height,
                }
            )

            raw = screenshot.raw
            sample_len = min(4000, len(raw))
            is_headless = len(raw) < 100000
            if (
                not is_headless
                and sample_len > 0
                and raw.count(b"\x00", 0, sample_len) / sample_len
                > self.BLACK_FRAME_THRESHOLD
            ):
                logger.warning("Post-capture detected black frame")
                self._stats.consecutive_failures += 1
                if self._should_rebuild(RuntimeError("Black frame")):
                    self._attempt_rebuild()
                return None

            img = Image.frombytes(
                "RGB", screenshot.size, screenshot.bgra, "raw", "BGRX"
            )

            try:
                if pyautogui is not None:
                    if self._pyautogui_lock is not None:
                        with self._pyautogui_lock:
                            cpx, cpy = pyautogui.position()
                    else:
                        cpx, cpy = pyautogui.position()
                    rel_x, rel_y = self._cursor_relative_to(mon, cpx, cpy)
                    if 0 <= rel_x < mon.width and 0 <= rel_y < mon.height:
                        draw = ImageDraw.Draw(img)
                        _draw_cursor(draw, rel_x, rel_y)
            except Exception as e:
                logger.debug("cursor drawing failed: %s", e)

            if self.scale != 1.0:
                new_size = (int(img.width * self.scale), int(img.height * self.scale))
                img = img.resize(new_size, Image.Resampling.NEAREST)

            buffer = io.BytesIO()
            img.save(
                buffer,
                format="JPEG",
                quality=self.quality,
                progressive=False,
                subsampling=1,
                optimize=False,
            )
            data = buffer.getvalue()

            self._stats.frames_captured += 1
            now = time.time()
            self._stats.last_success_time = now
            self._record_frame_time(now)
            if self._stats.consecutive_failures > 0:
                self._stats.consecutive_failures = 0
                if self.state != CaptureEngineState.HEALTHY:
                    self.state = CaptureEngineState.HEALTHY
            if self.state == CaptureEngineState.HEALTHY:
                self._handle_cross_thread_verified = True
            return data
        except Exception as e:
            self._stats.frames_failed += 1
            self._stats.consecutive_failures += 1
            self._stats.last_error = f"{type(e).__name__}: {e}"
            logger.warning(f"Capture failed: {e}")
            self._sct = None
            self._sct_thread_id = None
            if self._should_rebuild(e):
                self._attempt_rebuild()
            return None

    def _record_frame_time(self, ts: float) -> float:
        """Delegate real-time FPS tracking to CaptureStats."""
        return self._stats.record_frame_time(ts)

    def _get_active_monitor(self) -> MonitorInfo:
        """Get the monitor to capture from (with auto-tracking)."""
        if self._monitor_index is not None:
            idx = (
                max(1, min(self._monitor_index, len(self._monitors) - 1))
                if self._monitors
                else 1
            )
            return (
                self._monitors[idx]
                if idx < len(self._monitors)
                else MonitorInfo(0, 0, 0, 1920, 1080)
            )

        try:
            if pyautogui is not None:
                if self._pyautogui_lock is not None:
                    with self._pyautogui_lock:
                        cursor_x, cursor_y = pyautogui.position()
                else:
                    cursor_x, cursor_y = pyautogui.position()
            else:
                raise RuntimeError("pyautogui not available")
        except Exception as e:
            logger.debug("pyautogui position failed, using fallback monitor: %s", e)
            if self._monitors and self._current_monitor < len(self._monitors):
                return self._monitors[self._current_monitor]
            return MonitorInfo(0, 0, 0, 1920, 1080)

        cursor_x, cursor_y = self._cursor_for_monitor_match(cursor_x, cursor_y)

        for i, mon in enumerate(self._monitors[1:], start=1):
            if (
                mon.left <= cursor_x < mon.left + mon.width
                and mon.top <= cursor_y < mon.top + mon.height
            ):
                self._current_monitor = i
                return mon

        if len(self._monitors) > 1:
            return self._monitors[1]
        if self._monitors:
            return self._monitors[0]
        return MonitorInfo(0, 0, 0, 1920, 1080)

    def get_monitor_info(self) -> List[MonitorInfo]:
        """Return info about all monitors."""
        if not self._monitors and self.state != CaptureEngineState.REBUILDING:
            self._attempt_rebuild()
        return self._monitors

    def set_monitor(self, index: int = 0) -> bool:
        """Switch to a specific monitor (0 = auto-track)."""
        if index == 0:
            self._monitor_index = None
            return True
        if not self._monitors or len(self._monitors) <= max(1, index):
            if self.state != CaptureEngineState.REBUILDING:
                self._attempt_rebuild()
        if self._monitors and 1 <= index < len(self._monitors):
            self._monitor_index = index
            self._current_monitor = index
            return True
        if (
            self._attempt_rebuild()
            and self._monitors
            and 1 <= index < len(self._monitors)
        ):
            self._monitor_index = index
            self._current_monitor = index
            return True
        return False

    # ─── Properties ──────────────────────────────────────────────────────

    @property
    def state(self) -> CaptureEngineState:
        with self._state_lock:
            return self._state

    @state.setter
    def state(self, value: CaptureEngineState) -> None:
        changed = False
        old = None
        with self._state_lock:
            if self._state != value:
                old = self._state
                self._state = value
                changed = True
        if changed:
            logger.warning(
                f"ScreenCapture state: {old.name if old else 'None'} → {value.name}"
            )
            if self._on_state_change:
                try:
                    self._on_state_change(value)
                except Exception as e:
                    logger.warning("State change callback failed: %s", e)

    @property
    def monitor_count(self) -> int:
        monitors = getattr(self, "_monitors", None)
        if monitors:
            return max(0, len(monitors) - 1)
        return 0

    @property
    def current_monitor_index(self) -> int:
        return self._current_monitor

    @property
    def dimensions(self) -> tuple[int, int]:
        mon = self._get_active_monitor()
        return (mon.width, mon.height)

    @property
    def stats(self) -> CaptureStats:
        return self._stats

    @property
    def fps_estimate(self) -> float:
        """Get real-time FPS estimate from recent capture timestamps.
        Returns 0.0 if no frames captured in the last 5 seconds."""
        fps = self._stats.estimate_fps()
        # If we have a valid estimate, return it rounded
        if fps > 0:
            return round(fps)
        return 0.0

    # ─── Shared Fault-Tolerance Logic ────────────────────────────────────

    def _should_rebuild(self, error: Exception) -> bool:
        """Determine if an error warrants a full rebuild vs. transient retry."""
        error_msg = str(error).lower()
        rebuild_triggers = [
            "display",
            "screen",
            "monitor",
            "resolution",
            "grab",
            "mss",
            "bitmap",
            "gdi",
            "desktop",
            "session",
            "rdp",
            "disconnect",
            "access denied",
            "invalid handle",
            "device",
            "context",
            "dc",
        ]
        for trigger in rebuild_triggers:
            if trigger in error_msg:
                return True

        exception_type = type(error).__name__.lower()
        if any(
            k in exception_type
            for k in (
                "gdi",
                "displayconfig",
                "graphics",
                "pywintypes",
                "windowserror",
                "handle",
                "device not found",
            )
        ):
            return True
        if isinstance(error, OSError) and getattr(error, "winerror", None) in (
            6,
            2450,
            107375,
        ):
            return True
        if self._stats.consecutive_failures >= 2:
            return True
        return False

    def _attempt_rebuild(self) -> bool:
        """Public rebuild entry point with backoff enforcement."""
        now = time.time()
        time_since_last = now - self._last_rebuild_time
        if (
            time_since_last < self._rebuild_backoff
            and self.state != CaptureEngineState.REBUILDING
        ):
            logger.debug(
                f"Rebuild skipped: {self._rebuild_backoff - time_since_last:.1f}s remaining"
            )
            return False
        self._last_rebuild_time = now
        return self._build_engine()

    def force_rebuild(self) -> bool:
        """Force an immediate rebuild, bypassing backoff. Used on client reconnect."""
        self._last_rebuild_time = 0.0
        self._rebuild_backoff = self.REBUILD_BACKOFF_BASE
        return self._build_engine()

    def _fallback_capture(self) -> Optional[bytes]:
        """Use PIL ImageGrab when primary backend is dead. Slower but more resilient."""
        try:
            from PIL import ImageGrab

            mon = self._get_active_monitor()
            bbox = (
                mon.left,
                mon.top,
                mon.left + mon.width,
                mon.top + mon.height,
            )
            img = ImageGrab.grab(bbox=bbox)

            # Overlay cursor - serialized to avoid race with MouseWorker
            try:
                if pyautogui is not None:
                    if self._pyautogui_lock is not None:
                        with self._pyautogui_lock:
                            cpx, cpy = pyautogui.position()
                    else:
                        cpx, cpy = pyautogui.position()
                    rel_x, rel_y = self._cursor_relative_to(mon, cpx, cpy)
                    if 0 <= rel_x < mon.width and 0 <= rel_y < mon.height:
                        draw = ImageDraw.Draw(img)
                        _draw_cursor(draw, rel_x, rel_y)
            except Exception as e:
                logger.debug("fallback cursor draw failed: %s", e)

            if self.scale != 1.0:
                new_size = (int(img.width * self.scale), int(img.height * self.scale))
                img = img.resize(new_size, Image.Resampling.LANCZOS)

            buffer = io.BytesIO()
            img.save(
                buffer,
                format="JPEG",
                quality=max(20, self.quality - 20),
                optimize=False,
            )
            return buffer.getvalue()
        except Exception as e:
            logger.error(f"Fallback capture also failed: {e}")
            return None

    # ─── Main Capture Entry Point ────────────────────────────────────────

    def capture(self) -> Optional[bytes]:
        """Capture screen with full fault tolerance. Returns JPEG bytes or None."""
        if not self.enabled:
            return None

        # If in FAILED state, try periodic rebuild
        if self.state == CaptureEngineState.FAILED:
            if self._attempt_rebuild():
                logger.info("ScreenCapture recovered from FAILED state")
            else:
                return self._fallback_capture()

        # If rebuilding, don't attempt capture
        if self.state == CaptureEngineState.REBUILDING:
            return None

        return self._capture_frame()

    # ─── Lifecycle ───────────────────────────────────────────────────────

    def close(self) -> None:
        """Release all resources."""
        self.enabled = False
        self._teardown()
        self.state = CaptureEngineState.OFFLINE
        logger.info("ScreenCapture engine closed")
