"""Tes jalur HTTPS/WSS: sertifikat self-signed + streaming terenkripsi.

Browser HP hanya memberi akses kamera pada origin aman, jadi jalur ini yang
dipakai di lapangan. Klien di tes memakai sertifikat tanpa verifikasi karena
sertifikatnya memang self-signed.
"""

from __future__ import annotations

import contextlib
import io
import json
import socket
import ssl
import time
import urllib.request

import pytest
from PIL import Image

from master.config import SLAVE_DIR
from master.hub import Hub
from master.server import MasterServer

pytest.importorskip("cryptography")
websockets_sync = pytest.importorskip("websockets.sync.client")

from master.tls import ensure_cert, local_ipv4s, primary_ip, rank_ipv4s  # noqa: E402


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def jpeg(width=64, height=36) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 40, 90)).save(buffer, "JPEG")
    return buffer.getvalue()


def test_certificate_is_created_and_reused(tmp_path):
    created = ensure_cert(tmp_path)
    assert created is not None, "sertifikat gagal dibuat"
    cert_path, key_path = created
    assert cert_path.exists() and key_path.exists()
    assert b"BEGIN CERTIFICATE" in cert_path.read_bytes()

    again = ensure_cert(tmp_path)
    assert again == created
    assert cert_path.read_bytes() == again[0].read_bytes()

    from cryptography import x509

    certificate = x509.load_pem_x509_certificate(cert_path.read_bytes())
    san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    ips = {str(entry) for entry in san.get_values_for_type(x509.IPAddress)}
    assert set(local_ipv4s()) <= ips


@pytest.fixture()
def secure_server(tmp_path):
    tls = ensure_cert(tmp_path)
    assert tls is not None
    hub = Hub(pin="123456")
    server = MasterServer(
        hub,
        host="127.0.0.1",
        http_port=free_port(),
        redirect_port=None,
        slave_dir=SLAVE_DIR,
        tls=tls,
    )
    server.start()
    assert server.wait_ready(10)
    assert server.secure is True
    yield server
    server.stop()


def test_https_serves_slave_page(secure_server):
    context = ssl._create_unverified_context()  # noqa: S323 - sertifikat self-signed
    url = f"https://127.0.0.1:{secure_server.http_port}/api/info"
    with urllib.request.urlopen(url, timeout=5, context=context) as response:
        info = json.loads(response.read())
    assert info["secureContext"] is True
    # Origin yang sama dengan halaman: HP tidak perlu menerima sertifikat dua kali.
    assert info["wsUrl"] == f"wss://127.0.0.1:{secure_server.http_port}/ws"


def test_wss_stream_over_tls(secure_server):
    context = ssl._create_unverified_context()  # noqa: S323
    status, body, _ = _post_json(
        f"https://127.0.0.1:{secure_server.http_port}/api/pair",
        {"pin": "123456", "deviceId": "tls-dev", "name": "HP TLS"},
        context,
    )
    assert status == 200, body
    token = json.loads(body)["token"]

    with contextlib.ExitStack() as stack:
        connection = stack.enter_context(
            websockets_sync.connect(
                f"wss://127.0.0.1:{secure_server.http_port}/ws",
                ssl=context,
                open_timeout=5,
            )
        )
        connection.send(
            json.dumps(
                {"type": "hello", "token": token, "deviceId": "tls-dev", "name": "HP TLS"}
            )
        )
        assert json.loads(connection.recv(timeout=5))["type"] == "welcome"
        connection.send(jpeg())

        deadline = time.time() + 5
        camera = None
        while time.time() < deadline:
            with urllib.request.urlopen(
                f"https://127.0.0.1:{secure_server.http_port}/api/status",
                timeout=5,
                context=context,
            ) as response:
                payload = json.loads(response.read())
            if payload["cameras"]:
                camera = payload["cameras"][0]
                break
            time.sleep(0.05)

    assert camera is not None
    assert camera["width"] == 64 and camera["height"] == 36
    assert camera["name"] == "HP TLS"


def _post_json(url: str, payload: dict, context):
    data = json.dumps(payload).encode()
    request = urllib.request.Request(
        url, data=data, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=5, context=context) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def test_rank_ipv4s_prefers_default_route_over_virtual_adapters():
    """Adapter virtual (WSL/Hyper-V/VPN) tidak boleh jadi alamat utama.

    Kalau alamat itu yang tampil di jendela master, HP gagal memuat halaman
    walau server jalan — inilah keluhan "client tidak mendeteksi server".
    """
    order = rank_ipv4s(
        ["172.28.16.1", "169.254.10.20", "10.0.0.7", "192.168.1.5", "127.0.0.1"],
        preferred="10.0.0.7",
    )
    assert order[0] == "10.0.0.7"
    assert order.index("192.168.1.5") < order.index("172.28.16.1")
    assert order.index("172.28.16.1") < order.index("169.254.10.20")
    assert order[-1] == "127.0.0.1"


def test_primary_ip_is_never_loopback_or_virtual_when_lan_exists():
    assert primary_ip() == local_ipv4s()[0]
    if len(local_ipv4s()) > 1:
        assert not primary_ip().startswith("127.")


def test_urls_caches_local_address_lookup(monkeypatch):
    """Pencarian alamat lokal tidak boleh diulang di setiap permintaan.

    /api/info, /api/status, siaran penemuan, dan refresh jendela master semuanya
    memanggil urls(). Kalau setiap panggilan menjalankan getaddrinfo(), HP bisa
    menunggu lama sampai fetch()-nya dianggap gagal.
    """
    import master.server as server_module

    calls: list[int] = []

    def fake_local_ipv4s():
        calls.append(1)
        return ["127.0.0.1", "192.168.1.5", "172.28.16.1"]

    monkeypatch.setattr(server_module, "local_ipv4s", fake_local_ipv4s)
    server = MasterServer(Hub(pin="123456"), http_port=8443, tls=None, slave_dir=SLAVE_DIR)
    server.url_ip = "192.168.1.5"

    first = server.urls()
    server.urls()
    server.urls()
    assert len(calls) == 1, "alamat lokal dihitung ulang di setiap permintaan"
    assert first["alternates"] == ["http://172.28.16.1:8443/"]

    # Setelah TTL lewat, alamat dihitung ulang (mis. Wi-Fi pindah jaringan).
    server._alt_ips_at = 0.0
    server.urls()
    assert len(calls) == 2


def test_urls_expose_alternate_addresses():
    server = MasterServer(Hub(pin="123456"), http_port=8443, tls=None, slave_dir=SLAVE_DIR)
    urls = server.urls()
    assert urls["app"] == f"http://{urls['ip']}:8443/"
    assert all(url.startswith("http://") and url.endswith(":8443/") for url in urls["alternates"])
    assert all(not url.split("//")[1].startswith("127.") for url in urls["alternates"])
