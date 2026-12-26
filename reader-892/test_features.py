#!/usr/bin/env python3
"""기능 넣기·빼기를 USB 없이 시험한다. 실제 설치 이미지(super.img)가 있을 때만 전체 시험을 한다."""
import contextlib, io, os, shutil, subprocess, unittest
from pathlib import Path
from unittest.mock import patch
import flash_features as F
import installer_engine as E

IMG = Path(E.find_images()[0] or "없음") / "super.img"
ALL = F.FEATURES

SRC = open(IMG, "rb") if IMG.is_file() else None
class Fake:
    product = "PLF02 RAM write"
    def __init__(self): self.f = SRC; self.over = {}; self.allowed = []; self.n = 0; self.fail = -1
    def read_lba(self, l, c):
        self.f.seek((l - F.SUPER) * 512); d = bytearray(self.f.read(c * 512))
        for s, b in self.over.items():
            for k in range(8):
                if l <= s + k < l + c: o = (s + k - l) * 512; d[o:o + 512] = b[k * 512:k * 512 + 512]
        return bytes(d)
    def write_lba(self, l, d):
        F.guard(l, len(d) // 512, self.allowed); assert len(d) == 4096
        if self.n == self.fail: raise ValueError("끊김")
        self.n += 1; self.over[l] = d

class Names(unittest.TestCase):
    def test_product_name_survives_first_failures(self):
        import usb.core, usb.util
        from types import SimpleNamespace as N
        from plf_common import read_product
        for fails in (0, 1, 4):
            left = [fails]
            def get(dev, length, kind, index, langid=0):
                if left[0]: left[0] -= 1; raise usb.core.USBError("막 연결됨")
                import array; t = "PLF02 RAM write".encode("utf-16-le"); return array.array("B", bytes([len(t) + 2, 3]) + t)
            with patch("usb.control.get_descriptor", get): self.assertEqual(read_product(N(iProduct=2, langids=()), usb.util, wait=0), "PLF02 RAM write")
        with patch("usb.control.get_descriptor", side_effect=usb.core.USBError("x")): self.assertEqual(read_product(N(iProduct=2, langids=()), usb.util, wait=0), "")
    def test_parse(self):
        self.assertEqual(F.parse("fast,led"), ("led", "fast")); self.assertEqual(F.parse(""), ())
        for bad in ("x", "led,led", "led,../x"):
            with self.assertRaises(ValueError): F.parse(bad)
        self.assertEqual(tuple(k for k, _, _ in E.FEATURES), F.FEATURES)
    def test_helper(self):
        for c in ((), ALL, ("quiet",)):
            rc, sh, apk = F.payload(c); self.assertNotIn(b"@", sh.split(b"\n")[2]); self.assertLessEqual(len(sh), 4096); self.assertEqual(apk is None, "led" not in c)
        self.assertIn(b'OPTS="quiet fast nolock"', F.payload(ALL)[1])

@unittest.skipUnless(IMG.is_file(), "설치 이미지가 없어 건너뜀")
class Image(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.t = F.Target(IMG)
    @classmethod
    def tearDownClass(cls): cls.t.f.close()
    def go(self, dev, chosen, original=False): now = F.inspect(dev, self.t); return F.write(dev, self.t, self.t.blocks(chosen, original), now)
    def test_every_choice_from_every_choice(self):
        dev = Fake(); self.assertEqual(F.describe(self.t, F.inspect(dev, self.t)), "기본 OS")
        combos = [tuple(f for i, f in enumerate(ALL) if b >> i & 1) for b in range(1 << len(ALL))]
        for c in combos + combos[::-3]:
            self.go(dev, c); self.assertEqual(F.current(self.t, F.inspect(dev, self.t)), c); self.assertEqual(F.describe(self.t, F.inspect(dev, self.t)), "기능: " + (", ".join(c) or "없음")); self.assertEqual(self.go(dev, c), 0)
        self.go(dev, (), True); self.assertEqual(F.describe(self.t, F.inspect(dev, self.t)), "기본 OS")
        at = {l for l, d in dev.over.items() if d != Fake().read_lba(l, 8)}   # 되돌린 뒤 다른 곳은 앱 폴더 날짜뿐
        self.assertTrue(at <= {F.lba(b) for b in self.t.meta})
    def test_interrupted_then_retry(self):
        for k in (0, 1, 9, 14, 17):
            dev = Fake(); dev.fail = k
            with self.assertRaises(ValueError): self.go(dev, ALL)
            self.assertEqual(dev.allowed, []); dev.fail = -1; self.go(dev, ALL); self.assertEqual(F.describe(self.t, F.inspect(dev, self.t)), "기능: " + ", ".join(ALL))
    def test_refuses_unknown_os(self):
        for l in (F.SUPER, F.lba(0), F.lba(min(self.t.meta))):
            dev = Fake(); d = bytearray(dev.read_lba(l, 8)); d[1024 + 104 if l == F.lba(0) else 3000] ^= 1; dev.over[l] = bytes(d)
            with self.assertRaises(ValueError): self.go(dev, ALL)
            self.assertEqual(dev.n, 0)
    def test_other_versions_can_be_replaced(self):
        dev = Fake(); b = self.t.files[F.SH[0]][1]; dev.over[F.lba(b)] = b"#!old".ljust(4096, b"\0")
        self.assertEqual(F.describe(self.t, F.inspect(dev, self.t)), "다른 판의 기능"); self.go(dev, ALL)
        # 예전 판을 넣은 단말기도 무엇이 들어 있는지 알아보고, 하나만 뺄 수 있다
        dev.over[F.lba(b)] = dev.read_lba(F.lba(b), 8).replace(b"v4", b"v3")
        self.assertEqual(F.describe(self.t, F.inspect(dev, self.t)), "다른 판의 기능"); self.assertEqual(F.current(self.t, F.inspect(dev, self.t)), ALL)
        self.go(dev, ("led", "quiet", "fast")); self.assertEqual(F.current(self.t, F.inspect(dev, self.t)), ("led", "quiet", "fast"))
        a = self.t.files[F.APK[0]][1]; dev.over[F.lba(a)] = b"?" * 4096; dev.over[F.lba(a + 5)] = b"?" * 4096
        self.assertIsNone(F.current(self.t, F.inspect(dev, self.t)))
    def test_only_our_places(self):
        self.assertEqual(len(self.t.data), 14); self.assertTrue(all(F.SUPER + 2048 < F.lba(b) < F.SUPER + 6733208 for b in self.t.data | self.t.meta))
    def test_main_needs_confirm(self):
        dev = Fake()
        with patch.object(F, "RockUsbDevice", lambda: dev), patch.object(F, "precheck_device"), contextlib.redirect_stdout(io.StringIO()):
            with patch.dict(os.environ, {"PLF_CONFIRM": "FLASH"}): self.assertEqual(F.main(["--image-dir", str(IMG.parent), "--features", "led"]), 0)
            self.assertEqual(dev.n, 0)
            with patch.dict(os.environ, {"PLF_CONFIRM": "FEATURES"}):
                self.assertEqual(F.main(["--image-dir", str(IMG.parent), "--features", "led", "--check"]), 0); self.assertEqual(dev.n, 0)
                self.assertEqual(F.main(["--image-dir", str(IMG.parent), "--features", "led"]), 0); self.assertGreater(dev.n, 0)

if __name__ == "__main__": unittest.main()
