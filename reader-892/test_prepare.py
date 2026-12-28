# -*- coding: utf-8 -*-
"""기기와 인터넷 없이 준비물 받기, 드라이버 준비, 임시 프로그램, 설치 이미지 만들기 흐름을 시험한다."""
import hashlib, http.server, io, os, tempfile, threading, time, unittest, zipfile
from unittest.mock import patch
import build_writer, fetch, installer_engine as E, usb_driver

A, F, L = E.ANDROID, E.FASTBOOT, E.LOADER
CODE = {L: "2207:330C", F: "18D1:D00D"}


class Phone:
    """가짜 단말기와 가짜 PC 드라이버."""
    def __init__(self, c, known=(), uac=True, vanish=(L,), count=1, build892=True, authorized=True, silent=False, refuse=()):
        self.silent, self.refuse = silent, refuse      # refuse: 거부하면서 종료코드 0 을 돌려주는 명령
        self.c, self.mode, self.known_, self.uac, self.vanish, self.count = c, A, set(known), uac, set(vanish), count
        self.writer, self.cmds, self.stages, self.helpers, self.build892, self.authorized, self.replugged = False, [], [], 0, build892, authorized, 0

    def run(self, cmd, env=None):
        t = " ".join(os.path.basename(x) for x in cmd); self.cmds.append(t)
        if any(x in t for x in self.refuse): return 0
        if "reboot loader" in t: self.mode = L
        elif "reboot bootloader" in t: self.mode = F
        elif t.endswith("reboot") or "device_reset" in t: self.mode, self.writer = A, False
        elif "make_loader" in t:
            if not self.build892: self.c._progress("t", "[중단] 이 단말기의 U-Boot 는 892 판이 아닙니다"); return 1
            open(cmd[-1], "wb").close()
        elif "enter_writer" in t: self.mode, self.writer = L, True
        return 0

    def out(self, cmd, timeout=8):
        t = " ".join(cmd)
        if "boot_completed" in t: return "1" if self.mode == A and self.authorized else ""
        if t.endswith("devices"): return "x fastboot" if self.mode == F else "x device" if self.authorized else "x unauthorized"
        return ""

    def start_helper(self, log, stop, codes, command):
        self.helpers += 1; self.stop = stop
        if not os.path.exists(log): raise AssertionError("결과 파일을 미리 만들지 않으면 관리자 권한 도우미의 글을 읽을 수 없다")
        if not self.uac: return False
        open(log, "w").close()
        def go():
            left = list(codes)
            while left and not os.path.exists(stop):
                for code in list(left):
                    if self.mode and CODE.get(self.mode) == code:
                        self.known_.add(code); left.remove(code)
                        if self.mode in self.vanish: self.vanish.discard(self.mode); self.mode = None
                        if self.silent: continue
                        with open(log, "a", encoding="utf-8") as f: f.write("[완료] %s\n" % code)
                time.sleep(.01)
        threading.Thread(target=go, daemon=True).start(); return True

    def stage(self, name):
        self.stages.append(name); self.c.flags["stage"] = name
        if name == "power": self.replugged += 1; self.mode = A       # 사용자가 전원을 뽑았다 꽂음


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup); self.root = t.name
        self.use(patch.dict(E.CFG, {"writer_uimage": os.path.join(self.root, "w.uImage"), "backup_dir": os.path.join(self.root, "backup"), "install_out": "", "adb": "adb", "fastboot": "fastboot"}))
        self.use(patch.object(E, "WORK", os.path.join(self.root, "work"))); self.use(patch.object(E, "BASE", self.root))
        self.logs = []; self.c = E.Controller(lambda t, m: self.logs.append(m))
        self.c.stop.wait = lambda s=0: time.sleep(min(s, .01)) or self.c.stop.is_set()

    def use(self, p): p.start(); self.addCleanup(p.stop)

    def phone(self, **k):
        p = Phone(self.c, **k); c = self.c
        for t, n, v in ((E, "mode_key", lambda: (p.mode, None)), (E, "out", p.out), (E, "writer_running", lambda: p.writer), (c, "_run", p.run), (c, "_stage", p.stage),
                        (c, "_alive", lambda code: CODE.get(p.mode) == code and code in p.known_), (usb_driver, "known", lambda code: code in p.known_),
                        (usb_driver, "ready", lambda code: p.count == 1 and CODE.get(p.mode) == code and code in p.known_),
                        (usb_driver, "present", lambda: [p.mode] * p.count if p.mode else []), (usb_driver, "start_helper", p.start_helper)): self.use(patch.object(t, n, v))
        return p


class Connect(Base):
    def test_new_pc_one_permission_and_power_cycle(self):
        p = self.phone(); self.assertTrue(self.c.connect(), self.logs)
        self.assertEqual((p.helpers, p.replugged, p.writer), (1, 1, True)); self.assertTrue(os.path.exists(E.CFG["writer_uimage"])); self.assertTrue(os.path.exists(p.stop))
        self.assertFalse([x for x in p.cmds if "flash" in x or "stage" in x]); self.assertTrue(self.c.flags["writer_up"])

    def test_unreadable_helper_log_is_not_a_failure(self):
        p = self.phone(silent=True); self.assertTrue(self.c.connect(), self.logs); self.assertTrue(p.writer)

    def test_both_devices_vanish(self):
        p = self.phone(vanish=(L, F)); self.assertTrue(self.c.connect(), self.logs); self.assertEqual((p.helpers, p.replugged), (1, 2))

    def test_prepared_pc_goes_straight(self):
        open(E.CFG["writer_uimage"], "wb").close(); p = self.phone(known=CODE.values()); self.assertTrue(self.c.connect())
        self.assertEqual((p.helpers, p.replugged), (0, 0)); self.assertFalse([x for x in p.cmds if "reboot loader" in x or "make_loader" in x])

    def test_stock_refuses_plain_adb_reboot(self):
        """순정 892: 'adb reboot' 는 거부하면서 종료코드 0. 'adb shell reboot' 만 통한다."""
        p = self.phone(refuse=("-d reboot",)); self.assertTrue(self.c.connect(), self.logs); self.assertTrue(p.writer)
        self.assertFalse([x for x in p.cmds if "-d reboot" in x])

    def test_falls_back_when_shell_reboot_is_refused(self):
        self.use(patch.object(E, "LEAVE", .1)); p = self.phone(refuse=("shell reboot",)); self.assertTrue(self.c.connect(), self.logs); self.assertTrue(p.writer)

    def test_both_refused_says_so_and_stops(self):
        self.use(patch.object(E, "LEAVE", .1)); p = self.phone(refuse=("reboot",)); self.assertFalse(self.c.connect())
        self.assertIn("받지 않았습니다", self.c.flags["problem"]); self.assertEqual(len([x for x in p.cmds if "reboot" in x]), 2)

    def test_stuck_reboot_command_is_ended(self):
        import sys
        self.use(patch.object(E, "LEAVE", .5)); self.use(patch.object(E, "adb", lambda *a: [sys.executable, "-c", "import time; time.sleep(30)"]))
        self.use(patch.object(E, "mode_key", lambda: (A, None))); t = time.time(); self.assertFalse(self.c._leave("loader")); self.assertLess(time.time() - t, 10)

    def test_refused_permission(self):
        p = self.phone(uac=False); self.assertFalse(self.c.connect()); self.assertIn("아니요", self.c.flags["problem"]); self.assertEqual(p.helpers, 1); self.assertFalse(p.known_)
        d = E.derive(A, self.c.flags); self.assertEqual((d["cards"][0][0], d["btn"][1]), ("bad", "connect"))
        p.uac = True; self.assertTrue(self.c.connect()); self.assertEqual(self.c.flags["problem"], "")

    def test_two_terminals_change_nothing(self):
        p = self.phone(count=2); self.assertFalse(self.c.connect()); self.assertEqual(p.helpers, 0); self.assertIn("한 대만", self.c.flags["problem"])

    def test_other_firmware_stops(self):
        p = self.phone(known=CODE.values(), build892=False); self.assertFalse(self.c.connect()); self.assertIn("892", self.c.flags["problem"]); self.assertFalse([x for x in p.cmds if "enter_writer" in x])

    def test_asks_to_allow_and_cancel_works(self):
        p = self.phone(authorized=False); t = threading.Thread(target=self.c.connect); t.start(); time.sleep(.3)
        self.assertEqual(self.c.flags["stage"], "allow"); self.assertIn("허용", E.derive(A, self.c.flags)["lab"])
        self.c.request_cancel(); t.join(3); self.assertFalse(t.is_alive()); self.assertIn("중단", self.c.flags["problem"]); self.assertFalse(p.cmds)


    def test_return_to_normal_even_if_it_stops_at_fastboot(self):
        for stop_at, want in ((F, 2), (A, 1)):
            p = self.phone(); p.mode = L; real = p.run
            def run(cmd, env=None):
                r = real(cmd, env)
                if "device_reset" in p.cmds[-1]: p.mode = stop_at
                return r
            with patch.object(self.c, "_run", run): self.assertTrue(self.c.reboot_normal(L))
            self.assertEqual((len(p.cmds), p.mode), (want, A))


class AlreadyInstalled(Base):
    """이미 리니지OS가 든 단말기에는 지워지는 설치보다 '기능 넣기·빼기'를 앞에 보여 준다."""
    def look(self, found, image=True, **flags):
        self.phone().mode = L; self.c.flags.update(writer_up=True, prep_ok=True, os=None, **flags)
        E.CFG["install_out"] = "IMG" if image else ""
        with patch.object(E, "lineage_in", lambda: found), patch.object(E, "image_ready", lambda: image): self.c.seen(L)
        return E.derive(L, self.c.flags)

    def test_installed_device_offers_change_first(self):
        d = self.look(True); self.assertEqual((d["btn"][1], d["btn2"][1]), ("change", "reinstall")); self.assertIn("이미 설치", d["lab"]); self.assertIn("지웁니다", d["note"])
        self.assertFalse(self.c.flags["busy"]); self.assertIsNone(d["cards"])
        self.c.flags["screen"] = "original"; self.assertIn(E.SCREENS["original"], E.derive(L, self.c.flags)["cards"][0][2])

    def test_reinstall_goes_to_old_path_and_forgets_after_disconnect(self):
        self.look(True); self.c.flags["reinstall"] = True; self.assertEqual(E.derive(L, self.c.flags)["btn"][1], "backup")
        self.c.seen(A); self.assertEqual((self.c.flags["os"], self.c.flags["reinstall"]), (None, False))

    def test_stock_or_no_image_keeps_install_path(self):
        self.assertEqual(self.look(False)["btn"][1], "backup"); self.assertEqual(self.look(True, image=False)["btn"][1], "backup")

    def test_does_not_look_before_prepare_page_is_done(self):
        self.phone().mode = L; self.c.flags.update(writer_up=True, prep_ok=False)
        with patch.object(self.c, "_look", side_effect=AssertionError): self.c.seen(L)

    def test_connect_remembers_lineage_seen_while_on(self):
        self.phone(vanish=(), known=("2207:330C", "18D1:D00D"))
        with patch.object(E, "lineage_on", lambda: True), patch.object(E, "lineage_in", side_effect=AssertionError): self.assertTrue(self.c.connect(), self.logs)
        self.c.seen(L); self.assertEqual(E.derive(L, dict(self.c.flags, prep_ok=True))["btn"][1], "change")

    def test_broken_install_is_not_called_installed(self):
        for confirm, want in (("FLASH", False), ("RESTORE", False), ("FEATURES", True)):
            self.c.flags["os"] = True
            with patch.object(self.c, "_run", lambda *a, **k: 1): self.c._write("flashing", "installed", "x", [], confirm)
            self.assertEqual(self.c.flags["os"], want, confirm)


class PowerNotice(Base):
    """단말기가 안 보이면 어느 단계에서든 화면이 전원을 다시 켜 달라고 말해야 한다."""
    def says(self, mode=None, **k):
        f = dict(self.c.flags, prep_ok=True, **k); d = E.derive(mode, f)
        self.assertIn("전원을 뽑았다 꽂아", d["lab"]); self.assertTrue(d["alert"]); self.assertEqual(len(d["how"]), 3); self.assertTrue(E.activity(f, d)[0])

    def vanish_on(self, word, **k):
        p = self.phone(vanish=(), known=("2207:330C", "18D1:D00D"), **k); real, left = p.run, [1]
        def run(cmd, env=None):
            r = real(cmd, env)
            if word in p.cmds[-1] and left: left.pop(); p.mode, p.writer = None, False
            return r
        self.use(patch.object(self.c, "_run", run)); self.use(patch.object(E, "GONE", .05)); return p

    def test_vanish_at_every_reboot_asks_for_power_and_goes_on(self):
        for word in ("reboot loader", "device_reset", "reboot bootloader"):
            with self.subTest(word):
                if os.path.exists(E.CFG["writer_uimage"]): os.remove(E.CFG["writer_uimage"])
                p = self.vanish_on(word); self.assertTrue(self.c.connect(), self.logs); self.assertEqual(p.replugged, 1); self.assertTrue(p.writer)

    def test_normal_reboot_does_not_ask(self):
        p = self.phone(vanish=(), known=("2207:330C", "18D1:D00D")); self.assertTrue(self.c.connect()); self.assertEqual(p.replugged, 0)

    def test_screens(self):
        for lost in (True, False): self.says(busy=True, preparing=True, stage="power", stage_at=1, lost=lost)
        self.says(lost=True); self.says(lost=True, problem="x")
        self.assertIn("전원을 뽑고", E.derive(None, dict(self.c.flags, prep_ok=True))["note"])

    def test_failure_with_no_device_shows_power_then_clears(self):
        self.vanish_on("enter_writer")
        with patch.object(self.c, "_until", side_effect=lambda t, s, real=self.c._until: real(t, min(s, .2))): self.assertFalse(self.c.connect())
        self.assertTrue(self.c.flags["lost"]); self.says(); self.c.seen(E.ANDROID); self.assertFalse(self.c.flags["lost"])

    def test_never_asks_to_cut_power_while_writing(self):
        self.phone().mode = None
        self.c._job(lambda: self.c._fail("x"), "flashing"); self.assertFalse(self.c.flags["lost"])


class Movement(Base):
    """기다리는 화면이 멈춘 것처럼 보이지 않게, 늘 움직이는 줄과 진행률이 있어야 한다."""
    def line(self, mode=None, **k):
        f = dict(self.c.flags, prep_ok=True, **k); return E.activity(f, E.derive(mode, f), now=100)

    def test_every_busy_screen_has_a_line(self):
        for stage in E.PREP:
            wait, text = self.line(busy=True, preparing=True, stage=stage, stage_at=30)
            self.assertEqual(wait, stage in ("power", "allow", "driver"), stage); self.assertIn("1분 10초 지남", text)
        for k in (dict(backing=True, stage="check"), dict(backing=True, stage="build"), dict(flashing=True), dict(restoring=True), dict(featuring=True), dict(rebooting=True), {}):
            self.assertFalse(self.line(E.LOADER, busy=True, stage_at=30, **k)[0], k)
        self.assertTrue(self.line()[0])                       # 단말기 연결을 기다림
        self.assertIsNone(self.line(E.LOADER, writer_up=True))  # 누를 단추가 있는 화면

    def test_time_left(self):
        self.assertIn("5분쯤 남음", self.line(E.LOADER, busy=True, backing=True, stage="dump1", pct=20.0, stage_at=25)[1])
        self.assertIn("1분 안에 끝남", self.line(E.LOADER, busy=True, backing=True, stage="dump1", pct=80.0, stage_at=40)[1])
        self.assertNotIn("남음", self.line(E.LOADER, busy=True, backing=True, stage="dump1", pct=0.5, stage_at=40)[1])

    def test_compare_reports_percent(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a")
            with open(p, "wb") as f: f.write(bytes(9 << 20))
            self.c._sha(p, 0); self.assertEqual(self.c.flags["pct"], 50); self.c._sha(p, 50); self.assertEqual(self.c.flags["pct"], 100)

    def test_build_names_each_step(self):
        self.c._stage("build"); seen = []
        for t in ("$ python.exe make_tool_backup.py a b", "  LineageOS 23.2 GSI 준비", "  vendor fstab 수정", "  super.img 만들기", "  super.img 확인 완료 (파티션마다 원본과 같음)"):
            self.c._progress("t", t); seen.append(self.c.flags["detail"][:7])
        self.assertEqual(seen, ["5단계 중 %d" % i for i in range(1, 6)])

    def test_flash_percent_does_not_change_data(self):
        import flash_lineage as F, io, contextlib
        blocks = [bytes([i]) * 512 * 4 for i in range(5)]; out = io.StringIO()
        with patch.object(F.time, "monotonic", side_effect=iter(range(0, 1000, 2))), contextlib.redirect_stdout(out):
            self.assertEqual(list(F._counted(iter(blocks), 20, 40)), blocks)
        got = [float(x.split("%")[0]) for x in out.getvalue().splitlines()]; self.assertEqual(got, [60, 70, 80, 90, 99])


class Build(Base):
    def go(self, build=0, gsi=True):
        f = self.c.fetch; ran = []
        os.makedirs(f.dir); open(f.path("gsi"), "wb").close(); f.state["gsi"]["state"] = "ok"
        img = os.path.join(E.WORK, "output", "lineageos-23.2-1")
        def run(cmd, env=None):
            ran.append(os.path.basename(cmd[0] if cmd[0] == E.BUILDER else cmd[1]))
            if "make_tool" in ran[-1]: os.makedirs(cmd[-1])
            else: self.assertEqual(env, {"PLF_HOME": E.WORK}); os.makedirs(img)
            return build
        with patch.object(self.c, "_run", run), patch.object(f, "verified", lambda *a: gsi), patch.object(E, "find_images", lambda: (img if os.path.isdir(img) and not build else "", False)): r = self.c.build()
        return r, ran

    def test_builds_and_cleans(self):
        r, ran = self.go(); self.assertTrue(r); self.assertEqual(ran, ["make_tool_backup.py", "offline_build.exe"]); self.assertTrue(E.CFG["install_out"]); self.assertFalse(os.path.exists(os.path.join(E.WORK, "backup")))

    def test_failure_is_told(self):
        self.assertFalse(self.go(build=1)[0]); self.assertIn("백업은 안전", self.c.flags["problem"])

    def test_bad_gsi_removed(self):
        r, ran = self.go(gsi=False); self.assertFalse(r); self.assertEqual(ran, []); self.assertFalse(os.path.exists(self.c.fetch.path("gsi")))


class Server(http.server.BaseHTTPRequestHandler):
    data, cut, ranges, html, seen = b"", 0, True, False, []
    def log_message(self, *a): pass
    def do_GET(self):
        S = Server; r = self.headers.get("Range"); S.seen.append((r, self.headers.get("User-Agent"))); at = int(r[6:-1]) if r and S.ranges else 0
        self.send_response(206 if at else 200); self.send_header("Content-Type", "text/html" if S.html else "application/zip")
        if at: self.send_header("Content-Range", "bytes %d-%d/%d" % (at, len(S.data) - 1, len(S.data)))
        self.send_header("Content-Length", str(len(S.data) - at)); self.end_headers(); body = S.data[at:]
        if S.cut: body, S.cut = body[:S.cut], 0
        self.wfile.write(body); self.close_connection = True


class Download(Base):
    def setUp(self):
        super().setUp(); b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            for n in ("adb.exe", "fastboot.exe", "AdbWinApi.dll", "big.bin"): z.writestr("platform-tools/" + n, os.urandom(300000))
            z.writestr("../evil.txt", "x")
        Server.data, Server.cut, Server.ranges, Server.html, Server.seen = b.getvalue(), 0, True, False, []
        s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server); threading.Thread(target=s.serve_forever, daemon=True).start(); self.addCleanup(s.server_close); self.addCleanup(s.shutdown)
        self.use(patch.dict(fetch.ITEMS["tools"], url="http://127.0.0.1:%d/x" % s.server_port, size=len(Server.data), digest=hashlib.sha1(Server.data).hexdigest()))
        self.f = self.c.fetch; self.f.state["gsi"]["state"] = "ok"; self.f.stop.wait = lambda s=0: self.f.stop.is_set()

    def go(self): self.f.start(); self.f.thread.join(10); return self.f.state["tools"]

    def test_download_resume_and_unpack(self):
        Server.cut = 700000; self.assertEqual(self.go()["state"], "ok", self.logs); self.assertEqual(len(Server.seen), 2); self.assertTrue(Server.seen[1][0].startswith("bytes=") and Server.seen[1][0] != "bytes=0-")
        self.assertTrue(os.path.exists(os.path.join(self.root, "platform-tools", "adb.exe"))); self.assertFalse(os.path.exists(os.path.join(self.root, "evil.txt"))); self.assertEqual({u for _, u in Server.seen}, {fetch.AGENT})

    def test_server_without_resume(self):
        Server.cut, Server.ranges = 700000, False; self.assertEqual(self.go()["state"], "ok", self.logs)

    def test_wrong_file_is_rejected(self):
        Server.data = Server.data[:-1] + b"?"; st = self.go(); self.assertEqual(st["state"], "bad"); self.assertIn("공식 파일과 다릅니다", st["problem"]); self.assertEqual(os.listdir(self.f.dir), [])

    def test_web_page_instead_of_file(self):
        Server.html = True; self.assertEqual(self.go()["state"], "bad")
        self.c.flags["prep_ok"] = False; self.assertEqual(E.derive(None, self.c.flags)["btn"][0], "이어서 받기"); Server.html = False; self.assertEqual(self.go()["state"], "ok")


class Screens(Base):
    def test_every_stage_has_a_page(self):
        f = self.c.flags; f["prep_ok"] = False; self.assertEqual(E.derive(None, f)["btn"][1], "fetch_start"); self.assertTrue(E.derive(None, f)["terms"])
        for s in E.PREP: self.assertEqual(E.derive(None, dict(f, busy=True, preparing=True, stage=s))["lab"], E.PREP[s][0])
        for s in ("dump1", "dump2", "check", "gsi", "build", None): self.assertEqual(len(E.derive(L, dict(f, busy=True, backing=True, stage=s, pct=50))["cards"]), 5)
        f["prep_ok"] = True; self.assertIn("디버깅", E.derive(E.BOOTED, f)["lab"]); self.assertEqual(E.derive(E.BOOTED, dict(f, finished=True))["btn"][1], "finish")

    def test_writer_rejects_other_firmware(self):
        with self.assertRaises(ValueError): build_writer.make_writer(bytes(4 << 20))

    def test_driver_helper_touches_only_our_codes(self):
        log, stop = os.path.join(self.root, "l"), os.path.join(self.root, "s"); done = []
        with patch.object(usb_driver, "status", lambda: [dict(code=c, ready=False) for c in usb_driver.ALLOWED]), patch.object(usb_driver, "ready", lambda c: False), patch.object(usb_driver, "install", done.append), patch.object(time, "sleep", lambda s: None):
            usb_driver.helper(log, stop, ["2207:330C", "046D:C31C"])
        self.assertEqual(done, ["2207:330C"])
        with self.assertRaises(OSError): usb_driver.one("046D:C31C")


if __name__ == "__main__":
    unittest.main()
