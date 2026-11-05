@echo off
REM Build "Giga MasterCam.exe" (satu file, tanpa jendela konsol).
REM
REM Catatan: pakai Python 3.14. Pada Python 3.15 freeze cryptography 50 gagal
REM ("DLL load failed while importing _rust"), sehingga exe turun ke HTTP tanpa
REM TLS dan kamera HP diblokir browser.
setlocal
cd /d "%~dp0"

set "PY=python"
py -3.14 -c "import PyInstaller" >nul 2>nul && set "PY=py -3.14"

%PY% -c "import PyInstaller, cryptography, numpy, PIL" >nul 2>nul
if errorlevel 1 (
  echo Memasang dependensi build untuk %PY% ...
  %PY% -m pip install pyinstaller pillow numpy cryptography
  if errorlevel 1 (
    echo [!] Gagal memasang dependensi.
    pause
    exit /b 1
  )
)

if not exist "assets\gigamastercam.ico" (
  echo Membuat ikon...
  %PY% tools\make_icons.py
)

echo Membangun exe (1-3 menit)...
%PY% -m PyInstaller --noconfirm --clean GigaMasterCam.spec
if errorlevel 1 (
  echo [!] Build gagal.
  pause
  exit /b 1
)

echo.
echo Selesai: dist\Giga MasterCam.exe
echo Sertifikat dibuat otomatis di folder "data" sebelah exe saat pertama jalan.
