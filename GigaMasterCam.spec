# -*- mode: python ; coding: utf-8 -*-
"""Spec PyInstaller untuk "Giga MasterCam.exe".

    python -m PyInstaller --noconfirm --clean GigaMasterCam.spec

Hasil: dist/Giga MasterCam.exe (satu file, tanpa jendela konsol).

Untuk menelusuri masalah saat start, bangun versi konsol:

    set GMC_CONSOLE=1 && python -m PyInstaller --noconfirm --clean GigaMasterCam.spec
"""

import os
import sys
from pathlib import Path

import cryptography
from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).resolve()
sys.path.insert(0, str(ROOT))

# Paket master diimpor lewat launcher.py, tetapi impor di dalamnya banyak yang
# bersifat malas (PIL/numpy di dalam fungsi), jadi daftarkan eksplisit.
hiddenimports = (
    collect_submodules("master")
    + [
        "numpy",
        "PIL.Image",
        "PIL.ImageTk",
        "PIL._tkinter_finder",
        "cryptography",
        "tkinter",
    ]
)


def cryptography_binaries():
    """Salin semua .pyd/.dll cryptography dengan struktur folder aslinya.

    cryptography 50 memuat ``_rust.pyd`` (~10 MB) yang membutuhkan DLL di
    folder sekitarnya. Tanpa pemetaan ini exe gagal saat start dengan
    ``ImportError: DLL load failed while importing _rust``, dan aplikasi
    diam-diam turun ke HTTP tanpa TLS.
    """
    root = Path(cryptography.__file__).parent
    return [
        (str(path), str(path.parent.relative_to(root.parent)))
        for path in root.rglob("*")
        if path.suffix.lower() in (".pyd", ".dll")
    ]


a = Analysis(
    [str(ROOT / "launcher.py")],
    pathex=[str(ROOT)],
    binaries=cryptography_binaries(),
    datas=[(str(ROOT / "slave"), "slave")],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Giga MasterCam",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=bool(os.environ.get("GMC_CONSOLE")),
    disable_windowed_traceback=False,
    icon=str(ROOT / "assets" / "gigamastercam.ico"),
)
