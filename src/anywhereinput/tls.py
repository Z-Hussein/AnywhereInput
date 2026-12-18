"""Self-signed HTTPS for LAN use.

Clipboard, wake lock and Web Bluetooth require a secure context. ``localhost``
counts as one, a LAN IP does not - this module generates a self-signed
certificate covering the machine's local addresses so the browser client can
be used over ``https://`` without a tunnel.

The certificate is self-signed: browsers warn until it is trusted, and there
is no CA validation (a LAN attacker could impersonate the server). Opt-in
only - tunnels remain the recommended remote path.
"""

from __future__ import annotations

import ipaddress
import os
import socket
import ssl
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Tuple

from .config_loader import CONFIG_DIR
from .logging_config import get_logger

log = get_logger(__name__)

VALID_DAYS = 825  # Apple caps trusted certificates at 825 days


def cert_dir() -> Path:
    """Where the certificate lives (data dir if set, else config/certs)."""
    data_dir = os.environ.get("ANYWHEREINPUT_DATA_DIR")
    base = Path(data_dir).expanduser() if data_dir else CONFIG_DIR
    return base / "certs"


def local_sans(host: str = "127.0.0.1") -> Tuple[List[str], List[str]]:
    """DNS names and IP addresses the certificate should cover."""
    dns = {"localhost", socket.gethostname()}
    ips = {"127.0.0.1", "::1"}
    # Find this machine's primary LAN address without resolving the hostname:
    # DNS lookups can block for minutes on CI/offline networks. A UDP connect
    # only picks a route - it sends no packets.
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))  # TEST-NET-1, reserved for docs
            ips.add(sock.getsockname()[0])
    except OSError:
        pass
    if host and host not in ("0.0.0.0", "::"):
        try:
            ipaddress.ip_address(host)
            ips.add(host)
        except ValueError:
            dns.add(host)
    return sorted(dns), sorted(ips)


def _generate_with_cryptography(
    cert: Path, key: Path, dns: List[str], ips: List[str]
) -> bool:
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID
    except ImportError:
        return False

    key_obj = ec.generate_private_key(ec.SECP256R1())
    common_name = dns[0] if dns else "AnywhereInput"
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.now(timezone.utc)
    # Explicit type: the two comprehensions produce DNSName and IPAddress.
    san: List[x509.GeneralName] = [x509.DNSName(name) for name in dns]
    san += [x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]
    cert_obj = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key_obj.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None), critical=True
        )
        .sign(key_obj, hashes.SHA256())
    )
    cert.parent.mkdir(parents=True, exist_ok=True)
    cert.write_bytes(cert_obj.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(
        key_obj.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return True


def _generate_with_openssl(cert: Path, key: Path, dns: List[str], ips: List[str]) -> bool:
    # OpenSSL's IP: syntax is unambiguous for IPv4; skip IPv6 here.
    san = ",".join(
        [f"DNS:{name}" for name in dns] + [f"IP:{ip}" for ip in ips if ":" not in ip]
    )
    common_name = dns[0] if dns else "AnywhereInput"
    cert.parent.mkdir(parents=True, exist_ok=True)
    # A config file instead of -addext: macOS ships LibreSSL, whose `req`
    # rejects -addext, while a config file works with both implementations.
    config = (
        "[req]\n"
        "distinguished_name = dn\n"
        "x509_extensions = v3\n"
        "prompt = no\n"
        "[dn]\n"
        f"CN = {common_name}\n"
        "[v3]\n"
        f"subjectAltName = {san}\n"
        "basicConstraints = critical, CA:FALSE\n"
    )
    with tempfile.NamedTemporaryFile(
        "w", suffix=".cnf", delete=False, encoding="utf-8"
    ) as fh:
        fh.write(config)
        config_path = fh.name
    cmd = [
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-days",
        str(VALID_DAYS),
        "-keyout",
        str(key),
        "-out",
        str(cert),
        "-config",
        config_path,
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as e:
        log.debug("openssl certificate generation failed: %s", e)
        cert.unlink(missing_ok=True)
        key.unlink(missing_ok=True)
        return False
    finally:
        Path(config_path).unlink(missing_ok=True)
    return True


def ensure_certificate(host: str = "127.0.0.1") -> Tuple[Path, Path]:
    """Create the self-signed certificate on first use; return (cert, key)."""
    directory = cert_dir()
    cert = directory / "server.crt"
    key = directory / "server.key"
    if cert.exists() and key.exists():
        return cert, key

    dns, ips = local_sans(host)
    generated = _generate_with_cryptography(
        cert, key, dns, ips
    ) or _generate_with_openssl(cert, key, dns, ips)
    if not generated:
        raise RuntimeError(
            "Cannot create a certificate: install the [tls] extra "
            "(cryptography) or OpenSSL."
        )
    try:
        os.chmod(key, 0o600)
    except OSError:
        pass
    log.info("[TLS] Self-signed certificate created: %s", cert)
    log.info("[TLS] Covered names: %s", ", ".join(dns + ips))
    return cert, key


def make_ssl_context(host: str = "127.0.0.1") -> ssl.SSLContext:
    """SSL context for the aiohttp site (HTTPS + WSS on the same port)."""
    cert, key = ensure_certificate(host)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert), str(key))
    return context
