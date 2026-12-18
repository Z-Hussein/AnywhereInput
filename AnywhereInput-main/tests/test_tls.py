"""Tests for the self-signed HTTPS helpers."""

import ssl
import subprocess

import pytest

from anywhereinput import tls


def test_local_sans_cover_loopback_and_host():
    dns, ips = tls.local_sans("192.168.1.50")
    assert "localhost" in dns
    assert "127.0.0.1" in ips
    assert "192.168.1.50" in ips


def test_local_sans_hostname_goes_to_dns():
    dns, _ips = tls.local_sans("mybox.local")
    assert "mybox.local" in dns


def test_local_sans_does_no_dns_lookup(monkeypatch):
    """Resolving the hostname can hang for minutes on CI - never do it."""
    import socket

    def _boom(*_a, **_k):
        raise AssertionError("local_sans must not resolve hostnames")

    monkeypatch.setattr(socket, "getaddrinfo", _boom)
    monkeypatch.setattr(socket, "gethostbyname", _boom)
    dns, ips = tls.local_sans()
    assert "localhost" in dns
    assert "127.0.0.1" in ips


def test_cert_dir_uses_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ANYWHEREINPUT_DATA_DIR", str(tmp_path))
    assert tls.cert_dir() == tmp_path / "certs"


def _has_backend() -> bool:
    try:
        import cryptography  # noqa: F401

        return True
    except ImportError:
        pass
    try:
        subprocess.run(["openssl", "version"], capture_output=True, check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


requires_backend = pytest.mark.skipif(
    not _has_backend(), reason="needs cryptography or openssl"
)


@requires_backend
def test_ensure_certificate_creates_and_reuses(tmp_path, monkeypatch):
    monkeypatch.setenv("ANYWHEREINPUT_DATA_DIR", str(tmp_path))
    cert, key = tls.ensure_certificate("127.0.0.1")
    assert cert.exists() and key.exists()
    first = cert.stat().st_mtime_ns
    cert2, key2 = tls.ensure_certificate("127.0.0.1")
    assert (cert2, key2) == (cert, key)
    assert cert.stat().st_mtime_ns == first  # reused, not regenerated


@requires_backend
def test_make_ssl_context_loads(tmp_path, monkeypatch):
    monkeypatch.setenv("ANYWHEREINPUT_DATA_DIR", str(tmp_path))
    context = tls.make_ssl_context("127.0.0.1")
    assert isinstance(context, ssl.SSLContext)


@requires_backend
def test_certificate_covers_localhost_and_loopback(tmp_path, monkeypatch):
    x509 = pytest.importorskip("cryptography.x509")
    monkeypatch.setenv("ANYWHEREINPUT_DATA_DIR", str(tmp_path))
    cert, _key = tls.ensure_certificate("127.0.0.1")
    parsed = x509.load_pem_x509_certificate(cert.read_bytes())
    san = parsed.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    assert "localhost" in san.get_values_for_type(x509.DNSName)
    assert any(
        str(ip) == "127.0.0.1" for ip in san.get_values_for_type(x509.IPAddress)
    )
