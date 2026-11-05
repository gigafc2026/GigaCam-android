@echo off
setlocal
cd /d "%~dp0"

python -c "import PIL, websockets, cryptography" 2>nul
if errorlevel 1 (
  echo Memasang dependensi...
  python -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo [!] Gagal memasang dependensi. Jalankan manual: python -m pip install -r requirements.txt
    pause
    exit /b 1
  )
)

python -m master.main %*
if errorlevel 1 pause
