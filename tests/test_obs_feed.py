"""Tes feed kamera untuk OBS (opsi A).

OBS memakai Browser Source yang menarik ``/obs/<slot>`` lalu ``/mjpeg/<slot>``.
Karena OBS menolak sertifikat self-signed, kedua rute itu dilayani di port HTTP
biasa — tetapi hanya untuk loopback. Permintaan lain tetap dialihkan ke HTTPS.
"""

from __future__ import annotations

import http.client
import io
import json
import socket
import ssl
import time

import pytest
from PIL import Image

from master.config import SLAVE_DIR
from master.hub import Hub
from master.server import MasterServer

pytest.importorskip("cryptography")
websockets_sync = pytest.importorskip("websockets.sync.client")

from master.tls import ensure_cert  # noqa: E402


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def jpeg(width=160, height=90) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (30, 90, 200)).save(buffer, "JPEG")
    return buffer.getvalue()


@pytest.fixture()
def server(tmp_path):
    tls = ensure_cert(tmp_path)
    assert tls is not None
    instance = MasterServer(
        Hub(pin="123456"),
        host="127.0.0.1",
        http_port=free_port(),
        redirect_port=free_port(),
        slave_dir=SLAVE_DIR,
        tls=tls,
    )
    instance.start()
    assert instance.wait_ready(10)
    yield instance
    instance.stop()


def get(server, path: str, timeout: float = 5.0) -> http.client.HTTPResponse:
    connection = http.client.HTTPConnection("127.0.0.1", server.redirect_port, timeout=timeout)
    connection.request("GET", path)
    return connection.getresponse()


def test_loopback_mjpeg_served_without_tls(server):
    response = get(server, "/mjpeg/0")
    try:
        assert response.status == 200, "OBS harus dapat feed tanpa sertifikat"
        assert response.getheader("Content-Type", "").startswith("multipart/x-mixed-replace")
    finally:
        response.close()


def test_obs_page_is_self_contained(server):
    response = get(server, "/obs/3")
    try:
        assert response.status == 200
        body = response.read().decode("utf-8")
    finally:
        response.close()
    assert "const slot = 3" in body, "halaman harus menunjuk slot yang diminta"
    assert "'/mjpeg/' + slot" in body, "halaman harus menarik stream MJPEG"
    assert "object-fit" in body, "gambar harus memenuhi kanvas tanpa distorsi"
    assert "menyambung ulang" in body, "halaman harus menyambung ulang sendiri"


def test_obs_index_lists_every_slot(server):
    response = get(server, "/obs")
    try:
        body = response.read().decode("utf-8")
    finally:
        response.close()
    for slot in range(8):
        assert f"/obs/{slot}" in body


def test_obs_rejects_unknown_slot(server):
    response = get(server, "/obs/9")
    try:
        assert response.status == 400
    finally:
        response.close()


def test_non_camera_paths_still_redirect_to_https(server):
    for path in ("/", "/api/info", "/ws"):
        response = get(server, path)
        try:
            assert response.status == 302, f"{path} seharusnya dialihkan ke HTTPS"
            assert response.getheader("Location", "").startswith("https://")
        finally:
            response.close()


def test_frames_flow_through_plain_port(server):
    """Frame dari HP benar-benar sampai ke OBS lewat port 8080."""
    import urllib.request

    request = urllib.request.Request(
        f"https://127.0.0.1:{server.http_port}/api/pair",
        data=json.dumps({"pin": "123456", "deviceId": "obs-1", "name": "HP"}).encode(),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    # Port HTTPS memakai sertifikat self-signed: verifikasi dimatikan khusus tes.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(request, timeout=5, context=context) as response:
        token = json.loads(response.read())["token"]

    with websockets_sync.connect(
        f"wss://127.0.0.1:{server.http_port}/ws",
        ssl=context,
        open_timeout=5,
        max_size=8 * 1024 * 1024,
    ) as ws:
        ws.send(json.dumps({"type": "hello", "token": token, "deviceId": "obs-1", "name": "HP"}))
        assert json.loads(ws.recv(timeout=5))["type"] == "welcome"
        frame = jpeg()

        for _ in range(3):  # pastikan sudah ada frame sebelum pembaca mulai
            ws.send(frame)
            time.sleep(0.05)

        connection = http.client.HTTPConnection("127.0.0.1", server.redirect_port, timeout=5)
        connection.request("GET", "/mjpeg/0")
        response = connection.getresponse()
        assert response.status == 200
        received = b""
        try:
            for _ in range(40):
                # read1(): ambil apa pun yang tersedia, jangan tunggu penuh buffer
                chunk = response.read1(4096)
                if chunk:
                    received += chunk
                if b"\xff\xd8\xff" in received:
                    break
                ws.send(frame)
        finally:
            response.close()
            connection.close()
        assert b"\xff\xd8\xff" in received, "stream OBS harus berisi JPEG"
