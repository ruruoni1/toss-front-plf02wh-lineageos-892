# -*- coding: utf-8 -*-
"""설치 도우미 엔진 (UI와 분리) — Tk/Qt 어느 쪽이든 이 로직을 공유한다.

- 기기 USB 모드 감지, 단계/버튼 상태 산출(derive)
- reader-892 의 검증된 스크립트 호출(백업/설치/리셋/복구)
UI는 log 콜백만 넘기면 된다.
"""
import ctypes, html, os, re, sys, tempfile, threading, time, subprocess, glob, shutil, hashlib

VERSION = "v1.9"
# 이 프로그램이 설치하는 판: LineageOS 23.2 구글 포함판(플레이스토어). 이미지 manifest 의 gsi_sha256 과 대조한다.
GSI_SHA256 = "22b3c069445cc3d54819361a1636f7b27ff455dc547f300b868cecddb1b2e22d"
BUILD_SPACE = 13 * 10**9         # 설치 이미지를 만드는 동안 쓰는 공간(실측 + 여유)
DUMP_SIZE = 30539776 * 512      # 순정 eMMC 전체 크기

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from whatmode import detect, KNOWN  # noqa
import fetch, updater, usb_driver  # noqa

# ---- 실행 환경(소스 vs .exe) ----------------------------------------------
FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    SCRIPT_DIR = os.path.join(sys._MEIPASS, "scripts")   # 번들된 헬퍼 .py 들
    BASE = os.path.dirname(sys.executable)               # 쓰기 가능한 폴더(= exe 옆)
    BUILDER = os.path.join(sys._MEIPASS, "tools", "offline_build.exe")
    WRITER_DEFAULT = os.path.join(BASE, "reader-892-writer.uImage")
else:
    SCRIPT_DIR = HERE
    BASE = os.environ.get("PLF_BASE") or os.path.abspath(os.path.join(HERE, ".."))
    BUILDER = os.path.join(HERE, "..", "tools", "offline_build.exe")
    WRITER_DEFAULT = os.path.join(BASE if os.environ.get("PLF_BASE") else HERE, "reader-892-writer.uImage")
WORK = os.path.join(BASE, "work")                        # 내려받은 파일과 만든 설치 이미지

# ---- 설정 자동탐색 --------------------------------------------------------
def find_adb():
    cands = [os.path.join(BASE, "platform-tools", "adb.exe"), shutil.which("adb")]
    cands += glob.glob(os.path.join(BASE, "platform-tools*", "**", "adb.exe"), recursive=True)
    cands += glob.glob(os.path.join(BASE, "..", "platform-tools*", "**", "adb.exe"), recursive=True)
    for p in cands:
        if p and os.path.exists(p):
            return os.path.abspath(p)
    return "adb"

def find_fastboot(adb_path):
    cand = os.path.join(os.path.dirname(adb_path), "fastboot.exe")
    return cand if os.path.exists(cand) else (shutil.which("fastboot") or "fastboot")

CFG = {
    "adb": find_adb(),
    "writer_uimage": WRITER_DEFAULT,
    "backup_dir": os.path.join(BASE, "backup"),
    "install_out": "",
}
CFG["fastboot"] = find_fastboot(CFG["adb"])

# ---- 설치 이미지 찾기 ------------------------------------------------------
def image_status(d):
    """이미지 폴더 판정: 'ok' | 'old'(구글 없는 이전 판) | 'bad'. 자세한 해시 검사는 설치 전 점검이 한다."""
    need = ("super.img", "boot.img", "vbmeta.img", "SHA256SUMS", "manifest.txt",
            os.path.join("gpt", "primary.img"), os.path.join("gpt", "backup.img"))
    if not all(os.path.isfile(os.path.join(d, n)) for n in need):
        return "bad"
    try:
        with open(os.path.join(d, "manifest.txt"), encoding="utf-8") as f:
            m = dict(l.strip().split("=", 1) for l in f if "=" in l)
    except (OSError, UnicodeError):
        return "bad"
    if m.get("target") != "lineageos" or m.get("stock_build") != "892":
        return "bad"
    return "ok" if m.get("gsi_sha256", "").lower() == GSI_SHA256 else "old"

def find_images():
    """(가장 최근 구글 포함판 폴더 또는 "", 이전 판을 봤는지)"""
    roots = [BASE, os.path.join(WORK, "output"), os.path.join(BASE, "output"), os.path.join(BASE, "..", "tf-work", "output")]
    if os.environ.get("PLF_HOME"):
        roots.append(os.path.join(os.environ["PLF_HOME"], "output"))
    good, old = [], False
    for root in roots:
        for d in glob.glob(os.path.join(root, "lineageos-23.2-*")):
            st = image_status(d)
            if st == "ok": good.append(os.path.abspath(d))
            old = old or st == "old"
    return (max(good, key=os.path.basename) if good else ""), old

# 함께 넣을 수 있는 기능 (flash_features.py 의 이름과 같다)
FEATURES = [("led", "옆면 불빛 조절", "설정과 빠른 설정에서 색, 밝기, 깜빡임을 바꿉니다"),
            ("volume", "소리 크기 조절", "볼륨 버튼이 없는 단말기에서 소리를 쉽게 조절합니다"),
            ("quiet", "터치할 때 지직거림 줄이기", "터치음을 꺼서 스피커 잡음을 막습니다"),
            ("fast", "화면 전환 빠르게", "화면이 바뀌는 움직임을 짧게 해서 답답함을 줄입니다"),
            ("nolock", "잠금 화면 없이 바로 시작", "켜지면 밀어서 열 필요 없이 홈 화면이 바로 나옵니다")]
# 켜질 때 나오는 화면 (flash_screen.py 의 이름과 같다). 따로 고르지 않으면 고버스TV 화면이 들어간다.
SCREENS = {"goverse": "유튜브 고버스TV", "original": "원래 화면"}
CHANNEL = "https://www.youtube.com/@goverse82"
def feature_names(chosen):
    return ", ".join(n for k, n, _ in FEATURES if k in chosen) or "없음"

STEPS = [("prepare", "준비물 받기"), ("connect", "단말기 연결"), ("backup", "순정 백업"), ("features", "기능 선택"),
         ("install", "설치"), ("firstboot", "첫 부팅")]

ANDROID = (0x2207, 0x0006)
FASTBOOT = (0x18d1, 0xd00d)
LOADER = (0x2207, 0x330c)
BOOTED = (0x2207, 0x0007)

def adb(*a):  return [CFG["adb"], "-d"] + list(a)      # USB 로 연결된 것만(무선으로 붙은 기기는 건드리지 않는다)
def fb(*a):   return [CFG["fastboot"]] + list(a)
def py(s, *a):
    script = os.path.join(SCRIPT_DIR, s)
    if FROZEN:  # .exe 안엔 python.exe 가 없으니 exe 가 자기 자신으로 스크립트를 실행
        return [sys.executable, "--run-script", script] + list(a)
    return [sys.executable, script] + list(a)

# ---- subprocess 스트리밍 --------------------------------------------------
def run_stream(cmd, env_extra, log, proc_box=None):
    env = dict(os.environ); env.update(env_extra or {})
    env["PYTHONUTF8"] = "1"; env["PYTHONIOENCODING"] = "utf-8"; env["PYTHONUNBUFFERED"] = "1"
    short = " ".join(os.path.basename(c) if os.path.sep in c else c for c in cmd)
    log("t", "$ " + short); diag("$ " + short)
    p = None
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             cwd=BASE, env=env, text=True,
                             encoding="utf-8", errors="replace", bufsize=1,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if proc_box is not None: proc_box["p"] = p
        for line in p.stdout:
            line = line.rstrip()
            if line:
                tag = "y" if any(k in line for k in ("실패", "FAIL", "오류", "불일치", "중단")) else \
                      ("g" if any(k in line for k in ("OK", "완료", "통과", "일치", "확인")) else "t")
                log(tag, line); diag(line)
        p.wait()
    except Exception as e:
        log("y", "실행 실패: %s" % e); return 1
    finally:
        if proc_box is not None: proc_box["p"] = None
    log("g" if p.returncode == 0 else "y", "(종료코드 %d)" % p.returncode)
    diag("(종료코드 %s)" % p.returncode)
    return p.returncode

# ---- 진단 로그: 사용자가 '로그 보내기'를 누르면 분석용으로 구글 폼에 보낸다 -------
#   폼: PLF02WH 설치 도우미 로그 (응답이 오면 만든 사람에게 메일 알림)
LOG_FORM_URL = "https://docs.google.com/forms/d/e/1FAIpQLSfiIDjmOKQ-5WOjUpNxwO_fOnNdzewMiO7qbX4uI4ehWSnwTg/formResponse"
LOG_ENTRY = "entry.929138173"
LOG_MAX = 45000
_DIAG = []
_DIAG_LOCK = threading.Lock()

def _scrub(text):
    """보내기 전에 고유 번호를 가린다: 일련번호, 구글 등록번호(GSF) 같은 긴 숫자."""
    if not text: return text or ""
    text = re.sub(r"FD07[0-9A-Za-z]+", "(일련번호)", text)
    text = re.sub(r"(?<!\d)\d{12,}(?!\d)", "(가림)", text)
    return text

def diag(line):
    """세션 동안 일어난 일을 분석용 버퍼에 쌓는다(화면 로그와 별개로 자세히)."""
    try:
        with _DIAG_LOCK:
            _DIAG.append(time.strftime("%H:%M:%S ") + str(line))
            if len(_DIAG) > 2000: del _DIAG[:len(_DIAG) - 2000]
    except Exception:
        pass

def run_capture(cmd, timeout=10):
    """읽기전용 명령 하나를 돌려 종료코드·출력·오류를 함께 진단 버퍼에 남긴다."""
    short = " ".join(os.path.basename(c) if os.path.sep in c else c for c in cmd)
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rc, so, se = r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()
    except subprocess.TimeoutExpired:
        rc, so, se = None, "", "(시간 초과 %ds)" % timeout
    except OSError as e:
        rc, so, se = None, "", "(실행 실패: %s)" % e
    tail = (" | " + so.replace("\n", " / ")) if so else ""
    tail += (" | ERR " + se.replace("\n", " / ")) if se else ""
    diag("$ %s  → rc=%s%s" % (short, rc, tail))
    return rc, so, se

def probe_connection():
    """단말기 연결을 자세히 살핀다(읽기만). 무엇이 막혔는지 분류해 돌려준다.
    state: none(안 보임)/unauthorized(허용 안 함)/offline/closed(명령이 즉시 닫힘=보안 모드 의심)/shell_err/shell_ok."""
    _, devs, _ = run_capture([CFG["adb"], "devices", "-l"], 8)
    low = devs.lower()
    if "unauthorized" in low:
        state = "unauthorized"
    elif "offline" in low:
        state = "offline"
    elif re.search(r"\bdevice\b", low.split("\n", 1)[-1] if "\n" in low else low):
        state = "device"
    else:
        state = "none"
    closed = False
    if state == "device":
        _, so, se = run_capture([CFG["adb"], "-d", "shell", "echo", "__ok__"], 8)
        blob = (so + " " + se).lower()
        if "__ok__" in so:
            state = "shell_ok"
        elif "closed" in blob:
            state, closed = "closed", True
        elif "no devices" in blob or "not found" in blob:
            state = "none"
        elif se:
            state = "shell_err"
    return {"state": state, "closed": closed}

def report_text(extra="", name="", email=""):
    """지금 상태를 자세히 모아 분석용 로그 글을 만든다(고유 번호는 가린 뒤 돌려준다)."""
    head = ["==== PLF02WH 설치 도우미 로그 %s ====" % VERSION,
            "시각 " + time.strftime("%Y-%m-%d %H:%M:%S")]
    name, email = (name or "").strip(), (email or "").strip()
    if name or email:
        head.append("보내는 분 %s / 연락처 %s" % (name or "(이름 없음)", email or "(연락처 없음)"))
    try:
        import platform
        head.append("윈도우 " + platform.platform() + " / " + platform.machine())
    except Exception:
        pass
    head.append("adb 경로 " + CFG["adb"])
    if extra:
        head.append("메모 " + extra)
    head.append("---- 지금 다시 확인 ----")
    run_capture([CFG["adb"], "version"], 8)
    run_capture([CFG["adb"], "devices", "-l"], 8)
    run_capture([CFG["adb"], "-d", "get-state"], 8)
    run_capture([CFG["adb"], "-d", "shell", "echo", "__ok__"], 8)
    run_capture([CFG["adb"], "-d", "shell", "getprop", "sys.boot_completed"], 8)
    run_capture([CFG["adb"], "-d", "shell", "getprop", "ro.build.version.incremental"], 8)
    run_capture([CFG["adb"], "-d", "shell", "getprop", "ro.lineage.version"], 8)
    try:
        head.append("USB 보이는 모드 " + (", ".join(usb_driver.present()) or "(없음)"))
    except Exception:
        pass
    pc = probe_connection()
    head.append("연결 판정 " + pc["state"] + (" — 명령이 즉시 닫힘(제조사 보안 모드 의심)" if pc["closed"] else ""))
    head.append("---- 기록 ----")
    with _DIAG_LOCK:
        hist = list(_DIAG)
    text = "\n".join(head + hist[-600:])
    if len(text) > LOG_MAX:
        text = text[:200] + "\n…(중간 생략)…\n" + text[-(LOG_MAX - 400):]
    return _scrub(text)

def send_report(text):
    """로그 글을 구글 폼으로 보낸다. (성공여부, 메시지) 를 돌려준다. 보내기 전에 다시 한번 가린다."""
    import urllib.request, urllib.parse
    data = urllib.parse.urlencode({LOG_ENTRY: _scrub(text or "")[:LOG_MAX]}).encode("utf-8")
    req = urllib.request.Request(LOG_FORM_URL, data=data,
                                 headers={"User-Agent": "plf-installer", "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return (200 <= getattr(r, "status", 200) < 400), "보냈습니다"
    except Exception as e:
        return False, str(e)

# ---- 준비물 점검 ----------------------------------------------------------
def prereq_check():
    res = []
    try:
        import usb.core, libusb_package  # noqa
        res.append((True, "pyusb/libusb 설치됨"))
    except Exception:
        res.append((False, "pyusb/libusb 없음 → pip install pyusb libusb_package"))
    res.append((os.path.exists(CFG["adb"]) or bool(shutil.which("adb")), "adb 발견: %s" % CFG["adb"]))
    ok_w = os.path.exists(CFG["writer_uimage"])
    res.append((ok_w, "writer 로더 %s" % ("있음" if ok_w else "없음 → build_writer.py 로 생성")))
    found, old = find_images()
    if found: CFG["install_out"] = found
    if found:
        res.append((True, "설치 이미지(구글 포함판) %s" % found))
    elif old:
        res.append((False, "설치 이미지가 구글 없는 이전 판입니다 → GUIDE.md 3단계로 새로 만드세요"))
    else:
        res.append((False, "설치 이미지 없음 → GUIDE.md 3단계로 만든 폴더를 exe 옆에 두거나 설치 단계에서 고르세요"))
    return res

def have_tools():
    return os.path.exists(CFG["adb"]) or bool(shutil.which("adb"))

def image_ready():
    """쓸 설치 이미지가 있으면 True. 새로 만들어졌으면 찾아서 기억한다."""
    if not CFG["install_out"]: CFG["install_out"] = find_images()[0]
    return bool(CFG["install_out"])

def dumps():
    return [os.path.join(CFG["backup_dir"], "stock-dump%d.img" % i) for i in (1, 2)]

def space_needed():
    """앞으로 더 필요한 PC 공간(바이트)."""
    n = sum(DUMP_SIZE for d in dumps() if not os.path.exists(d)) + 10**9
    if not CFG["install_out"]: n += fetch.ITEMS["gsi"]["size"] + BUILD_SPACE
    return n

def out(cmd, timeout=8):
    """짧은 명령의 출력(실패하면 빈 글)."""
    try:
        return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    except (OSError, subprocess.SubprocessError): return ""

def writer_running():
    """330C 가 우리 임시 프로그램이면 True, 순정 로더면 False. 읽기만 한다."""
    try:
        import usb.core, usb.util, libusb_package
        from plf_common import read_product
        d = usb.core.find(idVendor=0x2207, idProduct=0x330c, backend=libusb_package.get_libusb1_backend())
        if d is None: return False
        try: return "PLF02 RAM write" in read_product(d, usb.util, tries=4)
        finally: usb.util.dispose_resources(d)
    except Exception: return False

def lineage_on():
    """켜져 있는 단말기가 리니지OS인가(adb)."""
    return bool(out(adb("shell", "getprop", "ro.lineage.version")))

def lineage_in():
    """작업 모드의 단말기에 설치 파일과 같은 리니지OS가 들어 있는가. 읽기만 한다."""
    return bool(CFG["install_out"]) and run_stream(py("flash_features.py", "--image-dir", CFG["install_out"], "--features", "", "--check"), {}, lambda *_: None) == 0

def mode_key():
    try:
        key, info = detect()
        return key, info
    except Exception:
        return None, None

# ---- 모드 → 단계/버튼 상태 ------------------------------------------------
USB_STEPS = ["단말기 <b>설정 → 기기 정보</b>에서 <b>빌드 번호</b>를 빠르게 7번 누릅니다", "<b>설정 → 시스템 → 개발자 옵션</b>에서 <b>USB 디버깅</b>을 켭니다",
             "USB로 PC와 연결하고, 단말기에 뜨는 창에서 <b>허용</b>을 누릅니다"]
TWO = ("백업·설치 상태", "임시 프로그램을 올리는 상태")
PREP = {   # 단계: (제목, 설명, 끝난 카드 수, 할 일)
    "allow": ("단말기 화면에서 '허용'을 눌러 주세요", "단말기에 'USB 디버깅을 허용하시겠습니까?'라는 창이 떠 있는지 보세요.", 0, None),
    "first": ("단말기를 작업 상태로 바꾸는 중입니다", "단말기 화면이 꺼졌다 켜질 수 있습니다. USB를 빼지 마세요.", 0, None),
    "driver": ("윈도우 창에서 '예'를 눌러 주세요", "단말기를 읽을 드라이버를 준비합니다. 창이 안 보이면 작업 표시줄에서 깜빡이는 방패를 누르세요.", 0, None),
    "power": ("지금 단말기 전원을 뽑았다 꽂아 주세요", "고장이 아닙니다. 드라이버 준비가 잘 끝났고, 전원만 다시 켜면 이어서 합니다.", 0,
              ["단말기 <b>전원</b>을 뽑고 5초 기다립니다", "전원을 다시 꽂습니다. <b>USB는 꽂아 둡니다</b>", "화면이 켜지면 나머지는 프로그램이 합니다"]),
    "make": ("임시 프로그램을 만드는 중입니다", "내 단말기에서 읽어 만듭니다. 단말기에는 아무것도 쓰지 않습니다.", 0, None),
    "second": ("단말기를 다시 켜는 중입니다", "1~2분 걸립니다. USB와 전원을 그대로 두세요.", 1, None),
    "load": ("거의 다 됐습니다", "임시 프로그램을 단말기 메모리에 올리는 중입니다. 저장된 내용은 바뀌지 않습니다.", 1, None),
}

# 설치 파일 만들기: 도구가 내보내는 글 → 화면에 보일 말
GONE = 75      # 다시 켜질 때 단말기가 안 보이는 시간은 보통 40초 안쪽. 이보다 길면 전원을 다시 켜 달라고 한다
LEAVE = 20     # 다시 켜라고 시킨 뒤 평소 상태를 떠날 때까지 기다리는 시간(초)
BUILD_STEPS = [("make_tool_backup", "백업에서 필요한 부분을 꺼내는 중"), ("GSI 준비", "받은 OS 파일의 압축을 푸는 중"), ("vendor fstab 수정", "내 단말기에 맞추는 중"),
               ("super.img 만들기", "설치 파일을 저장하는 중"), ("super.img 확인 완료", "마지막으로 확인하는 중")]

def time_text(sec):
    sec = int(sec); return "%d초" % sec if sec < 60 else "%d분 %d초" % divmod(sec, 60)

def activity(flags, d, now=None):
    """화면 아래에 늘 움직이는 줄: (기다리는 중인가, 글). 멈춘 화면이면 None."""
    busy, st = flags.get("busy"), flags.get("stage")
    if not busy and d["kind"] != "progress": return (not d.get("working"), d["wait"]) if d.get("wait") else None
    user = busy and flags.get("preparing") and st in ("power", "allow", "driver")
    text = {"power": "전원이 다시 켜지기를 기다리는 중", "allow": "단말기에서 '허용'을 누르기를 기다리는 중", "driver": "윈도우 창에서 '예'를 누르기를 기다리는 중"}[st] if user else flags.get("doing") or "자동으로 진행하는 중"
    at, pct = flags.get("stage_at"), flags.get("pct")
    if at:
        spent = max(0, (now or time.time()) - at); text += " · %s 지남" % time_text(spent)
        if st == "power" and spent >= 120: text += " · 아직 안 보여요. 전원선과 USB를 확인해 주세요"
        if pct and pct >= 2 and spent >= 5:
            left = spent * (100 - pct) / pct
            text += " · 1분 안에 끝남" if left < 60 else " · %d분쯤 남음" % round(left / 60)
    return bool(user), text

LOST = "단말기가 PC에 보이지 않습니다. 고장이 아니니 전원만 다시 켜 주세요."

def page(step, lab, todo, kind="todo", btn=None, pill="—", sub="", lamp="blue", **more):
    return dict(step=step, lamp=lamp, lab=lab, sub=sub, pill=pill, todo=todo, kind=kind, btn=btn, **more)

def derive(mode, flags):
    """지금 보여 줄 화면. 문제가 있었으면 맨 위에 주황색 카드를 붙인다."""
    d = _derive(mode, flags)
    if flags.get("problem") and not flags.get("busy") and flags.get("blocked") not in ("closed", "notstock"):
        d["cards"] = [("bad", "!", "멈춘 까닭", flags["problem"], "", None)] + list(d.get("cards") or [])
    return d

def _prepare(flags):
    f, step = flags["fetch"], "prepare"
    if f is None: return page(step, "이미 있는 준비물을 찾았습니다", "전에 쓰던 폴더를 그대로 씁니다. 다시 만들지 않아도 됩니다.", btn=("② 단말기 연결하기", "prep_next", True))
    cards = [f.card(k, str(i + 1)) for i, k in enumerate(f.state)]
    states = [x["state"] for x in f.state.values()]
    if f.active():
        ready = f.done("tools")
        return page(step, "받는 중입니다", "끊기면 멈춘 곳부터 이어서 받습니다." + (" 받는 동안 다음 단계로 넘어가도 됩니다." if ready else ""),
                    kind="page", cards=cards, btn=("② 단말기 연결하기", "prep_next", ready), btn2=("잠시 멈추기", "fetch_pause"))
    if all(x == "ok" for x in states):
        have = [("ok", "✓", t, n, "있음", None) for t, n, ok in (("임시 프로그램", os.path.basename(CFG["writer_uimage"]), os.path.exists(CFG["writer_uimage"])),
                ("순정 백업 2개", "backup 폴더", all(map(os.path.exists, dumps()))), ("설치 파일", os.path.basename(CFG["install_out"]), bool(CFG["install_out"]))) if ok]
        return page(step, "이미 있는 준비물을 찾았습니다" if have else "준비물을 다 받았습니다",
                    "전에 쓰던 것을 그대로 씁니다. 다시 만들지 않아도 됩니다." if have else "이제 단말기를 연결하면 됩니다.",
                    kind="page", cards=cards[:1] + have if have else cards, btn=("② 단말기 연결하기", "prep_next", True))
    try: free = shutil.disk_usage(BASE).free
    except OSError: free = 0
    need = space_needed(); enough = free >= need
    space = ("ok" if enough else "bad", "✓" if enough else "!", "PC 빈 공간", "%dGB 필요 · 지금 %dGB 비어 있음" % (-(-need // 10**9), free // 10**9), "충분함" if enough else "부족함", None)
    again = "bad" in states or "pause" in states
    terms = fetch.TERMS if not f.done("tools") else None
    return page(step, "준비물을 끝까지 받지 못했습니다" if "bad" in states else "잠시 멈췄습니다" if again else "필요한 것을 프로그램이 준비합니다",
                "단말기에는 아무 영향이 없습니다. 받은 부분은 남아 있습니다." if again else "직접 찾거나 옮길 파일은 없습니다. 이 PC만 인터넷에 연결되어 있으면 됩니다.",
                kind="page", cards=cards + [space], terms=terms, btn=("이어서 받기" if again else "모두 받기", "fetch_start", enough),
                btn2=None if f.done("gsi") else ("이미 받은 OS 파일 고르기", "pick_gsi"))

def _working(flags):
    """단말기 연결 준비 / 백업 진행 화면."""
    st = flags.get("stage") or "first"
    if flags.get("preparing"):
        t, desc, done, how = PREP.get(st, PREP["first"]); done = max(done, flags.get("phase") or 0)
        if st == "power":        # 다른 것은 치우고 할 일만 크게 보여 준다
            return page("connect", t, LOST if flags.get("lost") else desc, kind="page", how=how, alert=True, note="이 화면은 전원이 켜지면 저절로 넘어갑니다. 프로그램을 닫지 마세요.")
        cards = [("ok", "✓", n, "준비했습니다", "준비됨", None) if i < done else ("now", str(i + 1), n, "진행하고 있습니다" if st != "power" else "단말기가 다시 켜지면 이어서 합니다", "진행 중" if st not in ("power", "allow", "driver") else "기다림", None)
                 if i == done else ("", str(i + 1), n, "앞의 것이 끝나면 이어서 합니다", "", None) for i, n in enumerate(TWO)]
        return page("connect", t, desc, kind="page" if st in ("power", "allow", "driver") else "progress", cards=cards, how=how, wait="단말기를 기다리는 중…" if st in ("power", "allow") else None)
    order = ["dump1", "dump2", "check", "build"]; at = order.index(st) if st in order else (3 if st == "gsi" else 0); pct = flags.get("pct")
    f, cards = flags.get("fetch"), [("ok", "✓", "임시 프로그램 올리기", "단말기 메모리에만 있습니다 · 저장된 내용은 그대로", "완료", None)]
    rows = (("첫 번째 백업", "순정 전체를 PC에 저장합니다"), ("두 번째 백업", "한 번 더 저장합니다"), ("두 백업이 똑같은지 비교", "다르면 쓰지 않습니다"),
            ("내 단말기용 설치 파일 만들기", "백업과 받은 OS 파일로 PC에서 만듭니다"))
    for i, (n, note) in enumerate(rows):
        if i == 3 and st == "gsi" and f is not None: cards.append(f.card("gsi", "5"))
        elif i < at: cards.append(("ok", "✓", n, note, "완료", None))
        elif i == at: cards.append(("now", str(i + 2), n, "%.1fGB / %.1fGB" % (DUMP_SIZE * pct / 1e11, DUMP_SIZE / 1e9) if pct is not None and i < 2 else flags.get("detail") or note, "%d%%" % pct if pct is not None else "진행 중", pct))
        else: cards.append(("", str(i + 2), n, note, "기다림", None))
    building = st in ("build", "gsi")
    return page("backup", "내 단말기용 설치 파일을 만듭니다" if building else "단말기 전체를 백업합니다",
                "PC에서만 하는 일입니다. 몇 분 걸립니다." if building else "백업 두 개가 똑같은지 확인합니다. 1~3분 걸립니다." if st == "check" else "문제가 생겼을 때 되돌릴 유일한 파일입니다. 한 번에 15~20분쯤 걸립니다.",
                kind="page", cards=cards, note="전원과 USB를 빼지 마세요. PC가 절전으로 꺼지지 않게 막아 둡니다.", wait="자동으로 진행합니다")

def _derive(mode, flags):
    vidpid = ("%04x:%04x" % mode) if mode else "—"
    if flags.get("preparing") or flags.get("backing"): return dict(_working(flags), pill=vidpid)
    if flags.get("blocked") == "closed" and not flags.get("busy"):      # USB 디버깅을 '허용'해도 명령이 막힌 상태: 안전한 조치부터 안내
        return page("connect", "단말기가 PC 명령을 막고 있어요", "USB 디버깅을 '허용'해도 명령이 거부되는 상태입니다. 아래를 차례대로 해 주세요.",
                    kind="page", alert=True, pill=vidpid,
                    how=["단말기가 <b>평소 홈 화면까지</b> 완전히 켜졌는지 보세요. 로고에서 멈춰 있으면 전원을 뽑고 5초 뒤 다시 꽂아 끝까지 켭니다",
                         "<b>개발자 옵션</b>에서 <b>USB 디버깅</b>을 <b>껐다가 다시</b> 켭니다",
                         "바로 아래 <b>USB 디버깅 승인 취소</b>를 누른 뒤, USB를 뺐다 다시 꽂고 단말기 창에서 <b>허용</b>을 누릅니다",
                         "토스 단말기 <b>한 대만</b> 연결하고, 되도록 <b>다른 USB 케이블·포트</b>로 꽂아 봅니다",
                         "그런 다음 아래 <b>다시 시도</b>를 누릅니다"],
                    note="<b>위를 다 해봐도 똑같이 막히면</b> — 이 단말기에 이전 사용 때의 '보안 잠금'이 남아 있을 수 있어요. 이때는 <b>공장 초기화</b>로 풀립니다: 단말기 <b>하단의 「RECOV」 버튼을 누른 채 전원을 연결</b>하면 '지우는 중' 화면이 뜨면서 초기화됩니다(설치하면 어차피 다 지워지니 손해는 없어요). 초기화가 끝나면 USB 디버깅을 다시 켜고 아래 <b>다시 시도</b>를 눌러 주세요.<br>그래도 막히면 아래 <b>📄 로그 보내기</b>를 눌러 주세요.",
                    btn=("다시 시도", "connect", True))
    if flags.get("blocked") == "notstock" and not flags.get("busy"):      # 순정이지만 빌드 번호가 892가 아닌 다른 펌웨어
        return page("connect", "이 단말기는 892 버전이 아니에요", "지금 설치본은 빌드 번호 '892' 전용이라, 이 단말기에는 맞지 않습니다. 아래 방법으로 빌드 번호를 확인해 알려 주시면 맞는 방법을 찾아 드릴게요.",
                    kind="page", alert=True, pill=vidpid, image="version_guide.png",
                    how=["단말기에서 <b>설정 → 기기 정보</b>로 들어갑니다",
                         "목록에서 <b>빌드 번호</b>를 찾습니다",
                         "거기 보이는 <b>숫자</b>를 유튜브나 쓰레드(@goverse82)로 알려 주세요"],
                    note="메뉴가 안 보이거나 어려우면 아래 <b>📄 로그 보내기</b>를 눌러 주세요. 빌드 번호도 함께 보내집니다.",
                    btn=("다시 시도", "connect", True))
    up = flags.get("update")
    if up and up.state and not flags.get("busy"):
        notes = "".join("<br>· " + html.escape(str(n)) for n in (up.info.get("notes") or [])[:6])
        return page("prepare", "새 판 %s 로 바꾸는 중입니다" % up.info["version"], "끝나면 프로그램이 저절로 다시 열립니다. 단말기와 백업은 그대로입니다.", kind="page", cards=[up.card()], pill=vidpid,
                    note="<b>바뀐 점</b>" + notes if notes else None, btn2=("이번에는 그냥 쓰기", "update_skip"), wait="자동 업데이트 중", working=True)
    if flags.get("prep_ok") is False and not any(flags.get(k) for k in ("busy", "installed", "restored", "featured", "finished")): return dict(_prepare(flags), pill=vidpid)
    if flags.get("flashing"):
        return dict(step="install", lamp="blue", lab="리니지OS 설치 중", sub="쓰면서 되읽어 검증 · 뽑지 마세요",
                    pill=vidpid, todo="설치 중입니다. 끝날 때까지 기다리세요.", kind="progress", btn=None)
    if flags.get("featuring"):
        return dict(step="features", lamp="blue", lab="기능을 바꾸는 중", sub="쓰면서 되읽어 검증 · 뽑지 마세요",
                    pill=vidpid, todo="고른 기능만 바꾸고 있습니다. 앱과 저장된 내용은 그대로 둡니다.", kind="progress", btn=None)
    done = flags.get("installed") or flags.get("restored") or flags.get("featured")
    if flags.get("rebooting") or (done and mode is None):
        return dict(step="firstboot", lamp="blue", lab="기기가 다시 켜지는 중", sub="연결이 잠깐 끊기는 것은 정상입니다",
                    pill=vidpid, todo="기록은 끝났습니다. %s 전원과 USB를 그대로 두세요." % (
                        "1~2분이면 켜집니다." if flags.get("featured") else "첫 부팅은 5~15분 걸릴 수 있으니"),
                    kind="progress", btn=None)
    if flags.get("restoring"):
        return dict(step="install", lamp="blue", lab="순정으로 복구 중", sub="쓰면서 되읽어 검증 · 뽑지 마세요",
                    pill=vidpid, todo="순정 백업을 되돌려 쓰는 중입니다. 끝날 때까지 기다리세요.", kind="progress", btn=None)
    if flags.get("restored") and mode in (ANDROID, BOOTED):
        return dict(step="firstboot", lamp="ok", lab="순정으로 켜지는 중", sub="첫 부팅은 5~15분 걸릴 수 있어요",
                    pill=vidpid, todo="순정 복구를 마쳤습니다. 화면이 완전히 켜질 때까지 전원을 끊지 마세요.",
                    kind="ok", btn=("마침", "finish", True))
    if done and mode == FASTBOOT:
        return dict(step="firstboot", lamp="blue", lab="한 번 더 켜 주면 됩니다", sub="fastboot 화면에서 멈춘 상태",
                    pill=vidpid, todo="기록은 끝났습니다. 아래 버튼을 누르면 첫 부팅을 이어 갑니다.",
                    kind="todo", btn=("계속 켜기", "continue_boot", True))
    if done and mode == LOADER:
        return dict(step="firstboot", lamp="warn", lab="아직 작업 모드입니다", sub="기록은 끝났어요",
                    pill=vidpid, todo="🔌 전원선을 뽑고 5초 뒤 다시 꽂으세요.", kind="warn", btn=None)
    if flags.get("featured") and mode in (ANDROID, BOOTED):
        return dict(step="firstboot", lamp="ok", lab="기능을 바꿨습니다", sub="단말기가 켜지고 있어요",
                    pill=vidpid, todo="화면이 켜지면 설정에서 '옆면 불빛'이나 '소리 크기'를 찾아보세요. (고른 경우)",
                    kind="ok", btn=("마침", "finish", True))
    if flags.get("installed") and mode == ANDROID:
        return dict(step="firstboot", lamp="blue", lab="첫 부팅 중", sub="5~15분 걸릴 수 있어요",
                    pill=vidpid, todo="화면이 멈춘 것처럼 보여도 전원을 끊지 마세요. 다 켜지면 자동으로 알려 드립니다.",
                    kind="progress", btn=None)
    if mode == BOOTED and (done or flags.get("finished")):
        return page("firstboot", "LineageOS가 켜져 있어요 🎉", "축하합니다! 이제 인터넷에 연결하고 플레이스토어에 로그인하세요. 시스템 업데이트는 설치하지 마세요.",
                    kind="ok", btn=("마침", "finish", True), pill=vidpid, lamp="ok")
    if mode is None and flags.get("lost"):
        t, _, _, how = PREP["power"]
        return page("connect", t, LOST, kind="page", how=how[:2] + ["화면이 켜지면 <b>아래에 단추가 다시 나타납니다</b>. 그 단추를 누르세요"], alert=True, pill=vidpid, wait="전원이 다시 켜지기를 기다리는 중")
    if mode is None or mode == BOOTED or (mode[0] == 0x2207 and mode not in (ANDROID, LOADER)):
        return page("connect", "단말기에서 USB 디버깅을 켜 주세요" if mode else "단말기를 연결해 주세요", "켜지면 프로그램이 알아채고 저절로 다음으로 넘어갑니다.",
                    kind="page", how=USB_STEPS, note="다 했는데도 넘어가지 않으면 <b>단말기 전원을 뽑고 5초 뒤 다시 꽂아 주세요.</b><br>설치가 끝날 때까지 단말기는 인터넷에 연결하지 마세요. 인터넷은 PC만 쓰면 됩니다.", pill=vidpid, wait="단말기를 기다리는 중…")
    fresh = not os.path.exists(CFG["writer_uimage"]) or not all(map(usb_driver.known, usb_driver.ALLOWED))
    if mode in (ANDROID, FASTBOOT) or (mode == LOADER and flags.get("writer_up") is False):
        if fresh:
            return page("connect", "단말기를 찾았습니다", "PC가 단말기를 읽을 수 있게 준비합니다. 처음 한 번만 하며, 따로 고를 것은 없습니다.", kind="page", pill=vidpid,
                        how=["아래 <b>단말기 준비</b>를 누릅니다. 단말기가 몇 번 다시 켜집니다", "윈도우가 <b>이 앱이 디바이스를 변경하도록 허용할지</b> 물으면 <b>예</b>를 누릅니다"],
                        note="<b>마우스나 키보드는 바뀌지 않습니다.</b> 토스 단말기 한 대의 드라이버만 바꾸고, 윈도우에 들어 있는 마이크로소프트 드라이버를 씁니다.",
                        btn=("단말기 준비", "connect", True))
        return page("connect", "단말기를 찾았습니다", "아래 버튼을 누르면 단말기가 다시 켜지면서 작업 모드로 들어갑니다. 저장된 내용은 바뀌지 않습니다.", pill=vidpid,
                    btn=("작업 모드로 들어가기", "connect", True))
    if mode == LOADER:
        if flags.get("os") and not flags.get("reinstall"):      # 이미 설치한 단말기: 지워지는 설치보다 바꾸기를 앞에 둔다
            scr = flags.get("screen")
            return page("features", "리니지OS가 이미 설치되어 있습니다", "넣은 기능을 바꾸려면 아래 파란 단추를 누르세요. 앱과 저장된 내용은 그대로 둡니다.", kind="page", pill=vidpid,
                        cards=[("ok", "✓", "켜질 때 나오는 화면: " + SCREENS[scr], "아직 들어가지 않았습니다. '기능 넣기·빼기'까지 마쳐야 들어갑니다", "골라 둠", None)] if scr else None,
                        btn=("기능 넣기·빼기", "change", True), btn2=("처음부터 다시 설치", "reinstall"), note="<b>'처음부터 다시 설치'는 단말기 안의 앱·사진·설정을 모두 지웁니다.</b>")
        if not flags.get("backup_done"):
            have = all(map(os.path.exists, dumps()))
            return page("backup", "백업을 확인합니다" if have else "단말기 전체를 백업합니다",
                        "이미 만든 백업이 있습니다. 덮어쓰지 않고 확인만 합니다." if have else "문제가 생겼을 때 되돌릴 유일한 파일입니다. 버튼은 처음 한 번만 누르면 됩니다.",
                        pill=vidpid, btn=("③ 백업 확인" if have else "③ 순정 백업 시작", "backup", True), note="두 번 저장해서 똑같은지 비교하므로 30~40분쯤 걸립니다." if not have else None)
        if not CFG["install_out"]:
            return page("backup", "내 단말기용 설치 파일을 만들어야 합니다", "백업은 끝났습니다. 백업과 받은 OS 파일로 PC에서 만듭니다.", kind="page", pill=vidpid,
                        cards=[flags["fetch"].card("gsi", "1")] if flags.get("fetch") else None,
                        btn=("설치 파일 만들기", "build", True), btn2=("이미 만든 폴더 고르기", "pick_image"))
        if flags.get("features") is None:
            return page("features", "함께 넣을 기능을 고르세요", "고르지 않아도 리니지OS는 그대로 설치됩니다. 나중에 '기능 넣기·빼기'로 바꿀 수 있습니다.", kind="choose", pill=vidpid,
                        btn=("⑤ 설치로 넘어가기", "features_ok", True), btn2=("추가 기능 없이 설치", "features_none"))
        chosen = flags["features"]
        return page("install", "설치할 준비가 끝났습니다", "먼저 점검한 뒤, 한 번 더 물어보고 설치합니다.", kind="page", pill=vidpid,
                    cards=[("ok", "✓", "순정 백업 2개", "두 백업이 똑같습니다", "확인함", None), ("ok", "✓", "내 단말기용 설치 파일", "LineageOS 23.2 · 구글 포함판", "준비됨", None),
                           ("ok", "✓", "함께 넣을 기능", feature_names(chosen), "%d개" % len(chosen), None)],
                    note="<b>설치하면 단말기 안의 앱·사진·설정이 모두 지워집니다.</b>", btn=("⑤ 설치 시작", "install", True), btn2=("기능 다시 고르기", "features_again"))
    return dict(step="connect", lamp="warn", lab="알 수 없는 상태", sub=vidpid, pill=vidpid,
                todo="예상치 못한 모드입니다. 단말기 전원을 뽑았다 꽂아 주세요.", kind="warn", btn=None)

# ---- 컨트롤러: 작업 실행(블로킹) · UI가 스레드로 호출 ----------------------
class Controller:
    def __init__(self, log):
        self.log = log  # log(tag, text)
        self.fetch = fetch.Fetch(BASE, os.path.join(WORK, "downloads"), log)
        self.flags = {"backup_done": False, "backing": False, "flashing": False, "busy": False,
                      "restoring": False, "rebooting": False, "installed": False, "restored": False,
                      "featuring": False, "featured": False, "preparing": False, "finished": False,
                      "writer_up": None, "stage": None, "pct": None, "problem": "", "fetch": self.fetch,
                      "prep_ok": None, "features": None, "stage_at": None, "detail": "", "doing": "", "lost": False, "update": None,
                      "screen": None, "screen_now": "", "os": None, "reinstall": False}   # features: 고른 기능(아직 안 골랐으면 None), screen: 따로 고른 켜지는 화면, screen_now: 단말기에서 읽은 화면
        self.proc_box = {"p": None}
        self.stop, self.why, self.helper = threading.Event(), "", None
        self.stop_file = os.path.join(tempfile.gettempdir(), "plf02wh-stop-%d" % os.getpid())
        self._lock = threading.Lock()

    # --- 작업은 한 번에 하나만 ---
    def _job(self, fn, *flags, doing=""):
        """다른 작업이 돌고 있으면 시작하지 않는다. 예외가 나도 상태를 반드시 되돌린다."""
        if not self._lock.acquire(blocking=False):
            self.log("y", "다른 작업이 진행 중입니다."); return False
        try:
            writing = bool({"flashing", "restoring", "featuring"} & set(flags))   # 쓰다 멈췄을 때는 전원을 끊으라고 하지 않는다
            self.stop.clear(); self._clear_stop_file()
            self.flags.update(busy=True, problem="", stage=None, pct=None, phase=0, stage_at=time.time(), detail="", doing=doing, lost=False); self.why = ""
            self._awake(True)
            for f in flags: self.flags[f] = True
            result = fn()
            if result is False and self.why and not self.flags["problem"]: self._fail("점검을 통과하지 못했습니다")
            return result
        except Exception as e:
            self._fail("작업 실패: %s" % e); return False
        finally:
            if self.flags["problem"] and not writing and self.flags["stage"] not in ("build", "gsi") and mode_key()[0] is None: self.flags["lost"] = True
            for f in flags: self.flags[f] = False
            self._awake(False)
            self.flags["rebooting"] = self.flags["busy"] = False
            self._clear_stop_file(); self._lock.release()

    @staticmethod
    def _awake(on):
        """작업하는 동안 PC 가 절전으로 들어가지 않게 한다."""
        try: ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
        except (AttributeError, OSError): pass

    def _fail(self, text):
        """사용자가 볼 수 있게 화면에도 남긴다."""
        if self.stop.is_set() and not self.flags["flashing"] and not self.flags["restoring"] and not self.flags["featuring"]: text = "사용자가 중단했습니다"
        elif self.why and self.why not in text: text += " — " + self.why
        self.flags["problem"] = text; self.log("y", text); return False

    def _stage(self, name):
        self.flags.update(stage=name, pct=None, stage_at=time.time(), detail="")

    def _progress(self, tag, text):
        m = re.match(r"\s*(\d+(?:\.\d+)?)%", text)
        if m: self.flags["pct"] = min(100.0, float(m.group(1)))
        if self.flags["stage"] == "build":
            for i, (key, say) in enumerate(BUILD_STEPS):
                if key in text: self.flags["detail"] = "%d단계 중 %d · %s" % (len(BUILD_STEPS), i + 1, say); break
        if text.startswith("[중단]"): self.why = text[4:].strip()
        self.log(tag, text)

    def _clear_stop_file(self):
        try: os.remove(self.stop_file)
        except FileNotFoundError: pass

    def _run(self, cmd, env=None):
        if self.stop.is_set(): return 130
        return run_stream(cmd, dict(env or {}, PLF_STOP_FILE=self.stop_file), self._progress, self.proc_box)

    def seen(self, mode):
        """리니지OS가 완전히 켜진 것을 확인하면 설치 흐름을 끝낸다."""
        if mode != LOADER: self.flags["writer_up"] = None
        if mode is not None and not self.flags["busy"]: self.flags["lost"] = False
        if self.flags["busy"]: return
        if mode != LOADER: self.flags.update(os=None, reinstall=False)
        if mode == LOADER and self.flags["writer_up"] is None: self.flags["writer_up"] = writer_running()
        if mode == LOADER and self.flags["writer_up"] and self.flags["os"] is None and self.flags["prep_ok"] is not False:
            self._job(self._look, doing="단말기에 무엇이 들어 있는지 보는 중")
        if mode == BOOTED and self.flags["installed"]:
            self.flags["installed"] = False; self.flags["finished"] = True

    def _look(self):
        """작업 모드에서 리니지OS가 이미 들어 있는지 본다. 켜져 있을 때 이미 알았으면 다시 읽지 않는다."""
        self.flags["os"] = bool(self.flags["os"]) or (image_ready() and lineage_in())

    def free(self):
        """아직 아무 일도 시작하지 않았는가. 이때만 프로그램을 새 판으로 바꾼다."""
        f = self.flags; return not f["busy"] and f["prep_ok"] is False and not self.fetch.active()

    def hold(self):
        """업데이트로 닫히기 직전, 다른 작업이 시작되지 못하게 잡는다. 이미 무언가 시작했으면 False."""
        if not self._lock.acquire(blocking=False): return False
        if self.free(): return True
        self._lock.release(); return False

    # --- 개별 작업(블로킹) ---
    def connect(self):
        """평소 상태 → (처음이면 드라이버·임시 프로그램 준비) → 작업 모드. 단말기에는 아무것도 쓰지 않는다."""
        return self._job(self._connect, "preparing")

    def _until(self, test, seconds):
        end = time.time() + seconds
        while time.time() < end and not self.stop.is_set():
            if test(): return True
            self.stop.wait(0.5)
        return False

    def _booted(self):
        return out(adb("shell", "getprop", "sys.boot_completed")) == "1"

    def _go(self, target, mode, stage):
        """평소 상태까지 기다린 뒤 target 상태로 다시 켠다."""
        self.flags["blocked"] = None       # 다시 시도할 때마다 막힘 안내를 지운다
        out([CFG["adb"], "start-server"], 20)      # 처음 켤 때는 오래 걸려, 짧은 확인 명령이 시간 초과되지 않게 먼저 켜 둔다
        for _ in range(4):      # 도중에 전원을 다시 켜면 평소 상태로 돌아오므로 처음부터 다시 한다
            if mode_key()[0] == mode: return True
            if mode_key()[0] == FASTBOOT: self._run(fb("reboot"))
            self._stage(stage)
            if not self._seen_as((ANDROID, mode), 3600, stage): return self._fail("단말기가 다시 켜지지 않았습니다")
            if mode_key()[0] == mode: return True
            def up():
                if self._booted() or mode_key()[0] is None: return True
                self.flags["stage"] = "allow" if "unauthorized" in out([CFG["adb"], "devices"]) else stage
            if not self._until(up, 300):
                pc = probe_connection()
                if pc["closed"]:
                    self.flags["blocked"] = "closed"    # 화면에 '막힘 풀기' 안내를 띄운다
                    return self._fail("단말기가 PC 명령을 막고 있습니다. 화면 안내대로 해보고, 그래도 막히면 '📄 로그 보내기'를 눌러 주세요")
                if pc["state"] == "unauthorized":
                    return self._fail("단말기 화면에 뜬 'USB 디버깅을 허용하시겠습니까?' 창에서 '허용'을 눌러 주세요")
                return self._fail("단말기가 응답하지 않습니다. 토스 단말기를 한 대만 연결하고, 단말기 화면에서 USB 디버깅을 '허용'해 주세요. 계속 이러면 아래 '📄 로그 보내기'를 눌러 주세요")
            if mode_key()[0] is None: continue
            self._stage(stage); self._run(adb("shell", "sync"))
            self.flags["os"] = self.flags["os"] or lineage_on()
            if not self._leave(target): return self._fail("단말기가 다시 켜라는 명령을 받지 않았습니다. 단말기 전원을 뽑았다 꽂은 뒤 다시 해 주세요")
            if self._seen_as((mode, ANDROID), 3600, stage) and mode_key()[0] == mode: return True
            if self.stop.is_set(): break
        return self._fail("단말기가 작업 상태로 들어가지 않았습니다. 다시 해 주세요")

    def _leave(self, target):
        """target 상태로 다시 켜라고 시킨다. 순정 892 는 'adb reboot' 를 거부하면서도 종료코드 0 을 돌려주므로,
        종료코드가 아니라 단말기가 실제로 평소 상태를 떠났는지로 판단한다."""
        for cmd in (adb("shell", "reboot", target), adb("reboot", target)):
            t = threading.Timer(LEAVE, self._kill, (cmd,)); t.daemon = True; t.start()      # 연결이 끊길 때 adb 가 멈춰 있을 수 있다
            try: self._run(cmd)
            finally: t.cancel()
            if self._until(lambda: mode_key()[0] != ANDROID, LEAVE): return True
            if self.stop.is_set(): break
        return False

    def _kill(self, cmd):
        p = self.proc_box.get("p")
        if p and p.args == cmd:
            try: p.terminate()
            except OSError: pass

    def _seen_as(self, modes, seconds, stage):
        """단말기가 modes 상태로 보일 때까지 기다린다. 너무 오래 안 보이면 전원을 다시 켜 달라고 화면에 알린다."""
        gone = [time.time()]
        def look():
            m = mode_key()[0]
            if m is not None or usb_driver.present():
                gone[0] = time.time()
                if self.flags["stage"] == "power": self.flags["lost"] = False; self._stage(stage)
            elif time.time() - gone[0] > GONE and self.flags["stage"] != "power":
                self.flags["lost"] = True; self._stage("power")
            return m in modes
        return self._until(look, seconds)

    def _alive(self, code):
        if code == "18D1:D00D": return "fastboot" in out(fb("devices"))
        try:
            import usb.core, usb.util, libusb_package
            d = usb.core.find(idVendor=0x2207, idProduct=0x330c, backend=libusb_package.get_libusb1_backend())
            if d is None: return False
            try: d.get_active_configuration(); return True
            finally: usb.util.dispose_resources(d)
        except Exception: return False

    def _driver(self, code, target, mode, stage):
        """단말기 드라이버를 준비한다. 바꾼 뒤 연결이 끊기면 전원을 다시 켜 달라고 안내한다."""
        self._until(lambda: usb_driver.present().count(mode) >= 1, 10)
        if usb_driver.ready(code): 
            if self._until(lambda: self._alive(code), 10): return True
            self.flags["lost"] = True; return self._replug(code, target, mode, stage)
        if usb_driver.present().count(mode) != 1: return self._fail("토스 단말기를 한 대만 연결해 주세요. 드라이버는 바꾸지 않았습니다")
        self.flags["phase"] = usb_driver.ALLOWED.index(code); self._stage("driver")
        if not self.helper:
            base = os.path.join(tempfile.mkdtemp(prefix="plf-driver-"), "helper")
            self.helper = (base + ".log", base + ".stop")
            with open(self.helper[0], "w"): pass          # 미리 만들어 둬야 관리자 권한 도우미가 쓴 내용을 읽을 수 있다
            need = [c for c in usb_driver.ALLOWED if c == code or not usb_driver.known(c)]
            if not usb_driver.start_helper(*self.helper, need, py("usb_driver.py")):
                self.helper = None
                return self._fail("윈도우 창에서 '아니요'를 눌렀거나 창이 닫혔습니다. 다시 누르고 '예'를 골라 주세요. 바꾼 것은 없습니다")
        def said():
            try:
                with open(self.helper[0], encoding="utf-8") as f: return f.read()
            except OSError: return ""
        if not self._until(lambda: "[완료] " + code in said() or "[실패]" in said() or usb_driver.known(code), 120) or "[실패]" in said():
            self.log("t", said()); return self._fail("드라이버를 준비하지 못했습니다. 단말기에는 아무 영향이 없습니다. " + said().split("[실패]")[-1].strip()[:120])
        self.log("g", "드라이버 준비 완료: " + code)
        self._stage(stage); self.stop.wait(4)
        if self._until(lambda: self._alive(code), 5): return True
        return self._replug(code, target, mode, stage)

    def _replug(self, code, target, mode, stage):
        """전원을 다시 켜 달라고 하고, 켜지면 하던 상태로 되돌아간다."""
        self._stage("power")
        if not self._until(lambda: mode_key()[0] in (ANDROID, FASTBOOT), 3600): return self._fail("단말기가 다시 켜지지 않았습니다")
        self.flags["lost"] = False
        return self._go(target, mode, stage) and (self._until(lambda: usb_driver.ready(code) and self._alive(code), 15) or self._fail("드라이버를 바꿨지만 단말기를 읽지 못했습니다"))

    def _connect(self):
        self.helper, first = None, "2207:330C"; self.flags.update(os=None, reinstall=False)
        try:
            if mode_key()[0] == LOADER and writer_running(): self._look(); self.flags["writer_up"] = True; return True
            need = not os.path.exists(CFG["writer_uimage"])
            if need or not usb_driver.known(first):
                if not self._go("loader", LOADER, "first") or not self._driver(first, "loader", LOADER, "first"): return False
                if need:
                    self._stage("make")
                    if self._run(py("make_loader.py", CFG["writer_uimage"])) != 0:
                        if "892" in (self.why or ""): self.flags["blocked"] = "notstock"   # 순정이지만 빌드 번호가 892가 아님
                        return self._fail("단말기에서 재료를 읽지 못했습니다")
            if mode_key()[0] == LOADER:
                self._stage("second"); self._run(py("device_reset.py"))
                if not self._until(lambda: mode_key()[0] != LOADER, 20): return self._fail("단말기가 저절로 다시 켜지지 않았습니다. 단말기 전원을 뽑았다 꽂고, 화면이 켜지면 다시 해 주세요")
            if not self._go("bootloader", FASTBOOT, "second") or not self._driver("18D1:D00D", "bootloader", FASTBOOT, "second"): return False
            self._stage("load")
            if self._run(py("enter_writer_rawboot.py", CFG["writer_uimage"])) != 0 or not self._until(writer_running, 15):
                return self._fail("임시 프로그램을 올리지 못했습니다. 다시 해 주세요")
            self._look(); self.flags["writer_up"] = True; return True
        finally:
            if self.helper:
                with open(self.helper[1], "w"): pass      # 관리자 권한으로 도는 도우미를 끝낸다

    @staticmethod
    def dump_paths():
        return dumps()

    def backup(self):
        """순정 전체를 2번 저장해 비교한다. 이미 있는 백업은 절대 덮어쓰지 않는다."""
        def go():
            self.flags["backup_done"] = False
            self.flags["backup_done"] = self._backup()
            return self.flags["backup_done"] and (image_ready() or self._build())
        return self._job(go, "backing")

    def build(self):
        return self._job(lambda: image_ready() or self._build(), "backing")

    def _build(self):
        """순정 백업 + 받은 OS 파일 → 내 단말기용 설치 이미지. PC 에서만 한다."""
        self._stage("gsi")
        if not self.fetch.done("gsi") and not self.fetch.active(): self.fetch.start()
        self._until(lambda: self.fetch.done("gsi") or not self.fetch.active(), 6 * 3600)
        if not self.fetch.done("gsi"): return self._fail("OS 파일을 끝까지 받지 못했습니다. 인터넷을 확인하고 다시 눌러 주세요. 백업은 안전하게 저장되어 있습니다")
        self._stage("build"); gsi = self.fetch.path("gsi")
        if not self.fetch.verified("gsi", gsi):
            os.remove(gsi); self.fetch.state["gsi"].update(state="wait", got=0)
            return self._fail("받은 OS 파일이 손상되어 지웠습니다. 다시 누르면 새로 받습니다")
        if shutil.disk_usage(WORK).free < BUILD_SPACE: return self._fail("PC 빈 공간이 부족합니다. %dGB 이상 비워 주세요" % (BUILD_SPACE // 10**9))
        parts = os.path.join(WORK, "backup"); scratch = os.path.join(WORK, ".work")      # 둘 다 이 프로그램이 만드는 임시 폴더
        for d in (parts, scratch): shutil.rmtree(d, ignore_errors=True)
        try:
            ok = self._run(py("make_tool_backup.py", dumps()[0], os.path.join(parts, "stock892"))) == 0 and self._run([BUILDER], {"PLF_HOME": WORK}) == 0
        finally:
            for d in (parts, scratch): shutil.rmtree(d, ignore_errors=True)
        if self.stop.is_set() or not ok or not image_ready(): return self._fail("설치 파일을 만들지 못했습니다. 백업은 안전하게 저장되어 있습니다")
        self.log("g", "설치 파일 준비 완료"); return True

    def _backup(self):
        os.makedirs(CFG["backup_dir"], exist_ok=True)
        dumps = self.dump_paths()
        missing = [d for d in dumps if not os.path.exists(d)]
        for d in dumps:
            if d not in missing and os.path.getsize(d) != DUMP_SIZE:
                return self._fail("기존 백업의 크기가 맞지 않습니다: %s — 다른 곳으로 옮긴 뒤 다시 시도하세요" % d)
        parts = {d: d + ".part" for d in missing}   # 검증을 통과하기 전까지는 임시 이름
        self._drop(parts.values())                  # 지난번에 중단된 임시 파일
        try:
            need = DUMP_SIZE * len(missing)
            if missing and shutil.disk_usage(CFG["backup_dir"]).free < need + (1 << 30):
                return self._fail("디스크 공간이 부족합니다. %d GB 이상 비워 주세요" % (need // 10**9 + 2))
            if not missing:
                self.log("t", "이미 만든 백업이 있어 새로 읽지 않고 확인만 합니다")
            for d in missing:
                self._stage("dump%d" % (dumps.index(d) + 1))
                if self._run(py("backup_full.py", parts[d], "--require-stock")) != 0:
                    return self._fail("백업을 마치지 못했습니다")
            if not self._verify_dumps([parts.get(d, d) for d in dumps]):
                return False
            for d in missing:
                os.rename(parts[d], d)              # Windows: 같은 이름이 있으면 실패(덮어쓰지 않음)
        finally:
            self._drop(parts.values())
        self.log("g", "백업 2회 해시 일치 — 백업 신뢰 OK")
        return True

    @staticmethod
    def _drop(paths):
        for p in paths:
            if os.path.exists(p): os.remove(p)

    def _verify_dumps(self, dumps):
        """두 덤프가 같고 순정 892 인지 확인."""
        self._stage("check")
        self.log("t", "해시 비교 중… (몇 분 걸립니다)")
        self.flags["pct"] = 0.0
        a, b = self._sha(dumps[0], 0), self._sha(dumps[1], 50)
        if self.stop.is_set(): return False
        if a != b:
            return self._fail("두 백업의 해시가 서로 다릅니다(불일치) — 이 백업은 쓰지 않습니다")
        if self._run(py("flash_lineage.py", "--restore", dumps[0], "--verify-only")) != 0:
            return self._fail("이 백업은 순정(892) 백업이 아닙니다")
        return True

    def _sha(self, p, base=0):
        h, size, got = hashlib.sha256(), max(1, os.path.getsize(p)), 0
        with open(p, "rb") as f:
            for b in iter(lambda: f.read(1 << 22), b""):
                if self.stop.is_set(): return ""
                h.update(b); got += len(b); self.flags["pct"] = base + 50 * got / size
        return h.hexdigest()

    def install_check(self):
        """점검(드라이런)만. 통과하면 True."""
        self.log("t", "설치 전 점검(드라이런)…")
        def go():
            chosen = self.flags["features"] or ()
            if chosen and self._run(self._feature_cmd(chosen, "--verify-only")) != 0: return False
            if self.screen() == "goverse" and self._run(self._screen_cmd("goverse", "--verify-only")) != 0: self.log("y", "켜지는 화면은 준비되지 않아 원래 화면으로 설치됩니다")
            return self._run(py("flash_lineage.py", "--image-dir", CFG["install_out"], "--check")) == 0
        return self._job(go, doing="설치해도 되는지 점검하는 중")

    @staticmethod
    def _feature_cmd(chosen, *more):
        return py("flash_features.py", "--image-dir", CFG["install_out"], "--features", ",".join(chosen), *more)

    def screen(self):
        """설치할 때 넣을 켜지는 화면."""
        return self.flags["screen"] or "goverse"

    @staticmethod
    def _screen_cmd(screen, *more):
        return py("flash_screen.py", "--image-dir", CFG["install_out"], "--screen", screen, *more)

    def features_read(self):
        """단말기에 지금 들어 있는 기능(읽기 전용). 못 읽으면 False, 알 수 없는 내용이면 None."""
        got = []; self.flags["screen_now"] = ""
        def log(tag, text):
            if text.startswith("[들어 있는 기능]"): got.append(text.split("]", 1)[1].strip())
            if text.startswith("[켜지는 화면]"): self.flags["screen_now"] = text.split("]", 1)[1].strip()
            self.log(tag, text)
        def go():
            self.log("t", "지금 들어 있는 기능을 읽는 중…")
            if run_stream(self._feature_cmd((), "--check"), {"PLF_STOP_FILE": self.stop_file}, log, self.proc_box) != 0: return False
            run_stream(self._screen_cmd("goverse", "--check"), {"PLF_STOP_FILE": self.stop_file}, log, self.proc_box)      # 못 읽으면 화면은 건드리지 않는다
            return True
        if not self._job(go, doing="단말기에 든 기능을 읽는 중") or not got: return False
        if got[-1] == "모름": return None
        return tuple(k for k, _, _ in FEATURES if k in got[-1].split(","))

    def features_check(self, chosen):
        """이미 설치한 리니지OS에 기능만 바꾸기 전 점검(읽기 전용)."""
        self.log("t", "기능 바꾸기 전 점검…")
        return self._job(lambda: self._run(self._feature_cmd(chosen, "--check")) == 0, doing="바꿔도 되는지 점검하는 중")

    def features_flash(self, chosen, screen=None):
        """기능만 바꾼다. screen 을 주면 켜지는 화면도 바꾼다. 반드시 features_check 통과 + UI 확인 후 호출."""
        return self._job(lambda: self._write("featuring", "featured", "기능 바꾸기 완료", chosen, "FEATURES", screen), "featuring")

    def install_flash(self):
        """실제 설치. 반드시 install_check 통과 + UI 확인 후 호출. (스크립트가 쓰기 직전에 다시 점검한다)"""
        return self._job(lambda: self._write(
            "flashing", "installed", "설치 완료", ["--image-dir", CFG["install_out"]], "FLASH", "goverse" if self.screen() == "goverse" else None), "flashing")

    def restore_check(self):
        """순정 복구 전 점검(읽기 전용)."""
        def go():
            dumps = self.dump_paths()
            if not all(os.path.exists(d) for d in dumps):
                return self._fail("순정 백업 2개가 모두 있어야 합니다: %s" % CFG["backup_dir"])
            self.log("t", "순정 복구 전 점검…")
            return self._verify_dumps(dumps) and \
                self._run(py("flash_lineage.py", "--restore", dumps[0], "--check")) == 0
        return self._job(go)

    def recover(self):
        """순정 백업으로 되돌린다. 반드시 restore_check 통과 + UI 확인 후 호출."""
        return self._job(lambda: self._write(
            "restoring", "restored", "순정 복구 완료", ["--restore", self.dump_paths()[0]], "RESTORE"), "restoring")

    def _write(self, active, done, msg, args, confirm, screen=None):
        self.flags["installed"] = self.flags["restored"] = self.flags["featured"] = False
        if confirm != "FEATURES": self.flags["os"] = False      # 설치·복구가 도중에 멈춘 단말기를 '이미 설치됨'으로 보여 주지 않는다
        self.flags["doing"] = {"FEATURES": "기능을 쓰고 확인하는 중", "FLASH": "단말기에 쓰고 확인하는 중"}.get(confirm, "순정으로 되돌려 쓰는 중"); self._stage("write")
        cmd = self._feature_cmd(args) if confirm == "FEATURES" else py("flash_lineage.py", *args)
        if self._run(cmd, {"PLF_CONFIRM": confirm}) != 0:
            return self._fail("끝까지 쓰지 못했습니다. 전원을 뽑지 말고 같은 작업을 다시 시도하세요")
        chosen = self.flags["features"] or ()
        if confirm == "FLASH" and chosen:
            self._stage("write"); self.flags["doing"] = "고른 기능을 넣는 중"
            self.log("t", "기능 넣는 중: " + feature_names(chosen))
            if self._run(self._feature_cmd(chosen), {"PLF_CONFIRM": "FEATURES"}) != 0:
                self.log("y", "리니지OS 설치는 끝났지만 기능을 넣지 못했습니다. 켜진 뒤 '기능 넣기·빼기'로 다시 넣을 수 있습니다")
        if screen:                                     # 갓 설치한 OS에는 원래 화면이 들어 있다
            self._stage("write"); self.flags["doing"] = "켜지는 화면을 넣는 중"
            self.log("t", "켜지는 화면 넣는 중: " + SCREENS[screen])
            code = self._run(self._screen_cmd(screen), {"PLF_CONFIRM": "SCREEN"})
            if code == 2: return self._fail("켜지는 화면을 쓰다 끊겼습니다. 전원을 뽑지 말고 같은 작업을 다시 시도하세요")
            if code: self.log("y", "켜지는 화면은 바꾸지 못했습니다. 단말기는 그대로 쓸 수 있습니다")
        self.flags["rebooting"] = True; self.flags[done] = True; self.flags[active] = False
        self._stage("boot"); self.flags["doing"] = "단말기가 켜지기를 기다리는 중"
        self.stop.clear()
        self.log("g", msg + " — 재부팅합니다")
        if self._run(py("device_reset.py")) == 0:
            self.log("y", "1~2분 기다리면 켜집니다. 전원을 끊지 마세요" if confirm == "FEATURES" else "첫 부팅은 5~15분 걸립니다. 전원을 끊지 마세요")
            if not self._keep_booting(): self.log("y", "저절로 이어 켜지 못했습니다. 화면의 '계속 켜기'를 눌러 주세요")
        else:
            self.log("y", "자동 재부팅이 안 됐습니다. 기록은 끝났으니 전원을 뽑았다 꽂아 주세요")
        return True

    def _keep_booting(self):
        """다시 켠 뒤 fastboot 화면에서 멈추는 일이 잦다. 그때는 한 번만 이어 켠다(저장된 내용은 바뀌지 않는다)."""
        self._until(lambda: mode_key()[0] in (ANDROID, BOOTED, FASTBOOT), 40)
        if mode_key()[0] != FASTBOOT: return True
        self.log("t", "켜지다가 멈춰서 이어서 켭니다"); return self._run(fb("reboot")) == 0

    def continue_boot(self):
        return self.reboot_normal(FASTBOOT)

    def reboot_normal(self, mode):
        def go():
            if mode == FASTBOOT:
                self.log("t", "기기를 정상으로 되돌리는 중(fastboot reboot)…")
                return self._run(fb("reboot")) == 0
            if mode == LOADER:
                self.log("t", "기기를 정상으로 되돌리는 중(로더 리셋)…")
                if self._run(py("device_reset.py")) != 0: return self._fail("자동으로 되돌리지 못했습니다. 단말기 전원을 뽑았다 꽂아 주세요")
                return self._keep_booting()
            self.log("t", "지금은 되돌릴 작업이 없습니다."); return False
        return self._job(go, doing="단말기를 평소대로 다시 켜는 중")

    def request_cancel(self):
        """중단 신호. 우리 스크립트는 전송 도중 끊지 않고 전송 사이에서 스스로 멈춘다."""
        self.stop.set()
        with open(self.stop_file, "w"): pass
        p = self.proc_box.get("p")
        if p and p.args[0] in (CFG["adb"], CFG["fastboot"], BUILDER):
            try: p.terminate()
            except OSError: pass
        self.log("y", "중단을 요청했습니다. 안전한 지점에서 멈춥니다…")


def selftest():
    print("=== 준비물 점검 ===")
    for ok, m in prereq_check(): print(("[OK] " if ok else "[필요] ") + m)
    print("=== 모드 감지 ===")
    k, info = mode_key(); print("mode:", k, "-", info[0] if info else "연결 안 됨")
    print("=== derive ===")
    for m in [None, ANDROID, FASTBOOT, LOADER, BOOTED]:
        d = derive(m, {"backup_done": False})
        print("  %-14s step=%s kind=%s btn=%s" % (str(m), d["step"], d["kind"], d["btn"]))
    print("OK")


if __name__ == "__main__":
    selftest()
