"""Sertifikat TLS self-signed untuk LAN.

Browser HP hanya mengizinkan akses kamera (getUserMedia) di origin "secure",
jadi master wajib menyajikan HTTPS. Sertifikat dibuat sekali dan dipakai ulang;
kalau IP komputer berubah, sertifikat diperbarui otomatis.
"""

from __future__ import annotations

import datetime as _dt
import ipaddress
import json
import socket
from pathlib import Path

CERT_NAME = "gigamastercam-cert.pem"
KEY_NAME = "gigamastercam-key.pem"
META_NAME = "gigamastercam-cert.json"
VALID_DAYS = 3650
RENEW_BEFORE_DAYS = 15


def local_ipv4s() -> list[str]:
    """Semua alamat IPv4 lokal yang wajar dibuka dari HP."""
    ips: set[str] = {"127.0.0.1"}
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            ips.add(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass

    result = []
    for ip in ips:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if addr.is_loopback or addr.is_private or addr.is_link_local:
            result.append(ip)
    result.sort()
    return result or ["127.0.0.1"]


def primary_ip() -> str:
    for ip in local_ipv4s():
        if not ip.startswith("127."):
            return ip
    return "127.0.0.1"


def ensure_cert(cert_dir: Path) -> tuple[Path, Path] | None:
    """Pastikan sertifikat+key ada dan berlaku untuk IP sekarang."""
    cert_dir.mkdir(parents=True, exist_ok=True)
    cert_path = cert_dir / CERT_NAME
    key_path = cert_dir / KEY_NAME
    meta_path = cert_dir / META_NAME
    ips = local_ipv4s()

    if cert_path.exists() and key_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            usable = (
                set(meta.get("ips", [])) >= set(ips)
                and _days_left(meta.get("expires")) > RENEW_BEFORE_DAYS
            )
        except (OSError, ValueError):
            usable = False
        if usable:
            return cert_path, key_path

    generated = _generate(cert_path, key_path, ips)
    if generated:
        return generated
    return None


def _days_left(iso: str | None) -> float:
    if not iso:
        return 0.0
    try:
        expires = _dt.datetime.fromisoformat(iso)
    except ValueError:
        return 0.0
    return (expires - _dt.datetime.now()).total_seconds() / 86400.0


def _generate(cert_path: Path, key_path: Path, ips: list[str]) -> tuple[Path, Path] | None:
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError:
        return None

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = _dt.datetime.now()
    hostname = socket.gethostname() or "gigamastercam"

    names: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.DNSName(hostname),
        x509.DNSName(f"{hostname}.local"),
    ]
    for ip in ips:
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(ip)))
        except ValueError:
            continue

    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, "Giga MasterCam"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Giga MasterCam"),
        ]
    )
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - _dt.timedelta(days=1))
        .not_valid_after(now + _dt.timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )

    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (cert_path.parent / META_NAME).write_text(
        json.dumps(
            {
                "ips": ips,
                "expires": (now + _dt.timedelta(days=VALID_DAYS)).isoformat(),
                "fingerprint": cert.fingerprint(hashes.SHA256()).hex(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return cert_path, key_path
