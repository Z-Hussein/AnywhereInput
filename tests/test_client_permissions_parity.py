"""Cross-language consistency: the JS client's permission table vs Python."""

import re
from pathlib import Path

from anywhereinput._permissions import MESSAGE_PERMISSION_MAP, PERMISSIONS

STATIC = Path(__file__).parent.parent / "src/anywhereinput/static"


def _js_permissions_text() -> str:
    text = (STATIC / "utils/Permissions.js").read_text(encoding="utf-8")
    match = re.search(r"export const PERMISSIONS = \[(.*?)\];", text, re.S)
    assert match, "PERMISSIONS array not found in Permissions.js"
    return match.group(1)


def test_js_permission_list_matches_python():
    js_perms = re.findall(r'"([a-z_]+)"', _js_permissions_text())
    assert js_perms == PERMISSIONS


def test_js_message_map_matches_python():
    text = (STATIC / "utils/Permissions.js").read_text(encoding="utf-8")
    match = re.search(r"export const MESSAGE_PERMISSION_MAP = \{(.*?)\};", text, re.S)
    assert match, "MESSAGE_PERMISSION_MAP not found in Permissions.js"

    js_map = {}
    for key, value in re.findall(
        r'"([a-z_]+)":\s*(?:"([a-z_]+)"|null)', match.group(1)
    ):
        js_map[key] = value or None

    # The JS mirror doesn't need to carry every Python entry, but every entry
    # it does carry must agree.
    for msg_type, permission in js_map.items():
        assert MESSAGE_PERMISSION_MAP.get(msg_type) == permission, msg_type
