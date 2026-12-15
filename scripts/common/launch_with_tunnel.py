"""Launch the AnywhereInput server with a tunnel provider.

Cross-platform alternative to the interactive launcher menu:

    python scripts/common/launch_with_tunnel.py --provider cloudflare
    python scripts/common/launch_with_tunnel.py --provider local --fps 60

Anything after the provider is passed through to the normal CLI.
"""

import argparse
import subprocess
import sys

PROVIDERS = ["cloudflare", "tailscale", "pinggy", "zrok2", "local"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Launch AnywhereInput with a tunnel")
    parser.add_argument("--provider", choices=PROVIDERS, required=True)
    parser.add_argument(
        "extra", nargs=argparse.REMAINDER, help="extra flags forwarded to anywhereinput"
    )
    args = parser.parse_args(argv)

    cmd = [
        sys.executable,
        "-m",
        "anywhereinput",
        "--tunnel",
        args.provider,
        *args.extra,
    ]
    return subprocess.run(cmd).returncode


if __name__ == "__main__":
    sys.exit(main())
