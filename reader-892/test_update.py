"""자동 업데이트 시험. 인터넷과 기기 없이 가짜 릴리스 서버로 돌린다."""
import functools, hashlib, http.server, json, os, tempfile, threading, time, unittest, zipfile
from unittest.mock import patch
import installer_engine as E, updater as U

P, Q = 2**1279 - 1, 2**2203 - 1; N = P * Q; D = pow(65537, -1, (P - 1) * (Q - 1))      # 시험용 키

def sign(data):
    size = (N.bit_length() + 7) // 8; t = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(data).digest()
    return pow(int.from_bytes(b"\0\1" + b"\xff" * (size - 3 - len(t)) + b"\0" + t, "big"), D, N).to_bytes(size, "big")

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

class Update(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup); self.web, self.base = os.path.join(t.name, "web"), os.path.join(t.name, "내 폴더")
        os.makedirs(self.base); os.makedirs(os.path.join(self.web, "latest/download")); self.logs = []; self.busy = False
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=self.web)); threading.Thread(target=s.serve_forever, daemon=True).start(); self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        for p in (patch.object(U, "KEY", N), patch.dict(os.environ, PLF_UPDATE_URL="http://127.0.0.1:%d" % s.server_port)): p.start(); self.addCleanup(p.stop)

    def release(self, v="v1.4", names=("PLF02WH-Installer/PLF02WH-Installer.exe", "PLF02WH-Installer/_internal/a.txt"), damage=False, forge=False, **more):
        d = os.path.join(self.web, "download", v); os.makedirs(d, exist_ok=True); z = os.path.join(d, "PLF02WH-Installer-%s.zip" % v)
        with zipfile.ZipFile(z, "w") as f:
            for n in names: f.writestr(n, "새 " + v)
        with open(z, "rb") as f: b = f.read()
        m = json.dumps(dict(dict(version=v, file=os.path.basename(z), size=len(b), sha256=hashlib.sha256(b).hexdigest(), notes=["고침"]), **more)).encode(); sig = sign(m)
        if damage:
            with open(z, "wb") as f: f.write(b[:-1] + bytes([b[-1] ^ 1]))
        if forge: m = m.replace(b"\\uace0", b"\\uace1")
        for n, x in (("update.json", m), ("update.json.sig", sig)):
            with open(os.path.join(self.web, "latest/download", n), "wb") as f: f.write(x)

    def go(self, now="v1.3"):
        u = U.Updater(self.base, now, lambda t, m: self.logs.append(m), lambda: not self.busy); u.run(); return u

    def test_new_version_is_ready(self):
        self.release(); u = self.go(); self.assertEqual(u.state, "ready", self.logs); self.assertTrue(os.path.isfile(os.path.join(self.base, "_update", U.APP, U.EXE)))

    def test_same_or_older_is_ignored(self):
        for v in ("v1.3", "v1.2", "v1.3.0"): self.release(v); self.assertEqual(self.go().state, ""); self.assertFalse(os.listdir(self.base))

    def test_versions(self):
        self.assertGreater(U.number("v1.10"), U.number("v1.9")); self.assertGreater(U.number("v1.3.1"), U.number("v1.3"))
        for bad in ("1.4", "v1", "v1.4/../x", "", None): self.assertRaises(ValueError, U.number, bad)

    def test_bad_releases_are_refused(self):
        for k in (dict(forge=True), dict(damage=True), dict(file="x.zip"), dict(size=10**9), dict(sha256="../"), dict(names=("PLF02WH-Installer/../../x",)), dict(names=("other/x",)), dict(names=("PLF02WH-Installer/readme",))):
            with self.subTest(k): self.release(**k); self.assertEqual(self.go().state, ""); self.assertFalse(os.path.exists(os.path.join(self.base, "..", "x")))

    def test_wrong_key(self):
        self.release()
        with patch.object(U, "KEY", N - 2): self.assertEqual(self.go().state, "")

    def test_no_release_info_or_offline(self):
        self.assertEqual(self.go().state, "")
        with patch.dict(os.environ, PLF_UPDATE_URL="http://127.0.0.1:9"): self.assertEqual(self.go().state, "")

    def test_not_while_working(self):
        self.release(); self.busy = True; self.assertEqual(self.go().state, ""); self.assertFalse(os.path.exists(os.path.join(self.base, "_update")))

    def test_real_key_signs_nothing_else(self):
        self.assertEqual(U.signed(b"x", sign(b"y")), False)

    def folders(self):
        new = os.path.join(self.base, "_update", U.APP)
        for root, word in ((self.base, "옛"), (new, "새")):
            os.makedirs(os.path.join(root, "_internal")); 
            for n in ("_internal/a.txt", U.EXE):
                with open(os.path.join(root, n), "w", encoding="utf-8") as f: f.write(word)
        os.makedirs(os.path.join(self.base, "backup"))
        with open(os.path.join(self.base, "backup", "stock-dump1.img"), "w") as f: f.write("keep")
        return new

    def words(self):
        r = []
        for n in ("_internal/a.txt", U.EXE):
            with open(os.path.join(self.base, n), encoding="utf-8") as f: r.append(f.read())
        return r

    def test_replace_keeps_user_files_and_cleans_up(self):
        self.assertTrue(U.replace(self.folders(), self.base)); self.assertEqual(self.words(), ["새", "새"]); U.cleanup(self.base)
        self.assertEqual(sorted(os.listdir(self.base)), sorted([U.EXE, "_internal", "backup"])); self.assertTrue(os.path.getsize(os.path.join(self.base, "backup", "stock-dump1.img")))

    def test_locked_file_rolls_everything_back(self):
        new = self.folders()
        with open(os.path.join(self.base, U.EXE)):          # 윈도우는 열린 파일의 이름을 못 바꾼다
            self.assertFalse(U.replace(new, self.base, tries=2))
        self.assertEqual(self.words(), ["옛", "옛"])

    def test_controller_gate(self):
        c = E.Controller(lambda *a: None); self.assertFalse(c.free()); c.flags["prep_ok"] = False; self.assertTrue(c.hold())
        self.assertFalse(c._job(lambda: True)); c._lock.release(); c.flags["prep_ok"] = True; self.assertFalse(c.hold()); self.assertTrue(c._job(lambda: True))

if __name__ == "__main__": unittest.main()
