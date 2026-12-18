"""System audio capture (loopback) for streaming to browser clients.

Captures whatever the host is playing through its speakers and exposes it as
interleaved signed-16-bit little-endian PCM chunks.

Requires the optional ``[audio]`` extra (``soundcard`` + ``numpy``). On
Windows the default speaker's WASAPI loopback is captured; on Linux the
PulseAudio/PipeWire monitor of the default speaker; on macOS there is no
built-in loopback, so a virtual device such as BlackHole must be selected
with ``--audio-device``.
"""

import queue
import threading
from typing import List, Optional

from anywhereinput.logging_config import get_logger

log = get_logger(__name__)


def _load_soundcard():
    """Import soundcard lazily so the server runs without the audio extra."""
    import soundcard  # type: ignore[import-not-found]

    return soundcard


def float_to_s16le(samples) -> bytes:
    """Convert float samples in [-1, 1] to interleaved s16le PCM bytes.

    ``samples`` may be a numpy array (frames x channels) as returned by
    soundcard, a nested list, or a flat sequence of mono samples.
    """
    try:
        import numpy as np
    except ImportError:
        np = None  # type: ignore[assignment]

    if np is not None:
        arr = np.asarray(samples, dtype=np.float32)
        if arr.size == 0:
            return b""
        np.clip(arr, -1.0, 1.0, out=arr)
        return (arr * 32767.0).astype("<i2").tobytes()

    # Pure-python fallback (also used by tests without numpy installed).
    out = bytearray()
    for frame in samples:
        if isinstance(frame, (int, float)):
            frame = (frame,)
        for value in frame:
            v = int(max(-1.0, min(1.0, float(value))) * 32767.0)
            out += v.to_bytes(2, "little", signed=True)
    return bytes(out)


class AudioCapture:
    """Captures system audio on a background thread into a bounded queue."""

    def __init__(
        self,
        enabled: bool = False,
        sample_rate: int = 48000,
        channels: int = 2,
        chunk_ms: int = 40,
        device: Optional[str] = None,
    ) -> None:
        self.enabled = enabled
        self.sample_rate = max(8000, min(192000, int(sample_rate)))
        self.channels = max(1, min(8, int(channels)))
        self.chunk_frames = max(
            1, int(self.sample_rate * max(10, min(500, chunk_ms)) / 1000)
        )
        self.device = device or None
        # ~1 second of buffering; live audio means dropping old chunks is fine.
        self._queue: "queue.Queue[bytes]" = queue.Queue(maxsize=25)
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._error: Optional[str] = None

    # ── Status ───────────────────────────────────────────────────────────

    @property
    def available(self) -> bool:
        """True when audio was requested and the capture backend can load."""
        if not self.enabled:
            return False
        try:
            _load_soundcard()
            return True
        except Exception:
            return False

    @property
    def error(self) -> Optional[str]:
        return self._error

    def bytes_per_second(self) -> int:
        return self.sample_rate * self.channels * 2

    # ── Lifecycle ────────────────────────────────────────────────────────

    def start(self) -> bool:
        """Start the capture thread. Returns True if running."""
        if not self.enabled:
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._running = True
        self._thread = threading.Thread(
            target=self._run, name="audio-capture", daemon=True
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._running = False
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2.0)
        self._thread = None
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def get_chunk(self, timeout: Optional[float] = None) -> Optional[bytes]:
        """Return the next PCM chunk, or None on timeout."""
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None

    # ── Capture ─────────────────────────────────────────────────────────

    def _resolve_device(self, sc):
        """Pick the loopback device (or an explicit user-selected one)."""
        if self.device:
            return sc.get_microphone(id=self.device, include_loopback=True)
        speaker = sc.default_speaker()
        return sc.get_microphone(id=str(speaker.name), include_loopback=True)

    def _run(self) -> None:
        try:
            sc = _load_soundcard()
        except Exception as e:
            self._error = f"soundcard not available: {e}"
            log.warning(
                "[Audio] soundcard is not installed - audio streaming disabled. "
                "Install with: pip install anywhereinput[audio]"
            )
            self._running = False
            return

        try:
            mic = self._resolve_device(sc)
        except Exception as e:
            self._error = f"no loopback device: {e}"
            log.warning("[Audio] Could not find a loopback device: %s", e)
            try:
                names = [str(m) for m in sc.all_microphones(include_loopback=True)]
                log.info("[Audio] Available capture devices: %s", names)
            except Exception:
                pass
            self._running = False
            return

        log.info(
            "[Audio] Capturing from %s @ %d Hz, %d ch",
            mic,
            self.sample_rate,
            self.channels,
        )
        try:
            with mic.recorder(
                samplerate=self.sample_rate,
                channels=self.channels,
                blocksize=self.chunk_frames,
            ) as recorder:
                while self._running:
                    data = recorder.record(numframes=self.chunk_frames)
                    pcm = float_to_s16le(data)
                    if pcm:
                        self._push(pcm)
        except Exception as e:
            self._error = str(e)
            log.warning("[Audio] Capture stopped: %s", e)
        finally:
            self._running = False
            log.info("[Audio] Capture thread exited")

    def _push(self, pcm: bytes) -> None:
        """Enqueue a chunk, dropping the oldest one when full."""
        try:
            self._queue.put_nowait(pcm)
        except queue.Full:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(pcm)
            except queue.Full:
                pass


def list_capture_devices() -> List[str]:
    """Return names of devices usable for audio capture (for diagnostics)."""
    try:
        sc = _load_soundcard()
        return [str(m) for m in sc.all_microphones(include_loopback=True)]
    except Exception as e:
        log.debug("Could not list audio devices: %s", e)
        return []
