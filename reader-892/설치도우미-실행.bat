@echo off
chcp 65001 >nul
REM 토스프론트 리니지OS 설치 도우미 실행기 (더블클릭)
cd /d "%~dp0\.."
set PYTHONUTF8=1
python reader-892\installer_app_qt.py
if errorlevel 1 (
  echo.
  echo [안내] 실행에 문제가 있으면:  python -m pip install PySide6-Essentials pyusb libusb_package
  echo        그리고 Python 3 과 platform-tools(adb) 설치를 확인하세요.
  pause
)
