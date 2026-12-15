"""Token management API endpoints (admin-facing token CRUD)."""

from aiohttp import web

from anywhereinput._ip import extract_ip, is_local_origin
from anywhereinput._constants import WS_CLOSE_KICKED
from anywhereinput.logging_config import get_audit_logger, get_logger

audit_log = get_audit_logger()
log = get_logger(__name__)


def _expiry_from_body(body: dict) -> str | None:
    """Resolve an ISO UTC expiry from 'expires_in' (seconds) or 'expires_at'."""
    from datetime import datetime, timedelta, timezone

    from anywhereinput.auth import parse_expiry

    expires_at = body.get("expires_at")
    if expires_at:
        parsed = parse_expiry(expires_at)
        return parsed.isoformat() if parsed else None
    expires_in = body.get("expires_in")
    if expires_in is not None:
        try:
            seconds = int(expires_in)
        except (TypeError, ValueError):
            return None
        if seconds > 0:
            return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()
    return None


class TokenAPI:
    """Token CRUD endpoints - registered as aiohttp routes."""

    def __init__(self, server):
        self._srv = server

    def _require_localhost(self, request) -> bool:
        ip, _ = self._srv._get_client_ip(request)
        if str(ip) not in ("127.0.0.1", "::1", "localhost"):
            return False
        # Browsers attach Origin to cross-origin requests: a web page opened on
        # this machine must not be able to drive the admin API (the CORS
        # middleware allows any origin to read responses).
        origin = request.headers.get("Origin", "")
        if origin and not is_local_origin(origin):
            return False
        return True

    async def list_tokens(self, request):
        """Return all active tokens (masked values)."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        # Expired tokens are unusable - drop them so the store stays clean.
        self._srv.token_manager.purge_expired()
        token_list = []
        for tok, info in self._srv.token_manager.tokens.items():
            token_list.append(
                {
                    "token": tok[:12] + "...",
                    "full_token": tok,
                    "name": info.get("name", "auto-generated"),
                    "created": info.get("created", ""),
                    "permissions": info.get("permissions", []),
                    "allowed_ips": info.get("allowed_ips", []),
                    "expires_at": info.get("expires_at"),
                }
            )
        return web.json_response({"tokens": token_list})

    async def create_token(self, request):
        """Create a new token - merges with existing store."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        try:
            body = await request.json()
        except Exception as e:
            log.debug("create_token JSON parse failed: %s", e)
            body = {}
        if not isinstance(body, dict):
            return web.json_response({"error": "Invalid JSON body"}, status=400)
        name = body.get("name", body.get("label", "manual") or "manual")
        permissions = body.get(
            "permissions", self._srv.token_manager.DEFAULT_PERMISSIONS()
        )
        if not isinstance(permissions, list):
            return web.json_response(
                {"error": "permissions must be a list"}, status=400
            )
        allowed_ips = body.get("allowed_ips", [])
        if not isinstance(allowed_ips, list):
            return web.json_response(
                {"error": "allowed_ips must be a list"}, status=400
            )
        expires_at = _expiry_from_body(body)
        if expires_at is None and (body.get("expires_at") or body.get("expires_in")):
            # Don't silently create a never-expiring token when an expiry was asked for.
            return web.json_response(
                {"error": "invalid expires_in/expires_at"}, status=400
            )
        new_token = self._srv.token_manager.generate_token(name=name, length=32)
        # Overwrite default permissions with custom ones
        if new_token in self._srv.token_manager.tokens:
            self._srv.token_manager.tokens[new_token]["permissions"] = permissions
            self._srv.token_manager.tokens[new_token]["allowed_ips"] = allowed_ips
            if expires_at:
                self._srv.token_manager.tokens[new_token]["expires_at"] = expires_at
            self._srv.token_manager._save_tokens()

        # Audit log
        client_ip, _ = self._srv._get_client_ip(request)
        audit_log.token_created(new_token, name, permissions, allowed_ips, client_ip)

        return web.json_response(
            {
                "token": new_token,
                "name": name,
                "permissions": permissions,
                "expires_at": expires_at,
            },
            status=201,
        )

    async def revoke_token(self, request):
        """Revoke a token by its full value."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        full_token = request.match_info.get("token_id", "")
        ok = self._srv.token_manager.revoke(full_token)
        if not ok:
            return web.json_response({"error": "Token not found"}, status=404)

        # Audit log
        client_ip, _ = self._srv._get_client_ip(request)
        audit_log.token_revoked(full_token, client_ip, "api_revoke")

        return web.json_response({"ok": True})

    async def update_token(self, request):
        """Update token name or permissions."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        full_token = request.match_info.get("token_id", "")
        if full_token not in self._srv.token_manager.tokens:
            return web.json_response({"error": "Token not found"}, status=404)
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON"}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"error": "Invalid JSON body"}, status=400)
        token_info = self._srv.token_manager.tokens[full_token]
        old_name = token_info.get("name", "")
        old_perms = token_info.get("permissions", [])
        if "name" in body:
            token_info["name"] = body["name"]
        if "permissions" in body:
            if not isinstance(body["permissions"], list):
                return web.json_response(
                    {"error": "permissions must be a list"}, status=400
                )
            token_info["permissions"] = body["permissions"]
        if "allowed_ips" in body:
            if not isinstance(body["allowed_ips"], list):
                return web.json_response(
                    {"error": "allowed_ips must be a list"}, status=400
                )
            token_info["allowed_ips"] = body["allowed_ips"]
        if "expires_in" in body or "expires_at" in body:
            if body.get("expires_at") is None and body.get("expires_in") is None:
                token_info.pop("expires_at", None)  # never expires
            else:
                new_expiry = _expiry_from_body(body)
                if new_expiry is None:
                    return web.json_response(
                        {"error": "invalid expires_in/expires_at"}, status=400
                    )
                token_info["expires_at"] = new_expiry
        self._srv.token_manager._save_tokens()

        # Audit log for config change
        client_ip, _ = self._srv._get_client_ip(request)
        if "name" in body and body["name"] != old_name:
            audit_log.admin_config_changed(
                client_ip, f"token.{full_token[:12]}.name", old_name, body["name"]
            )
        if "permissions" in body and body["permissions"] != old_perms:
            audit_log.admin_config_changed(
                client_ip,
                f"token.{full_token[:12]}.permissions",
                old_perms,
                body["permissions"],
            )

        return web.json_response({"ok": True, "token": token_info})

    def register_routes(self, router):
        """Register token routes on the aiohttp router."""
        if not hasattr(self._srv, "token_manager") or not self._srv.token_manager:
            log.error("TokenAPI: server has no token_manager")
            return
        router.add_get("/api/tokens", self.list_tokens)
        router.add_post("/api/tokens", self.create_token)
        router.add_delete("/api/tokens/{token_id}", self.revoke_token)
        router.add_patch("/api/tokens/{token_id}", self.update_token)
        # Client management
        router.add_get("/api/clients", self.list_clients)
        router.add_post("/api/clients/{client_id}/kick", self.kick_client)
        # Blocked IPs management
        router.add_post("/api/blocked-ips", self.add_blocked_ip)
        router.add_get("/api/tokens/{token_id}/blocked-ips", self.list_blocked_ips)
        router.add_delete("/api/tokens/{token_id}/blocked-ips/{ip}", self.unblock_ip)

    async def list_clients(self, request):
        """Return currently connected WebSocket clients."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        client_list = []
        async with self._srv.clients_lock:
            for ws in self._srv.clients:
                token = self._srv._client_tokens.get(ws)
                meta = self._srv._client_meta.get(ws)
                client_id = meta.get("client_id", "") if meta else ""
                # Validate client_id is a proper string, not a WebSocket object repr
                if (
                    not isinstance(client_id, str)
                    or "WebSocketResponse" in client_id
                    or "<" in client_id
                    or ">" in client_id
                ):
                    client_id = ""
                client_list.append(
                    {
                        "id": client_id,
                        "ip": meta.get("ip", "unknown") if meta else "unknown",
                        "token": token[:12] + "..." if token else "unknown",
                        "full_token": token if token else "",
                        "connected": not ws.closed,
                    }
                )
        return web.json_response({"clients": client_list})

    async def kick_client(self, request):
        """Kick a client and add their IP to the token's block list."""
        client_id = request.match_info.get("client_id", "")

        # Validate client_id - reject WebSocket object repr strings
        if (
            not isinstance(client_id, str)
            or "WebSocketResponse" in client_id
            or "<" in client_id
            or ">" in client_id
        ):
            return web.json_response({"error": "Invalid client ID"}, status=400)

        # Find the client by ID
        ws_to_kick = None
        token_to_kick = None
        client_ip = None

        async with self._srv.clients_lock:
            for ws in self._srv.clients:
                meta = self._srv._client_meta.get(ws)
                if meta and meta.get("client_id") == client_id:
                    ws_to_kick = ws
                    token_to_kick = self._srv._client_tokens.get(ws)
                    if meta:
                        ip_str = meta.get("ip", "")
                        client_ip = extract_ip(ip_str)
                    break

        if ws_to_kick is None:
            return web.json_response({"error": "Client not found"}, status=404)

        if token_to_kick is None or token_to_kick not in self._srv.token_manager.tokens:
            # Close without adding to block list
            await ws_to_kick.close(
                code=WS_CLOSE_KICKED, message=b"Disconnected by admin"
            )
            return web.json_response(
                {"ok": True, "message": "Client disconnected (no token)"}
            )

        # Revoke the kicked client's token so they can't reconnect with it.
        self._srv.token_manager.revoke(token_to_kick)

        if client_ip:
            # Store blocked IP on a tombstone entry keyed by the revoked token for audit trail only.
            self._srv.token_manager.tokens[token_to_kick] = {
                "name": f"revoked-{client_id}",
                "created": "",
                "permissions": [],
                "blocked_ips": [client_ip],
            }
            self._srv.token_manager._save_tokens()

        # Close the WebSocket connection
        try:
            await ws_to_kick.close(
                code=WS_CLOSE_KICKED, message=b"Disconnected by admin"
            )
        except Exception as e:
            log.debug("kick_client ws close failed: %s", e)

        # Audit log: client kicked + IP blocked
        kicker_ip, _ = self._srv._get_client_ip(request)
        audit_log.client_kicked(client_ip, token_to_kick, kicker_ip, client_id)
        if client_ip:
            audit_log.ip_blocked(client_ip, token_to_kick, kicker_ip)

        return web.json_response(
            {
                "ok": True,
                "message": f"Client kicked, IP {client_ip} added to block list",
            }
        )

    async def add_blocked_ip(self, request):
        """Add an IP to the global block list (blocks all tokens for that IP)."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON"}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"error": "Invalid JSON body"}, status=400)
        ip = str(body.get("ip", "")).strip()
        if not ip:
            return web.json_response({"error": "IP is required"}, status=400)
        if ip not in self._srv.token_manager.blocked_ips:
            self._srv.token_manager.blocked_ips.append(ip)
        self._srv.token_manager._save_tokens()

        # Audit log
        kicker_ip, _ = self._srv._get_client_ip(request)
        audit_log.ip_blocked(ip, "manual", kicker_ip)

        return web.json_response({"ok": True, "message": f"IP {ip} blocked"})

    async def list_blocked_ips(self, request):
        """Return blocked IPs for a token."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        token_id = request.match_info.get("token_id", "")
        if token_id not in self._srv.token_manager.tokens:
            return web.json_response({"error": "Token not found"}, status=404)
        token_data = self._srv.token_manager.tokens[token_id]
        blocked_ips = token_data.get("blocked_ips", [])
        return web.json_response({"blocked_ips": blocked_ips})

    async def unblock_ip(self, request):
        """Remove an IP from a token's block list."""
        if not self._require_localhost(request):
            return web.json_response({"error": "unauthorized"}, status=403)
        token_id = request.match_info.get("token_id", "")
        ip = request.match_info.get("ip", "")
        if token_id not in self._srv.token_manager.tokens:
            return web.json_response({"error": "Token not found"}, status=404)
        token_data = self._srv.token_manager.tokens[token_id]
        blocked_ips = token_data.get("blocked_ips", [])
        if ip not in blocked_ips:
            return web.json_response({"error": "IP not in block list"}, status=404)
        blocked_ips.remove(ip)
        token_data["blocked_ips"] = blocked_ips
        self._srv.token_manager._save_tokens()

        # Audit log
        unblocker_ip, _ = self._srv._get_client_ip(request)
        audit_log.ip_unblocked(ip, token_id, unblocker_ip)

        return web.json_response({"ok": True, "message": f"IP {ip} unblocked"})
