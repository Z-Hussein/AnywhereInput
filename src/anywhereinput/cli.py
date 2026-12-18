"""Shared CLI arguments for the AnywhereInput entry points.

Both ``anywhereinput`` (launcher) and ``anywhereinput-server`` use these, so
flags can never drift between the two parsers.
"""

import argparse

from ._constants import (
    TUNNEL_CHOICES,
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_FPS,
    DEFAULT_QUALITY,
    DEFAULT_SCALE,
    DEFAULT_AUDIO_SAMPLE_RATE,
    DEFAULT_AUDIO_CHANNELS,
)
from .config_loader import get_setting
from .logging_config import add_logging_args, safe_print


def print_tunnel_help() -> None:
    safe_print("\nTunnel Quick Help")
    safe_print("  cloudflare  Free, no account, random URL each run")
    safe_print("  tailscale   Tailnet P2P, account + same tailnet required")
    safe_print("  pinggy      SSH-based tunnel, good behind strict firewalls")
    safe_print("  zrok2       Open-source tunnel with free-tier limits")
    safe_print("  local       No tunnel, same network only (--tunnel local)")


def resolve_defaults(cfg: dict) -> dict:
    """Resolve config-backed CLI defaults (shared by parser and help text)."""
    return {
        "host": get_setting(cfg, "server", "host", default=DEFAULT_HOST),
        "port": get_setting(cfg, "server", "port", default=DEFAULT_PORT),
        "fps": get_setting(cfg, "screen_capture", "fps", default=DEFAULT_FPS),
        "quality": get_setting(
            cfg, "screen_capture", "quality", default=DEFAULT_QUALITY
        ),
        "scale": get_setting(cfg, "screen_capture", "scale", default=DEFAULT_SCALE),
        "audio": bool(get_setting(cfg, "audio", "enabled", default=True)),
        "audio_rate": get_setting(cfg, "audio", "sample_rate", default=None),
        "audio_channels": get_setting(cfg, "audio", "channels", default=None),
        "audio_device": get_setting(cfg, "audio", "device", default=None),
    }


def resolve_audio_defaults(args) -> None:
    """Pick lean audio defaults when streaming over a tunnel or low bandwidth.

    Explicit ``--audio-rate`` / ``--audio-channels`` (or config values) win;
    only unset values are adjusted (48 kHz stereo local, 24 kHz mono remote).
    """
    tunnel = getattr(args, "tunnel", None)
    lean = bool(getattr(args, "low_bandwidth", False)) or tunnel not in (
        None,
        "local",
    )
    if getattr(args, "audio_rate", None) is None:
        args.audio_rate = 24000 if lean else DEFAULT_AUDIO_SAMPLE_RATE
    if getattr(args, "audio_channels", None) is None:
        args.audio_channels = 1 if lean else DEFAULT_AUDIO_CHANNELS


def add_server_arguments(parser: argparse.ArgumentParser, cfg: dict) -> None:
    """Add the flags shared by every server entry point.

    Args:
        parser: Target argument parser.
        cfg: Loaded YAML config dict (values become argparse defaults).
    """
    d = resolve_defaults(cfg)
    _host_default = d["host"]
    _port_default = d["port"]
    _fps_default = d["fps"]
    _quality_default = d["quality"]
    _scale_default = d["scale"]
    _audio_default = d["audio"]
    _audio_rate_default = get_setting(cfg, "audio", "sample_rate", default=None)
    _audio_channels_default = get_setting(cfg, "audio", "channels", default=None)
    _audio_device_default = get_setting(cfg, "audio", "device", default=None)

    network = parser.add_argument_group("Network")
    network.add_argument(
        "--host",
        default=_host_default,
        help="Bind address",
    )
    network.add_argument(
        "--port",
        type=int,
        default=_port_default,
        help="Server port",
    )
    network.add_argument(
        "--https",
        action="store_true",
        default=False,
        help=(
            "Serve HTTPS with a self-signed certificate. Needed for clipboard "
            "and wake lock on a LAN IP (browsers will warn until trusted). "
            "Not supported with the admin app, which expects plain HTTP."
        ),
    )

    streaming = parser.add_argument_group("Streaming")
    streaming.add_argument(
        "--fps",
        type=int,
        default=_fps_default,
        help=f"Capture FPS (1-120). Default: {_fps_default}",
    )
    streaming.add_argument(
        "--quality",
        type=int,
        default=_quality_default,
        help=(
            f"JPEG quality for low latency (1-95). Lower = faster encode/decode"
            f" but blurrier. Default: {_quality_default}."
        ),
    )
    streaming.add_argument(
        "--scale",
        type=float,
        default=_scale_default,
        help=(
            f"Scale factor for capture (0.1-1.0). Lower = smaller image = much"
            f" less data to transmit. 0.5 = half resolution. Default: {_scale_default}."
        ),
    )
    streaming.add_argument(
        "--monitor", type=int, default=0, help="Monitor index: 0=auto, 1+=fixed"
    )
    streaming.add_argument(
        "--no-capture", action="store_true", help="Disable screen capture"
    )
    streaming.add_argument(
        "--low-bandwidth",
        action="store_true",
        help="Optimize for mobile data / slow connections (15fps, 60%% quality, half scale). "
        "Adaptive streaming auto-adjusts further.",
    )
    streaming.add_argument(
        "--audio",
        action=argparse.BooleanOptionalAction,
        default=_audio_default,
        help="Stream system audio to the client (default: on; requires the [audio] extra). "
        "Use --no-audio to disable.",
    )
    streaming.add_argument(
        "--audio-device",
        default=_audio_device_default,
        help="Audio capture device name (default: system speaker loopback).",
    )
    streaming.add_argument(
        "--audio-rate",
        type=int,
        default=_audio_rate_default,
        help=f"Audio sample rate in Hz (default: {_audio_rate_default}).",
    )
    streaming.add_argument(
        "--audio-channels",
        type=int,
        choices=[1, 2],
        default=_audio_channels_default,
        help="Audio channels: 1=mono, 2=stereo.",
    )

    connectivity = parser.add_argument_group("Connectivity")
    connectivity.add_argument(
        "--tunnel",
        choices=TUNNEL_CHOICES,
        help="Tunnel provider (default: interactive menu)",
    )
    connectivity.add_argument(
        "--help-tunnels",
        action="store_true",
        help="Show tunnel quick help and exit",
    )

    add_logging_args(parser)
