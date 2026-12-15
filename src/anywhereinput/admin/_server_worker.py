"""ServerProcessWorker - subprocess management."""

import os
import subprocess
import threading
from typing import Optional

from anywhereinput._constants import (
    DEFAULT_PORT,
    DEFAULT_FPS,
    DEFAULT_QUALITY,
    DEFAULT_SCALE,
)
from PyQt6.QtCore import QThread, pyqtSignal

from ._utils import _PROJECT_ROOT


class ServerProcessWorker(QThread):
    """Runs `anywhereinput` server as a subprocess and streams output."""

    log_signal = pyqtSignal(str)  # type: ignore[call-arg]
    status_signal = pyqtSignal(str)  # type: ignore[call-arg]  # "running", "stopped"

    def __init__(
        self,
        port: int = DEFAULT_PORT,
        tunnel: str = "local",
        fps: int = DEFAULT_FPS,
        quality: int = DEFAULT_QUALITY,
        scale: float = DEFAULT_SCALE,
        audio: bool = True,
        audio_rate: int = 48000,
        audio_channels: int = 2,
        audio_device: str | None = None,
        https: bool = False,
    ):
        super().__init__()
        self._port = port
        self._tunnel = tunnel
        self._fps = fps
        self._quality = quality
        self._scale = scale
        self._audio = audio
        self._audio_rate = audio_rate
        self._audio_channels = audio_channels
        self._audio_device = audio_device
        self._https = https
        self._proc: Optional[subprocess.Popen[str]] = None
        self._running = False
        # Set by stop() so a stop arriving before Popen() completes still wins.
        self._stop_requested = False

    def run(self) -> None:
        cmd = [
            "anywhereinput",
            "--tunnel",
            self._tunnel,
            "--host",
            "127.0.0.1",
            "--port",
            str(self._port),
            "--fps",
            str(self._fps),
            "--quality",
            str(self._quality),
            "--scale",
            str(self._scale),
            "--log-level",
            "INFO",
        ]
        if self._audio:
            cmd += [
                "--audio",
                "--audio-rate",
                str(self._audio_rate),
                "--audio-channels",
                str(self._audio_channels),
            ]
            if self._audio_device:
                cmd += ["--audio-device", self._audio_device]
        else:
            cmd.append("--no-audio")
        if self._https:
            cmd.append("--https")
        cmd_str = " ".join(cmd)
        self.log_signal.emit(f"[CMD] {cmd_str}")

        try:
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"

            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=0,
                cwd=str(_PROJECT_ROOT),
                env=env,
            )
        except Exception as e:
            self.log_signal.emit(f"[ERR] Failed to start server: {e}")
            # Keep the UI consistent: otherwise it stays in "Starting" forever.
            self.status_signal.emit("stopped")
            return

        # stop() may have run while we were spawning the process.
        if self._stop_requested:
            self._terminate_proc()
            self.status_signal.emit("stopped")
            return

        self._running = True
        self.status_signal.emit("running")

        def reader():
            try:
                for line in iter(self._proc.stdout.readline, ""):
                    stripped = line.rstrip("\n\r")
                    if stripped:
                        self.log_signal.emit(stripped)
            except (ValueError, OSError):
                # Pipe closed while shutting down - expected.
                pass

        t = threading.Thread(target=reader, daemon=True)
        t.start()

        self._proc.wait()
        self._running = False
        self._close_stdout()
        self.status_signal.emit("stopped")
        self.log_signal.emit("[INFO] Server process exited.")

    def _close_stdout(self) -> None:
        if self._proc and self._proc.stdout:
            try:
                self._proc.stdout.close()
            except Exception:
                pass

    def _terminate_proc(self) -> None:
        proc = self._proc
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
        self._close_stdout()

    def stop(self) -> None:
        self._stop_requested = True
        self._terminate_proc()
        self._running = False

    @property
    def is_running(self) -> bool:
        if self._proc is None:
            return False
        return self._proc.poll() is None
