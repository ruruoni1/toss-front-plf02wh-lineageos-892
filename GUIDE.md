# 토스 프론트(PLF02WH · 892)에 LineageOS 23.2 올리기 — 따라 하기 가이드

이 가이드는 **당신이 가진** 토스 프론트 1.5세대(PLF02WH, RK3399, 펌웨어 **892**)에
직접 **구글 플레이스토어가 포함된 LineageOS 23.2**를 설치하도록 단계별로 안내합니다.

> 💡 **더 쉬운 길이 있습니다.** 명령어가 부담되면 [README](README.md)의 **설치 도우미 프로그램**을 쓰세요.
> 버튼만 눌러 백업·설치·되돌리기를 할 수 있습니다. v1.3부터는 드라이버, 로더, 설치 이미지까지 프로그램이 준비합니다. 이 가이드는
> **프로그램 없이 손으로 할 때** 보는 상세 매뉴얼입니다.

## 이 가이드가 맞는지 먼저 확인하세요

- [ ] 기기가 **당신 소유**이고, 공장초기화해도 되는 기기인가요? (결제 영업에 쓰는 기기면 하지 마세요)
- [ ] 펌웨어가 **892**인가요? (설정에서 버전 확인. 번호가 다르면 백업 해시·오프셋이 달라 그대로는 안 됩니다)
- [ ] PC에서 `adb devices`에 기기가 `device`로 보이나요? (개발자 옵션 → USB 디버깅 ON)
- [ ] **기기를 인터넷에 연결하지 않을** 준비가 됐나요? (설치가 끝날 때까지 Wi-Fi/랜선 금지)

하나라도 아니오면 멈추고, 아래 "안전 원칙"을 다시 읽으세요.

## 안전 원칙 (꼭)

1. **당신의 순정 전체 백업을 먼저 만들고 해시로 검증**한 뒤에만 쓰기 단계로 갑니다. 백업이 유일한 복구 수단입니다.
2. **절대 건드리지 않는 영역**: `idbloader`(LBA 64), `uboot`(16384), `trust`(24576). 이 가이드의 도구는 여기 쓰기를 코드로 막습니다. 당신도 이 영역엔 어떤 쓰기 명령도 내리지 마세요.
3. **설치가 끝날 때까지 기기를 인터넷에 연결하지 마세요.** OTA가 롤백/재잠금을 일으켜 설치가 무효가 될 수 있습니다.
4. **순정 펌웨어는 당신 기기에서만 나옵니다.** 남의 덤프를 쓰지 말고, 아래 2단계에서 직접 뽑으세요.

> 든든한 점: 892 U-Boot에는 부팅 실패 시 스스로 로더(rockusb)로 떨어지는 길이 있습니다.
> 백업만 있으면, 설치가 실패해도 로더로 다시 들어가 복원할 수 있습니다(벽돌 아님).

---

## 준비물 🖥️[설치]

1. **이 저장소를 PC에 내려받으세요.** 안의 `reader-892/` 스크립트를 그대로 씁니다.
2. 작업 폴더를 하나 정하세요. 이 가이드는 예시로 `C:\plf` 를 씁니다(당신 경로로 바꿔 읽으세요).
3. 필요한 프로그램은 **[tools/DOWNLOADS.md](tools/DOWNLOADS.md)** 의 공식 링크로 받으세요:
   Python 3(+ `pip install pyusb libusb_package capstone`), platform-tools(adb/fastboot),
   Zadig 2.9, Rust/cargo, LineageOS 23.2 GSI, 그리고 빌드 도구 tf-fw-tool.

## 이 작업, 얼마나 자동인가? (솔직하게)

**"스크립트만 돌리면 끝"은 아닙니다.** 아래처럼 섞여 있습니다. 각 단계에 아이콘으로 표시해 뒀습니다.

- 🖥️ **[설치]** 프로그램 설치 (처음 한 번)
- 🖱️ **[클릭]** 화면에서 직접 클릭 (주로 Zadig 드라이버 교체)
- 🔌 **[전원]** 기기 전원을 뽑았다 꽂기
- ▶️ **[스크립트]** 명령 한 줄 실행 — 여기가 대부분이고, 어려운 계산은 스크립트가 다 합니다

즉 **당신이 하는 건 "프로그램 몇 개 깔고 → 가끔 클릭·전원 조작 → 나머지는 스크립트 실행"** 입니다.

## 스크립트, 이렇게 실행하세요 (컴퓨터 초보용 · 처음이면 꼭 읽기)

"스크립트 실행"은 어렵지 않습니다. **명령 한 줄을 창에 붙여넣고 Enter**가 전부입니다.
가이드의 회색 칸(예: `python reader-892\whatmode.py`)이 바로 그 "한 줄"입니다.

### 1) 명령 입력창(PowerShell) 열기 — 저장소 폴더에서 바로
1. 파일 탐색기로 **이 저장소를 내려받은 폴더**를 엽니다(안에 `reader-892` 폴더가 보이는 곳).
2. 그 폴더 창 맨 위의 **주소 표시줄**(지금 경로가 적힌 칸)을 마우스로 클릭해 글자를 지우고,
   `powershell` 이라고 친 뒤 **Enter**.
3. 파란색(또는 검은색) 창이 뜨면 성공입니다. 이 창은 **이미 그 폴더 안에** 있어서 바로 명령을 칠 수 있습니다.

### 2) 명령을 붙여넣고 실행
1. 가이드의 회색 칸 명령을 마우스로 드래그해 **복사**(Ctrl+C).
2. 아까 연 파란 창에 대고 **마우스 오른쪽 버튼 한 번** = 붙여넣기(Ctrl+V도 됨).
3. **Enter**를 누르면 실행됩니다.

### 3) 결과 읽기
- 몇 줄 글자가 나오고, 스크립트가 끝나면 성공/실패를 알려줍니다. 다음 명령도 **같은 창**에 붙여넣고 Enter 하면 됩니다.
- 창을 닫았다 다시 열었다면, 위 1)번처럼 **다시 저장소 폴더에서** 열어야 합니다.

### 처음 한 번만 — 준비됐는지 확인
파란 창에 아래를 붙여넣고 Enter:
```powershell
python --version
```
`Python 3.xx` 같이 나오면 OK. "찾을 수 없습니다"류가 나오면 **Python부터 설치**하세요(준비물).

> 💡 명령 속 `reader-892\whatmode.py` 는 "reader-892 폴더 안의 whatmode.py 파일을 실행"이라는 뜻입니다.
> 창이 저장소 폴더에서 열려 있으면 경로를 더 칠 필요 없이 그대로 됩니다.
> 가장 먼저 `python reader-892\whatmode.py` 를 한번 실행해 보면 감이 옵니다(지금 기기 모드를 알려줍니다).

## 당신 기기의 USB 모드 확인하는 법 (중요)

작업 내내 **"지금 기기가 무슨 모드인지"** 를 알아야 합니다. 세 가지 방법이 있고, **1번을 권장**합니다.

### 방법 1 (권장) — 확인 스크립트 ▶️
명령 한 줄이면 한국어로 알려줍니다.
```powershell
python reader-892\whatmode.py
```
나오는 예시:
```
● 현재 모드: fastboot 모드   [18d1:d00d]
   → writer 로더를 올릴 수 있는 상태입니다. 'enter_writer_rawboot.py'로 진행하세요.
```
전원을 뺐다 꽂으며 바뀌는 걸 **실시간**으로 보려면:
```powershell
python reader-892\whatmode.py --watch
```
(전원을 뽑으면 "안 보입니다", 다시 꽂으면 부팅하며 모드가 바뀌는 게 그대로 찍힙니다. 멈출 땐 Ctrl+C)

### 방법 2 — 윈도우 장치 관리자 🖱️
1. 키보드에서 **Windows키 + X** → **장치 관리자** 클릭.
2. 목록에서 기기를 찾습니다. 보통 **"유니버설 직렬 버스 컨트롤러"** 또는 **"기타 장치"** 아래에 있습니다.
3. 해당 장치를 **오른쪽 클릭 → 속성 → [세부 정보] 탭 → 속성을 "하드웨어 ID"로** 선택.
4. 거기 보이는 `USB\VID_____&PID_____` 의 네 자리 두 개가 모드입니다. 아래 표와 맞춰 보세요.

### 방법 3 — adb/fastboot 명령 ▶️
```powershell
adb devices       # 뭔가 'device'로 나오면 → 평소 안드로이드(2207:0006)
fastboot devices  # 뭔가 나오면 → fastboot 모드(18d1:d00d)
```

### 모드 대조표

| 보이는 값 (PID) | 뜻 | 다음에 할 일 |
|---|---|---|
| `2207:0006` | 평소 안드로이드(adb 켜짐) | `adb shell reboot loader` 또는 `reboot bootloader`로 작업 모드 진입 |
| `18d1:d00d` | **fastboot** | `enter_writer_rawboot.py`로 로더 올리기 |
| `2207:330c` | **로더**(읽기/쓰기 창구) | 백업·설치 스크립트 사용 |
| `2207:0007` | **LineageOS 완전 부팅됨** | 설치 성공한 모습(디버깅 꺼져 adb엔 안 보임) |

---

## 1단계 · 드라이버를 WinUSB로 바꾸기 🖱️[클릭]

**목표:** PC의 파이썬(pyusb)이 로더 장치를 열 수 있게 만듭니다.

**할 일:**
```powershell
adb shell reboot loader      # 기기가 2207:330c (로더)로 전환
```
`2207:330C`가 보이면 **Zadig**를 실행 → 목록에서 그 장치를 골라 → 드라이버를 **WinUSB**로 **Replace** 하세요.
**이름은 PC마다 다르게 나오니 이름을 믿지 말고, USB ID가 `2207 330C`인지 꼭 확인하세요.** 다른 장치를 바꾸면 마우스나 키보드가 멈출 수 있습니다.
fastboot 상태(`18D1 D00D`)도 같은 방법으로 한 번 바꿉니다.
끝나면 기기 전원을 뺐다 꽂아 평소 상태로 돌아옵니다.

**안 되면:** 로더가 안 보이면 `adb devices`로 먼저 `device`인지 확인하세요. Zadig는 **로더/ fastboot 상태에서만** 바꾸세요(부팅 중에 바꾸면 끊깁니다).

---

## 2단계 · 당신 기기 순정을 통째로 백업 (가장 중요) ▶️[스크립트] 🔌[전원]

**목표:** 무슨 일이 생겨도 되돌릴 수 있는 완전 백업을 확보합니다.

### 2-1. 순정 U-Boot 꺼내서 "쓰기 가능한 RAM 로더" 만들기
순정 로더는 큰 영역(super)을 못 읽습니다. 그래서 **당신 기기의 순정 U-Boot**를 패치한 임시 로더를 만듭니다.
`uboot` 파티션은 앞쪽 영역이라 순정 로더로도 읽힙니다. 로더 모드에서 RKDevTool의 **Export Image**로
`Start=0x4000`, `Count=0x2000`(4MiB)을 읽어 `stock-uboot-892.img`로 저장한 뒤:
```powershell
python reader-892\build_writer.py C:\plf\stock-uboot-892.img
#  → reader-892-writer.uImage 생성 (읽기제한 해제 + 쓰기경로 보존, 명령어까지 자동 검증)
```
> 이 스크립트의 패치 위치는 **892 U-Boot** 기준입니다. 당신 기기도 892면 그대로 맞습니다.
> (다른 빌드면 위치를 다시 찾아야 합니다. 원리는 작업기록 7.8·7.44 참고)

### 2-2. 그 로더를 RAM에 올리고 전체 백업
```powershell
adb shell reboot bootloader                                   # 2207:0006 → 18d1:d00d (fastboot)
python reader-892\enter_writer_rawboot.py reader-892\reader-892-writer.uImage
#  → 로더가 RAM에서 실행되어 2207:330c 로 다시 뜸
python reader-892\backup_full.py C:\plf\stock-dump1.img --require-stock
python reader-892\backup_full.py C:\plf\stock-dump2.img --require-stock
#  → 두 파일의 sha256이 같아야 백업 신뢰 가능(비트 단위 일치)
```
> `--require-stock`은 이미 개조된 기기를 순정 백업으로 착각하고 저장하는 일을 막습니다.

> **반드시 `enter_writer_rawboot.py`를 쓰세요.** `fastboot boot ...`(fastboot.exe)는 이미지를
> 멋대로 재포장해 892가 못 알아봅니다.

**성공 확인:** 두 덤프의 sha256이 동일. 끝나면 **전원을 뽑아** 로더를 끕니다.

---

## 3단계 · 당신 백업 + GSI로 설치 이미지 만들기 🖥️▶️

**목표:** 당신 기기에 맞는 super/boot/vbmeta를 생성합니다.

[tf-fw-tool](https://github.com/lovebycoma/tf-fw-tool) 0.4.0에 이 저장소의 패치를 적용해 **당신 백업**과
**LineageOS 23.2 구글 포함판(GAPPS)** 으로 이미지를 만듭니다. (아래는 PowerShell 기준, `C:\plf` 예시)

1. [DOWNLOADS.md](tools/DOWNLOADS.md)의 GAPPS 파일을 받아 `C:\plf\tf-work\downloads\`에 **이름 그대로** 넣습니다.
2. 전체 백업을 도구가 읽는 형식으로 바꿉니다.
```powershell
python reader-892\make_tool_backup.py C:\plf\stock-dump1.img C:\plf\tf-work\backup\stock892
```
3. 도구를 받아 패치하고 이미지를 만듭니다. `C:\plf\repo`는 이 저장소를 받은 폴더로 바꾸세요.
```powershell
git clone https://github.com/lovebycoma/tf-fw-tool.git C:\plf\tf-fw-tool
cd C:\plf\tf-fw-tool
git -c core.autocrlf=false checkout 1fce2e7
git apply --ignore-whitespace C:\plf\repo\tools\tf-fw-tool-gapps.patch
$env:PLF_HOME = "C:\plf\tf-work"
cargo run --release --example offline_build
#  → C:\plf\tf-work\output\lineageos-23.2-...\ 생성 (아직 기기엔 안 씀)
```
직접 만든 `lineageos-23.2-...` 폴더를 설치 도우미에서 쓰려면 exe 옆에 복사하거나, 프로그램에서 폴더를 고르세요.
도구는 같은 백업으로 만든 이전 이미지 폴더를 자동으로 지웁니다. 남기고 싶으면 먼저 다른 곳에 복사하세요.

**왜 되나(요약):** vbmeta를 dm-verity 끈 채 당신 PC에서 만든 키로 서명하고, 설치 때 `security`를 비우면
U-Boot가 "잠금 상태를 못 읽어 unlocked로 간주" → 당신 서명 이미지를 받아들입니다. 구글 포함판이 커서 super를 3.75GiB로 늘리느라 GPT를 1회 바꿉니다(원본 GPT는 백업에 있음).

---

### 이미지 제작 도구 빌드

설치 도우미를 소스로 실행하거나 exe로 직접 만들 때만 필요합니다. 위에서 패치한 tf-fw-tool 폴더에서:
```powershell
$env:RUSTFLAGS = "-C target-feature=+crt-static"
cargo build --release --example offline_build
Copy-Item target\release\examples\offline_build.exe C:\plf\repo\tools\
```
기본 설정으로 빌드하면 exe 안에 PC의 사용자 폴더 경로가 남을 수 있습니다. 다른 사람에게 줄 때는 `--remap-path-prefix`로 지우세요.

---

## 4단계 · 건너뛰기

예전 가이드에 있던 '안전한 리허설'은 처음 원리를 확인할 때 쓴 단계라 이제 필요 없습니다. 바로 5단계로 가세요.
(당시 스크립트 `stage2a_vbmeta_security.py`는 기록용으로만 남겨 두었습니다.)

---

## 5단계 · 설치 (되돌릴 수 없는 쓰기) ▶️[스크립트]

**할 일:**
```powershell
# 다시 writer 로더로: (평소부팅 →) adb shell reboot bootloader → enter_writer_rawboot.py
$img = "C:\plf\tf-work\output\lineageos-23.2-..."      # 3단계에서 만든 폴더 이름으로 바꾸세요
python reader-892\flash_lineage.py --image-dir $img --check    # 먼저 점검만 (안 씀)
```
점검이 전부 통과하면, 실제로 씁니다. **기기 안의 앱·사진·설정은 모두 지워집니다.**
```powershell
$env:PLF_CONFIRM = "FLASH"
python reader-892\flash_lineage.py --image-dir $img
Remove-Item Env:PLF_CONFIRM
```
이 도구는 쓰는 족족 되읽어 대조하고, 보호영역 쓰기는 거부합니다. `super`(3.75GiB)는 7분 안팎 걸립니다.
`[기록 완료] ...` 메시지가 나오면 성공입니다. 중간에 끊겼다면 전원을 뽑지 말고 같은 명령을 다시 실행하세요.

구글 없는 이전 판(v1.0)을 이미 설치한 기기도 같은 방법으로 바꿀 수 있습니다. 리니지OS에서 USB 디버깅을 켜고,
처음에 만들어 둔 순정 백업으로 3단계부터 진행하세요. (개조한 뒤에는 순정 백업을 새로 만들 수 없습니다)

---

## 6단계 · 첫 부팅 (가장 많이 실수하는 곳) 🔌[전원]

```powershell
python reader-892\device_reset.py     # 또는 그냥 전원을 뽑았다 꽂기
```

**★ 꼭 지킬 것:** 첫 부팅은 데이터 영역 초기화 때문에 **5~15분** 걸립니다.
화면이 로고에서 멈춘 것처럼 보여도 **절대 중간에 전원을 끊지 마세요.** 끊으면 매번 처음부터라 영영 안 올라옵니다.

- 로고에서 오래 멈췄다면: **전원을 완전히 끄고 5초 뒤 다시 켠 뒤, 이번엔 끊지 말고** 끝까지 기다리세요.
- fastboot 화면에서 멈추면 `fastboot reboot`를 한 번 실행하세요. (프로그램은 '계속 켜기' 버튼을 보여 줍니다)
- 설정 화면이 나오면 인터넷을 연결하고 홈 화면까지 진행한 뒤, **플레이스토어**를 열어 로그인합니다.
- **시스템 업데이트는 설치하지 마세요.** 플레이스토어의 앱 업데이트는 괜찮습니다.
- "Play 프로텍트 인증을 받지 않은 기기"라고 나오면 <https://www.google.com/android/uncertified> 에서 기기를 등록하세요.

**설치 확인(선택):** 설정 → 휴대전화 정보 → 빌드번호 7번 탭 → 개발자 옵션 → USB 디버깅 ON → PC에서
`adb shell getprop ro.lineage.version` 이 `23.2-...-GSI`, `adb shell getprop sys.boot_completed` 가 `1`이면 완료입니다.

---

## 7단계 · 추가 기능 넣기·빼기 (선택) ▶️[스크립트]

옆면 불빛과 소리 크기 메뉴 같은 [추가 기능](README.md#추가-기능)을 넣습니다. 앱과 저장된 내용은 지워지지 않습니다.
설치 도우미를 쓴다면 작업 모드에서 **기능 넣기·빼기**를 누르면 됩니다. 명령으로 하려면:

```powershell
# writer 로더로: 설정에서 USB 디버깅을 켜고 adb shell reboot bootloader → enter_writer_rawboot.py
python reader-892\flash_features.py --image-dir $img --features led,volume,quiet,fast,nolock --check   # 점검만 (안 씀)
$env:PLF_CONFIRM = "FEATURES"
python reader-892\flash_features.py --image-dir $img --features led,volume,quiet,fast,nolock
Remove-Item Env:PLF_CONFIRM
python reader-892\device_reset.py
```

- `led` 옆면 불빛 · `volume` 소리 크기 · `quiet` 지직거림 줄이기 · `fast` 화면 전환 빠르게 · `nolock` 잠금 화면 없이 바로 시작
- **켜 둘 것만** 적습니다. 적지 않은 기능은 빠지고, `--features ""`는 모두 뺍니다.
- `$img`는 설치할 때 쓴 이미지 폴더입니다. 다른 판이 설치된 기기는 기록하지 않고 멈춥니다.

---

## 안 될 때 (트러블슈팅)

| 증상 | 해결 |
|---|---|
| 로고에서 멈춘 듯 | 첫 부팅 중일 수 있음 → **끊지 말고** 콜드 부팅 1회를 끝까지 대기(6단계) |
| adb엔 `device`인데 명령이 `error: closed` | 초기부팅(`2207:0006`)에서 멈춤 → 콜드 부팅으로 완주시키기 |
| 다 켜졌는데 adb에 안 보임 | 정상(`2207:0007`, 디버깅 꺼짐). 쓰려면 개발자 옵션에서 USB 디버깅 ON |
| 파이썬이 장치를 못 엶 | 그 USB ID를 **Zadig로 WinUSB** 교체(1단계) |
| `fastboot boot`로 로더가 안 뜸 | `enter_writer_rawboot.py` 사용(fastboot.exe 재포장 문제 회피) |
| 부팅이 아예 안 됨 | 기기가 rockusb/fastboot로 떨어짐 → `enter_writer_rawboot.py`로 로더 재진입 → 백업으로 복원(7) |

## 복구

- 보호영역을 안 건드렸다면 로더 진입 경로는 늘 살아 있습니다.
- writer 로더 상태에서 2단계 백업으로 순정을 되돌립니다. 먼저 `--check`로 점검하세요. 기기 데이터는 지워집니다.
```powershell
python reader-892\flash_lineage.py --restore C:\plf\stock-dump1.img --check
$env:PLF_CONFIRM = "RESTORE"
python reader-892\flash_lineage.py --restore C:\plf\stock-dump1.img
Remove-Item Env:PLF_CONFIRM
```
- 이 순정 복구는 가상 기기 검사만 통과했고 **실제 기기에서는 아직 시험하지 않았습니다.**

---

## 크레딧 · 면책

이 가이드는 [lovebycoma/tf-fw-tool](https://github.com/lovebycoma/tf-fw-tool),
[kyseong00](https://github.com/kyseong00/toss-front-lineageos-builder), luftaquila,
[FLOVER124](https://github.com/FLOVER124/toss-front-plf02wh-lineageos-guide) 등 선행 공개 작업에 빚지고 있습니다.
**본인 소유 기기**에 대한 개인 연구·백업 목적이며, 따라 하다 생긴 손상의 책임은 본인에게 있습니다. 순정 펌웨어는 배포하지 않습니다.
