"""WebSocket (RFC 6455) minimalis di port yang sama dengan HTTPS.

Kenapa tidak memakai library + port terpisah? Browser memperlakukan
``wss://host:8444`` sebagai origin TLS tersendiri: sertifikat self-signed harus
dipercaya ulang untuk port itu, dan sebagian browser (iOS Safari) menolaknya
walaupun halaman di port 8443 sudah diterima. Akibatnya HP pertama jalan, HP
berikutnya gagal dengan pesan "Koneksi gagal". Dengan WebSocket di port yang
sama, koneksi otomatis dipercaya karena satu origin dengan halaman.

Modul ini hanya memuat bagian protokol yang dipakai browser: handshake,
frame teks/biner (termasuk fragmentasi dan panjang 16/64 bit), ping/pong, dan
close. Masking klien divalidasi sesuai RFC.
"""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading
import time

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 8 * 1024 * 1024

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA


class WsClosed(Exception):
    def __init__(self, code: int = 1000, reason: str = "") -> None:
        super().__init__(reason or f"closed {code}")
        self.code = code
        self.reason = reason


def accept_key(client_key: str) -> str:
    digest = hashlib.sha1((client_key + GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _unmask(payload: bytes, mask: bytes) -> bytes:
    """XOR payload dengan mask 4 byte (cepat: satu operasi big-int)."""
    length = len(payload)
    if not length:
        return b""
    key = (mask * (length // 4 + 1))[:length]
    return (int.from_bytes(payload, "big") ^ int.from_bytes(key, "big")).to_bytes(length, "big")


class WebSocket:
    """Satu koneksi WebSocket di atas socket milik BaseHTTPRequestHandler."""

    def __init__(self, rfile, wfile, sock) -> None:
        self.rfile = rfile
        self.wfile = wfile
        self.sock = sock
        self._lock = threading.Lock()
        self._closed = False
        self.last_rx = time.time()

    # -------------------------------------------------------------- handshake
    @classmethod
    def accept(cls, handler) -> "WebSocket | None":
        headers = handler.headers
        if (headers.get("Upgrade", "") or "").lower() != "websocket":
            return None
        key = headers.get("Sec-WebSocket-Key")
        if not key:
            return None
        handler.send_response(101, "Switching Protocols")
        handler.send_header("Upgrade", "websocket")
        handler.send_header("Connection", "Upgrade")
        handler.send_header("Sec-WebSocket-Accept", accept_key(key))
        handler.end_headers()
        handler.close_connection = True
        try:
            handler.wfile.flush()
        except OSError:
            return None
        return cls(handler.rfile, handler.wfile, handler.connection)

    # ------------------------------------------------------------------ baca
    def settimeout(self, seconds: float | None) -> None:
        try:
            self.sock.settimeout(seconds)
        except OSError:
            pass

    def _read_exactly(self, count: int) -> bytes:
        if count == 0:
            return b""
        data = self.rfile.read(count)
        if not data or len(data) < count:
            raise WsClosed(1006, "koneksi tertutup")
        return data

    def _read_frame(self) -> tuple[bool, int, bytes]:
        first, second = self._read_exactly(2)
        fin = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack(">H", self._read_exactly(2))[0]
        elif length == 127:
            length = struct.unpack(">Q", self._read_exactly(8))[0]
        if length > MAX_MESSAGE:
            raise WsClosed(1009, "pesan terlalu besar")
        if not masked:
            raise WsClosed(1002, "frame dari klien harus di-mask")
        mask = self._read_exactly(4)
        payload = self._read_exactly(length) if length else b""
        self.last_rx = time.time()
        return fin, opcode, _unmask(payload, mask)

    def recv(self):
        """Kembalikan str (teks), bytes (biner), atau None kalau ditutup."""
        buffer = b""
        started = False
        while True:
            try:
                fin, opcode, payload = self._read_frame()
            except WsClosed as exc:
                if exc.code not in (1000, 1001, 1006):
                    self.close(exc.code, exc.reason)
                return None

            if opcode == OP_CLOSE:
                try:
                    self.close(1000)
                except Exception:
                    pass
                return None
            if opcode == OP_PING:
                try:
                    self._send_frame(OP_PONG, payload)
                except (OSError, WsClosed):
                    return None
                continue
            if opcode == OP_PONG:
                continue

            if opcode in (OP_TEXT, OP_BINARY):
                started = True
                buffer = payload
                text = opcode == OP_TEXT
            elif opcode == OP_CONT and started:
                buffer += payload
            else:
                raise WsClosed(1002, "opcode tidak didukung")
            if len(buffer) > MAX_MESSAGE:
                raise WsClosed(1009, "pesan terlalu besar")
            if not fin:
                continue
            if text:
                return buffer.decode("utf-8", "replace")
            return buffer

    # ----------------------------------------------------------------- tulis
    def _send_frame(self, opcode: int, payload: bytes = b"") -> None:
        if self._closed:
            raise WsClosed(1006, "sudah ditutup")
        header = bytearray([0x80 | opcode])
        length = len(payload)
        if length < 126:
            header.append(length)
        elif length < 65536:
            header.append(126)
            header.extend(struct.pack(">H", length))
        else:
            header.append(127)
            header.extend(struct.pack(">Q", length))
        with self._lock:
            self.wfile.write(bytes(header) + payload)
            self.wfile.flush()

    def send_text(self, text: str) -> None:
        self._send_frame(OP_TEXT, text.encode("utf-8"))

    def send_json(self, payload: dict) -> None:
        try:
            self.send_text(json.dumps(payload))
        except (OSError, WsClosed):
            pass

    def send_ping(self) -> None:
        self._send_frame(OP_PING, b"")

    def close(self, code: int = 1000, reason: str = "") -> None:
        if self._closed:
            return
        try:
            self._send_frame(OP_CLOSE, struct.pack(">H", code) + reason.encode("utf-8")[:120])
        except (OSError, WsClosed):
            pass
        self.shutdown()

    def shutdown(self) -> None:
        self._closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Heartbeat:
    """Kirim ping berkala dan tutup koneksi yang tidak lagi menjawab."""

    def __init__(self, ws: WebSocket, interval: float = 15.0, idle: float = 50.0) -> None:
        self.ws = ws
        self.interval = interval
        self.idle = idle
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="giga-mastercam-heartbeat", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            if self.ws._closed:
                return
            if time.time() - self.ws.last_rx > self.idle:
                self.ws.shutdown()
                return
            try:
                self.ws.send_ping()
            except (OSError, WsClosed):
                return
