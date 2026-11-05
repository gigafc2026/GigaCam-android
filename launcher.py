"""Titik masuk untuk build .exe (PyInstaller).

PyInstaller menjalankan skrip ini sebagai program utama, bukan sebagai bagian
paket ``master``, sehingga impor relatif di dalam paket tidak bisa dipakai
langsung. Skrip ini meneruskan semuanya ke ``master.main``.

    python launcher.py --headless --no-vcam      # sama seperti python -m master.main
"""

from __future__ import annotations

import multiprocessing

from master.main import main

if __name__ == "__main__":
    # Wajib untuk build --onefile: kalau ada modul yang memakai multiprocessing,
    # anak proses tidak boleh menjalankan ulang UI/server.
    multiprocessing.freeze_support()
    raise SystemExit(main())
