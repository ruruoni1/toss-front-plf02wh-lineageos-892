# 준비물 — 공식 다운로드 링크 · 체크섬

> 이 저장소는 **외부 프로그램 바이너리와 순정 펌웨어를 포함하지 않습니다.**
> (저작권·배포 문제 + 기기마다 값이 다름). 아래 공식 출처에서 직접 받으세요.
> 받은 뒤 가능한 항목은 **sha256을 꼭 대조**하세요.

> **설치 도우미 v1.3을 쓰면 이 목록을 직접 받을 필요가 없습니다.** 손으로 하거나 소스에서 빌드할 때만 보세요.

## PC 도구

| 프로그램 | 용도 | 공식 출처 |
|---|---|---|
| **Python 3** | 스크립트 실행 | https://www.python.org/downloads/ |
| pyusb / libusb_package / capstone | USB·디스어셈블 | `pip install pyusb libusb_package capstone` |
| **platform-tools** (adb/fastboot) | 모드 전환·디버깅 | https://developer.android.com/tools/releases/platform-tools |
| **Zadig 2.9** | USB 드라이버 → WinUSB | https://zadig.akeo.ie/ |
| **Rust / cargo** | tf-fw-tool 빌드 | https://rustup.rs/ |
| RKDevTool 2.96 (선택) | 파티션 GUI 확인 | Rockchip 배포(커뮤니티 미러). 쓰기 기능은 사용하지 않음 |
| Rockchip USB Driver (선택) | RKDevTool용 | Rockchip DriverAssistant |

## 설치 이미지 빌드 재료

| 항목 | 출처 / 값 |
|---|---|
| **tf-fw-tool** (빌드 도구) | https://github.com/lovebycoma/tf-fw-tool |
| **LineageOS 23.2 GSI** (MisterZtr, **GAPPS**-EXT4) | [LineageOS-23.2-20260524-GAPPS-EXT4-GSI.7z](https://sourceforge.net/projects/misterztr-gsi/files/LineageOS/Android%2016/LineageOS-23.2-20260524-GAPPS-EXT4-GSI.7z/download) |
| └ sha256 (위 파일) | `22b3c069445cc3d54819361a1636f7b27ff455dc547f300b868cecddb1b2e22d` |
| rkdeveloptool / rkbin (참고) | https://github.com/rockchip-linux/rkdeveloptool · https://github.com/rockchip-linux/rkbin |

> ⚠️ **GSI는 날짜·버전이 바뀝니다.** 설치 도우미는 위 파일(20260524 구글 포함판)로 만든 이미지만 설치합니다.

## 각자 기기에서 만들어야 하는 것 (배포 불가 · 설치 도우미는 자동으로 만듭니다)

| 항목 | 만드는 법 |
|---|---|
| `stock-full-emmc-892-dumpN.img` | [GUIDE.md](../GUIDE.md) 2단계 — writer 로더로 전체 백업 |
| `stock-uboot-892.img` | 백업/순정 로더에서 `uboot` 파티션(LBA 16384, 4MiB) 추출 |
| `reader-892-writer.uImage` | `build_writer.py`로 **본인 순정 U-Boot**를 패치해 생성 |
| super/boot/vbmeta/gpt (설치본) | tf-fw-tool로 **본인 백업 + GSI**에서 빌드 |

이 파일들은 순정 펌웨어에서 파생되므로 **공개 배포하지 않습니다.** 각자 본인 기기에서 생성하세요.
