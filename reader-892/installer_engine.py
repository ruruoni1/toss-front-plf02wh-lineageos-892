# -*- coding: utf-8 -*-
"""설치 도우미 엔진 (UI와 분리) — Tk/Qt 어느 쪽이든 이 로직을 공유한다.

- 기기 USB 모드 감지, 단계/버튼 상태 산출(derive)
- reader-892 의 검증된 스크립트 호출(백업/설치/리셋/복구)
UI는 log 콜백만 넘기면 된다.
"""
import os, sys, tempfile, threading, subprocess, glob, shutil, hashlib

VERSION = "v1.1"
# 이 프로그램이 설치하는 판: LineageOS 23.2 구글 포함판(플레이스토어). 이미지 manifest 의 gsi_sha256 과 대조한다.
GSI_SHA256 = "22b3c069445cc3d54819361a1636f7b27ff455dc547f300b868cecddb1b2e22d"
DUMP_SIZE = 30539776 * 512      # 순정 eMMC 전체 크기

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from whatmode import detect, KNOWN  # noqa

# ---- 실행 환경(소스 vs .exe) ----------------------------------------------
FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    SCRIPT_DIR = os.path.join(sys._MEIPASS, "scripts")   # 번들된 헬퍼 .py 들
    BASE = os.path.dirname(sys.executable)               # 쓰기 가능한 폴더(= exe 옆)
    WRITER_DEFAULT = os.path.join(BASE, "reader-892-writer.uImage")
else:
    SCRIPT_DIR = HERE
    BASE = os.path.abspath(os.path.join(HERE, ".."))
    WRITER_DEFAULT = os.path.join(HERE, "reader-892-writer.uImage")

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
    roots = [BASE, os.path.join(BASE, "output"), os.path.join(BASE, "..", "tf-work", "output")]
    if os.environ.get("PLF_HOME"):
        roots.append(os.path.join(os.environ["PLF_HOME"], "output"))
    good, old = [], False
    for root in roots:
        for d in glob.glob(os.path.join(root, "lineageos-23.2-*")):
            st = image_status(d)
            if st == "ok": good.append(os.path.abspath(d))
            old = old or st == "old"
    return (max(good, key=os.path.basename) if good else ""), old

STEPS = [("connect", "연결 확인"), ("backup", "순정 백업"),
         ("install", "설치"), ("firstboot", "첫 부팅")]

ANDROID = (0x2207, 0x0006)
FASTBOOT = (0x18d1, 0xd00d)
LOADER = (0x2207, 0x330c)
BOOTED = (0x2207, 0x0007)

def adb(*a):  return [CFG["adb"]] + list(a)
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
    log("t", "$ " + " ".join(os.path.basename(c) if os.path.sep in c else c for c in cmd))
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
                log(tag, line)
        p.wait()
    except Exception as e:
        log("y", "실행 실패: %s" % e); return 1
    finally:
        if proc_box is not None: proc_box["p"] = None
    log("g" if p.returncode == 0 else "y", "(종료코드 %d)" % p.returncode)
    return p.returncode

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

def mode_key():
    try:
        key, info = detect()
        return key, info
    except Exception:
        return None, None

# ---- 모드 → 단계/버튼 상태 ------------------------------------------------
def derive(mode, flags):
    vidpid = ("%04x:%04x" % mode) if mode else "—"
    if flags.get("flashing"):
        return dict(step="install", lamp="blue", lab="리니지OS 설치 중", sub="쓰면서 되읽어 검증 · 뽑지 마세요",
                    pill=vidpid, todo="설치 중입니다. 끝날 때까지 기다리세요.", kind="progress", btn=None)
    if flags.get("backing"):
        return dict(step="backup", lamp="blue", lab="순정 백업 진행 중", sub="끝날 때까지 USB를 뽑지 마세요",
                    pill=vidpid, todo="순정 전체를 저장·검증 중입니다. (약 10분)", kind="progress", btn=None)
    done = flags.get("installed") or flags.get("restored")
    if flags.get("rebooting") or (done and mode is None):
        return dict(step="firstboot", lamp="blue", lab="기기가 다시 켜지는 중", sub="연결이 잠깐 끊기는 것은 정상입니다",
                    pill=vidpid, todo="기록은 끝났습니다. 첫 부팅은 5~15분 걸릴 수 있으니 전원과 USB를 그대로 두세요.",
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
    if flags.get("installed") and mode == ANDROID:
        return dict(step="firstboot", lamp="blue", lab="첫 부팅 중", sub="5~15분 걸릴 수 있어요",
                    pill=vidpid, todo="화면이 멈춘 것처럼 보여도 전원을 끊지 마세요. 다 켜지면 자동으로 알려 드립니다.",
                    kind="progress", btn=None)
    if mode == BOOTED:
        return dict(step="firstboot", lamp="ok", lab="LineageOS가 켜져 있어요 🎉", sub="다시 설치하려면 설정에서 USB 디버깅을 켜세요",
                    pill=vidpid, todo="축하합니다! 이제 인터넷에 연결하고 플레이스토어에 로그인하세요. 시스템 업데이트는 설치하지 마세요.", kind="ok",
                    btn=("마침", "finish", True))
    if mode is None:
        return dict(step="connect", lamp="off", lab="기기가 연결되지 않았어요", sub="USB와 전원을 확인하세요",
                    pill="—", todo="기기를 켜고 USB로 연결하세요. 연결되면 자동 안내됩니다.", kind="todo", btn=None)
    if mode == ANDROID:
        return dict(step="connect", lamp="blue", lab="평소 안드로이드 상태", sub="작업 모드로 들어갈 준비 완료",
                    pill=vidpid, todo="아래 버튼을 누르면 백업용 작업 모드로 전환합니다(기기 재시작).",
                    kind="todo", btn=("① 작업 모드로 들어가기", "enter_loader", True))
    if mode == FASTBOOT:
        return dict(step="connect", lamp="blue", lab="fastboot 모드", sub="로더를 올릴 수 있어요",
                    pill=vidpid, todo="아래 버튼을 누르면 writer 로더를 올립니다.", kind="todo",
                    btn=("writer 로더 올리기", "raw_boot", os.path.exists(CFG["writer_uimage"])))
    if mode == LOADER:
        if not flags.get("backup_done"):
            return dict(step="backup", lamp="blue", lab="로더(작업 모드)", sub="순정 백업을 시작할 수 있어요",
                        pill=vidpid, todo="먼저 순정 전체를 백업합니다. 이미 만든 백업이 있으면 덮어쓰지 않고 확인만 합니다.",
                        kind="todo", btn=("② 순정 백업 시작", "backup", True))
        if not CFG["install_out"]:
            return dict(step="install", lamp="warn", lab="설치 이미지가 필요해요", sub="구글 포함판 이미지 폴더를 골라 주세요",
                        pill=vidpid, todo="GUIDE.md 3단계로 만든 'lineageos-23.2-…' 폴더를 고르세요.",
                        kind="todo", btn=("설치 이미지 폴더 고르기", "pick_image", True))
        return dict(step="install", lamp="blue", lab="로더(작업 모드)", sub="설치를 시작할 수 있어요",
                    pill=vidpid, todo="설치를 시작합니다. 먼저 점검(드라이런)으로 확인한 뒤 실제 설치합니다.",
                    kind="todo", btn=("③ 설치 시작", "install", True))
    return dict(step="connect", lamp="warn", lab="알 수 없는 상태", sub=vidpid, pill=vidpid,
                todo="예상치 못한 모드입니다. 취소(정상으로 되돌리기)나 비상 복구를 쓰세요.", kind="warn", btn=None)

# ---- 컨트롤러: 작업 실행(블로킹) · UI가 스레드로 호출 ----------------------
class Controller:
    # UI가 보여줄 작업에 대한 확인 문구
    CONFIRM = {
        "enter_loader": "작업 모드로 들어가면 기기가 재시작됩니다.\n(설치를 시작할 때만 누르세요)\n\n계속할까요?",
        "raw_boot": "writer 로더를 기기에 올립니다.\n\n계속할까요?",
    }

    def __init__(self, log):
        self.log = log  # log(tag, text)
        self.flags = {"backup_done": False, "backing": False, "flashing": False, "busy": False,
                      "restoring": False, "rebooting": False, "installed": False, "restored": False}
        self.proc_box = {"p": None}
        self.stop = threading.Event()
        self.stop_file = os.path.join(tempfile.gettempdir(), "plf02wh-stop-%d" % os.getpid())
        self._lock = threading.Lock()

    # --- 작업은 한 번에 하나만 ---
    def _job(self, fn, *flags):
        """다른 작업이 돌고 있으면 시작하지 않는다. 예외가 나도 상태를 반드시 되돌린다."""
        if not self._lock.acquire(blocking=False):
            self.log("y", "다른 작업이 진행 중입니다."); return False
        try:
            self.stop.clear(); self._clear_stop_file()
            self.flags["busy"] = True
            for f in flags: self.flags[f] = True
            return fn()
        except Exception as e:
            self.log("y", "작업 실패: %s" % e); return False
        finally:
            for f in flags: self.flags[f] = False
            self.flags["rebooting"] = self.flags["busy"] = False
            self._clear_stop_file(); self._lock.release()

    def _clear_stop_file(self):
        try: os.remove(self.stop_file)
        except FileNotFoundError: pass

    def _run(self, cmd, env=None):
        if self.stop.is_set(): return 130
        return run_stream(cmd, dict(env or {}, PLF_STOP_FILE=self.stop_file), self.log, self.proc_box)

    def seen(self, mode):
        """리니지OS가 완전히 켜진 것을 확인하면 설치 흐름을 끝낸다."""
        if mode == BOOTED and not self.flags["busy"]:
            self.flags["installed"] = False

    # --- 개별 작업(블로킹) ---
    def enter_loader(self):
        def go():
            ok = self._run(adb("shell", "reboot", "bootloader")) == 0
            self.log("t", "fastboot 전환 대기…"); return ok
        return self._job(go)

    def raw_boot(self):
        return self._job(lambda: self._run(py("enter_writer_rawboot.py", CFG["writer_uimage"])) == 0)

    @staticmethod
    def dump_paths():
        return [os.path.join(CFG["backup_dir"], "stock-dump%d.img" % i) for i in (1, 2)]

    def backup(self):
        """순정 전체를 2번 저장해 비교한다. 이미 있는 백업은 절대 덮어쓰지 않는다."""
        def go():
            self.flags["backup_done"] = False
            self.flags["backup_done"] = self._backup()
            return self.flags["backup_done"]
        return self._job(go, "backing")

    def _backup(self):
        os.makedirs(CFG["backup_dir"], exist_ok=True)
        dumps = self.dump_paths()
        missing = [d for d in dumps if not os.path.exists(d)]
        for d in dumps:
            if d not in missing and os.path.getsize(d) != DUMP_SIZE:
                self.log("y", "기존 백업의 크기가 맞지 않습니다: %s — 다른 곳으로 옮긴 뒤 다시 시도하세요" % d)
                return False
        parts = {d: d + ".part" for d in missing}   # 검증을 통과하기 전까지는 임시 이름
        self._drop(parts.values())                  # 지난번에 중단된 임시 파일
        try:
            need = DUMP_SIZE * len(missing)
            if missing and shutil.disk_usage(CFG["backup_dir"]).free < need + (1 << 30):
                self.log("y", "디스크 공간이 부족합니다. %d GB 이상 비워 주세요" % (need // 10**9 + 2))
                return False
            if not missing:
                self.log("t", "이미 만든 백업이 있어 새로 읽지 않고 확인만 합니다")
            for d in missing:
                if self._run(py("backup_full.py", parts[d], "--require-stock")) != 0:
                    self.log("y", "백업을 마치지 못했습니다"); return False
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
        self.log("t", "해시 비교 중… (몇 분 걸립니다)")
        a, b = self._sha(dumps[0]), self._sha(dumps[1])
        if self.stop.is_set(): return False
        if a != b:
            self.log("y", "두 백업의 해시가 서로 다릅니다(불일치) — 이 백업은 쓰지 않습니다"); return False
        if self._run(py("flash_lineage.py", "--restore", dumps[0], "--verify-only")) != 0:
            self.log("y", "이 백업은 순정(892) 백업이 아닙니다"); return False
        return True

    def _sha(self, p):
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for b in iter(lambda: f.read(1 << 22), b""):
                if self.stop.is_set(): return ""
                h.update(b)
        return h.hexdigest()

    def install_check(self):
        """점검(드라이런)만. 통과하면 True."""
        self.log("t", "설치 전 점검(드라이런)…")
        return self._job(lambda: self._run(
            py("flash_lineage.py", "--image-dir", CFG["install_out"], "--check")) == 0)

    def install_flash(self):
        """실제 설치. 반드시 install_check 통과 + UI 확인 후 호출. (스크립트가 쓰기 직전에 다시 점검한다)"""
        return self._job(lambda: self._write(
            "flashing", "installed", "설치 완료", ["--image-dir", CFG["install_out"]], "FLASH"), "flashing")

    def restore_check(self):
        """순정 복구 전 점검(읽기 전용)."""
        def go():
            dumps = self.dump_paths()
            if not all(os.path.exists(d) for d in dumps):
                self.log("y", "순정 백업 2개가 모두 있어야 합니다: %s" % CFG["backup_dir"]); return False
            self.log("t", "순정 복구 전 점검…")
            return self._verify_dumps(dumps) and \
                self._run(py("flash_lineage.py", "--restore", dumps[0], "--check")) == 0
        return self._job(go)

    def recover(self):
        """순정 백업으로 되돌린다. 반드시 restore_check 통과 + UI 확인 후 호출."""
        return self._job(lambda: self._write(
            "restoring", "restored", "순정 복구 완료", ["--restore", self.dump_paths()[0]], "RESTORE"), "restoring")

    def _write(self, active, done, msg, args, confirm):
        self.flags["installed"] = self.flags["restored"] = False
        if self._run(py("flash_lineage.py", *args), {"PLF_CONFIRM": confirm}) != 0:
            self.log("y", "끝까지 쓰지 못했습니다. 전원을 뽑지 말고 같은 작업을 다시 시도하세요")
            return False
        self.flags["rebooting"] = True; self.flags[done] = True; self.flags[active] = False
        self.stop.clear()
        self.log("g", msg + " — 재부팅합니다")
        if self._run(py("device_reset.py")) == 0:
            self.log("y", "첫 부팅은 5~15분 걸립니다. 전원을 끊지 마세요")
        else:
            self.log("y", "자동 재부팅이 안 됐습니다. 기록은 끝났으니 전원을 뽑았다 꽂아 주세요")
        return True

    def continue_boot(self):
        return self.reboot_normal(FASTBOOT)

    def reboot_normal(self, mode):
        def go():
            if mode == FASTBOOT:
                self.log("t", "기기를 정상으로 되돌리는 중(fastboot reboot)…")
                return self._run(fb("reboot")) == 0
            if mode == LOADER:
                self.log("t", "기기를 정상으로 되돌리는 중(로더 리셋)…")
                return self._run(py("device_reset.py")) == 0
            self.log("t", "지금은 되돌릴 작업이 없습니다."); return False
        return self._job(go)

    def request_cancel(self):
        """중단 신호. 우리 스크립트는 전송 도중 끊지 않고 전송 사이에서 스스로 멈춘다."""
        self.stop.set()
        with open(self.stop_file, "w"): pass
        p = self.proc_box.get("p")
        if p and p.args[0] in (CFG["adb"], CFG["fastboot"]):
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
