"""Shared helpers for the admin package."""

import json
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths - locate the project root relative to this package
# ---------------------------------------------------------------------------
_THIS_DIR = Path(__file__).resolve().parent  # .../anywhereinput/admin/
_ANYWHEREINPUT_DIR = _THIS_DIR.parent  # .../anywhereinput/
_PROJECT_ROOT = _ANYWHEREINPUT_DIR.parent.parent

# ---------------------------------------------------------------------------
# Server scheme - the admin app talks to the local server over HTTP or HTTPS
# ---------------------------------------------------------------------------
_server_scheme = "http"


def set_server_scheme(https: bool) -> None:
    """Record whether the launched server speaks HTTPS (affects all API calls)."""
    global _server_scheme
    _server_scheme = "https" if https else "http"


def server_scheme() -> str:
    return _server_scheme


def server_url(port: int, path: str = "") -> str:
    """Loopback base URL for the server, honoring the HTTPS choice."""
    return f"{_server_scheme}://127.0.0.1:{port}{path}"


def install_server_ssl_context() -> None:
    """Accept the self-signed certificate for loopback admin calls.

    Only ever used against 127.0.0.1, which a network attacker cannot
    intercept, so skipping CA validation is acceptable here.
    """
    if _server_scheme != "https":
        return
    import ssl
    import urllib.request as urq

    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    urq.install_opener(urq.build_opener(urq.HTTPSHandler(context=context)))


# ---------------------------------------------------------------------------
# First-run state
# ---------------------------------------------------------------------------
_STATE_FILE = _PROJECT_ROOT / ".admin_state.json"


def _load_state() -> dict:
    if _STATE_FILE.exists():
        try:
            return json.loads(_STATE_FILE.read_text())
        except Exception:
            pass
    return {}


def _save_state(state: dict) -> None:
    _STATE_FILE.write_text(json.dumps(state, indent=2))


def is_first_run() -> bool:
    return not _load_state().get("setup_completed", False)


def mark_setup_completed() -> None:
    state = _load_state()
    state["setup_completed"] = True
    _save_state(state)
