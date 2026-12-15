"""HTTP REST endpoints for AnywhereInput server."""

from typing import TYPE_CHECKING

from aiohttp import web

from .server_metrics import (
    HTML_CONTENT_TYPE,
    TEXT_CONTENT_TYPE,
    format_metrics,
    format_metrics_html,
)

if TYPE_CHECKING:
    from .server_core import AnywhereInputServer


class HTTPHandlers:
    """Stateless HTTP request handlers - takes server reference for state access."""

    def __init__(self, server: "AnywhereInputServer") -> None:
        self.server = server

    # ── Access control ───────────────────────────────────────────────────

    def _client_ip(self, request) -> str:
        return str(self.server._get_client_ip(request)[0])

    def _authorized(self, request, permission: str | None = None) -> bool:
        """Loopback clients are trusted (admin app / local browser).

        Remote clients (including tunneled ones, whose real IP arrives via
        X-Forwarded-For) must present a valid token as
        ``Authorization: Bearer <token>`` or ``?token=<token>``.
        """
        ip = self._client_ip(request)
        if ip in ("127.0.0.1", "::1", "localhost"):
            return True
        auth = request.headers.get("Authorization", "")
        token = ""
        if auth.lower().startswith("bearer "):
            token = auth[7:].strip()
        if not token:
            token = request.query.get("token", "")
        return bool(token) and self.server.token_manager.validate(
            token, permission=permission, client_ip=ip
        )

    def register_routes(self, router) -> None:
        """Register HTTP routes on the aiohttp router."""
        router.add_get("/health", self.health_check)
        router.add_get("/metrics", self.metrics)
        router.add_get("/api/screen", self.screen_info)
        router.add_get("/api/engine", self.engine_info)
        router.add_get("/api/monitors", self.monitors_info)
        router.add_post("/api/monitor/{index}", self.set_monitor)

    async def health_check(self, request) -> web.Response:
        """Unauthenticated health endpoint for load balancers and monitoring.

        Returns:
            JSON response with server status, uptime, and connected clients.
        """
        import time as _time

        uptime = (
            _time.time() - self.server._start_time
            if hasattr(self.server, "_start_time")
            else 0
        )
        screen_state = getattr(
            getattr(self.server.screen, "state", None), "name", "UNKNOWN"
        ).lower()
        return web.json_response(
            {
                "status": "ok",
                "uptime_s": round(uptime, 1),
                "clients": len(self.server.clients),
                "screen": screen_state,
                "tunnel": self.server.tunnel_manager.url,
            }
        )

    async def metrics(self, request) -> web.Response:
        """Prometheus metrics (same access rule as the other info endpoints).

        Loopback is trusted; remote scrapers need a token. Browsers get a
        readable HTML dashboard, scrapers the text exposition format. Never
        exposes token values, client IPs, clipboard or chat content.
        """
        if not self._authorized(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        accept = request.headers.get("Accept", "")
        if "text/html" in accept:
            return web.Response(
                body=format_metrics_html(self.server).encode("utf-8"),
                headers={"Content-Type": HTML_CONTENT_TYPE},
            )
        return web.Response(
            body=format_metrics(self.server).encode("utf-8"),
            headers={"Content-Type": TEXT_CONTENT_TYPE},
        )

    async def screen_info(self, request) -> web.Response:
        """Return screen dimensions as JSON.

        Returns:
            JSON response with {"width": int, "height": int}.
        """
        if not self._authorized(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            w, h = self.server.screen.dimensions  # type: ignore[attr-defined]
        except Exception as e:
            return web.json_response(
                {"error": "screen_unavailable", "message": str(e)}, status=503
            )
        return web.json_response({"width": w, "height": h})

    async def engine_info(self, request) -> web.Response:
        """Return input engine and screen engine health status.

        Returns:
            JSON response with engine state, screen engine status,
            real-time FPS estimate, and bandwidth in bytes/sec.
        """
        if not self._authorized(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        status = self.server.mouse_worker.get_engine_status()
        screen_state = getattr(
            getattr(self.server.screen, "state", None), "name", "HEALTHY"
        ).lower()
        status["screen_engine"] = {
            "state": screen_state,
            "enabled": self.server.screen.enabled,  # type: ignore[attr-defined]
        }

        # Real-time FPS from capturer stats (moving average over last 5s)
        fps_estimate = getattr(self.server.screen, "fps_estimate", 0)  # type: ignore[attr-defined]
        status["fps"] = fps_estimate
        # Also include base target FPS and effective FPS for debugging
        try:
            base_fps = self.server.screen.fps  # type: ignore[attr-defined]
            status["screen_engine"]["target_fps"] = base_fps
            status["screen_engine"]["quality"] = self.server.screen.quality  # type: ignore[attr-defined]
            adaptive_ratio = getattr(self.server, "_adaptive_skip_ratio", 0)
            if adaptive_ratio > 0:
                effective = max(5, base_fps // (1 + adaptive_ratio))
                status["screen_engine"]["effective_fps"] = effective
        except Exception:
            pass

        # Bandwidth: bytes/sec sent to all clients over last 5s window
        bw_bytes_sec = 0.0
        try:
            bw_bytes_sec = self.server.broadcast.get_bandwidth_bytes_per_sec()
        except Exception:
            pass
        status["bandwidth_bytes_sec"] = round(bw_bytes_sec, 1) if bw_bytes_sec else 0.0

        return web.json_response(status)

    async def monitors_info(self, request) -> web.Response:
        """Return list of monitors and current capture target.

        Returns:
            JSON response with monitors list, current monitor index, and auto_track flag.
        """
        if not self._authorized(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        monitors = self.server.screen.get_monitor_info()  # type: ignore[attr-defined]
        return web.json_response(
            {
                "monitors": [m.to_dict() for m in monitors],
                "current": self.server.screen.current_monitor_index,  # type: ignore[attr-defined]
                "auto_track": self.server.screen._monitor_index is None,  # type: ignore[attr-defined]
            }
        )

    async def set_monitor(self, request) -> web.Response:
        """Switch capture monitor.

        Args:
            request: aiohttp request with monitor index in path.

        Returns:
            JSON response with success flag and current monitor info.
        """
        if not self._authorized(request):
            return web.json_response({"error": "unauthorized"}, status=401)
        try:
            idx = int(request.match_info["index"])
            ok = self.server.screen.set_monitor(idx)  # type: ignore[attr-defined]
            return web.json_response(
                {
                    "success": ok,
                    "monitor": self.server.screen.current_monitor_index,  # type: ignore[attr-defined]
                    "auto_track": self.server.screen._monitor_index is None,  # type: ignore[attr-defined]
                }
            )
        except ValueError:
            return web.json_response(
                {"success": False, "error": "Invalid monitor index"}, status=400
            )
