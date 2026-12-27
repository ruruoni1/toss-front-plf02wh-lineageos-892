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
        q = patch.object(E, "image_ready", lambda: True); q.start(); self.addCleanup(q.stop)
        m = patch.object(E, "mode_key", lambda: (E.BOOTED, ("", ""))); m.start(); self.addCleanup(m.stop)      # 연결된 실제 단말기를 보지 않는다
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

    def scripts(self):
        return [next((os.path.basename(x) for x in c if x.endswith(".py")), "") for c, _ in self.runs]

    def test_install_adds_chosen_features_after_os(self):
        for chosen, want in (((), ["flash_lineage.py", "flash_screen.py", "device_reset.py"]),
                             (("led", "fast"), ["flash_lineage.py", "flash_features.py", "flash_screen.py", "device_reset.py"])):
            self.runs.clear(); self.c.flags["features"] = chosen
            with patch.object(self.c, "_run", self.fake_run()): self.assertTrue(self.c.install_flash())
            self.assertEqual(self.scripts(), want); self.assertTrue(self.c.flags["installed"])
        cmd, env = self.runs[1]
        self.assertEqual(cmd[cmd.index("--features") + 1], "led,fast"); self.assertEqual(env, {"PLF_CONFIRM": "FEATURES"})

    def test_feature_failure_keeps_os_and_boots(self):
        self.c.flags["features"] = ("led",)
        def run(cmd, env=None): self.runs.append((cmd, env)); return int(any("flash_features" in x for x in cmd))
        with patch.object(self.c, "_run", run): self.assertTrue(self.c.install_flash())
        self.assertEqual(self.scripts()[-1], "device_reset.py"); self.assertTrue(any("기능을 넣지 못했습니다" in m for m in self.logs))

    def test_screen_default_hidden_choice_and_failures(self):
        with patch.object(self.c, "_run", self.fake_run()): self.assertTrue(self.c.install_flash())
        cmd, env = self.runs[1]; self.assertEqual(cmd[cmd.index("--screen") + 1], "goverse"); self.assertEqual(env, {"PLF_CONFIRM": "SCREEN"})
        self.runs.clear(); self.c.flags["screen"] = "original"           # 갓 설치한 OS에는 이미 원래 화면이 있다
        with patch.object(self.c, "_run", self.fake_run()): self.assertTrue(self.c.install_flash())
        self.assertEqual(self.scripts(), ["flash_lineage.py", "device_reset.py"]); self.c.flags["screen"] = None
        for code, ok in ((1, True), (2, False)):                          # 1: 되돌려 놓음 → 켠다, 2: 끊김 → 다시 켜지 않는다
            self.runs.clear()
            def run(cmd, env=None): self.runs.append((cmd, env)); return code if any("flash_screen" in x for x in cmd) else 0
            with patch.object(self.c, "_run", run): self.assertEqual(self.c.install_flash(), ok)
            self.assertEqual(self.scripts()[-1] == "device_reset.py", ok); self.assertEqual(self.c.flags["installed"], ok)

    def test_screen_changes_with_features_only_when_asked(self):
        for screen in ("goverse", "original"):
            self.runs.clear()
            with patch.object(self.c, "_run", self.fake_run()): self.assertTrue(self.c.features_flash(("led",), screen))
            self.assertEqual(self.scripts(), ["flash_features.py", "flash_screen.py", "device_reset.py"]); cmd = self.runs[1][0]; self.assertEqual(cmd[cmd.index("--screen") + 1], screen)

    def test_install_check_survives_missing_screen(self):
        def run(cmd, env=None): self.runs.append((cmd, env)); return int(any("flash_screen" in x for x in cmd))
        with patch.object(self.c, "_run", run): self.assertTrue(self.c.install_check())
        self.assertTrue(any("원래 화면으로 설치" in m for m in self.logs)); self.assertTrue(all("PLF_CONFIRM" not in (e or {}) for _, e in self.runs))

    def test_reads_installed_features(self):
        for line, want in (("[들어 있는 기능] led,fast", ("led", "fast")), ("[들어 있는 기능] 없음", ()), ("[들어 있는 기능] 모름", None), ("다른 글", False)):
            def run(cmd, env, log, box): self.assertIn("--check", cmd); self.assertNotIn("PLF_CONFIRM", env); log("g", line); return 0
            with patch.object(E, "run_stream", run): self.assertEqual(self.c.features_read(), want)
        with patch.object(E, "run_stream", lambda *a: 1): self.assertIs(self.c.features_read(), False)

    def test_change_features_only_never_touches_os(self):
        with patch.object(self.c, "_run", self.fake_run()):
            self.assertTrue(self.c.features_check(("volume",))); self.assertTrue(self.c.features_flash(()))
        self.assertEqual(self.scripts(), ["flash_features.py", "flash_features.py", "device_reset.py"])
        self.assertIn("--check", self.runs[0][0]); self.assertEqual(self.runs[1][0][-1], "")
        self.assertTrue(self.c.flags["featured"]); self.assertEqual(E.derive(E.BOOTED, self.c.flags)["lab"], "기능을 바꿨습니다")
        with patch.object(self.c, "_run", self.fake_run(result=1)): self.assertFalse(self.c.features_flash(("led",)))
        self.assertFalse(self.c.flags["featured"])

    def test_continues_boot_once_when_stuck_in_fastboot(self):
        for modes, result, sent, ok in (([E.LOADER, None, E.FASTBOOT], 0, 1, True), ([E.LOADER, None, E.ANDROID], 0, 0, True), ([None, E.FASTBOOT], 1, 1, False)):
            for job in (lambda: self.c.features_flash(("led",), "original"), self.c.install_flash, self.c.recover):
                left = list(modes); self.runs.clear(); self.logs.clear()
                def run(cmd, env=None): self.runs.append((cmd, env)); return result if cmd == E.fb("reboot") else 0
                with patch.object(self.c, "_run", run), patch.object(self.c.stop, "wait", lambda s: None), \
                     patch.object(E, "mode_key", lambda: (left.pop(0) if len(left) > 1 else left[0], ("", ""))): self.assertTrue(job())
                cmds = [c for c, _ in self.runs]; self.assertEqual(cmds.count(E.fb("reboot")), sent)
                if sent: self.assertEqual(cmds[-1], E.fb("reboot"))
                self.assertEqual(any("계속 켜기" in m for m in self.logs), not ok); self.assertFalse(self.c.flags["busy"] or self.c.flags["rebooting"])
        # 쓰지 못했으면 다시 켜지 않는다
        self.runs.clear()
        with patch.object(self.c, "_run", self.fake_run(result=1)), patch.object(E, "mode_key", lambda: (E.FASTBOOT, ("", ""))): self.assertFalse(self.c.features_flash(("led",)))
        self.assertNotIn(E.fb("reboot"), [c for c, _ in self.runs])

    def test_one_job_at_a_time_and_recovers_from_exception(self):
        inner = []
        self.assertTrue(self.c._job(lambda: inner.append(self.c.connect()) or True))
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
        self.assertEqual(self.runs[2][1], {"PLF_CONFIRM": "FLASH"})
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
        d = E.derive(E.LOADER, f); self.assertEqual((d["btn"][1], d["btn2"][1]), ("build", "pick_image"))
        self.assertEqual(E.derive(E.LOADER, dict(f, writer_up=False))["btn"][1], "connect")   # 순정 로더로는 백업·설치하지 않는다
        E.CFG["install_out"] = "IMG"
        self.assertEqual(E.derive(E.LOADER, f)["btn"][1], "features_ok")
        for chosen in ((), ("led",)):
            self.assertEqual(E.derive(E.LOADER, dict(f, features=chosen))["btn"][1], "install")


if __name__ == "__main__":
    unittest.main()
