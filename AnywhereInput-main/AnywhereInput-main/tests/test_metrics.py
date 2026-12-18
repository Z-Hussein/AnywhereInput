"""Tests for the Prometheus /metrics endpoint."""

from types import SimpleNamespace
from unittest import mock

import pytest

from anywhereinput.screen_capture import CaptureEngineState
from anywhereinput.server.server_http import HTTPHandlers
from anywhereinput.server.server_metrics import format_metrics, format_metrics_html


def _make_server(state=CaptureEngineState.HEALTHY):
    screen = SimpleNamespace(
        enabled=True,
        fps=120,
        fps_estimate=57,
        quality=32,
        state=state,
        _stats=SimpleNamespace(frames_captured=1234, frames_failed=7),
    )
    return SimpleNamespace(
        _start_time=1000.0,
        clients={"a", "b"},
        token_manager=SimpleNamespace(tokens={"secret-token": {}}),
        screen=screen,
        broadcast=SimpleNamespace(get_bandwidth_bytes_per_sec=lambda: 2048.0),
        audio=SimpleNamespace(available=True),
        _adaptive_skip_ratio=1,
    )


def _make_request(remote="127.0.0.1", headers=None, query=None):
    req = mock.MagicMock()
    req.remote = remote
    req.headers = headers or {}
    req.query = query or {}
    return req


class TestFormatMetrics:
    def test_exposes_operational_values(self):
        text = format_metrics(_make_server())
        assert "anywhereinput_up 1" in text
        assert "anywhereinput_clients 2" in text
        assert "anywhereinput_tokens 1" in text
        assert "anywhereinput_fps 57" in text
        assert "anywhereinput_target_fps 120" in text
        assert "anywhereinput_jpeg_quality 32" in text
        assert "anywhereinput_adaptive_skip_ratio 1" in text
        assert "anywhereinput_bandwidth_bytes_per_second 2048" in text
        assert "anywhereinput_frames_captured_total 1234" in text
        assert "anywhereinput_frames_failed_total 7" in text
        assert "anywhereinput_audio_available 1" in text
        assert "# TYPE anywhereinput_up gauge" in text
        assert "# TYPE anywhereinput_frames_captured_total counter" in text

    def test_screen_state_label(self):
        text = format_metrics(_make_server(CaptureEngineState.DEGRADED))
        assert 'anywhereinput_screen_state{state="degraded"} 1' in text

    def test_never_exposes_secrets(self):
        text = format_metrics(_make_server())
        assert "secret-token" not in text

    def test_survives_missing_attributes(self):
        # Metrics are best-effort - a bare server object must not raise.
        text = format_metrics(SimpleNamespace())
        assert "anywhereinput_up 1" in text
        assert "anywhereinput_clients 0" in text

    def test_bandwidth_errors_are_swallowed(self):
        srv = _make_server()

        def boom():
            raise RuntimeError("nope")

        srv.broadcast = SimpleNamespace(get_bandwidth_bytes_per_sec=boom)
        assert "anywhereinput_bandwidth_bytes_per_second 0" in format_metrics(srv)

    def test_text_output_is_grouped(self):
        text = format_metrics(_make_server())
        for group in ("# Server", "# Screen capture", "# Network", "# Audio"):
            assert group in text

    def test_html_dashboard_is_readable(self):
        page = format_metrics_html(_make_server())
        assert page.startswith("<!doctype html>")
        assert 'http-equiv="refresh"' in page
        # Plain-language cards, not metric names.
        for title in ("Status", "Devices connected", "Screen sharing", "Access keys"):
            assert f"<h2>{title}</h2>" in page
        assert "Online" in page
        assert "57 fps" in page
        # Raw names stay available in the technical details section.
        assert "anywhereinput_fps" in page
        assert "Technical details" in page

    def test_html_shows_state_in_plain_words(self):
        page = format_metrics_html(_make_server(CaptureEngineState.DEGRADED))
        assert "Slow connection - quality reduced" in page
        assert ">Degraded</span>" in page
        assert "#f59e0b" in page  # warning color for degraded

    def test_html_never_exposes_secrets(self):
        assert "secret-token" not in format_metrics_html(_make_server())


class TestMetricsEndpoint:
    def _handler(self, remote):
        srv = _make_server()
        srv._get_client_ip = mock.Mock(return_value=(remote, 1234))
        srv.token_manager.validate = mock.Mock(return_value=True)
        return HTTPHandlers(srv), srv

    @pytest.mark.asyncio
    async def test_loopback_allowed_without_token(self):
        handler, srv = self._handler("127.0.0.1")
        resp = await handler.metrics(_make_request())
        assert resp.status == 200
        assert "anywhereinput_up 1" in resp.text
        assert resp.headers["Content-Type"].startswith("text/plain")
        srv.token_manager.validate.assert_not_called()

    @pytest.mark.asyncio
    async def test_remote_without_token_is_401(self):
        handler, srv = self._handler("203.0.113.5")
        srv.token_manager.validate.return_value = False
        resp = await handler.metrics(_make_request())
        assert resp.status == 401

    @pytest.mark.asyncio
    async def test_remote_with_token(self):
        handler, srv = self._handler("203.0.113.5")
        resp = await handler.metrics(
            _make_request(headers={"Authorization": "Bearer t0k"})
        )
        assert resp.status == 200
        srv.token_manager.validate.assert_called_once_with(
            "t0k", permission=None, client_ip="203.0.113.5"
        )

    @pytest.mark.asyncio
    async def test_browser_gets_html_dashboard(self):
        handler, _srv = self._handler("127.0.0.1")
        req = _make_request(headers={"Accept": "text/html,application/xhtml+xml"})
        resp = await handler.metrics(req)
        assert resp.status == 200
        assert resp.headers["Content-Type"].startswith("text/html")
        assert "<!doctype html>" in resp.text

    @pytest.mark.asyncio
    async def test_scraper_gets_text_format(self):
        handler, _srv = self._handler("127.0.0.1")
        req = _make_request(headers={"Accept": "text/plain;version=0.0.4"})
        resp = await handler.metrics(req)
        assert resp.headers["Content-Type"].startswith("text/plain")
        assert "anywhereinput_up 1" in resp.text

    @pytest.mark.asyncio
    async def test_route_is_registered(self):
        srv = _make_server()
        handler = HTTPHandlers(srv)
        router = mock.MagicMock()
        handler.register_routes(router)
        paths = [call.args[0] for call in router.add_get.call_args_list]
        assert "/metrics" in paths
