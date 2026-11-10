"""Tes penemuan server lewat UDP (dipakai tombol "Cari PC otomatis" di HP)."""

from __future__ import annotations

import json
import socket

from master.config import SLAVE_DIR
from master.discovery import DiscoveryResponder, is_discovery_request
from master.hub import Hub
from master.server import MasterServer


def free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ask(port: int, payload: bytes, timeout: float = 2.0):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(payload, ("127.0.0.1", port))
        try:
            data, _ = sock.recvfrom(4096)
        except socket.timeout:
            return None
    return data


def test_responder_answers_with_connectable_url():
    hub = Hub(pin="123456")
    server = MasterServer(hub, host="127.0.0.1", http_port=8443, redirect_port=None, slave_dir=SLAVE_DIR)
    responder = DiscoveryResponder(
        server.urls, max_cameras=hub.max_cameras, pin_required=hub.pin_required
    )
    port = free_udp_port()
    assert responder.start(port=port) is True
    try:
        reply = ask(port, json.dumps({"type": "discover", "app": "gigacam"}).encode())
        assert reply is not None, "master tidak menjawab siaran penemuan"
        info = json.loads(reply)
        assert info["type"] == "gigacam-server"
        assert info["url"] == server.urls()["app"]
        assert info["url"].endswith(":8443/")
        assert info["port"] == 8443
        assert info["maxCameras"] == hub.max_cameras
        assert info["pinRequired"] is True
        # PIN dan token tidak boleh ikut terkirim ke jaringan.
        assert "pin" not in info and "token" not in info
        assert hub.pin not in reply.decode("utf-8")
    finally:
        responder.stop()


def test_responder_accepts_plain_text_probe_and_ignores_garbage():
    hub = Hub(pin="123456")
    server = MasterServer(hub, host="127.0.0.1", http_port=8443, redirect_port=None, slave_dir=SLAVE_DIR)
    responder = DiscoveryResponder(server.urls)
    port = free_udp_port()
    assert responder.start(port=port) is True
    try:
        assert ask(port, b"GIGACAM?") is not None
        assert ask(port, b"halo dunia", timeout=0.6) is None
        assert ask(port, b'{"type":"lain"}', timeout=0.6) is None
    finally:
        responder.stop()


def test_stop_releases_port_and_running_flag():
    hub = Hub(pin="123456")
    server = MasterServer(hub, host="127.0.0.1", http_port=8443, redirect_port=None, slave_dir=SLAVE_DIR)
    responder = DiscoveryResponder(server.urls)
    port = free_udp_port()
    assert responder.start(port=port) is True
    assert responder.running is True
    responder.stop()
    assert responder.running is False
    assert ask(port, b"GIGACAM?", timeout=0.5) is None

    # Port bisa dipakai lagi setelah stop (mis. master dijalankan ulang).
    again = DiscoveryResponder(server.urls)
    assert again.start(port=port) is True
    again.stop()


def test_request_filter():
    assert is_discovery_request(b'{"type":"discover"}') is True
    assert is_discovery_request(b"GIGACAM?") is True
    assert is_discovery_request(b"") is False
    assert is_discovery_request(b"bukan json") is False
    assert is_discovery_request(b"[1,2,3]") is False
