@echo off
REM Build APK rilis ke ..\dist\GigaCam-1.2.1.apk
REM Butuh: JDK 17+ (JAVA_HOME) dan Android SDK (ANDROID_HOME, default D:\android-sdk).
setlocal
cd /d "%~dp0"

if not defined ANDROID_HOME (
  if exist "D:\android-sdk" set "ANDROID_HOME=D:\android-sdk"
)
if not defined ANDROID_HOME (
  echo [!] ANDROID_HOME belum diset. Pasang Android SDK, lalu set variabel itu.
  pause
  exit /b 1
)
if not defined JAVA_HOME (
  echo [!] JAVA_HOME belum diset. Butuh JDK 17 atau lebih baru.
  pause
  exit /b 1
)

call gradlew.bat assembleRelease
if errorlevel 1 (
  echo [!] Build APK gagal.
  pause
  exit /b 1
)

if not exist "..\dist" mkdir "..\dist"
copy /y "app\build\outputs\apk\release\app-release.apk" "..\dist\GigaCam-1.2.1.apk" >nul
echo.
echo Selesai: dist\GigaCam-1.2.1.apk
echo APK ini ditandatangani debug key, jadi bisa langsung dipasang (sideload).
