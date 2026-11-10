"""Tes end-to-end: REST API, halaman statis, dan kanal WebSocket frame."""

from __future__ import annotations

import contextlib
import io
import json
import socket
import time
import urllib.error
import urllib.request

import pytest
from PIL import Image

from master.config import SLAVE_DIR
from master.hub import Hub
from master.server import MasterServer

websockets_sync = pytest.importorskip("websockets.sync.client")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def jpeg_bytes(width=96, height=54, color=(0, 160, 90)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, "JPEG")
    return buffer.getvalue()


@pytest.fixture()
def server():
    hub = Hub(pin="123456")
    instance = MasterServer(
        hub,
        host="127.0.0.1",
        http_port=free_port(),
        redirect_port=None,
        slave_dir=SLAVE_DIR,
    )
    instance.start()
    assert instance.wait_ready(10), "server tidak siap"
    yield instance
    instance.stop()


def http_get(server, path, method="GET", payload=None):
    url = f"http://127.0.0.1:{server.http_port}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        url, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def ws_connect(server):
    # WebSocket sengaja berada di port yang sama dengan halaman (satu origin).
    return websockets_sync.connect(
        f"ws://127.0.0.1:{server.http_port}/ws", open_timeout=5, max_size=8 * 1024 * 1024
    )


def hello(server, pin="123456", device="dev-1", name="HP Tes"):
    status, body, _ = http_get(
        server, "/api/pair", "POST", {"pin": pin, "deviceId": device, "name": name}
    )
    assert status == 200, body
    return json.loads(body)


def wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_info_endpoint(server):
    status, body, headers = http_get(server, "/api/info")
    assert status == 200
    info = json.loads(body)
    assert info["maxCameras"] == 8
    assert info["wsUrl"].endswith(f":{server.http_port}/ws")
    assert info["capture"]["presets"]
    assert headers["Cache-Control"] == "no-store"


def test_static_slave_files(server):
    status, body, headers = http_get(server, "/")
    assert status == 200
    assert b"GigaCam" in body
    assert "text/html" in headers["Content-Type"]

    status, body, headers = http_get(server, "/app.js")
    assert status == 200
    assert "javascript" in headers["Content-Type"]
    assert b"getUserMedia" in body

    status, _, headers = http_get(server, "/style.css")
    assert status == 200 and "text/css" in headers["Content-Type"]

    status, _, _ = http_get(server, "/..%2fmaster%2fhub.py")
    assert status in (403, 404)


def test_pairing_rejects_wrong_pin(server):
    status, body, _ = http_get(server, "/api/pair", "POST", {"pin": "000000"})
    assert status == 403
    assert "PIN" in json.loads(body)["error"]

    status, body, _ = http_get(server, "/api/pair", "POST", {"pin": "123456", "deviceId": "d1"})
    assert status == 200
    assert json.loads(body)["token"]


def test_websocket_stream_end_to_end(server):
    pairing = hello(server)
    frame = jpeg_bytes(160, 90)

    with ws_connect(server) as socket_ws:
        socket_ws.send(
            json.dumps(
                {
                    "type": "hello",
                    "token": pairing["token"],
                    "deviceId": "dev-1",
                    "name": "HP Tes",
                }
            )
        )
        welcome = json.loads(socket_ws.recv(timeout=5))
        assert welcome["type"] == "welcome"
        assert welcome["slot"] == 0

        socket_ws.send(frame)
        assert wait_for(lambda: json.loads(http_get(server, "/api/status")[1])["cameras"])

        status, body, headers = http_get(server, "/api/status")
        payload = json.loads(body)
        camera = payload["cameras"][0]
        assert camera["frames"] >= 1
        assert camera["width"] == 160 and camera["height"] == 90
        assert payload["activeSlot"] == 0

        status, jpeg, headers = http_get(server, "/api/frame/0.jpg")
        assert status == 200
        assert headers["Content-Type"] == "image/jpeg"
        assert jpeg == frame

    assert wait_for(lambda: not json.loads(http_get(server, "/api/status")[1])["cameras"])


def test_handler_error_returns_json_instead_of_closing(server, monkeypatch):
    """Kesalahan di handler harus jadi HTTP 500, bukan socket ditutup.

    Socket yang ditutup tanpa jawaban adalah sumber pesan browser
    "network error when attempting to fetch resource".
    """

    def boom(self):
        raise RuntimeError("boom")

    monkeypatch.setattr(MasterServer, "urls", boom)
    # /api/status memakai urls(); /api/info menyusun jawabannya sendiri.
    status, body, headers = http_get(server, "/api/status")
    assert status == 500
    assert "boom" in json.loads(body)["error"]
    assert "application/json" in headers["Content-Type"]


def test_websocket_rejects_bad_token(server):
    with ws_connect(server) as socket_ws:
        socket_ws.send(json.dumps({"type": "hello", "token": "palsu"}))
        message = json.loads(socket_ws.recv(timeout=5))
        assert message["type"] == "error"
        assert message["code"] == 4001


def test_ninth_camera_is_rejected(server):
    with contextlib.ExitStack() as stack:
        for index in range(8):
            pairing = hello(server, device=f"dev-{index}", name=f"HP {index}")
            socket_ws = stack.enter_context(ws_connect(server))
            socket_ws.send(
                json.dumps(
                    {
                        "type": "hello",
                        "token": pairing["token"],
                        "deviceId": f"dev-{index}",
                        "name": f"HP {index}",
                    }
                )
            )
            assert json.loads(socket_ws.recv(timeout=5))["type"] == "welcome"

        assert wait_for(
            lambda: len(json.loads(http_get(server, "/api/status")[1])["cameras"]) == 8
        )

        # HP ke-9 sudah ditolak sejak pairing (lebih cepat & jelas).
        status, body, _ = http_get(
            server, "/api/pair", "POST", {"pin": "123456", "deviceId": "dev-extra", "name": "HP 9"}
        )
        assert status == 409
        assert "8" in json.loads(body)["error"]

        # Kalau tetap memaksa lewat token, WebSocket menolak dengan 4029.
        token = server.hub.pair("123456", "dev-extra", "HP 9", "127.0.0.1")
        socket_ws = stack.enter_context(ws_connect(server))
        socket_ws.send(
            json.dumps(
                {"type": "hello", "token": token, "deviceId": "dev-extra", "name": "HP 9"}
            )
        )
        message = json.loads(socket_ws.recv(timeout=5))
        assert message["type"] == "error"
        assert message["code"] == 4029
