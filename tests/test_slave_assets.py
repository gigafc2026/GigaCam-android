"""Konsistensi aset slave: id DOM, file statis, dan manifest.

Tes ini menangkap kelas bug yang sulit terlihat tanpa membuka browser:
``document.getElementById`` yang mengembalikan ``null`` karena id-nya tidak
ada di HTML (menyebabkan TypeError dan halaman berhenti di tengah init).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

SLAVE = Path(__file__).resolve().parent.parent / "slave"
HTML = (SLAVE / "index.html").read_text(encoding="utf-8")
JS = (SLAVE / "app.js").read_text(encoding="utf-8")


def html_ids() -> set[str]:
    return set(re.findall(r'id="([^"]+)"', HTML))


def js_ids() -> set[str]:
    return set(re.findall(r"\$\('([^']+)'\)", JS))


def test_every_id_used_by_js_exists_in_html():
    missing = js_ids() - html_ids()
    assert not missing, f"app.js memakai id yang tidak ada di index.html: {sorted(missing)}"


def test_js_ids_are_not_empty():
    assert len(js_ids()) > 15


def test_html_assets_exist():
    refs = re.findall(r'(?:src|href)="(/[^"#]+)"', HTML)
    assert refs, "index.html tidak mereferensikan aset apa pun"
    for ref in refs:
        assert (SLAVE / ref.lstrip("/")).is_file(), f"aset hilang: {ref}"


def test_manifest_is_valid_and_icons_exist():
    manifest = json.loads((SLAVE / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["start_url"] == "/"
    assert manifest["scope"] == "/"
    assert manifest["display"] == "standalone"
    assert manifest["icons"]
    for icon in manifest["icons"]:
        assert (SLAVE / icon["src"].lstrip("/")).is_file(), icon["src"]


def test_service_worker_exists_and_is_registered():
    assert (SLAVE / "sw.js").is_file()
    assert "serviceWorker.register('/sw.js')" in JS


def test_start_button_does_not_depend_on_capture_stream():
    """Regresi: tombol Mulai kirim tidak boleh butuh state.stream yang belum ada."""
    assert "state.running || !state.stream" not in JS
    assert "els.startButton.disabled = state.running || state.starting;" in JS


def test_resolution_height_read_from_selected_option():
    """Regresi: tinggi harus dari option terpilih, bukan dari elemen <select>."""
    assert "els.resSelect.dataset.height" not in JS
    assert "selectedOptions" in JS
