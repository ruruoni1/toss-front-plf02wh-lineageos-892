# -*- coding: utf-8 -*-
"""프로그램 자동 업데이트. 단말기는 건드리지 않는다.

시작할 때 깃허브 릴리스의 update.json 을 읽는다. 만든 사람의 서명이 맞고 지금보다 새 판일 때만 받아서 바꾼다.
바꾸는 것은 NAMES 에 적힌 프로그램 파일뿐이고 backup, work, platform-tools, uImage 는 그대로 둔다.
"""
import ctypes, hashlib, json, os, re, shutil, subprocess, sys, threading, time, urllib.request, zipfile
import fetch

REPO = "https://github.com/ruruoni1/toss-front-plf02wh-lineageos-892/releases"
APP, EXE = "PLF02WH-Installer", "PLF02WH-Installer.exe"
NAMES = ("_internal", EXE, "먼저읽기.txt", "사용한-공개소프트웨어.txt")
KEY = int("D6D969492CBA2EFCF035014ABF5A29FE6A73CAB825B8D2A42A10726E5179C56A06A2199FD152CD44871BCDE5F33A0EA85883171D24C0B2D8C4C5CDE9DDC2322220BDA7338488F0409FEAC9D4B71D0360F7A7917242C6D206A4ACC04BCDCBA5242F3EDF13FD6662E4FC2E7AC4FB4D371C4BF4184AF61A648E335B3C3D2E1DA2125CB1AE0AFCCD0C0E3D22B710F902B2392E0E1E42E5BE5E3A8CF80D631159D8065B417CDAB537246D0F5775984BB2C2B771D5D44730832B2BBEFB6B09C231523C3823DFF2C5BADC35DBDAFD44567689E1B148528B7DBC84A323E8FB5BE39EDE451FBA269383232F5D0758A7C9A46779083A7BEF748CD76420FDB644A9AEF70B8D01F69D378CA557A6439A8E3D896620388228C6B0A85AB8441AA667E1B4350B0FF5376E3D17DFEE792AAC35AD02E824FEBF09CC6F511B22B3239AA142811523E8A002809819362CCA5574039DA27BEA069EC5FC9FAE4D2B116DC585A785E05B112633C66B282AB75244C0DDCAAACF088285E5DAA57675ED4CFFB283F37042C803", 16)      # 업데이트 서명 확인용 공개 키(RSA-3072)


def number(v):
    if not re.fullmatch(r"v\d{1,4}(\.\d{1,4}){1,2}", v or ""): raise ValueError("판 이름이 이상합니다")
    return tuple(int(x) for x in v[1:].split(".")) + (0,) * (2 - v.count("."))


def signed(data, sig):
    """RSA PKCS#1 v1.5 + SHA-256 서명 확인."""
    size = (KEY.bit_length() + 7) // 8
    if len(sig) != size: return False
    tail = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(data).digest()
    return pow(int.from_bytes(sig, "big"), 65537, KEY).to_bytes(size, "big") == b"\0\1" + b"\xff" * (size - 3 - len(tail)) + b"\0" + tail


def parse(data, sig):
    if not signed(data, sig): raise ValueError("만든 사람의 서명이 맞지 않습니다")
    m = json.loads(data.decode("utf-8")); number(m["version"])
    if m["file"] != "%s-%s.zip" % (APP, m["version"]) or not 0 < int(m["size"]) < 400 * 10**6 or not re.fullmatch("[0-9a-f]{64}", m["sha256"]): raise ValueError("업데이트 정보가 이상합니다")
    return m


def cleanup(base):
    """지난 업데이트가 남긴 임시 파일을 치운다(방금 끝난 도우미가 닫히기를 잠깐 기다린다)."""
    left = [os.path.join(base, "_update")] + [os.path.join(base, n + e) for n in NAMES for e in (".old", ".new")]
    for _ in range(20):
        for p in left:
            if os.path.isdir(p): shutil.rmtree(p, ignore_errors=True)
            elif os.path.exists(p):
                try: os.remove(p)
                except OSError: pass
        if not any(map(os.path.exists, left)): return
        time.sleep(.5)


class Updater:
    """상태: ''(할 일 없음) → now(받는 중) → ready(바꿀 준비 끝)."""
    def __init__(self, base, version, log, free):
        self.base, self.version, self.log, self.free = base, version, log, free      # free(): 사용자가 아직 아무 일도 시작하지 않았는가
        self.dir = os.path.join(base, "_update"); self.info, self.fetch, self.state = None, None, ""
        self.url = os.environ.get("PLF_UPDATE_URL") or REPO                         # 시험용 주소도 서명이 맞아야만 쓴다

    def _read(self, name, most):
        with urllib.request.urlopen(urllib.request.Request("%s/latest/download/%s" % (self.url, name), headers={"User-Agent": fetch.AGENT}), timeout=6) as r: data = r.read(most + 1)
        if len(data) > most: raise ValueError("업데이트 정보가 너무 큽니다")
        return data

    def start(self): threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        cleanup(self.base)
        try:
            m = parse(self._read("update.json", 20000), self._read("update.json.sig", 2000))
            if number(m["version"]) <= number(self.version): self.log("t", "프로그램이 최신판입니다 (%s)" % self.version); return
            if not self.free(): self.log("t", "새 판 %s 이 있습니다. 다음에 켤 때 바꿉니다" % m["version"]); return
            os.makedirs(self.dir)
            item = dict(title="새 판 " + m["version"], note="", size=int(m["size"]), name=m["file"], algo="sha256", digest=m["sha256"], url="%s/download/%s/%s" % (self.url, m["version"], m["file"]))
            self.fetch = fetch.Fetch(self.base, self.dir, self.log, {"app": item}); self.fetch.state["app"]["state"] = "now"; self.info = m; self.state = "now"
            self.fetch.get("app", tries=3); self._unpack(self.fetch.path("app"))
            if self.fetch.stop.is_set(): raise fetch.Paused
            self.state = "ready"
        except fetch.Paused: self.state = ""; self.log("t", "이번에는 업데이트하지 않습니다")
        except Exception as e: self.state = ""; self.log("t", "업데이트를 확인하지 못해 지금 판을 씁니다 (%s)" % e)

    def _unpack(self, path):
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                parts = n.split("/")
                if parts[0] != APP or ".." in parts or "\\" in n or ":" in n: raise ValueError("압축 파일의 내용이 예상과 다릅니다")
            z.extractall(self.dir)
        if not os.path.isfile(os.path.join(self.dir, APP, EXE)) or not os.path.isdir(os.path.join(self.dir, APP, "_internal")): raise ValueError("압축 파일의 내용이 예상과 다릅니다")

    def skip(self):
        if self.fetch: self.fetch.stop.set()
        self.state = ""

    def launch(self):
        """새 판에게 바꿔 달라고 맡긴다. 이 프로그램은 바로 닫혀야 한다."""
        run([os.path.join(self.dir, APP, EXE), "--apply-update", self.base, str(os.getpid()), self.info["version"]], self.base)

    def card(self): return self.fetch.card("app", "1")


def run(cmd, cwd):
    try: ctypes.windll.kernel32.SetDllDirectoryW(None)      # 지금 판의 DLL 폴더를 물려주지 않는다
    except (AttributeError, OSError): pass
    subprocess.Popen(cmd, cwd=cwd, env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"), close_fds=True)


def wait_exit(pid, seconds=60):
    k = ctypes.windll.kernel32; k.OpenProcess.restype = ctypes.c_void_p; h = k.OpenProcess(0x100000, False, pid)
    if h: k.WaitForSingleObject(ctypes.c_void_p(h), seconds * 1000); k.CloseHandle(ctypes.c_void_p(h))


def _rename(a, b, tries=30):
    for i in range(tries):
        try: os.rename(a, b); return
        except OSError:
            if i == tries - 1: raise
            time.sleep(.5)


def replace(src, base, tries=30):
    """새 파일을 모두 옆에 복사한 뒤 이름만 바꾼다. 하나라도 안 되면 전부 원래대로 돌린다."""
    names, done = [n for n in NAMES if os.path.exists(os.path.join(src, n))], []
    at = lambda n, e="": os.path.join(base, n + e)
    try:
        for n in names: (shutil.copytree if os.path.isdir(os.path.join(src, n)) else shutil.copy2)(os.path.join(src, n), at(n, ".new"))
        for n in names:
            had = os.path.exists(at(n))
            if had: _rename(at(n), at(n, ".old"), tries)
            done.append((n, had)); _rename(at(n, ".new"), at(n), tries)
        return True
    except OSError:
        for n, had in reversed(done):
            if os.path.exists(at(n)): _rename(at(n), at(n, ".new"), tries)
            if had: _rename(at(n, ".old"), at(n), tries)
        return False


def apply(base, pid, version):
    wait_exit(int(pid))
    ok = replace(os.path.dirname(sys.executable), base)
    run([os.path.join(base, EXE), "--updated" if ok else "--update-failed", version], base)
