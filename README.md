# 토스 프론트 1.5세대(PLF02WH · 펌웨어 892) → LineageOS 23.2 설치 기록

> 단종(EOL) 대비로 **본인 소유** 토스 프론트 결제단말(Rockchip RK3399, 펌웨어 892)을
> 순정 전체 백업한 뒤 **구글 플레이스토어가 포함된 LineageOS 23.2 (Android 16) GSI** 를 올려 부팅에 성공한
> 전 과정 기록과 도구 모음입니다.

## 🖥️ 설치 도우미 프로그램 (가장 쉬운 방법)

명령어를 몰라도 **버튼만 눌러 따라 할 수 있는 프로그램**을 함께 만들었습니다.

![설치 도우미 화면](docs/app-screenshot.png)

- 기기 USB 모드를 **실시간 감지**해, 지금 눌러야 할 버튼만 켜 줍니다(실수 방지).
- **v1.3부터 파일을 따로 준비하지 않습니다.** 구글 연결 도구와 OS 파일은 프로그램이 공식 주소에서 받고, 임시 로더와 설치 파일은 내 단말기에서 읽어 만듭니다.
- **USB 드라이버도 프로그램이 준비합니다.** Zadig 없이 윈도우에 들어 있는 마이크로소프트 WinUSB 드라이버를 토스 단말기 한 대에만 지정합니다.
- **v1.3부터 자동으로 업데이트합니다.** 켤 때 이 저장소의 릴리스에 새 판이 있으면 받아서 바꾸고 다시 열립니다. 만든 사람의 서명이 맞는 파일만 쓰고, 작업을 시작한 뒤에는 바꾸지 않습니다. 받는 동안 "이번에는 그냥 쓰기"로 건너뛸 수 있습니다.
- **준비물 받기 → 단말기 연결 → 순정 백업(해시 검증) → 기능 선택 → 설치(점검 후) → 첫 부팅** 순서를 자동 안내.
- 직접 하는 일은 USB 디버깅 켜기, 윈도우 허용 창에서 "예" 누르기, 안내가 나올 때 전원 뽑았다 꽂기입니다. 오래 걸리는 일은 진행률과 남은 시간을 보여 줍니다.
- **취소 / ↩ 정상으로 되돌리기** 버튼으로 작업 모드에서 빠져나오고, **🆘 비상 복구** 로 순정 백업을 되돌려 씁니다.
- **[추가 기능](#추가-기능)을 골라 넣을 수 있습니다.** 이미 설치한 기기에도 OS를 다시 설치하지 않고 넣거나 뺄 수 있습니다.
- **v1.1부터 구글 포함판을 설치합니다.** v1.0용으로 만든 이미지(구글 없는 판)는 설치되지 않으니 새로 만들어야 합니다.

실행 방법은 두 가지입니다.

- **파이썬 없이(권장)** — [릴리스](../../releases)의 `PLF02WH-Installer` 압축을 풀고 `PLF02WH-Installer.exe` 더블클릭.
- **소스로 실행** — `pip install PySide6-Essentials pyusb libusb_package` 뒤 `python reader-892/installer_app_qt.py` (또는 `reader-892/설치도우미-실행.bat`). 이미지 제작 도구 `tools/offline_build.exe`는 [GUIDE.md](GUIDE.md#이미지-제작-도구-빌드)대로 먼저 빌드하세요.

> 필요한 것: Windows 10/11 64비트, 인터넷, USB 케이블, **PC 빈 공간 47GB**. 순정 펌웨어에서 나온 파일은 배포본에 없으며, 프로그램이 만든 `backup`, `work`, `reader-892-writer.uImage`는 다른 사람에게 주지 마세요.

## 추가 기능

볼륨 버튼이 없고 옆면 LED를 쓸 방법이 없던 점을 메우는 선택 기능입니다. 고르지 않아도 LineageOS는 그대로 설치됩니다.

| 기능 | 내용 |
|---|---|
| 옆면 불빛 조절 | 단말기 설정에 메뉴 추가. 색(초록·빨강·노랑), 밝기, 깜빡임, 밤에 끄기, 빠른 설정 버튼 |
| 소리 크기 조절 | 단말기 설정에 메뉴 추가. 미디어·알림·알람, 빠른 설정 버튼 |
| 터치할 때 지직거림 줄이기 | 터치음을 꺼서 스피커 잡음을 막음 |
| 화면 전환 빠르게 | 화면이 바뀌는 움직임을 절반으로 줄임 |
| 잠금 화면 없이 바로 시작 | 켜지면 밀어서 열 필요 없이 홈 화면이 바로 나옴. 직접 정한 비밀번호나 패턴은 그대로 묻습니다 |

![단말기 설정에 추가된 화면](docs/device-features.png)

이미 LineageOS(구글 포함판)를 설치한 기기는 작업 모드에서 파란 **기능 넣기·빼기**를 누르세요. **처음부터 다시 설치**는 앱과 내용을 모두 지우니 누르지 마세요. 지금 들어 있는 기능을 읽어 보여 주고, 하나씩 따로 넣거나 뺄 수 있습니다. 앱과 저장된 내용은 그대로 남습니다.

![기능 넣기·빼기 화면](docs/app-features.png)

- **바꾸는 곳:** system 안의 쓰지 않는 파일 세 개(원격 접속용 `phh-remotectl` 두 개, 퀄컴 통신칩용 `QcRilAm.apk`)의 자리와 그 파일 정보뿐입니다. 기능을 모두 빼면 `QcRilAm.apk`는 원래 내용으로 돌아갑니다.
- **시험:** 실제 기기에서 v1.3까지의 네 기능 조합 16가지를 모두 기록하고 부팅해 메뉴와 설정값을 확인했습니다.
- 잠금 화면 기능은 넣기 → 빼기 → 다시 넣기로 따로 확인했습니다. 빼면 잠금 화면은 그다음에 켤 때부터 다시 나옵니다.
- 불빛과 소리 기능을 둘 다 빼면 골라 둔 불빛 색과 밝기는 지워집니다.

### 켜질 때 나오는 화면

이 프로그램으로 설치하면 켜질 때 토스 로고와 리니지OS 화면 대신 **유튜브 [고버스TV](https://www.youtube.com/@goverse82) 화면**이 나옵니다. 이 프로그램을 만든 채널이며, 화면의 QR로 채널에 들어갈 수 있습니다. 기능을 하나도 고르지 않아도 들어갑니다.

<img src="reader-892/features/splash.png" width="180" alt="켜질 때 나오는 고버스TV 화면">

- **다른 화면으로 바꾸고 싶으면** 유튜브나 쓰레드(@goverse82)로 문의하세요. 방법을 알려 드립니다.
- 이미 설치한 단말기의 화면은 저절로 바뀌지 않습니다. 넣고 싶으면 **기능 넣기·빼기**에서 켜세요.
- **바꾸는 곳:** boot 안의 로고 그림 두 장과 그 확인 값, 거기에 맞춰 다시 서명한 vbmeta, system 안의 `bootanimation.zip`뿐입니다. 쓰다가 잘못되면 직전 내용으로 되돌립니다.

## 결과

| 항목 | 값 |
|---|---|
| 기기 | 토스 프론트 1.5세대 · PLF02WH · RK3399 · 펌웨어 892 (Android 11 기반) |
| 설치 OS | **LineageOS 23.2** (`LineageOS-23.2-20260524-GAPPS-EXT4-GSI`) · Android 16 (SDK 36) |
| 부팅 | 첫 설정 통과 → **홈 화면 진입 성공**, 무정지 가동 확인 |
| 구글 | 플레이스토어 로그인, 유튜브 설치·로그인·영상 재생 확인 |
| 마운트 | system(/)·vendor·odm(super 동적 파티션), /data 정상 |
| 보안 | SELinux Enforcing |
| 보호영역 | idbloader·uboot·trust **전 과정 미접촉** |
| 복구 | 순정 eMMC 전체 비트단위 백업 보유 (벽돌 아님) |

## 무엇을 했나 (요약)

1. **순정 eMMC 전체 비트단위 백업** — 복구 보장(2회 교차검증, 해시 일치).
2. **쓰기 가능한 RAM U-Boot 로더 제작** — 순정 U-Boot를 패치(읽기제한 해제, 쓰기 경로 보존)해
   RAM에서만 실행. `fastboot` raw boot로 적재 후 `pyusb` rockusb로 R/W.
3. **AVB/lock 우회(설계 의도대로)** — `security` 파티션을 비우면 U-Boot가 lock state를
   못 읽어 "assume unlocked" → 자가서명 vbmeta(dm-verity off, flags=1) 수락.
   정적 분석 + 실측으로 892에서 성립을 확인.
4. **플래시 + 되읽기 검증** — `pyusb` rockusb `WRITE_LBA`로 super/boot/vbmeta 등 기록,
   매 청크 `READ_LBA`로 되읽어 SHA256 대조. 보호영역은 호스트 가드가 원천 차단.
5. **콜드 부팅으로 첫 부팅 완주** — 전원 완전 차단 후 재투입한 깨끗한 콜드 부팅이
   첫 부팅(/data 초기화 등)을 끝까지 돌려 홈 화면 진입.

## 👉 따라 하려면

- **설치 도우미 프로그램** (위 참고) — 가장 쉬움. 버튼만 누르면 됩니다.
- **[GUIDE.md — 설치 상세 가이드](GUIDE.md)** : 프로그램 없이 손으로 할 때의 단계별 명령·주의사항.
- **[tools/DOWNLOADS.md — 준비물 다운로드](tools/DOWNLOADS.md)** : 필요한 프로그램 공식 링크·체크섬.

자세한 경과(조사·실험 전체)는 [작업기록](PLF02WH_892_개조_작업기록_2026-12-21.md)과
[플래시 계획](PLF02WH_892_플래시계획_2026-12-23.md)에 시간순으로 정리돼 있습니다.

## 안전 · 법적 고지

- **본인 소유의 단종 기기**를 대상으로 한 개인 연구/백업 기록입니다.
- **순정 펌웨어 바이너리(토스/제조사)는 이 저장소에 포함하지 않습니다.**
  로더·드라이버·eMMC 덤프·`*.img` 등은 모두 제외했습니다. 각자 **본인 기기에서** 백업해야 합니다.
- 보호영역(idbloader·uboot·trust)은 전 과정에서 쓰지 않았습니다.
- 결제 서비스에 쓰는 기기를 그대로 개조하는 용도가 아닙니다. 따라 하다 생기는 손상·손실의 책임은 본인에게 있습니다.
- **단말기를 인터넷에 연결하면** OTA로 롤백/재잠금이 일어날 수 있으니, 개조 전·중에는 네트워크를 연결하지 마세요. 설치를 마치고 LineageOS가 켜진 뒤에는 연결해도 됩니다. 단, 시스템 업데이트는 설치하지 마세요.
- 구글 인증을 받은 기기가 아니어서 은행·결제 앱과 일부 영상 앱은 실행되지 않을 수 있습니다.

## 먼저 나온 공개 작업들 (감사)

본 기록은 아래 선행 공개 프로젝트들에 크게 빚지고 있습니다.

- [kyseong00/toss-front-lineageos-builder](https://github.com/kyseong00/toss-front-lineageos-builder) — 603/761 빌더.
- [lovebycoma/tf-fw-tool](https://github.com/lovebycoma/tf-fw-tool) — LineageOS 23.2 GSI, 799 실기 검증. 본 작업의 핵심 전략(**security 비움 → unlocked**)을 실증한 도구.
- [luftaquila PLF OS 가이드](https://github.com/luftaquila) — RK3399 토스 프론트 개조 가이드.
- [FLOVER124/toss-front-plf02wh-lineageos-guide](https://github.com/FLOVER124/toss-front-plf02wh-lineageos-guide) — 설치 전제조건 가이드.
- [Rockchip rkdeveloptool](https://github.com/rockchip-linux/rkdeveloptool) · [rkbin](https://github.com/rockchip-linux/rkbin)

## 구성

```
README.md                         이 문서
PLF02WH_892_개조_작업기록_*.md     전체 조사·실험·성공 기록(시간순)
PLF02WH_892_플래시계획_*.md        설치 플래시 계획서
reader-892/                       도구 모음 (파이썬)
  installer_app_qt.py             ★ 설치 도우미 프로그램 (Qt 화면)
  installer_engine.py             도우미 엔진 (모드 감지·작업 실행)
  fetch.py                        연결 도구·OS 파일 받기 (이어받기, 해시 확인)
  usb_driver.py                   토스 단말기에만 WinUSB 드라이버 지정
  make_loader.py                  단말기의 순정 U-Boot 를 읽어 임시 로더 만들기
  updater.py                      프로그램 자동 업데이트 (서명 확인)
  make_release.py                 릴리스에 올릴 zip 과 서명 만들기 (만든 사람용)
  whatmode.py                     현재 USB 모드 확인
  build_writer.py                 쓰기가능 RAM 로더 빌드
  flash_lineage.py                ★ 구글 포함판 설치 · 순정 복구 + 되읽기 검증
  flash_features.py               ★ 추가 기능 넣기 · 빼기
  flash_screen.py                 켜질 때 나오는 화면 넣기
  features/                       추가 기능 파일 (설정 앱, 불빛 도우미, 켜지는 화면)
  plf_common.py                   USB 전송·파티션 표·쓰기 보호 공통 코드
  make_tool_backup.py             전체 백업 → tf-fw-tool 백업 폴더 변환
  test_flash.py · test_engine.py · test_features.py · test_screen.py · test_prepare.py · test_update.py  기기 없이 돌리는 자동 검사
  stage2b_flash.py                (기록용) 처음 성공한 구글 없는 판 설치 스크립트
  backup_full.py                  순정 eMMC 전체 백업
  enter_writer_rawboot.py         fastboot → writer 로더 적재
  device_reset.py                 로더/기기 재부팅
  stage2a_vbmeta_security.py      자가서명 vbmeta + security=0 지속성 테스트
  build_exe.bat / 설치도우미-실행.bat   exe 빌드 / 실행기
tools/tf-fw-tool-gapps.patch      tf-fw-tool이 구글 포함판을 쓰게 하는 패치
tools/THIRD_PARTY.txt             이미지 제작 도구에 든 공개 소프트웨어와 사용 조건
desk-app/os-features/app/         추가 기능 설정 앱의 소스 (자바)
docs/                             화면 그림
evidence-2026-12-21/              RKDevTool 등 과정 스크린샷
```

> 순정 펌웨어/로더/드라이버/eMMC 덤프 등 대용량·바이너리·저작권 자산은
> `.gitignore`로 저장소에서 제외했습니다. 완성된 `.exe`는 저장소가 아니라
> **GitHub 릴리스**로 배포합니다(용량이 커서 git에 넣지 않음).
