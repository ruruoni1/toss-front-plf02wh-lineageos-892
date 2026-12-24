# -*- coding: utf-8 -*-
"""설치 도우미 엔진 (UI와 분리) — Tk/Qt 어느 쪽이든 이 로직을 공유한다.

- 기기 USB 모드 감지, 단계/버튼 상태 산출(derive)
- reader-892 의 검증된 스크립트 호출(백업/설치/리셋/복구)
UI는 log 콜백만 넘기면 된다.
"""
import os, sys, time, threading, subprocess, glob, shutil, hashlib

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
    cands = [shutil.which("adb"),
             os.path.join(BASE, "platform-tools", "adb.exe"),
             r"D:\Toss\platform-tools-latest-windows\platform-tools\adb.exe"]
    cands += glob.glob(os.path.join(BASE, "**", "adb.exe"), recursive=True)
    for p in cands:
        if p and os.path.exists(p):
            return p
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
def run_stream(cmd, env_extra, log, proc_box=None, stop_event=None):
    env = dict(os.environ); env.update(env_extra or {})
    env["PYTHONUTF8"] = "1"; env["PYTHONIOENCODING"] = "utf-8"
    log("t", "$ " + " ".join(os.path.basename(c) if os.path.sep in c else c for c in cmd))
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             cwd=BASE, env=env, text=True,
                             encoding="utf-8", errors="replace", bufsize=1)
    except Exception as e:
        log("y", "실행 실패: %s" % e); return 1
    if proc_box is not None: proc_box["p"] = p
    stopped = False
    for line in p.stdout:
        if stop_event is not None and stop_event.is_set():
            stopped = True
            try: p.terminate()
            except Exception: pass
            log("y", "사용자 요청으로 중단했습니다."); break
        line = line.rstrip()
        if line:
            tag = "g" if any(k in line for k in ("OK", "완료", "통과", "일치")) else \
                  ("y" if any(k in line for k in ("실패", "FAIL", "오류", "불일치", "중단")) else "t")
            log(tag, line)
    p.wait()
    if proc_box is not None: proc_box["p"] = None
    if stopped: return 130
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
    cands = glob.glob(os.path.join(BASE, "**", "lineageos-23.2-*", "super.img"), recursive=True)
    if cands: CFG["install_out"] = os.path.dirname(cands[0])
    res.append((bool(cands), "설치 이미지 %s" % (CFG["install_out"] if cands else "없음 → tf-fw-tool 로 빌드")))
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
    if flags.get("await_power"):
        return dict(step="install", lamp="warn", lab="전원을 뽑았다 꽂아 주세요", sub="다시 켜지면 자동 감지합니다",
                    pill="대기", todo="🔌 전원선을 뽑고 5초 뒤 다시 꽂으세요. 사람이 하는 유일한 손작업입니다.",
                    kind="warn", btn=None)
    if mode == BOOTED:
        return dict(step="firstboot", lamp="ok", lab="설치 완료 🎉", sub="LineageOS 23.2 정상 부팅",
                    pill=vidpid, todo="축하합니다! Wi-Fi는 당분간 연결하지 마세요.", kind="ok",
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
                        pill=vidpid, todo="먼저 순정 전체를 백업합니다(복구 보장). 2번 저장해 해시로 검증.",
                        kind="todo", btn=("② 순정 백업 시작", "backup", True))
        return dict(step="install", lamp="blue", lab="로더(작업 모드)", sub="설치를 시작할 수 있어요",
                    pill=vidpid, todo="설치를 시작합니다. 먼저 점검(드라이런)으로 확인한 뒤 실제 설치합니다.",
                    kind="todo", btn=("③ 설치 시작", "install", bool(CFG["install_out"])))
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
        self.flags = {"backup_done": False, "backing": False, "flashing": False,
                      "await_power": False, "busy": False}
        self.proc_box = {"p": None}
        self.stop = threading.Event()

    # --- 개별 작업(블로킹) ---
    def _run(self, cmd, env=None, track=False):
        pb = self.proc_box if track else None
        se = self.stop if track else None
        return run_stream(cmd, env, self.log, pb, se)

    def enter_loader(self):
        if self.flags["busy"]: return
        self.flags["busy"] = True
        self._run(adb("shell", "reboot", "bootloader"))
        self.log("t", "fastboot 전환 대기…")
        self.flags["busy"] = False

    def raw_boot(self):
        if self.flags["busy"]: return
        self.flags["busy"] = True
        self._run(py("enter_writer_rawboot.py", CFG["writer_uimage"]))
        self.flags["busy"] = False

    def backup(self):
        if self.flags["busy"]: return
        self.stop.clear(); self.flags["busy"] = self.flags["backing"] = True
        os.makedirs(CFG["backup_dir"], exist_ok=True)
        d1 = os.path.join(CFG["backup_dir"], "stock-dump1.img")
        d2 = os.path.join(CFG["backup_dir"], "stock-dump2.img")
        rc = self._run(py("backup_full.py", d1), track=True)
        if rc == 0:
            rc = self._run(py("backup_full.py", d2), track=True)
        if rc == 0:
            self.log("t", "해시 비교 중…")
            if self._sha(d1) == self._sha(d2):
                self.log("g", "백업 2회 해시 일치 — 백업 신뢰 OK"); self.flags["backup_done"] = True
            else:
                self.log("y", "백업 해시 불일치! 다시 시도하세요")
        self.flags["backing"] = self.flags["busy"] = False

    @staticmethod
    def _sha(p):
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
        return h.hexdigest()

    def install_check(self):
        """점검(드라이런)만. 통과하면 True."""
        if self.flags["busy"]: return False
        self.flags["busy"] = True
        self.log("t", "설치 전 점검(드라이런)…")
        rc = self._run(py("stage2b_flash.py", "--check"))
        self.flags["busy"] = False
        return rc == 0

    def install_flash(self):
        """실제 설치. 반드시 install_check 통과 + UI 확인 후 호출."""
        self.stop.clear(); self.flags["busy"] = self.flags["flashing"] = True
        rc = self._run(py("stage2b_flash.py"), {"STAGE2B_CONFIRM": "FLASH"}, track=True)
        self.flags["flashing"] = False
        if rc == 0:
            self.log("g", "설치 완료 — 재부팅합니다")
            self._run(py("device_reset.py"))
            self.flags["await_power"] = True
            self.log("y", "전원을 뽑았다 꽂으세요(첫 부팅은 5~15분, 끊지 마세요)")
        self.flags["busy"] = False

    def recover(self):
        if self.flags["busy"]: return
        self.stop.clear(); self.flags["busy"] = True
        self.log("t", "비상 복구: 순정 vbmeta/security 원복")
        self._run(py("stage2a_vbmeta_security.py", "restore"), {"STAGE2A_CONFIRM": "WRITE"})
        self.flags["busy"] = False

    def reboot_normal(self, mode):
        if mode == FASTBOOT:
            self.log("t", "기기를 정상으로 되돌리는 중(fastboot reboot)…")
            self._run(fb("reboot"))
        elif mode == LOADER:
            self.log("t", "기기를 정상으로 되돌리는 중(로더 리셋)…")
            self._run(py("device_reset.py"))
        else:
            self.log("t", "지금은 되돌릴 작업이 없습니다.")

    def request_cancel(self):
        """작업 중이면 중단 신호. (UI가 flashing 경고를 먼저 처리)"""
        self.stop.set()
        p = self.proc_box.get("p")
        if p:
            try: p.terminate()
            except Exception: pass
        self.log("y", "중단을 요청했습니다…")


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
