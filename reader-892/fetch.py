# -*- coding: utf-8 -*-
"""준비물 내려받기: 공식 주소에서 받고, 이어받고, 해시로 확인한다. 기기는 건드리지 않는다."""
import hashlib, os, shutil, tempfile, threading, time, urllib.error, urllib.request, zipfile

ITEMS = {
    "tools": dict(title="PC 연결 도구", note="구글 공식 도구 · 단말기와 PC를 연결합니다", size=8188601,
                  name="platform-tools_r37.0.3-win.zip", algo="sha1", digest="7fea85bc18d0480bc81d3603952d666f49496e5a",
                  url="https://dl.google.com/android/repository/platform-tools_r37.0.3-win.zip"),
    "gsi": dict(title="구글 포함판 OS 파일", note="LineageOS 23.2 · 플레이스토어가 들어 있습니다", size=1167859370,
                name="LineageOS-23.2-20260524-GAPPS-EXT4-GSI.7z", algo="sha256",
                digest="22b3c069445cc3d54819361a1636f7b27ff455dc547f300b868cecddb1b2e22d",
                url="https://sourceforge.net/projects/misterztr-gsi/files/LineageOS/Android%2016/"
                    "LineageOS-23.2-20260524-GAPPS-EXT4-GSI.7z/download"),
}
TERMS = "https://developer.android.com/studio/terms"
AGENT = "plf-installer"      # 개인 정보 없는 프로그램 이름만


def size_text(n):
    return "%.1fGB" % (n / 1e9) if n >= 1e9 else "%dMB" % max(1, round(n / 1e6))


class Paused(Exception): pass


class Fetch:
    def __init__(self, base, downloads, log, items=None):
        self.items = ITEMS if items is None else items
        self.base, self.dir, self.log = base, downloads, log
        self.state = {k: dict(state="wait", got=0, left=None, problem="") for k in self.items}
        self.stop, self.lock, self.thread = threading.Event(), threading.Lock(), None

    def path(self, key): return os.path.join(self.dir, self.items[key]["name"])

    def active(self): return bool(self.thread and self.thread.is_alive())

    def done(self, key): return self.state[key]["state"] == "ok"

    def look(self, have_tools, need_gsi):
        """이미 있는 것은 다시 받지 않는다."""
        if have_tools: self.state["tools"]["state"] = "ok"
        gsi = self.path("gsi")
        if not need_gsi or (os.path.isfile(gsi) and os.path.getsize(gsi) == self.items["gsi"]["size"]): self.state["gsi"]["state"] = "ok"
        elif os.path.isfile(gsi + ".part"): self.state["gsi"]["got"] = os.path.getsize(gsi + ".part")

    def start(self):
        with self.lock:
            if self.active(): return
            self.stop.clear()
            for k in self.items:
                if not self.done(k): self.state[k].update(state="wait", problem="")
            self.thread = threading.Thread(target=self._run, daemon=True); self.thread.start()

    def pause(self): self.stop.set()

    def _run(self):
        for k in self.items:
            st = self.state[k]
            if st["state"] == "ok": continue
            st["state"] = "now"
            try:
                self.get(k)
                if k == "tools": self.unpack_tools()
                st["state"] = "ok"; self.log("g", self.items[k]["title"] + " 준비됨 (공식 파일과 일치)")
            except Paused:
                st["state"] = "pause"; self.log("t", "받기를 잠시 멈췄습니다"); return
            except Exception as e:
                st.update(state="bad", problem=str(e)); self.log("t", "%s: %s" % (self.items[k]["title"], e))

    def digest(self, key, path):
        h = hashlib.new(self.items[key]["algo"])
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 22), b""):
                if self.stop.is_set(): raise Paused
                h.update(b)
        return h.hexdigest()

    def verified(self, key, path):
        return os.path.getsize(path) == self.items[key]["size"] and self.digest(key, path) == self.items[key]["digest"]

    def get(self, key, tries=6):
        it, st, out = self.items[key], self.state[key], self.path(key)
        os.makedirs(self.dir, exist_ok=True)
        if os.path.isfile(out):
            if self.verified(key, out): return
            os.remove(out)
        part, fail = out + ".part", 0
        while True:
            have = os.path.getsize(part) if os.path.exists(part) else 0
            if have > it["size"]: os.remove(part); have = 0
            st["got"] = have
            if have == it["size"]: break
            if shutil.disk_usage(self.dir).free < it["size"] - have + (1 << 30): raise OSError("PC 빈 공간이 부족합니다")
            try:
                self._piece(it, st, part, have); fail = 0
            except Paused: raise
            except (OSError, urllib.error.URLError, ValueError) as e:
                if os.path.exists(part) and os.path.getsize(part) > have: fail = 0      # 조금이라도 받았으면 다시 센다
                fail += 1
                if fail >= tries: raise OSError("인터넷 연결이 끊겼습니다") from e
                if self.stop.wait(min(2 ** fail, 15)): raise Paused
        st["left"] = None
        if not self.verified(key, part):
            os.remove(part); st["got"] = 0
            raise OSError("받은 파일이 공식 파일과 다릅니다. 지웠으니 다시 받아 주세요")
        os.replace(part, out)

    def _piece(self, it, st, part, have):
        req = urllib.request.Request(it["url"], headers={"User-Agent": AGENT, **({"Range": "bytes=%d-" % have} if have else {})})
        with urllib.request.urlopen(req, timeout=20) as r:
            if have and r.status != 206: have = 0                                       # 이어받기를 못 하면 처음부터
            elif have and not r.headers.get("Content-Range", "").startswith("bytes %d-" % have): raise ValueError("이어받는 위치가 다릅니다")
            if "text/html" in (r.headers.get("Content-Type") or ""): raise ValueError("파일 대신 웹페이지가 왔습니다")
            with open(part, "ab" if have else "wb") as f:
                t0, n0, got = time.time(), have, have
                while got < it["size"]:
                    if self.stop.is_set(): raise Paused
                    b = r.read(1 << 18)
                    if not b: raise ValueError("중간에 끊겼습니다")
                    f.write(b); got += len(b); st["got"] = got
                    dt = time.time() - t0
                    if dt > 3: st["left"] = (it["size"] - got) * dt / (got - n0)

    def unpack_tools(self):
        target = os.path.join(self.base, "platform-tools")
        tmp = tempfile.mkdtemp(prefix=".tools-", dir=self.base)
        try:
            with zipfile.ZipFile(self.path("tools")) as z:
                z.extractall(tmp, [n for n in z.namelist() if n.startswith("platform-tools/") and ".." not in n])
            new = os.path.join(tmp, "platform-tools")
            if not all(os.path.isfile(os.path.join(new, n)) for n in ("adb.exe", "fastboot.exe", "AdbWinApi.dll")):
                raise OSError("압축 파일의 내용이 예상과 다릅니다")
            if os.path.exists(target): os.rename(target, target + "-이전-%d" % time.time())   # 사용자의 폴더는 지우지 않는다
            os.rename(new, target)
        finally: shutil.rmtree(tmp, ignore_errors=True)

    def use_file(self, path):
        """이미 받아 둔 OS 파일을 확인하고 쓴다."""
        self.stop.clear()
        if not self.verified("gsi", path): raise OSError("이 프로그램이 쓰는 공식 OS 파일이 아닙니다")
        os.makedirs(self.dir, exist_ok=True); out = self.path("gsi")
        if not os.path.exists(out):
            try: os.link(path, out)
            except OSError: shutil.copyfile(path, out + ".copy"); os.replace(out + ".copy", out)
        self.state["gsi"].update(state="ok", problem="")

    def card(self, key, mark):
        it, st = self.items[key], self.state[key]; s = st["state"]; pct = min(99, int(100 * st["got"] / it["size"]))
        if s == "ok": return ("ok", "✓", it["title"], "준비했습니다", "준비됨", None)
        if s == "now":
            left = st["left"]; when = "" if left is None else " · 1분 안에 끝남" if left < 60 else " · %d분쯤 남음" % round(left / 60)
            return ("now", mark, it["title"], "%s / %s%s" % (size_text(st["got"]), size_text(it["size"]), when) if st["got"] < it["size"] else "공식 파일이 맞는지 확인하는 중", "%d%%" % pct, pct)
        if s == "bad": return ("bad", "!", it["title"], st["problem"], "멈춤", pct if st["got"] else None)
        if s == "pause": return ("bad", "!", it["title"], "%s까지 받아 두었습니다" % size_text(st["got"]), "잠시 멈춤", pct)
        return ("", mark, it["title"], it["note"] if not st["got"] else "%s까지 받아 둔 것을 이어서 받습니다" % size_text(st["got"]), "약 " + size_text(it["size"]), None)
