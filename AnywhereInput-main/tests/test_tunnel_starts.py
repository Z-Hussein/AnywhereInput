"""Tunnel provider start-up tests using fake subprocesses."""

import io
import time
from unittest import mock

import pytest


def _wait_for(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_pinggy_start_parses_url(monkeypatch):
    from anywhereinput.tunnel_manager import PinggyTunnel

    urls = []
    proc = mock.MagicMock()
    proc.stdout = io.StringIO("Welcome to Pinggy\nhttps://abc-123.pinggy-free.link\n")
    monkeypatch.setattr(
        "anywhereinput.tunnel_manager.subprocess.Popen", lambda cmd, **kw: proc
    )

    result = PinggyTunnel().start("127.0.0.1", 8008, urls.append)

    assert result is proc
    assert _wait_for(lambda: bool(urls))
    assert urls == ["https://abc-123.pinggy-free.link"]


def test_cloudflare_start_parses_url(monkeypatch):
    from anywhereinput.tunnel_manager import CloudflareTunnel

    urls = []
    proc = mock.MagicMock()
    proc.poll.return_value = None
    proc.stdout = io.StringIO(
        "2026-01-01 INF |  https://abc-def.trycloudflare.com  |\n"
    )

    with mock.patch.object(
        CloudflareTunnel, "_find_or_download", return_value="cloudflared"
    ), mock.patch.object(
        CloudflareTunnel, "_resolve_binary_path", side_effect=lambda b: b
    ), mock.patch(
        "anywhereinput.tunnel_manager.os.path.isfile", return_value=True
    ), mock.patch(
        "anywhereinput.tunnel_manager.subprocess.Popen", return_value=proc
    ), mock.patch(
        "anywhereinput.tunnel_manager.time.sleep"
    ):
        result = CloudflareTunnel().start("127.0.0.1", 8008, urls.append)

    assert result is proc
    assert _wait_for(lambda: bool(urls))
    assert urls == ["https://abc-def.trycloudflare.com"]


def test_cloudflare_start_reports_immediate_exit(monkeypatch):
    from anywhereinput.tunnel_manager import CloudflareTunnel

    proc = mock.MagicMock()
    proc.poll.return_value = 1  # exited immediately
    proc.returncode = 1
    proc.stdout = io.StringIO("")

    with mock.patch.object(
        CloudflareTunnel, "_find_or_download", return_value="cloudflared"
    ), mock.patch.object(
        CloudflareTunnel, "_resolve_binary_path", side_effect=lambda b: b
    ), mock.patch(
        "anywhereinput.tunnel_manager.os.path.isfile", return_value=True
    ), mock.patch(
        "anywhereinput.tunnel_manager.subprocess.Popen", return_value=proc
    ), mock.patch(
        "anywhereinput.tunnel_manager.time.sleep"
    ):
        with pytest.raises(RuntimeError, match="exited immediately"):
            CloudflareTunnel().start("127.0.0.1", 8008, lambda u: None)


def test_kill_process_group_terminates():
    import platform

    from anywhereinput.tunnel_manager import TunnelManager

    tm = TunnelManager()
    proc = mock.MagicMock()
    proc.pid = 12345
    proc.poll.return_value = None

    if platform.system() == "Windows":
        tm._kill_process_group(proc)
        proc.terminate.assert_called_once()
        proc.wait.assert_called()
    else:
        # The fake pid does not exist, so getpgid must be stubbed or the
        # code correctly falls back to proc.kill().
        with mock.patch(
            "anywhereinput.tunnel_manager.os.getpgid", return_value=12345
        ), mock.patch("anywhereinput.tunnel_manager.os.killpg") as killpg:
            tm._kill_process_group(proc)
        killpg.assert_called_once()


def test_kill_process_group_escalates_on_timeout():
    import subprocess

    from anywhereinput.tunnel_manager import TunnelManager

    tm = TunnelManager()
    proc = mock.MagicMock()
    proc.pid = 12345
    proc.wait.side_effect = subprocess.TimeoutExpired(cmd="x", timeout=3)

    tm._kill_process_group(proc)
    proc.kill.assert_called()
