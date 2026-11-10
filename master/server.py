"""Server LAN master: halaman HP (slave), REST API, dan WebSocket frame.

Semua berjalan di SATU port (default 8443, TLS). WebSocket ikut di port yang
sama supaya HP tidak perlu memercayai sertifikat self-signed dua kali: browser
memperlakukan port berbeda sebagai origin TLS berbeda, dan sebagian browser
menolak `wss` di port lain walau halamannya sudah dibuka.
"""

from __future__ import annotations

import json
import ssl
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from .config import (
    APP_NAME,
    CAPTURE_PRESETS,
    DEFAULT_CAPTURE_FPS,
    DEFAULT_CAPTURE_HEIGHT,
    DEFAULT_CAPTURE_WIDTH,
    DEFAULT_HTTP_PORT,
    DEFAULT_JPEG_QUALITY,
    DEFAULT_PLAIN_HTTP_PORT,
    MAX_CAMERAS,
    MAX_FRAME_BYTES,
    REDIRECT_PORT,
    SLAVE_DIR,
    VERSION,
)
from .frames import jpeg_size
from .hub import Hub
from .tls import local_ipv4s, primary_ip
from .wsserver import Heartbeat, WebSocket, WsClosed

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".webmanifest": "application/manifest+json",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

LOOPBACK = {"127.0.0.1", "::1", "localhost"}

# Halaman pembungkus untuk Browser Source OBS. ``__SLOT__`` diganti nomor slot.
_OBS_PAGE = """<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<title>GigaCam — feed OBS</title>
<style>
  html, body { margin: 0; height: 100%; background: #000; overflow: hidden; }
  #feed { width: 100%; height: 100%; object-fit: contain; display: block; }
  #note {
    position: absolute; inset: 0; display: flex; align-items: center;
    justify-content: center; color: #9aa4b2;
    font: 16px system-ui, -apple-system, sans-serif; background: #000;
  }
</style>
</head>
<body>
<img id="feed" alt="" />
<div id="note">menunggu kamera…</div>
<script>
(() => {
  const slot = __SLOT__;
  const img = document.getElementById('feed');
  const note = document.getElementById('note');
  let tries = 0;

  function start() {
    note.style.display = 'flex';
    note.textContent = 'menunggu kamera ' + (slot + 1) + '…';
    img.src = '/mjpeg/' + slot + '?t=' + Date.now();
  }

  img.addEventListener('load', () => {
    tries = 0;
    if (img.naturalWidth > 0) note.style.display = 'none';
  });

  img.addEventListener('error', () => {
    note.style.display = 'flex';
    note.textContent = 'menyambung ulang ke kamera ' + (slot + 1) + '…';
    setTimeout(start, Math.min(5000, 400 * Math.pow(1.6, tries++)));
  });

  start();
})();
</script>
</body>
</html>
"""


class _AppHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "GigaCam"
    sys_version = ""

    # ------------------------------------------------------------- utilitas
    @property
    def app(self) -> "MasterServer":
        return self.server.app  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 - API stdlib
        if not getattr(self.server, "quiet", True):
            super().log_message(fmt, *args)

    def _send(
        self,
        status: int,
        body: bytes = b"",
        ctype: str = "text/plain; charset=utf-8",
        headers: dict | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if length <= 0 or length > 64 * 1024:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def _is_loopback(self) -> bool:
        addr = (self.client_address or ("", 0))[0]
        return addr in LOOPBACK

    def _host_only(self) -> str:
        host = (self.headers.get("Host") or "").strip()
        if not host:
            return self.app.url_ip
        if host.startswith("["):  # IPv6 literal
            return host[1 : host.find("]")]
        return host.rsplit(":", 1)[0] or self.app.url_ip

    # ---------------------------------------------------------------- GET
    def do_GET(self) -> None:  # noqa: N802 - API stdlib
        try:
            self._route()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:  # pragma: no cover - jalur darurat
            # Tanpa ini socket ditutup tanpa jawaban, dan browser hanya melaporkan
            # "network error when attempting to fetch resource" tanpa sebab.
            self.app.hub.log(f"GET {self.path} gagal: {exc}")
            try:
                self._json(500, {"error": f"server error: {exc}"})
            except OSError:
                pass

    def _route(self) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/ws":
            return self._ws_session()
        if path in ("/", "/index.html"):
            return self._static("index.html")
        if path == "/api/info":
            return self._api_info()
        if path == "/api/status":
            return self._api_status()
        if path.startswith("/api/frame/"):
            return self._api_frame(path.rsplit("/", 1)[-1])
        if path.startswith("/mjpeg/"):
            return self._mjpeg(path.rsplit("/", 1)[-1])
        if path == "/obs" or path.startswith("/obs/"):
            return self._obs(path)
        if path == "/health":
            return self._json(200, {"ok": True, "app": APP_NAME, "version": VERSION})
        return self._static(path.lstrip("/"))

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_POST(self) -> None:  # noqa: N802
        try:
            path = unquote(urlparse(self.path).path)
            if path == "/api/pair":
                return self._api_pair()
            return self._json(404, {"error": "endpoint tidak dikenal"})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:  # pragma: no cover - jalur darurat
            self.app.hub.log(f"POST {self.path} gagal: {exc}")
            try:
                self._json(500, {"error": f"server error: {exc}"})
            except OSError:
                pass

    # ------------------------------------------------------------- statis
    def _static(self, rel: str) -> None:
        root: Path = self.app.slave_dir
        target = (root / rel).resolve()
        if target != root and root not in target.parents:
            return self._send(403, b"forbidden")
        if not target.is_file():
            return self._send(404, b"file tidak ada")
        ctype = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        headers = {"X-Content-Type-Options": "nosniff"}
        if target.suffix.lower() == ".webmanifest":
            headers["Access-Control-Allow-Origin"] = "*"
        self._send(200, target.read_bytes(), ctype, headers)

    # ---------------------------------------------------------------- API
    def _ws_url(self, host: str) -> str:
        scheme = "wss" if self.app.secure else "ws"
        return f"{scheme}://{host}:{self.app.http_port}/ws"

    def _api_info(self) -> None:
        app = self.app
        self._json(
            200,
            {
                "app": APP_NAME,
                "version": VERSION,
                "maxCameras": app.hub.max_cameras,
                "pinRequired": app.hub.pin_required,
                "secureContext": app.secure,
                "httpPort": app.http_port,
                "wsUrl": self._ws_url(self._host_only()),
                "capture": {
                    "presets": CAPTURE_PRESETS,
                    "defaultWidth": DEFAULT_CAPTURE_WIDTH,
                    "defaultHeight": DEFAULT_CAPTURE_HEIGHT,
                    "defaultFps": DEFAULT_CAPTURE_FPS,
                    "jpegQuality": DEFAULT_JPEG_QUALITY,
                },
                "freeSlots": len(app.hub.free_slots()),
            },
        )

    def _api_status(self) -> None:
        app = self.app
        snapshot = app.hub.snapshot()
        if not self._is_loopback():
            snapshot.pop("pin", None)
        snapshot["server"] = {
            "urls": app.urls(),
            "secure": app.secure,
            "version": VERSION,
        }
        snapshot["virtualCamera"] = app.vcam_status()
        snapshot["messages"] = app.hub.messages(6)
        self._json(200, snapshot)

    def _api_pair(self) -> None:
        body = self._read_json()
        hub = self.app.hub
        device_id = str(body.get("deviceId") or "")[:64]
        name = str(body.get("name") or "")[:48]
        remote = (self.client_address or ("?", 0))[0]
        token = hub.pair(str(body.get("pin") or ""), device_id, name, remote)
        if token is None:
            return self._json(
                403, {"error": "PIN salah. Cek PIN yang tampil di aplikasi master."}
            )
        already = any(cam.device_id == device_id for cam in hub.cameras()) if device_id else False
        if not already and not hub.free_slots():
            return self._json(
                409, {"error": f"Komputer sudah menerima {hub.max_cameras} kamera."}
            )
        self._json(
            200,
            {
                "token": token,
                "wsUrl": self._ws_url(self._host_only()),
                "maxCameras": hub.max_cameras,
                "limits": {
                    "maxWidth": 1920,
                    "maxHeight": 1080,
                    "maxFrameBytes": MAX_FRAME_BYTES,
                },
            },
        )

    def _api_frame(self, slot_text: str) -> None:
        slot = _as_slot(slot_text)
        if slot is None:
            return self._send(400, b"slot tidak valid")
        jpeg, _ = self.app.hub.latest_frame(slot)
        if not jpeg:
            return self._send(404, b"belum ada frame")
        self._send(200, jpeg, "image/jpeg", {"X-Frame-Slot": str(slot)})

    def _mjpeg(self, slot_text: str) -> None:
        """Stream multipart untuk pratinjau/OBS Media Source."""
        slot = _as_slot(slot_text)
        if slot is None:
            return self._send(400, b"slot tidak valid")
        boundary = "gigacamframe"
        self.send_response(200)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={boundary}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        last_version = -1
        deadline = time.time() + 30
        try:
            while not self.app.stopping:
                jpeg, version = self.app.hub.latest_frame(slot)
                if jpeg is None:
                    if time.time() > deadline:
                        return
                    time.sleep(0.05)
                    continue
                deadline = time.time() + 30
                if version != last_version:
                    last_version = version
                    self.wfile.write(
                        b"--" + boundary.encode() + b"\r\n"
                        b"Content-Type: image/jpeg\r\n"
                        b"Content-Length: " + str(len(jpeg)).encode() + b"\r\n\r\n"
                    )
                    self.wfile.write(jpeg)
                    self.wfile.write(b"\r\n")
                    self.wfile.flush()
                time.sleep(0.01)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    # ----------------------------------------------------------------- obs
    def _obs(self, path: str) -> None:
        """Halaman pembungkus untuk Browser Source OBS.

        Satu halaman per slot: kanvas hitam, gambar MJPEG memenuhi kanvas, dan
        menyambung ulang sendiri kalau HP berhenti mengirim (server menutup
        stream setelah 30 detik tanpa frame).
        """
        if path in ("/obs", "/obs/"):
            links = "".join(
                f'<a href="/obs/{slot}">Kamera {slot + 1}</a>' for slot in range(MAX_CAMERAS)
            )
            page = (
                "<!DOCTYPE html><html lang=id><meta charset=utf-8>"
                "<title>GigaCam — feed OBS</title>"
                "<style>body{background:#000;color:#ddd;font:16px system-ui;padding:24px}"
                "a{display:block;color:#4ea1ff;padding:6px 0}</style>"
                f"<h1>Feed OBS</h1><p>Browser Source: <code>http://127.0.0.1:{self.app.redirect_port or self.app.http_port}/obs/&lt;slot&gt;</code></p>{links}</html>"
            )
            return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")

        slot = _as_slot(path.rsplit("/", 1)[-1])
        if slot is None:
            return self._send(400, b"slot tidak valid", "text/html; charset=utf-8")
        page = _OBS_PAGE.replace("__SLOT__", str(slot))
        return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")

    # ------------------------------------------------------------ websocket
    def _ws_session(self) -> None:
        ws = WebSocket.accept(self)
        if ws is None:
            return self._json(426, {"error": "endpoint ini butuh upgrade WebSocket"})

        hub = self.app.hub
        remote = (self.client_address or ("?", 0))[0]
        session = uuid.uuid4().hex
        camera = None
        heartbeat = None
        try:
            ws.settimeout(10.0)
            raw = ws.recv()
            ws.settimeout(None)

            hello = None
            if isinstance(raw, str):
                try:
                    hello = json.loads(raw)
                except json.JSONDecodeError:
                    hello = None
            if not isinstance(hello, dict) or hello.get("type") != "hello":
                ws.send_json(
                    {"type": "error", "code": 4002, "message": "Pesan pertama harus hello."}
                )
                ws.close(4002, "hello tidak valid")
                return

            token = str(hello.get("token") or "")
            if not hub.validate_token(token):
                ws.send_json(
                    {
                        "type": "error",
                        "code": 4001,
                        "message": "Token tidak valid, silakan pairing ulang dengan PIN.",
                    }
                )
                ws.close(4001, "token tidak valid")
                return

            camera = hub.attach(
                token=token,
                device_id=str(hello.get("deviceId") or "")[:64],
                name=str(hello.get("name") or "")[:48],
                remote=remote,
                session=session,
            )
            if camera is None:
                ws.send_json(
                    {
                        "type": "error",
                        "code": 4029,
                        "message": f"Komputer sudah menerima {hub.max_cameras} kamera.",
                    }
                )
                ws.close(4029, "server penuh")
                return

            ws.send_json(
                {
                    "type": "welcome",
                    "slot": camera.slot,
                    "cameraLabel": camera.slot + 1,
                    "maxCameras": hub.max_cameras,
                    "serverTime": time.time(),
                }
            )
            heartbeat = Heartbeat(ws)
            heartbeat.start()

            while True:
                message = ws.recv()
                if message is None:
                    break
                if isinstance(message, (bytes, bytearray)):
                    data = bytes(message)
                    if len(data) > MAX_FRAME_BYTES:
                        continue
                    width, height = jpeg_size(data)
                    hub.push_frame(camera.slot, data, width, height)
                else:
                    try:
                        payload = json.loads(message)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(payload, dict) and payload.get("type") == "bye":
                        break
        except (WsClosed, TimeoutError, OSError):
            pass
        except Exception as exc:  # pragma: no cover - jangan sampai thread mati
            hub.log(f"WS error: {exc}")
        finally:
            if heartbeat is not None:
                heartbeat.stop()
            ws.shutdown()
            if camera is not None:
                hub.detach(camera.slot, "socket ditutup", session=session)


class _PlainHandler(_AppHandler):
    """Port HTTP biasa (default 8080): arahkan ke HTTPS, KECUALI feed kamera
    untuk OBS di komputer yang sama.

    OBS (FFmpeg/CEF) menolak sertifikat self-signed, jadi `/mjpeg/<slot>` dan
    `/obs/<slot>` dilayani tanpa TLS — hanya untuk 127.0.0.1/::1 — agar
    Browser Source bisa menarik gambar tanpa urusan sertifikat. Permintaan
    dari perangkat lain tetap dialihkan ke HTTPS.
    """

    LOCAL_PREFIXES = ("/mjpeg/", "/obs")

    def do_GET(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)
        if self._is_loopback() and path.startswith(self.LOCAL_PREFIXES):
            return super().do_GET()
        self._redirect()

    def do_HEAD(self) -> None:  # noqa: N802
        self._redirect()

    def do_POST(self) -> None:  # noqa: N802
        self._redirect()

    def _redirect(self) -> None:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0] or self.app.url_ip
        target = f"https://{host}:{self.app.http_port}{self.path}"
        body = f"<h1>GigaCam</h1><p>Buka <a href='{target}'>{target}</a></p>".encode()
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_HEAD = do_GET  # noqa: N815

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return


# Nama lama dipertahankan agar kode/tes yang mengimpornya tetap jalan.
_RedirectHandler = _PlainHandler


def _as_slot(text: str) -> int | None:
    try:
        slot = int(text.split(".")[0])
    except (TypeError, ValueError):
        return None
    return slot if 0 <= slot < MAX_CAMERAS else None


class MasterServer:
    """Mengelola thread HTTP/HTTPS (halaman, API, WebSocket, MJPEG)."""

    def __init__(
        self,
        hub: Hub,
        *,
        host: str = "0.0.0.0",
        http_port: int | None = None,
        redirect_port: int | None = None,
        slave_dir: Path | str | None = SLAVE_DIR,
        tls: tuple[Path, Path] | None = None,
        quiet: bool = True,
        vcam_status_provider=None,
    ) -> None:
        self.hub = hub
        self.host = host
        self.secure = tls is not None
        self.http_port = int(
            http_port or (DEFAULT_HTTP_PORT if self.secure else DEFAULT_PLAIN_HTTP_PORT)
        )
        self.redirect_port = (
            redirect_port if redirect_port is not None else (REDIRECT_PORT if self.secure else None)
        )
        self.slave_dir = Path(slave_dir).resolve() if slave_dir else Path(SLAVE_DIR).resolve()
        self.tls = tls
        self.quiet = quiet
        self.url_ip = primary_ip()
        self._alt_ips: list[str] = []
        self._alt_ips_at = 0.0
        self.stopping = False
        self._vcam_status_provider = vcam_status_provider

        self._ssl_ctx: ssl.SSLContext | None = None
        self._http_servers: list[ThreadingHTTPServer] = []
        self._threads: list[threading.Thread] = []
        self._started = False
        self._lock = threading.Lock()

    # -------------------------------------------------------------- publik
    def vcam_status(self) -> dict:
        if self._vcam_status_provider is None:
            return {"available": False, "error": "backend tidak dikonfigurasi"}
        try:
            return self._vcam_status_provider()
        except Exception as exc:  # pragma: no cover - defensif
            return {"available": False, "error": str(exc)}

    def _alternate_ips(self) -> list[str]:
        """Alamat lain di PC ini, dihitung paling sering setiap 30 detik.

        Mencari alamat berarti memanggil getaddrinfo() + probe rute default, dan
        di Windows itu bisa lambat. ``urls()`` dipanggil di setiap /api/info,
        /api/status, siaran penemuan, dan setiap refresh jendela master, jadi
        hasilnya di-cache supaya permintaan HP tidak ikut menunggu DNS.
        """
        now = time.time()
        if not self._alt_ips or now - self._alt_ips_at > 30.0:
            self._alt_ips = [ip for ip in local_ipv4s() if not ip.startswith("127.")]
            self._alt_ips_at = now
        return self._alt_ips

    def urls(self) -> dict:
        scheme = "https" if self.secure else "http"
        ws = "wss" if self.secure else "ws"
        # Semua alamat lain yang bisa dicoba HP. Kalau PC punya beberapa adapter
        # (Wi-Fi + Hyper-V/WSL/VPN), alamat utama bisa jadi bukan yang dijangkau
        # HP; daftar ini membuat pengguna bisa mencoba alamat lain tanpa menebak.
        alternates = [
            f"{scheme}://{ip}:{self.http_port}/"
            for ip in self._alternate_ips()
            if ip != self.url_ip
        ]
        return {
            "app": f"{scheme}://{self.url_ip}:{self.http_port}/",
            "ws": f"{ws}://{self.url_ip}:{self.http_port}/ws",
            "ip": self.url_ip,
            "httpPort": self.http_port,
            "secure": self.secure,
            "alternates": alternates,
        }

    def start(self) -> dict:
        with self._lock:
            if self._started:
                return self.urls()
            self._started = True

        if self.tls is not None:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(str(self.tls[0]), str(self.tls[1]))
            try:
                ctx.set_alpn_protocols(["http/1.1"])
            except NotImplementedError:  # pragma: no cover
                pass
            self._ssl_ctx = ctx

        self._start_http(self.http_port, self._ssl_ctx, _AppHandler)
        if self.secure and self.redirect_port:
            self._start_http(self.redirect_port, None, _PlainHandler)
        return self.urls()

    def wait_ready(self, timeout: float = 10.0) -> bool:
        """Tunggu sampai port benar-benar menerima koneksi (untuk tes/script)."""
        deadline = time.time() + timeout
        ports = [self.http_port]
        if self.secure and self.redirect_port:
            ports.append(self.redirect_port)
        while time.time() < deadline:
            if all(_port_open(self.host, port) for port in ports):
                return True
            time.sleep(0.05)
        return False

    def stop(self, timeout: float = 5.0) -> None:
        self.stopping = True
        for server in self._http_servers:
            try:
                server.shutdown()
            except Exception:  # pragma: no cover
                pass
            try:
                server.server_close()
            except Exception:  # pragma: no cover
                pass
        self._http_servers.clear()
        for thread in self._threads:
            thread.join(timeout=timeout)
        self._threads.clear()
        self._started = False

    # ------------------------------------------------------------- internal
    def _spawn(self, target, name: str) -> None:
        thread = threading.Thread(target=target, name=name, daemon=True)
        thread.start()
        self._threads.append(thread)

    def _start_http(self, port: int, ssl_ctx: ssl.SSLContext | None, handler) -> None:
        httpd = ThreadingHTTPServer((self.host, port), handler)
        httpd.daemon_threads = True
        httpd.quiet = self.quiet  # type: ignore[attr-defined]
        httpd.app = self  # type: ignore[attr-defined]
        if ssl_ctx is not None:
            httpd.socket = ssl_ctx.wrap_socket(httpd.socket, server_side=True)
        self._http_servers.append(httpd)
        self._spawn(lambda: httpd.serve_forever(poll_interval=0.2), f"gigacam-http-{port}")


def _port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    import socket

    target = "127.0.0.1" if host in ("0.0.0.0", "") else host
    try:
        with socket.create_connection((target, port), timeout=timeout):
            return True
    except OSError:
        return False
