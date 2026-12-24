@echo off
chcp 65001 >nul
REM 설치 도우미를 단독 실행 .exe(onedir) 로 빌드한다.
REM 결과: dist\PLF02WH-Installer\PLF02WH-Installer.exe
cd /d "%~dp0\.."
python -m PyInstaller --noconfirm --clean --windowed ^
  --name PLF02WH-Installer ^
  --collect-all libusb_package ^
  --collect-submodules usb ^
  --hidden-import usb.backend.libusb1 ^
  --add-data "reader-892\backup_full.py;scripts" ^
  --add-data "reader-892\stage2b_flash.py;scripts" ^
  --add-data "reader-892\enter_writer_rawboot.py;scripts" ^
  --add-data "reader-892\device_reset.py;scripts" ^
  --add-data "reader-892\stage2a_vbmeta_security.py;scripts" ^
  --add-data "reader-892\whatmode.py;scripts" ^
  --specpath build ^
  --workpath build\pyi ^
  --distpath dist ^
  reader-892\installer_app_qt.py
echo.
echo [완료] dist\PLF02WH-Installer\PLF02WH-Installer.exe
pause
