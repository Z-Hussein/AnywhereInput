"""Prometheus metrics for the AnywhereInput server.

``GET /metrics`` serves the Prometheus text exposition format to scrapers and
a plain-language status page to browsers (chosen by the Accept header).
Only operational numbers are exposed - never token values, client IPs,
clipboard or chat content.
"""

from __future__ import annotations

import html
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, List, Tuple

if TYPE_CHECKING:
    from .server_core import AnywhereInputServer

TEXT_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
HTML_CONTENT_TYPE = "text/html; charset=utf-8"

_STATE_COLORS = {
    "healthy": "#10b981",
    "degraded": "#f59e0b",
    "rebuilding": "#3b82f6",
    "failed": "#ef4444",
    "offline": "#6b7280",
}

_STATE_WORDS = {
    "healthy": "Working normally",
    "degraded": "Slow connection - quality reduced",
    "rebuilding": "Reconnecting to the screen...",
    "failed": "Screen capture failed - retrying",
    "offline": "Screen sharing is off",
}


@dataclass
class Metric:
    """One exposition-format sample."""

    name: str
    value: float
    help: str
    metric_type: str = "gauge"
    labels: Dict[str, str] = field(default_factory=dict)


def _safe(getter, default):
    """Run a best-effort getter; any failure becomes the default."""
    try:
        value = getter()
        return default if value is None else value
    except Exception:
        return default


def collect_metrics(server: "AnywhereInputServer") -> List[Tuple[str, List[Metric]]]:
    """Gather metrics grouped by area. Best-effort - never raises."""
    uptime = 0.0
    start = getattr(server, "_start_time", None)
    if start is not None:
        uptime = max(0.0, time.time() - start)

    screen = getattr(server, "screen", None)
    state = getattr(getattr(screen, "state", None), "name", "UNKNOWN").lower()
    stats = getattr(screen, "_stats", None)
    bandwidth = _safe(lambda: server.broadcast.get_bandwidth_bytes_per_sec(), 0.0)

    return [
        (
            "Server",
            [
                Metric("anywhereinput_up", 1, "Server is running."),
                Metric(
                    "anywhereinput_uptime_seconds",
                    uptime,
                    "Seconds since the server started.",
                ),
                Metric(
                    "anywhereinput_clients",
                    len(getattr(server, "clients", None) or []),
                    "Connected WebSocket clients.",
                ),
                Metric(
                    "anywhereinput_tokens",
                    len(
                        getattr(getattr(server, "token_manager", None), "tokens", {})
                        or {}
                    ),
                    "Active tokens.",
                ),
            ],
        ),
        (
            "Screen capture",
            [
                Metric(
                    "anywhereinput_screen_state",
                    1,
                    "Current capture engine state (1 for the active state).",
                    labels={"state": state},
                ),
                Metric(
                    "anywhereinput_screen_enabled",
                    bool(getattr(screen, "enabled", False)),
                    "Screen capture is enabled.",
                ),
                Metric(
                    "anywhereinput_fps",
                    getattr(screen, "fps_estimate", 0),
                    "Measured capture frames per second.",
                ),
                Metric(
                    "anywhereinput_target_fps",
                    getattr(screen, "fps", 0),
                    "Configured target frames per second (1-120).",
                ),
                Metric(
                    "anywhereinput_jpeg_quality",
                    getattr(screen, "quality", 0),
                    "Current JPEG quality (adaptive, 1-95).",
                ),
                Metric(
                    "anywhereinput_adaptive_skip_ratio",
                    getattr(server, "_adaptive_skip_ratio", 0),
                    "Adaptive frame-skip ratio (0 = none, 1 = every 2nd frame, ...).",
                ),
                Metric(
                    "anywhereinput_frames_captured_total",
                    getattr(stats, "frames_captured", 0),
                    "Frames captured since start.",
                    metric_type="counter",
                ),
                Metric(
                    "anywhereinput_frames_failed_total",
                    getattr(stats, "frames_failed", 0),
                    "Failed capture attempts since start.",
                    metric_type="counter",
                ),
            ],
        ),
        (
            "Network",
            [
                Metric(
                    "anywhereinput_bandwidth_bytes_per_second",
                    bandwidth,
                    "Bytes sent to all clients per second (5s window).",
                ),
            ],
        ),
        (
            "Audio",
            [
                Metric(
                    "anywhereinput_audio_available",
                    bool(getattr(getattr(server, "audio", None), "available", False)),
                    "System-audio streaming is available.",
                ),
            ],
        ),
    ]


# ─── Prometheus text exposition ─────────────────────────────────────────


def _num(value) -> str:
    """Render a number for the exposition format (booleans become 0/1)."""
    try:
        if isinstance(value, bool):
            return "1" if value else "0"
        if isinstance(value, int):
            return str(value)
        text = f"{float(value):.3f}".rstrip("0").rstrip(".")
        return text or "0"
    except (TypeError, ValueError):
        return "0"


def _escape_label(value) -> str:
    """Escape a label value (backslash, quote, newline) per the spec."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def format_metrics(server: "AnywhereInputServer") -> str:
    """Render the metrics in Prometheus text exposition format."""
    lines: List[str] = []
    for group, metrics in collect_metrics(server):
        lines.append(f"# {group}")
        for m in metrics:
            label_str = ""
            if m.labels:
                inner = ",".join(
                    f'{k}="{_escape_label(v)}"' for k, v in m.labels.items()
                )
                label_str = "{" + inner + "}"
            lines.append(f"# HELP {m.name} {m.help}")
            lines.append(f"# TYPE {m.name} {m.metric_type}")
            lines.append(f"{m.name}{label_str} {_num(m.value)}")
    return "\n".join(lines) + "\n"


# ─── Plain-language status page ────────────────────────────────────────


def _pretty(name: str, value) -> str:
    """Format a value for humans (units instead of raw numbers)."""
    if name == "anywhereinput_uptime_seconds":
        secs = int(value)
        if secs >= 3600:
            return f"{secs // 3600} h {(secs % 3600) // 60:02d} m"
        if secs >= 60:
            return f"{secs // 60} m {secs % 60:02d} s"
        return f"{float(value):.1f} s"
    if name.endswith("_bytes_per_second"):
        kb = float(value) / 1024
        return f"{kb:.1f} KB/s" if kb >= 1 else f"{float(value):.0f} B/s"
    if name in ("anywhereinput_fps", "anywhereinput_target_fps"):
        return f"{int(value)} fps"
    if name in ("anywhereinput_screen_enabled", "anywhereinput_audio_available"):
        return "yes" if value else "no"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.1f}"
    return str(value)


_HTML_STYLE = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body {
    margin: 0; padding: 24px;
    font-family: system-ui, -apple-system, "Segoe UI", sans-serif;
    background: #0b1220; color: #f8fafc;
}
header { max-width: 960px; margin: 0 auto 20px; }
h1 { font-size: 24px; margin: 0 0 4px; }
.sub { color: #94a3b8; font-size: 14px; margin: 0; }
.cards {
    display: grid; gap: 14px; max-width: 960px; margin: 0 auto 24px;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
}
.card {
    background: #111827; border: 1px solid #2d3748; border-radius: 14px;
    padding: 16px 18px;
}
.card .icon { font-size: 20px; }
.card h2 { font-size: 13px; font-weight: 600; color: #94a3b8; margin: 6px 0 4px; }
.card .big {
    font-size: 22px; font-weight: 700; margin: 0 0 6px;
    font-variant-numeric: tabular-nums;
}
.card .explain { color: #64748b; font-size: 12.5px; line-height: 1.45; margin: 0; }
.badge {
    display: inline-block; padding: 2px 10px; border-radius: 999px;
    border: 1px solid; font-size: 11px; font-weight: 600;
    vertical-align: middle; margin-left: 6px;
}
.technical { max-width: 960px; margin: 0 auto; }
details {
    background: #111827; border: 1px solid #2d3748;
    border-radius: 14px; padding: 14px 18px;
}
summary { cursor: pointer; color: #94a3b8; font-size: 14px; font-weight: 600; }
table { width: 100%; border-collapse: collapse; margin-top: 10px; }
td { padding: 8px 4px; border-top: 1px solid #1e293b; vertical-align: top; }
tr:first-child td { border-top: none; }
code { color: #93c5fd; font-size: 13px; }
.hint { color: #64748b; font-size: 12px; margin-top: 2px; }
.value {
    text-align: right; font-variant-numeric: tabular-nums;
    font-weight: 600; white-space: nowrap; padding-left: 16px;
}
"""


def _card(icon: str, title: str, big: str, explain: str) -> str:
    return (
        '<article class="card">'
        f'<div class="icon">{icon}</div>'
        f"<h2>{html.escape(title)}</h2>"
        f'<p class="big">{big}</p>'
        f'<p class="explain">{html.escape(explain)}</p>'
        "</article>"
    )


def format_metrics_html(server: "AnywhereInputServer") -> str:
    """Render a plain-language status page (auto-refreshes every 2s)."""
    metrics: Dict[str, Metric] = {}
    for _group, items in collect_metrics(server):
        for m in items:
            metrics[m.name] = m

    def value(name: str, default=0):
        m = metrics.get(name)
        return default if m is None else m.value

    state_metric = metrics.get("anywhereinput_screen_state")
    state = state_metric.labels.get("state", "unknown") if state_metric else "unknown"
    state_color = _STATE_COLORS.get(state, "#6b7280")
    state_words = _STATE_WORDS.get(state, state)
    badge = (
        f'<span class="badge" style="background:{state_color}1a;'
        f'color:{state_color};border-color:{state_color}55">'
        f"{html.escape(state.capitalize())}</span>"
    )

    screen_on = bool(value("anywhereinput_screen_enabled"))
    fps = int(value("anywhereinput_fps"))
    cards = [
        _card(
            "🟢",
            "Status",
            "Online",
            "The server is running and ready to accept connections.",
        ),
        _card(
            "⏱️",
            "Running for",
            html.escape(
                _pretty(
                    "anywhereinput_uptime_seconds",
                    value("anywhereinput_uptime_seconds"),
                )
            ),
            "How long the server has been running since it started.",
        ),
        _card(
            "📱",
            "Devices connected",
            str(int(value("anywhereinput_clients"))),
            "Phones, tablets or computers controlling this PC right now.",
        ),
        _card(
            "🖥️",
            "Screen sharing",
            f"{'On' if screen_on else 'Off'} · {fps} fps{badge}",
            f"{state_words}. Frames per second: higher means a smoother picture.",
        ),
        _card(
            "🖼️",
            "Picture quality",
            str(int(value("anywhereinput_jpeg_quality"))),
            "Lowered automatically on a slow connection and restored when it recovers.",
        ),
        _card(
            "📶",
            "Network use",
            html.escape(
                _pretty(
                    "anywhereinput_bandwidth_bytes_per_second",
                    value("anywhereinput_bandwidth_bytes_per_second"),
                )
            ),
            "Data sent to the connected devices each second.",
        ),
        _card(
            "🔊",
            "PC sound",
            "Available" if value("anywhereinput_audio_available") else "Off",
            "Whether the PC's audio can be streamed to the devices.",
        ),
        _card(
            "🔑",
            "Access keys",
            str(int(value("anywhereinput_tokens"))),
            "Passwords ('tokens') that let a device connect to this PC.",
        ),
    ]

    rows: List[str] = []
    for _group, items in collect_metrics(server):
        for m in items:
            labels = ""
            if m.labels:
                labels = (
                    "{"
                    + ",".join(f'{k}="{_escape_label(v)}"' for k, v in m.labels.items())
                    + "}"
                )
            rows.append(
                "<tr>"
                f"<td><code>{html.escape(m.name)}{html.escape(labels)}</code>"
                f'<div class="hint">{html.escape(m.help)}</div></td>'
                f'<td class="value">{html.escape(_num(m.value))}</td>'
                "</tr>"
            )

    return (
        "<!doctype html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="refresh" content="2">'
        "<title>AnywhereInput status</title>"
        f"<style>{_HTML_STYLE}</style></head><body>"
        "<header>"
        "<h1>AnywhereInput status</h1>"
        '<p class="sub">This PC is sharing its screen and accepting remote '
        "control &middot; updates every 2 seconds</p>"
        "</header>"
        f'<main class="cards">{"".join(cards)}</main>'
        '<section class="technical"><details>'
        "<summary>Technical details (for admins &amp; monitoring tools)</summary>"
        f"<table>{''.join(rows)}</table>"
        "</details></section>"
        "</body></html>"
    )
