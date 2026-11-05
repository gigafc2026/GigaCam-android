"""Tes protokol WebSocket sendiri (RFC 6455) di port yang sama dengan HTTPS.

Klien di sini adalah library ``websockets`` yang standar, jadi implementasi
sendiri (handshake, masking, panjang 16/64 bit, fragmentasi, ping/pong, close)
diuji terhadap peer yang patuh spesifikasi — bukan terhadap dirinya sendiri.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import socket
import struct
import time

import numpy as np
import pytest
from PIL import Image

from master.config import SLAVE_DIR
from master.hub import Hub
from master.server import MasterServer
from master.wsserver import GUID, accept_key

websockets_sync = pytest.importorskip("websockets.sync.client")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def jpeg(width=128, height=72) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (40, 120, 220)).save(buffer, "JPEG")
    return buffer.getvalue()


@pytest.fixture()
def server():
    hub = Hub(pin="123456")
    instance = MasterServer(
        hub, host="127.0.0.1", http_port=free_port(), redirect_port=None, slave_dir=SLAVE_DIR
    )
    instance.start()
    assert instance.wait_ready(10)
    yield instance
    instance.stop()


def pair(server, device="dev-1") -> str:
    import urllib.request

    request = urllib.request.Request(
        f"http://127.0.0.1:{server.http_port}/api/pair",
        data=json.dumps({"pin": "123456", "deviceId": device, "name": "HP"}).encode(),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.loads(response.read())["token"]


def raw_handshake(server, path="/ws"):
    sock = socket.create_connection(("127.0.0.1", server.http_port), timeout=5)
    key = base64.b64encode(b"0123456789abcdef").decode()
    request = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: 127.0.0.1:{server.http_port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n\r\n"
    )
    sock.sendall(request.encode())
    response = b""
    while b"\r\n\r\n" not in response:
        chunk = sock.recv(4096)
        if not chunk:
            break
        response += chunk
    return sock, key, response.decode("latin-1")


def masked_frame(opcode: int, payload: bytes, fin: bool = True) -> bytes:
    mask = b"\x37\xfa\x21\x3d"
    header = bytearray([(0x80 if fin else 0) | opcode])
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack(">H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack(">Q", length))
    header.extend(mask)
    body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return bytes(header) + body


def test_accept_key_matches_rfc6455():
    key = "dGhlIHNhbXBsZSBub25jZQ=="
    assert accept_key(key) == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
    assert hashlib.sha1((key + GUID).encode()).digest()  # sanity


def test_handshake_headers(server):
    sock, key, response = raw_handshake(server)
    try:
        first_line = response.splitlines()[0]
        assert "101" in first_line, response
        assert accept_key(key) in response
        assert "upgrade: websocket" in response.lower()
    finally:
        sock.close()


def test_non_websocket_request_gets_426(server):
    import urllib.error
    import urllib.request

    try:
        urllib.request.urlopen(f"http://127.0.0.1:{server.http_port}/ws", timeout=5)
    except urllib.error.HTTPError as error:
        assert error.code == 426
    else:  # pragma: no cover
        raise AssertionError("/ws seharusnya menolak GET biasa")


def test_binary_frames_over_125_bytes(server):
    token = pair(server)
    frame = jpeg(320, 180)
    assert len(frame) > 125
    with websockets_sync.connect(
        f"ws://127.0.0.1:{server.http_port}/ws", open_timeout=5, max_size=8 * 1024 * 1024
    ) as ws:
        ws.send(json.dumps({"type": "hello", "token": token, "deviceId": "dev-1", "name": "HP"}))
        assert json.loads(ws.recv(timeout=5))["type"] == "welcome"
        ws.send(frame)
        deadline = time.time() + 5
        while time.time() < deadline:
            camera = server.hub.camera(0)
            if camera is not None and camera.frames >= 1:
                break
            time.sleep(0.05)
        # Dicek sebelum socket ditutup: penutupan socket memang mengosongkan slot.
        camera = server.hub.camera(0)
        assert camera is not None
        assert camera.frames == 1
        assert (camera.width, camera.height) == (320, 180)
        assert camera.jpeg == frame


def test_large_frame_uses_64bit_length(server):
    token = pair(server)
    noise = np.random.randint(0, 255, (720, 1280, 3), dtype=np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(noise).save(buffer, "JPEG", quality=90)
    big = buffer.getvalue()
    assert len(big) > 65535, "butuh payload besar agar panjang 64-bit terpakai"
    with websockets_sync.connect(
        f"ws://127.0.0.1:{server.http_port}/ws", open_timeout=5, max_size=8 * 1024 * 1024
    ) as ws:
        ws.send(json.dumps({"type": "hello", "token": token, "deviceId": "dev-1", "name": "HP"}))
        ws.recv(timeout=5)
        ws.send(big)
        deadline = time.time() + 5
        while time.time() < deadline:
            camera = server.hub.camera(0)
            if camera is not None and camera.jpeg is not None:
                break
            time.sleep(0.05)
        camera = server.hub.camera(0)
        assert camera is not None
        assert camera.jpeg == big
        assert (camera.width, camera.height) == (1280, 720)


def test_fragmented_message_is_reassembled(server):
    token = pair(server)
    frame = jpeg(640, 360)
    half = len(frame) // 2

    sock, _, response = raw_handshake(server)
    try:
        assert "101" in response.splitlines()[0]
        sock.sendall(
            masked_frame(0x1, json.dumps({"type": "hello", "token": token, "deviceId": "dev-1"}).encode())
        )
        time.sleep(0.2)
        sock.sendall(masked_frame(0x2, frame[:half], fin=False))
        sock.sendall(masked_frame(0x0, frame[half:], fin=True))

        deadline = time.time() + 5
        while time.time() < deadline:
            camera = server.hub.camera(0)
            if camera is not None and camera.jpeg is not None:
                break
            time.sleep(0.05)
        camera = server.hub.camera(0)
        assert camera is not None
        assert camera.jpeg == frame, "frame hasil fragmentasi harus utuh"
    finally:
        sock.close()


def test_ping_is_answered_with_pong(server):
    sock, _, _ = raw_handshake(server)
    try:
        sock.sendall(masked_frame(0x9, b"halo"))
        sock.settimeout(5)
        data = sock.recv(16)
        assert data[0] & 0x0F == 0xA, f"opcode pong tidak diterima: {data!r}"
        assert b"halo" in data
    finally:
        sock.close()


def test_close_frame_ends_session_and_frees_slot(server):
    token = pair(server)
    ws = websockets_sync.connect(
        f"ws://127.0.0.1:{server.http_port}/ws",
        open_timeout=5,
        max_size=8 * 1024 * 1024,
        legacy=True,
    )
    try:
        ws.send(json.dumps({"type": "hello", "token": token, "deviceId": "dev-1", "name": "HP"}))
        ws.recv(timeout=5)
        assert server.hub.camera(0) is not None
    finally:
        ws.close()

    deadline = time.time() + 5
    while time.time() < deadline and server.hub.camera(0) is not None:
        time.sleep(0.05)
    assert server.hub.camera(0) is None, "slot harus dikosongkan setelah socket ditutup"


def test_unmasked_client_frame_is_rejected(server):
    sock, _, _ = raw_handshake(server)
    try:
        # frame tanpa mask: hanya header + payload
        sock.sendall(bytes([0x81, 0x02]) + b"hi")
        sock.settimeout(5)
        data = sock.recv(16)
        assert not data or (data[0] & 0x0F) == 0x8, "server harus menutup koneksi"
    finally:
        sock.close()


def test_eight_clients_can_stream_concurrently(server):
    connections = []
    try:
        for index in range(8):
            token = pair(server, device=f"dev-{index}")
            ws = websockets_sync.connect(
                f"ws://127.0.0.1:{server.http_port}/ws",
                open_timeout=5,
                max_size=8 * 1024 * 1024,
                legacy=True,
            )
            ws.send(
                json.dumps(
                    {"type": "hello", "token": token, "deviceId": f"dev-{index}", "name": f"HP {index}"}
                )
            )
            assert json.loads(ws.recv(timeout=5))["type"] == "welcome"
            connections.append(ws)

        assert len(server.hub.cameras()) == 8
        for ws in connections:
            ws.send(jpeg(64, 36))

        deadline = time.time() + 5
        while time.time() < deadline:
            if all(c.frames >= 1 for c in server.hub.cameras()):
                break
            time.sleep(0.05)
        assert all(c.frames >= 1 for c in server.hub.cameras())
    finally:
        for ws in connections:
            ws.close()
