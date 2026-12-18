"""Shared IP parsing and validation utilities."""

import ipaddress
import os
from typing import List, Optional, Tuple


def is_loopback(host: str) -> bool:
    """Return True if *host* is a loopback address (127.0.0.0/8, ::1)."""
    try:
        return ipaddress.ip_address(host.split("%")[0]).is_loopback
    except ValueError:
        return host in ("localhost",)


def is_local_origin(origin: str) -> bool:
    """Return True if an Origin header value points at a loopback host."""
    if not origin or origin == "null":
        return False
    host = origin.split("://", 1)[1] if "://" in origin else origin
    host = host.split("/", 1)[0]
    if host.startswith("["):
        end = host.find("]")
        host = host[1:end] if end > 0 else host
    else:
        host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return is_loopback(host)


def resolve_client_ip(peer_host: str, forwarded_for: Optional[str]) -> str:
    """Return the effective client IP for a request.

    ``X-Forwarded-For`` is only trusted when the direct peer is loopback
    (i.e. a local tunnel agent or reverse proxy such as cloudflared, ssh,
    nginx running on the same machine). Otherwise any client could spoof the
    header to bypass IP allow/block lists and rate limits.

    Set ``ANYWHEREINPUT_TRUST_FORWARDED_FOR=1`` to trust the header from any
    peer (e.g. when running behind a reverse proxy on another host).
    """
    if forwarded_for:
        first = forwarded_for.split(",")[0].strip()
        trust_any = os.environ.get("ANYWHEREINPUT_TRUST_FORWARDED_FOR", "").lower() in (
            "1",
            "true",
            "yes",
        )
        if first and first != "unknown" and (trust_any or is_loopback(peer_host)):
            return first
    return peer_host


def parse_ip_str(addr: str) -> Tuple[str, int]:
    """Parse 'host:port' or bare host from aiohttp request.remote.

    Returns (host, port) tuple.
    """
    addr = addr.strip()
    if not addr or addr == "unknown":
        return ("unknown", 0)
    if addr.startswith("["):
        bracket_end = addr.rfind("]")
        if (
            bracket_end != -1
            and bracket_end + 1 < len(addr)
            and addr[bracket_end + 1] == ":"
        ):
            host = addr[1:bracket_end]
            port_str = addr[bracket_end + 2 :]
            port = int(port_str) if port_str.isdigit() else 0
            return (host, port)
        return (addr[1:-1] if addr.endswith("]") else addr, 0)
    last_colon = addr.rfind(":")
    # Only 'host:port' when there is exactly one colon - bare IPv6 addresses
    # (e.g. '::1' or '2003:abc::1') must not be split into host + port.
    if last_colon > 0 and addr.count(":") == 1:
        potential_port = addr[last_colon + 1 :]
        if potential_port.isdigit():
            return (addr[:last_colon], int(potential_port))
    return (addr, 0)


def extract_ip(client_ip: str) -> str:
    """Extract IP address from stored format:
    - Bracketed IPv6 with port: [::1]:8080 -> ::1
    - Bare IPv6 (no port): 2003:abc::1 or 2003:abc::1%eth0 -> 2003:abc::1
    - IPv4 with port: 192.168.1.1:8080 -> 192.168.1.1
    - Bare IPv4: 192.168.1.1 -> 192.168.1.1
    """
    if client_ip.startswith("["):
        # Bracketed IPv6 with port: [::1]:8080 -> extract ::1
        bracket_end = client_ip.find("]")
        return client_ip[1:bracket_end] if bracket_end > 0 else client_ip
    # Bare IPv6: 2003:abc::1 or 2003:abc::1%eth0 (multiple colons or zone index)
    if client_ip.count(":") >= 2 or "%" in client_ip:
        return client_ip.split("%")[0]  # strip zone index if present
    # IPv4 with port: 192.168.1.1:8080 or bare IP
    return client_ip.split(":")[0] if ":" in client_ip else client_ip


def ip_allowed(client_ip: str, allowed_ips: List[str]) -> bool:
    """Check if client_ip matches any CIDR or exact IP in allowed_ips."""
    try:
        client = ipaddress.ip_address(extract_ip(client_ip))
        for allowed in allowed_ips:
            allowed = allowed.strip()
            if not allowed:
                continue
            try:
                if "/" in allowed:
                    network = ipaddress.ip_network(allowed, strict=False)
                    if client in network:
                        return True
                else:
                    if client == ipaddress.ip_address(allowed):
                        return True
            except ValueError:
                continue
    except ValueError:
        pass
    return False


def ip_blocked(client_ip: str, ip_list: List[str]) -> bool:
    """Check if client_ip matches any CIDR or exact IP in ip_list."""
    try:
        client = ipaddress.ip_address(extract_ip(client_ip))
        for blocked in ip_list:
            blocked = blocked.strip()
            if not blocked:
                continue
            try:
                if "/" in blocked:
                    network = ipaddress.ip_network(blocked, strict=False)
                    if client in network:
                        return True
                else:
                    if client == ipaddress.ip_address(blocked):
                        return True
            except ValueError:
                continue
    except ValueError:
        pass
    return False
