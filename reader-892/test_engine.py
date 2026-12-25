# -*- coding: utf-8 -*-
"""기기 없이 설치 도우미 엔진의 판단과 백업 보호를 시험한다."""
import os, tempfile, unittest
from unittest.mock import patch
import installer_engine as E


def make_image(root, name, gsi=E.GSI_SHA256):
    d = os.path.join(root, name)
    os.makedirs(os.path.join(d, "gpt"))
    for n in ("super.img", "boot.img", "vbmeta.img", "SHA256SUMS", "gpt/primary.img", "gpt/backup.img"):
        open(os.path.join(d, n), "wb").close()
    with open(os.path.join(d, "manifest.txt"), "w", encoding="utf-8") as f:
        f.write("target=lineageos\nstock_build=892\ngsi_sha256=%s\n" % gsi)
    return d


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        p = patch.dict(E.CFG, {"backup_dir": os.path.join(self.root, "backup"), "install_out": ""})
        p.start(); self.addCleanup(p.stop)
        self.logs = []
        self.c = E.Controller(lambda t, m: self.logs.append(m))
        self.runs = []

    def fake_run(self, result=0, data=b"D" * 8):
        def run(cmd, env=None):
            self.runs.append((cmd, env))
            if any("backup_full" in c for c in cmd):
                with open(cmd[cmd.index("--require-stock") - 1], "wb") as f: f.write(data)
            return result
        return run

    def test_image_selection(self):
        old = make_image(self.root, "lineageos-23.2-20270101-000000", "4" * 64)
        make_image(self.root, "lineageos-23.2-20261225-000000")
        new = make_image(self.root, "lineageos-23.2-20261226-000000")
        self.assertEqual(E.image_status(old), "old")
        self.assertEqual(E.image_status(self.root), "bad")
        with patch.object(E, "BASE", self.root):
            self.assertEqual(E.find_images(), (os.path.abspath(new), True))

    def test_backup_new_then_never_overwritten(self):
        with patch.object(E, "DUMP_SIZE", 8), patch.object(self.c, "_run", self.fake_run()):
            self.c.backup()
            self.assertTrue(self.c.flags["backup_done"])
            before = [os.stat(p).st_mtime_ns for p in self.c.dump_paths()]
            self.runs.clear(); self.c.backup()
            self.assertTrue(self.c.flags["backup_done"])
            self.assertFalse([r for r in self.runs if "--require-stock" in r[0]])
            self.assertEqual(before, [os.stat(p).st_mtime_ns for p in self.c.dump_paths()])

    def test_backup_failures(self):
        with patch.object(E, "DUMP_SIZE", 8), patch.object(self.c, "_run", self.fake_run(result=1)):
            self.c.backup()
        self.assertFalse(self.c.flags["backup_done"]); self.assertFalse(self.c.flags["busy"])
        self.assertFalse(os.path.exists(self.c.dump_paths()[0]))
        for p, d in zip(self.c.dump_paths(), (b"A" * 8, b"B" * 8)):
            with open(p, "wb") as f: f.write(d)
        with patch.object(E, "DUMP_SIZE", 8), patch.object(self.c, "_run", self.fake_run()):
            self.c.backup()
        self.assertFalse(self.c.flags["backup_done"])
        with patch.object(self.c, "_run", self.fake_run()):   # 서로 다른 백업으로는 복구하지 않는다
            self.runs.clear(); self.assertFalse(self.c.restore_check()); self.assertEqual(self.runs, [])

    def test_unverified_backup_is_not_kept(self):
        def run(cmd, env=None):
            if "--verify-only" in cmd: return 1
            return self.fake_run()(cmd, env)
        with patch.object(E, "DUMP_SIZE", 8), patch.object(self.c, "_run", run):
            self.c.backup()
        self.assertFalse(self.c.flags["backup_done"])
        self.assertEqual(os.listdir(E.CFG["backup_dir"]), [])

    def test_one_job_at_a_time_and_recovers_from_exception(self):
        inner = []
        self.assertTrue(self.c._job(lambda: inner.append(self.c.raw_boot()) or True))
        self.assertEqual(inner, [False])
        def boom(): raise RuntimeError("x")
        self.assertFalse(self.c._job(boom, "flashing"))
        self.assertFalse(self.c.flags["flashing"] or self.c.flags["busy"])
        self.assertTrue(self.c._job(lambda: True))

    def test_cancel_uses_stop_file_only(self):
        def go():
            self.c.request_cancel()
            self.assertTrue(os.path.exists(self.c.stop_file)); return True
        self.c._job(go)
        self.assertFalse(os.path.exists(self.c.stop_file))

    def test_write_commands_and_states(self):
        E.CFG["install_out"] = "IMG"
        with patch.object(self.c, "_run", self.fake_run()):
            self.assertTrue(self.c.install_check())
            self.assertEqual(self.runs[-1][0][-3:], ["--image-dir", "IMG", "--check"])
            self.assertIsNone(self.runs[-1][1])
            self.c.install_flash()
        self.assertEqual(self.runs[1][1], {"PLF_CONFIRM": "FLASH"})
        self.assertTrue(self.c.flags["installed"])
        f = self.c.flags
        self.assertEqual(E.derive(None, f)["step"], "firstboot")
        self.assertEqual(E.derive(E.FASTBOOT, f)["btn"][1], "continue_boot")
        self.assertIsNone(E.derive(E.ANDROID, f)["btn"])
        self.assertEqual(E.derive(E.BOOTED, f)["btn"][1], "finish")

    def test_restore_needs_backup_and_failed_write_does_not_reset(self):
        self.c.flags["installed"] = True
        with patch.object(self.c, "_run", self.fake_run(result=1)):
            self.assertFalse(self.c.restore_check()); self.assertEqual(self.runs, [])
            self.c.recover()
        self.assertEqual(self.runs[0][1], {"PLF_CONFIRM": "RESTORE"})
        self.assertEqual(len(self.runs), 1)
        self.assertFalse(self.c.flags["restored"] or self.c.flags["installed"]); self.assertFalse(self.c.flags["busy"])

    def test_loader_buttons(self):
        f = dict(self.c.flags)
        self.assertEqual(E.derive(E.LOADER, f)["btn"][1], "backup")
        f["backup_done"] = True
        self.assertEqual(E.derive(E.LOADER, f)["btn"][1], "pick_image")
        E.CFG["install_out"] = "IMG"
        self.assertEqual(E.derive(E.LOADER, f)["btn"][1], "install")


if __name__ == "__main__":
    unittest.main()
