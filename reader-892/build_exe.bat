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
  --paths reader-892 ^
  --hidden-import flash_lineage ^
  --add-data "%CD%\reader-892\backup_full.py;scripts" ^
  --add-data "%CD%\reader-892\flash_lineage.py;scripts" ^
  --add-data "%CD%\reader-892\plf_common.py;scripts" ^
  --add-data "%CD%\reader-892\enter_writer_rawboot.py;scripts" ^
  --add-data "%CD%\reader-892\device_reset.py;scripts" ^
  --add-data "%CD%\reader-892\whatmode.py;scripts" ^
  --specpath build ^
  --workpath build\pyi ^
  --distpath dist ^
  reader-892\installer_app_qt.py
if errorlevel 1 (
  echo [실패] 위 오류를 확인하세요.
  pause
  exit /b 1
)
copy /y "reader-892\먼저읽기.txt" "dist\PLF02WH-Installer\" >nul
echo.
echo [완료] dist\PLF02WH-Installer\PLF02WH-Installer.exe
pause
