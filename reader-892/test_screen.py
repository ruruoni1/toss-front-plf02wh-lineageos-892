#!/usr/bin/env python3
"""켜지는 화면 바꾸기를 USB 없이 시험한다. 실제 설치 파일과 서명 키가 있을 때만 전체 시험을 한다."""
import contextlib, io, os, shutil, tempfile, unittest, zipfile, zlib
from pathlib import Path
from unittest.mock import patch
import flash_features as F
import flash_screen as S
import installer_engine as E

DIR = Path(E.find_images()[0] or "없음")
HAVE = (DIR / "super.img").is_file() and (DIR.parent / "avb-key.pem").is_file()


class Fake:
    """설치 파일을 그대로 담은 가짜 단말기. 섹터 단위로 덮어쓴 내용을 기억한다."""
    product = "PLF02 RAM write"
    def __init__(self):
        self.base = [(S.BOOT, (DIR / "boot.img").read_bytes()), (S.VBMETA, (DIR / "vbmeta.img").read_bytes())]
        self.f = open(DIR / "super.img", "rb"); self.over = {}; self.allowed = []; self.n = 0; self.fail = (); self.seen = []
    def read_lba(self, l, c):
        for at, d in self.base:
            if at <= l < at + len(d) // 512: out = bytearray(d[(l - at) * 512:(l - at + c) * 512]); break
        else: self.f.seek((l - F.SUPER) * 512); out = bytearray(self.f.read(c * 512))
        assert len(out) == c * 512
        for k in range(c):
            if l + k in self.over: out[k * 512:k * 512 + 512] = self.over[l + k]
        return bytes(out)
    def write_lba(self, l, d):
        S.guard(l, len(d) // 512, self.allowed); self.n += 1
        if self.n in self.fail: raise ValueError("끊김")
        self.seen.append((l, len(d) // 512))
        for k in range(len(d) // 512): self.over[l + k] = d[k * 512:k * 512 + 512]


class Assets(unittest.TestCase):
    def test_files(self):
        a = F.HERE / "features"; self.assertEqual(len(zlib.decompress((a / "splash.bin").read_bytes())), S.PIXELS)
        z = zipfile.ZipFile(a / "bootanimation.zip"); self.assertIsNone(z.testzip()); self.assertTrue(all(i.compress_type == 0 for i in z.infolist()))
        self.assertTrue(z.read("desc.txt").startswith(b"800 1280 30\n")); self.assertEqual(set(S.NAMES), set(E.SCREENS))


@unittest.skipUnless(HAVE, "설치 파일이나 서명 키가 없어 건너뜀")
class Device(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.s = S.Screen(DIR)
    @classmethod
    def tearDownClass(cls): cls.s.target.f.close()
    def setUp(self): self.d = Fake(); self.addCleanup(self.d.f.close)
    def go(self, want): return S.write(self.d, self.s, want, S.inspect(self.d, self.s))
    def state(self): return S.state(self.s, S.inspect(self.d, self.s))

    def test_put_and_take_back(self):
        self.assertEqual(self.state(), "원래 화면"); self.assertGreater(self.go("goverse"), 0); self.assertEqual(self.state(), "고버스TV"); self.assertEqual(self.go("goverse"), 0)
        self.go("original"); self.assertEqual(self.state(), "원래 화면"); clean = Fake()
        self.assertTrue(all(clean.read_lba(l, 1) == d for l, d in self.d.over.items())); clean.f.close()
        spans = [(lba, lba + len(v["original"]) // 512) for lba, v in self.s.area.values()]
        self.assertTrue(all(any(a <= l and l + n <= b for a, b in spans) for l, n in self.d.seen)); self.assertEqual(self.d.allowed, [])

    def test_other_logo_is_recognised_and_replaced(self):
        boot = self.s.area["boot"][1]["original"]; mine = S.make_boot(boot, b"\x20\x18\x10" * (800 * 1280)); self.d.base[0] = (S.BOOT, mine)
        self.assertEqual(self.state(), "다른 화면"); self.go("goverse"); self.assertEqual(self.state(), "고버스TV")

    def test_works_together_with_features(self):
        t = self.s.target; F.write(self.d, t, t.blocks(F.FEATURES, False), F.inspect(self.d, t)); self.go("goverse")
        self.assertEqual(F.current(t, F.inspect(self.d, t)), F.FEATURES); F.write(self.d, t, t.blocks((), False), F.inspect(self.d, t)); self.assertEqual(self.state(), "고버스TV")

    def test_failure_goes_back(self):
        total = Fake(); S.write(total, self.s, "goverse", S.inspect(total, self.s)); total.f.close()
        for k in (1, 2, total.n // 2, total.n):
            d = Fake(); d.fail = (k,)
            with self.assertRaisesRegex(ValueError, "되돌렸습니다"): S.write(d, self.s, "goverse", S.inspect(d, self.s))
            self.assertEqual(S.state(self.s, S.inspect(d, self.s)), "원래 화면"); self.assertEqual(d.allowed, []); d.f.close()
        d = Fake(); d.fail = (3, 4)
        with self.assertRaises(S.Unfinished): S.write(d, self.s, "goverse", S.inspect(d, self.s))
        d.fail = (); d.f.close()

    def test_refuses_different_boot(self):
        self.d.over[S.BOOT + 40] = b"?" * 512
        with self.assertRaises(ValueError): self.go("goverse")
        self.assertEqual(self.d.n, 0)

    def test_wrong_or_missing_key(self):
        with tempfile.TemporaryDirectory() as t:
            out = Path(t) / "img"; out.mkdir()
            for n in ("boot.img", "vbmeta.img"): shutil.copy(DIR / n, out)
            with patch.object(F, "Target", lambda _: self.s.target):
                with self.assertRaisesRegex(ValueError, "avb-key"): S.Screen(out)
                self.assertNotIn("goverse", S.Screen(out, need=False).area["vbmeta"][1])
        n, d = S.read_key(DIR.parent / "avb-key.pem"); a = self.s.area
        with self.assertRaisesRegex(ValueError, "서명 키"): S.make_vbmeta(a["vbmeta"][1]["original"], a["boot"][1]["original"], a["boot"][1]["goverse"], (n, d + 2))

    def test_main_needs_confirm(self):
        def run(*a, **env):
            with patch.object(S, "RockUsbDevice", lambda: self.d), patch.object(S, "precheck_device"), patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()) as o: return S.main(["--image-dir", str(DIR), *a]), o.getvalue()
        os.environ.pop("PLF_CONFIRM", None)
        self.assertEqual(run()[0], 0); self.assertEqual(run(PLF_CONFIRM="FLASH")[0], 0); self.assertEqual(run("--check", PLF_CONFIRM="SCREEN")[0], 0); self.assertEqual(self.d.n, 0)
        code, text = run(PLF_CONFIRM="SCREEN"); self.assertEqual(code, 0); self.assertIn("[켜지는 화면] 원래 화면", text); self.assertIn("[켜지는 화면] 고버스TV", run("--check")[1])
        self.assertEqual(run("--screen", "original", PLF_CONFIRM="SCREEN")[0], 0); self.assertEqual(self.state(), "원래 화면")


if __name__ == "__main__": unittest.main()
