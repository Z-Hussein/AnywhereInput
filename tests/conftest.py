"""Pytest configuration for AnywhereInput - mocks pyautogui/mss/PIL before imports."""
import sys
from pathlib import Path

src = Path(__file__).parent.parent / "src"
if str(src) not in sys.path:
    sys.path.insert(0, str(src))

import types
import importlib.machinery


def _install(name, module):
    """Register *module* in sys.modules with a real spec.

    A bare types.ModuleType has __spec__ = None, and
    importlib.util.find_spec() raises ValueError for such modules. Some
    libraries probe for optional deps that way (qrcode checks find_spec("PIL")),
    so every fake gets a spec.
    """
    module.__spec__ = importlib.machinery.ModuleSpec(name, None)
    sys.modules[name] = module
    return module


# ═══ Mock pyautogui ══════════════════════════════════════════════════════
class _PG:
    FAILSAFE = False
    @staticmethod
    def size(): return (1920, 1080)
    @staticmethod
    def position(): return (960, 540)
    @staticmethod
    def moveTo(*a, **k): pass
    @staticmethod
    def moveRel(*a, **k): pass
    @staticmethod
    def mouseDown(*a, **k): pass
    @staticmethod
    def mouseUp(*a, **k): pass
    @staticmethod
    def click(*a, **k): pass
    @staticmethod
    def scroll(*a, **k): pass
    @staticmethod
    def press(*a, **k): pass
    @staticmethod
    def write(*a, **k): pass
    @staticmethod
    def typewrite(*a, **k): pass
    @staticmethod
    def hotkey(*a, **k): pass

_pg = types.ModuleType('pyautogui')
for _n in dir(_PG):
    if not _n.startswith('_'): setattr(_pg, _n, getattr(_PG, _n))
_install('pyautogui', _pg)

# ═══ Mock PIL / PIL.ImageDraw ════════════════════════════════════════════
class _Img:
    """Minimal fake Pillow Image that writes a JPEG header to file_obj."""
    Resampling = type('R', (), {'NEAREST': 0, 'BILINEAR': 2, 'BICUBIC': 3, 'LANCZOS': 4})

    def __init__(self, w=1920, h=1080):
        self.width, self.height = w, h
        self.size = (w, h)
        self.format = "JPEG"

    @classmethod
    def new(cls, mode, size, color=None):
        """Create a new image - used by headless fallback."""
        w, h = size if isinstance(size, tuple) else (size, size)
        return cls(w, h)

    @classmethod
    def frombytes(cls, mode, size, data, *args, **kwargs):
        return cls(size[0], size[1])

    @staticmethod
    def open(f, *args, **kwargs):
        img = _Img()
        img.format = "JPEG"
        img.size = (1920, 1080)
        return img

    def save(self, file_obj, fmt="JPEG", quality=95, **kw):
        # Write a minimal valid JPEG (FF D8 FF E0 header) to the buffer
        # Make it large enough (>100 bytes) to pass server validation
        h = b'\xff\xd8\xff\xe0' + b'\x00' * 150
        if hasattr(file_obj, 'write'):
            file_obj.write(h)

    def resize(self, size_or_tuple, resampling=None, **kw):
        s = size_or_tuple if isinstance(size_or_tuple, tuple) else (size_or_tuple[0], size_or_tuple[1])
        return _Img(s[0], s[1])
        s = size_or_tuple if isinstance(size_or_tuple, tuple) else (size_or_tuple[0], size_or_tuple[1])
        return _Img(size[0], size[1])

_PIL = types.ModuleType('PIL')
_PIL.__path__ = []  # behave like a package so submodule probes work
_PIL.Image = _Img
_install('PIL', _PIL)

class _ID(types.ModuleType):
    @staticmethod
    def Draw(*a, **k):
        d = types.SimpleNamespace()
        d.line = lambda *a2, **k2: None
        d.ellipse = lambda *a2, **k2: None
        return d
_install('PIL.ImageDraw', _ID('PIL.ImageDraw'))

# ═══ Mock mss ════════════════════════════════════════════════════════════
class _MSS:
    class _Sct:
        # mss always returns a virtual-desktop entry at index 0 (same dims as real monitors),
        # followed by real physical monitors.  The ScreenCapture code skips index 0 via
        # `monitor_count = max(0, len(monitors) - 1)` so we need ≥2 valid entries here.
        # Virtual desktop has combined width; each monitor must have unique (left,top,w,h)
        # to survive the dedup step in _build_engine.
        monitors = [
            {"left": 0, "top": 0, "width": 3840, "height": 1080},   # virtual desktop
            {"left": 0, "top": 0, "width": 1920, "height": 1080},   # monitor 1
        ]
        def grab(self, region=None):
            s = types.SimpleNamespace()
            s.left = 0; s.top = 0; s.width = 1920; s.height = 1080; s.size = (1920, 1080)
            # Generate non-black frame data (simple pattern) to avoid black-frame detection
            # Use a small repeating pattern instead of full gradient for speed
            frame_size = 1920 * 1080 * 4
            # Create pattern: 4 bytes per pixel (BGRA), repeating every 4 pixels
            pattern = bytes([i % 256 for i in range(4)]) * (frame_size // 4)
            s.bgra = pattern
            s.raw = s.bgra
            return s
        def close(self): pass
    @staticmethod
    def mss():
        return _MSS._Sct()
_install('mss', _MSS)

# ═══ Mock screeninfo ═════════════════════════════════════════════════════
class _Mon:
    def __init__(self):
        self.left, self.top = 0, 0
        self.width, self.height = 1920, 1080
        self.index = 0
        self.primary = True
_si = types.ModuleType('screeninfo')
_si.get_monitors = lambda: [_Mon()]
_install('screeninfo', _si)

# ═══ Redirect logging to temp directory during tests ═══════════════════════
import logging
import logging.handlers
import tempfile
import shutil
from unittest.mock import patch
import socket
import pytest

_test_log_dir = None


@pytest.fixture(autouse=True, scope="session")
def _redirect_logging_to_tmpdir():
    """Redirect all file logging to a temp directory so tests don't pollute logs/."""
    global _test_log_dir
    _test_log_dir = tempfile.mkdtemp(prefix="anywhereinput_test_logs_")

    from anywhereinput import logging_config

    original_get_log_dir = logging_config.get_log_dir

    def _test_get_log_dir():
        from pathlib import Path
        return Path(_test_log_dir)

    with patch.object(logging_config, "get_log_dir", _test_get_log_dir):
        # Reset root logger handlers so they point to the temp dir
        root = logging.getLogger()
        for handler in root.handlers[:]:
            if isinstance(handler, logging.handlers.RotatingFileHandler):
                root.removeHandler(handler)
                handler.close()

        # Add fresh file handler pointing to temp dir
        log_path = Path(_test_log_dir) / "anywhereinput.log"
        file_handler = logging.handlers.RotatingFileHandler(
            log_path, maxBytes=10 * 1024 * 1024, backupCount=2, encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)
        fmt = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)

        yield

    # Cleanup: close temp handlers, remove temp dir
    for handler in root.handlers[:]:
        if isinstance(handler, logging.handlers.RotatingFileHandler):
            root.removeHandler(handler)
            handler.close()
    shutil.rmtree(_test_log_dir, ignore_errors=True)
    _test_log_dir = None


# ═══ Fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture
def free_tcp_port():
    """Allocate and return a free TCP port on 127.0.0.1; close it immediately.

    Used by ws_test.py for ephemeral WebSocket server binding.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    sock.close()
    yield port
    # No cleanup needed - port is already released when the socket closed
