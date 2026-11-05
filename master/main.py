"""Titik masuk aplikasi master.

Contoh:
    python -m master.main
    python -m master.main --pin 123456 --width 1920 --height 1080
    python -m master.main --headless
"""

from __future__ import annotations

import argparse
import sys
import time

from . import config
from .hub import Hub
from .server import MasterServer
from .tls import ensure_cert
from .vcam import VirtualCamera, obs_virtual_camera_installed, obs_virtual_camera_ready


def _echo(text: str = "") -> None:
    """Tulis ke konsol tanpa gagal saat build --windowed (sys.stdout = None)."""
    stream = sys.stdout
    if stream is None:
        return
    try:
        stream.write(text + "\n")
        stream.flush()
    except (OSError, ValueError):
        return


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="giga-mastercam",
        description="Terima kamera HP lewat Wi-Fi dan jadikan virtual camera di PC.",
    )
    parser.add_argument("--pin", default=None, help="PIN 6 digit (default: acak)")
    parser.add_argument("--max-cameras", type=int, default=config.MAX_CAMERAS, help="maksimal kamera (<=8)")
    parser.add_argument(
        "--http-port",
        type=int,
        default=None,
        help="port HTTPS halaman HP + REST API + WebSocket",
    )
    parser.add_argument(
        "--ws-port",
        type=int,
        default=None,
        help=argparse.SUPPRESS,  # lama: WebSocket kini di port yang sama
    )
    parser.add_argument("--width", type=int, default=config.DEFAULT_OUT_WIDTH, help="lebar output virtual camera")
    parser.add_argument("--height", type=int, default=config.DEFAULT_OUT_HEIGHT, help="tinggi output virtual camera")
    parser.add_argument("--fps", type=int, default=config.DEFAULT_OUT_FPS, help="frame rate output virtual camera")
    parser.add_argument("--no-tls", action="store_true", help="sajikan HTTP biasa (kamera HP akan diblokir browser)")
    parser.add_argument("--no-vcam", action="store_true", help="jangan aktifkan virtual camera")
    parser.add_argument("--headless", action="store_true", help="tanpa jendela desktop")
    return parser.parse_args(argv)


def banner(server: MasterServer, hub: Hub, vcam: VirtualCamera) -> str:
    urls = server.urls()
    status = vcam.status()
    lines = [
        "",
        "=" * 62,
        f" {config.APP_NAME} {config.VERSION}",
        "-" * 62,
        f" Halaman HP  : {urls['app']}",
        f" WebSocket   : {urls['ws']}",
        f" PIN         : {hub.pin}",
        f" Kamera      : maksimal {hub.max_cameras} HP sekaligus",
    ]
    if not vcam.enabled:
        lines.append(" Virtual cam : dimatikan (--no-vcam)")
    elif status["available"]:
        lines.append(f" Virtual cam : AKTIF ({status['size']})")
    else:
        lines.append(f" Virtual cam : BELUM AKTIF - {status['error']}")

    if vcam.enabled and not obs_virtual_camera_ready():
        if obs_virtual_camera_installed():
            lines.append("               OBS ada, tapi 'OBS Virtual Camera' belum terdaftar:")
            lines.append("               buka OBS > Start Virtual Camera > tutup OBS.")
        else:
            lines.append("               Pasang OBS Studio (butuh driver virtual camera-nya).")
    lines.append("=" * 62)
    lines.append(" Buka URL di atas dari HP (satu jaringan Wi-Fi), terima")
    lines.append(" peringatan sertifikat, masukkan PIN, lalu 'Mulai kirim'.")
    lines.append("")
    return "\n".join(lines)


def run(args: argparse.Namespace) -> int:
    hub = Hub(max_cameras=args.max_cameras, pin=args.pin or None)

    tls = None
    if not args.no_tls:
        tls = ensure_cert(config.CERT_DIR)
        if tls is None:
            _echo("[!] Sertifikat HTTPS tidak bisa dibuat.")
            _echo("    Pasang dulu: pip install cryptography")
            _echo("    Tanpa HTTPS, browser HP akan memblokir kamera.")
        else:
            _echo("[!] Mode --no-tls: browser modern memblokir kamera pada HTTP biasa.")

    vcam = VirtualCamera(
        hub,
        width=args.width,
        height=args.height,
        fps=args.fps,
        enabled=not args.no_vcam,
    )
    server = MasterServer(
        hub,
        http_port=args.http_port,
        tls=tls,
        vcam_status_provider=vcam.status,
    )

    try:
        server.start()
    except OSError as exc:
        _echo(f"[x] Port tidak bisa dipakai: {exc}")
        _echo("    Coba port lain, misal: --http-port 9443")
        return 1

    vcam.start()
    _echo(banner(server, hub, vcam))

    def shutdown() -> None:
        vcam.stop()
        server.stop()

    try:
        if args.headless:
            while True:
                time.sleep(0.5)
        else:
            try:
                from .ui import run_ui
            except Exception as exc:  # tkinter tidak tersedia
                _echo(f"[!] UI desktop tidak bisa dibuka ({exc}); jalan mode headless.")
                while True:
                    time.sleep(0.5)
            else:
                run_ui(hub, server, vcam, on_close=shutdown)
    except KeyboardInterrupt:
        _echo("\nBerhenti…")
    finally:
        shutdown()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.width % 2 or args.height % 2:
        _echo("[x] --width dan --height harus angka genap (format NV12).")
        return 2
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
