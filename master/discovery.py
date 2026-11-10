"""Penemuan server master di jaringan lokal lewat siaran UDP.

Aplikasi HP menyiarkan paket kecil ke ``255.255.255.255``; master menjawabnya
dengan alamat yang bisa langsung dibuka. Jadi pengguna tidak perlu mengetik
``192.168.x.x:8443`` lagi.

    HP  -> 255.255.255.255:47777   {"type": "discover", "app": "gigacam"}
    PC  -> IP HP (unicast)         {"type": "gigacam-server", ...}

Aturan yang dijaga di sini:

- **Tidak ada rahasia di jawaban.** PIN dan token pairing tidak pernah dikirim;
  ``pinRequired`` hanya memberi tahu bahwa PIN akan diminta.
- **Tanpa state per klien.** Siapa pun di jaringan yang menyiarkan pertanyaan
  akan dijawab, dan master tidak menyimpan apa pun dari siaran itu.
- **Gagal dengan tenang.** Kalau port UDP sudah dipakai (mis. GigaCam kedua di
  PC yang sama) atau diblokir, penemuan dimatikan dan server tetap jalan —
  pengguna tinggal mengisi alamat manual seperti biasa.
"""

from __future__ import annotations

import json
import socket
import threading

from .config import APP_NAME, DISCOVERY_PORT, MAX_CAMERAS, VERSION

REQUEST_TYPE = "discover"
RESPONSE_TYPE = "gigacam-server"

# Teks polos untuk memudahkan tes manual, mis.:
#   echo GIGACAM? | nc -u -w1 192.168.1.5 47777
PLAIN_REQUEST = "GIGACAM?"


class DiscoveryResponder:
    """Menjawab siaran penemuan selama server master hidup."""

    def __init__(
        self,
        urls_provider,
        *,
        port: int = DISCOVERY_PORT,
        max_cameras: int = MAX_CAMERAS,
        pin_required: bool = True,
        log=None,
    ) -> None:
        self._urls_provider = urls_provider
        self.port = int(port)
        self.max_cameras = int(max_cameras)
        self.pin_required = bool(pin_required)
        self._log = log or (lambda _message: None)
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stopping = threading.Event()

    # -------------------------------------------------------------- publik
    @property
    def running(self) -> bool:
        return self._sock is not None

    def start(self, port: int | None = None) -> bool:
        """Mulai mendengarkan. Mengembalikan False bila port tidak bisa dipakai."""
        if self._sock is not None:
            return True
        if port is not None:
            self.port = int(port)

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind(("", self.port))
        except OSError as exc:
            sock.close()
            self._log(f"Penemuan otomatis mati: {exc}")
            return False

        sock.settimeout(0.5)
        self._sock = sock
        self._stopping.clear()
        self._thread = threading.Thread(
            target=self._serve, name="gigacam-discovery", daemon=True
        )
        self._thread.start()
        self._log(f"Penemuan otomatis aktif di UDP {self.port}")
        return True

    def stop(self) -> None:
        self._stopping.set()
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:  # pragma: no cover - defensif
                pass
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=2.0)

    # ------------------------------------------------------------ internal
    def _serve(self) -> None:
        while not self._stopping.is_set():
            sock = self._sock
            if sock is None:
                return
            try:
                data, address = sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            if not is_discovery_request(data):
                continue
            try:
                sock.sendto(json.dumps(self._payload()).encode("utf-8"), address)
            except OSError:
                continue

    def _payload(self) -> dict:
        try:
            urls = self._urls_provider() or {}
        except Exception:  # pragma: no cover - jangan sampai thread mati
            urls = {}
        return {
            "type": RESPONSE_TYPE,
            "app": APP_NAME,
            "version": VERSION,
            "hostname": socket.gethostname(),
            "url": urls.get("app", ""),
            "ip": urls.get("ip", ""),
            "port": urls.get("httpPort", 0),
            "secure": bool(urls.get("secure")),
            # Alamat lain di PC yang sama (adapter virtual, LAN kedua, dst).
            "alternates": list(urls.get("alternates") or []),
            "maxCameras": self.max_cameras,
            "pinRequired": self.pin_required,
        }


def is_discovery_request(data: bytes) -> bool:
    """True bila paket UDP ini pertanyaan penemuan yang sah."""
    text = data.decode("utf-8", "ignore").strip()
    if text.upper() in (PLAIN_REQUEST, "GIGACAM"):
        return True
    try:
        message = json.loads(text)
    except ValueError:
        return False
    if not isinstance(message, dict):
        return False
    return message.get("type") in (REQUEST_TYPE, "gigacam-discover")
