"""Tes output startup (banner) supaya tidak ada baris status ganda."""

from __future__ import annotations

from master.hub import Hub
from master.main import banner


class StubServer:
    def urls(self) -> dict:
        return {
            "app": "https://192.168.1.5:8443/",
            "ws": "wss://192.168.1.5:8444/ws",
            "ip": "192.168.1.5",
            "httpPort": 8443,
            "wsPort": 8444,
            "secure": True,
        }


class StubVcam:
    def __init__(self, enabled=True, available=True, error=None) -> None:
        self.enabled = enabled
        self.available = available
        self.error = error

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "available": self.available,
            "backend": "obs-virtual-camera",
            "size": "1280x720@30",
            "frames": 0,
            "fps": 0.0,
            "sourceSlot": None,
            "error": self.error,
            "driverInstalled": True,
            "obsInstalled": True,
            "driverHint": None,
        }


def cam_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(" Virtual cam")]


def test_banner_reports_active_virtual_camera_once():
    hub = Hub(pin="123456")
    lines = cam_lines(banner(StubServer(), hub, StubVcam()))
    assert len(lines) == 1
    assert "AKTIF" in lines[0]
    assert "8443" in banner(StubServer(), hub, StubVcam())
    assert "PIN         : 123456" in banner(StubServer(), hub, StubVcam())


def test_banner_reports_disabled_virtual_camera_once():
    lines = cam_lines(banner(StubServer(), Hub(pin="1"), StubVcam(enabled=False, available=False)))
    assert len(lines) == 1
    assert "dimatikan" in lines[0]


def test_banner_reports_failure_reason():
    lines = cam_lines(
        banner(
            StubServer(),
            Hub(pin="1"),
            StubVcam(available=False, error="shared memory gagal"),
        )
    )
    assert len(lines) == 1
    assert "BELUM AKTIF" in lines[0]
    assert "shared memory gagal" in lines[0]
