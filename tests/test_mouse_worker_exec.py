"""MouseWorker execution tests with a recording pyautogui stand-in."""

import time
from unittest import mock

from anywhereinput import mouse_worker as mw_mod
from anywhereinput.mouse_worker import MouseWorker


def _make_worker(monkeypatch):
    recorder = mock.MagicMock()
    recorder.size.return_value = (1920, 1080)
    recorder.position.return_value = (10, 20)
    monkeypatch.setattr(mw_mod, "pyautogui", recorder)
    # On Linux under Xvfb the worker takes the direct-X11 path and never
    # calls pyautogui for moves - force the pyautogui path for the test.
    monkeypatch.setattr(mw_mod.MouseWorker, "_init_x11", staticmethod(lambda: None))
    return MouseWorker(), recorder


def _wait_for(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_worker_executes_batched_input(monkeypatch):
    worker, rec = _make_worker(monkeypatch)
    worker.start()
    try:
        worker.enqueue({"type": "move_relative", "dx": 10, "dy": -5})
        worker.enqueue({"type": "click", "button": "left", "clicks": 1})
        worker.enqueue({"type": "move_absolute", "x": 100, "y": 200})
        worker.enqueue({"type": "key", "key": "a"})
        worker.enqueue({"type": "type", "text": "hey"})
        worker.enqueue({"type": "hotkey", "keys": ["ctrl", "c"]})

        assert _wait_for(lambda: rec.hotkey.called and rec.moveTo.called)
    finally:
        worker.stop()
        worker.join(timeout=2)

    rec.moveRel.assert_called()
    rec.moveTo.assert_called_with(100, 200, duration=0)
    rec.click.assert_called()
    rec.press.assert_any_call("a")
    rec.hotkey.assert_called_with("ctrl", "c")


def test_worker_releases_stuck_buttons_on_stop(monkeypatch):
    worker, rec = _make_worker(monkeypatch)
    worker.mouse_down_state = {"left": True}
    worker.stop()
    rec.mouseUp.assert_called_with(button="left")


def test_enqueue_drops_oldest_when_full(monkeypatch):
    worker, _rec = _make_worker(monkeypatch)
    overflow = 20
    for i in range(worker.queue.maxsize + overflow):
        worker.enqueue({"type": "key", "key": str(i)})

    assert worker.queue.qsize() == worker.queue.maxsize
    first = worker.queue.get_nowait()
    assert first["key"] == str(overflow)  # oldest entries were dropped


def test_worker_without_pyautogui(monkeypatch):
    monkeypatch.setattr(mw_mod, "pyautogui", None)
    worker = MouseWorker()
    worker.start()
    worker.join(timeout=2)
    assert not worker.is_alive()
    worker.stop()  # must not raise


def test_engine_state_transitions(monkeypatch):
    worker, _rec = _make_worker(monkeypatch)
    assert worker.get_engine_state() == "healthy"

    worker.consecutive_failures = 1
    assert worker.get_engine_state() == "degraded"

    worker.recovering_until = time.monotonic() + 60
    assert worker.get_engine_state() == "recovering"

    worker.consecutive_failures = worker.max_failures_before_offline
    assert worker.get_engine_state() == "offline"

    status = worker.get_engine_status()
    assert status["state"] == "offline"
    assert "consecutive_failures" in status
