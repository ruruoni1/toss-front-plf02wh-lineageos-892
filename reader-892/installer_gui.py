# -*- coding: utf-8 -*-
"""토스프론트 리니지OS 설치 도우미 (v1)

기기 USB 모드를 실시간 감지해, 지금 눌러야 할 버튼만 켜주는 마법사 GUI.
무거운 작업(백업/설치)은 reader-892 의 검증된 스크립트를 그대로 호출(subprocess)한다.

실행:   python reader-892/installer_gui.py
자가점검(GUI 없이):  python reader-892/installer_gui.py --selftest

주의: 실제 설치(플래시)는 되돌릴 수 없다. 이 프로그램도 반드시 '점검(드라이런)'을 먼저 돌리고,
      사용자가 창에서 '설치'를 직접 확인해야만 STAGE2B_CONFIRM=FLASH 로 실제 쓰기를 한다.
필요: pip install pyusb libusb_package  (+ Python 3, platform-tools(adb/fastboot))
"""
import os, sys, time, threading, subprocess, queue, glob, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from whatmode import detect, KNOWN          # 모드 감지 재사용

# ---- 설정(각자 환경에 맞게 자동탐색/수정) --------------------------------
def find_adb():
    for p in ([shutil.which("adb")] +
              glob.glob(r"C:\**\platform-tools\adb.exe", recursive=False) +
              glob.glob(os.path.join(HERE, "..", "**", "adb.exe"), recursive=True) +
              [r"D:\Toss\platform-tools-latest-windows\platform-tools\adb.exe"]):
        if p and os.path.exists(p):
            return p
    return "adb"

def find_fastboot(adb_path):
    cand = os.path.join(os.path.dirname(adb_path), "fastboot.exe")
    if os.path.exists(cand):
        return cand
    return shutil.which("fastboot") or "fastboot"

CFG = {
    "adb": find_adb(),
    "writer_uimage": os.path.join(HERE, "reader-892-writer.uImage"),
    "backup_dir": os.path.join(HERE, "..", "backup"),
    "install_out": "",   # tf-fw-tool 빌드 결과 폴더 (super.img 등이 있는 곳) — 점검에서 자동탐색
}
CFG["fastboot"] = find_fastboot(CFG["adb"])

STEPS = [("connect", "연결 확인"), ("backup", "순정 백업"),
         ("install", "설치"), ("firstboot", "첫 부팅")]

# ---- 엔진: subprocess 실행(로그 스트리밍) ---------------------------------
def run_stream(cmd, env_extra, log, proc_box=None, stop_event=None):
    env = dict(os.environ); env.update(env_extra or {})
    env["PYTHONUTF8"] = "1"; env["PYTHONIOENCODING"] = "utf-8"
    log(("t", "$ " + " ".join(os.path.basename(c) if os.path.sep in c else c for c in cmd)))
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             cwd=os.path.join(HERE, ".."), env=env, text=True,
                             encoding="utf-8", errors="replace", bufsize=1)
    except Exception as e:
        log(("y", "실행 실패: %s" % e)); return 1
    if proc_box is not None: proc_box["p"] = p
    stopped = False
    for line in p.stdout:
        if stop_event is not None and stop_event.is_set():
            stopped = True
            try: p.terminate()
            except Exception: pass
            log(("y", "사용자 요청으로 중단했습니다.")); break
        line = line.rstrip()
        if line:
            tag = "g" if any(k in line for k in ("OK", "완료", "통과", "일치")) else \
                  ("y" if any(k in line for k in ("실패", "FAIL", "오류", "불일치", "중단")) else "t")
            log((tag, line))
    p.wait()
    if proc_box is not None: proc_box["p"] = None
    if stopped: return 130
    log(("g" if p.returncode == 0 else "y", "(종료코드 %d)" % p.returncode))
    return p.returncode

def adb(*args):
    return [CFG["adb"]] + list(args)

def py(script, *args):
    return [sys.executable, os.path.join(HERE, script)] + list(args)

# ---- 준비물 점검 ----------------------------------------------------------
def prereq_check():
    res = []
    try:
        import usb.core, libusb_package  # noqa
        res.append((True, "pyusb/libusb 설치됨"))
    except Exception:
        res.append((False, "pyusb/libusb 없음 → pip install pyusb libusb_package"))
    res.append((os.path.exists(CFG["adb"]) or shutil.which("adb"), "adb 발견: %s" % CFG["adb"]))
    res.append((os.path.exists(CFG["writer_uimage"]),
                "writer 로더(reader-892-writer.uImage) %s" %
                ("있음" if os.path.exists(CFG["writer_uimage"]) else "없음 → build_writer.py 로 먼저 생성")))
    # 설치 이미지 자동탐색
    cands = glob.glob(os.path.join(HERE, "..", "**", "lineageos-23.2-*", "super.img"), recursive=True)
    if cands:
        CFG["install_out"] = os.path.dirname(cands[0])
    res.append((bool(cands), "설치 이미지 %s" % (CFG["install_out"] if cands else "없음 → tf-fw-tool 로 빌드 필요")))
    return res

# ---- 모드 → 단계/버튼 상태 ------------------------------------------------
def mode_key():
    key, info = detect()
    return key, info

def derive(mode, flags):
    """현재 모드와 진행 플래그로 (step, lamp, lab, sub, pill, todo, button) 결정."""
    off = mode is None
    vidpid = ("%04x:%04x" % mode) if mode else "—"
    is_android = mode == (0x2207, 0x0006)
    is_loader  = mode == (0x2207, 0x330c)
    is_fastboot= mode == (0x18d1, 0xd00d)
    is_booted  = mode == (0x2207, 0x0007)

    if flags.get("flashing"):
        return dict(step="install", lamp="#2f6bff", lab="리니지OS 설치 중", sub="쓰면서 되읽어 검증합니다 · 뽑지 마세요",
                    pill=vidpid, todo="설치 중입니다. 끝날 때까지 기다리세요.", btn=None)
    if flags.get("backing"):
        return dict(step="backup", lamp="#2f6bff", lab="순정 백업 진행 중", sub="끝날 때까지 USB를 뽑지 마세요",
                    pill=vidpid, todo="순정 전체를 저장·검증 중입니다. (약 10분)", btn=None)
    if flags.get("await_power"):
        return dict(step="install", lamp="#e8890c", lab="전원을 뽑았다 꽂아 주세요", sub="다시 켜지면 자동 감지합니다",
                    pill="대기", todo="🔌 전원선을 뽑고 5초 뒤 다시 꽂으세요. 사람이 하는 유일한 손작업입니다.", btn=None)
    if is_booted:
        return dict(step="firstboot", lamp="#17a34a", lab="설치 완료 🎉", sub="LineageOS 23.2 정상 부팅",
                    pill=vidpid, todo="축하합니다! Wi-Fi는 당분간 연결하지 마세요.", btn=("마침", "finish", True))
    if off:
        return dict(step="connect", lamp="#c3ccda", lab="기기가 연결되지 않았어요", sub="USB와 전원을 확인하세요",
                    pill="—", todo="기기를 켜고 USB로 연결하세요. 연결되면 자동 안내됩니다.", btn=None)
    if is_android:
        return dict(step="connect", lamp="#2f6bff", lab="평소 안드로이드 상태", sub="작업 모드로 들어갈 준비 완료",
                    pill=vidpid, todo="아래 버튼을 누르면 백업용 작업 모드로 전환합니다(기기 재시작).",
                    btn=("① 작업 모드로 들어가기", "enter_loader", True))
    if is_fastboot:
        return dict(step="connect", lamp="#2f6bff", lab="fastboot 모드", sub="로더를 올릴 수 있어요",
                    pill=vidpid, todo="아래 버튼을 누르면 writer 로더를 올립니다.",
                    btn=("writer 로더 올리기", "raw_boot", os.path.exists(CFG["writer_uimage"])))
    if is_loader:
        if not flags.get("backup_done"):
            return dict(step="backup", lamp="#2f6bff", lab="로더(작업 모드)", sub="순정 백업을 시작할 수 있어요",
                        pill=vidpid, todo="먼저 순정 전체를 백업합니다(복구 보장). 2번 저장해 해시로 검증.",
                        btn=("② 순정 백업 시작", "backup", True))
        return dict(step="install", lamp="#2f6bff", lab="로더(작업 모드)", sub="설치를 시작할 수 있어요",
                    pill=vidpid, todo="설치를 시작합니다. 먼저 '점검(드라이런)'으로 확인한 뒤 실제 설치합니다.",
                    btn=("③ 설치 시작", "install", bool(CFG["install_out"])))
    return dict(step="connect", lamp="#e8890c", lab="알 수 없는 상태", sub=vidpid, pill=vidpid,
                todo="예상치 못한 모드입니다. 비상 복구를 쓰거나 전원을 재투입하세요.", btn=None)

# =====================  여기부터 GUI (Tkinter)  ============================
def main():
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("토스프론트 리니지OS 설치 도우미 · PLF02WH(892)")
    root.geometry("780x620"); root.configure(bg="#dfe3ea")
    logq = queue.Queue()
    flags = {"backup_done": False, "backing": False, "flashing": False,
             "await_power": False, "busy": False}
    proc_box = {"p": None}
    stop_event = threading.Event()
    def log(item): logq.put(item)

    # ---- 레이아웃 ----
    win = tk.Frame(root, bg="#ffffff"); win.pack(fill="both", expand=True, padx=14, pady=14)
    tbar = tk.Frame(win, bg="#f4f6fa"); tbar.pack(fill="x")
    tk.Label(tbar, text="  ● ● ●", fg="#c7ccd4", bg="#f4f6fa").pack(side="left")
    tk.Label(tbar, text="토스프론트 리니지OS 설치 도우미  ·  PLF02WH(892)",
             bg="#f4f6fa", fg="#3a4453", font=("Malgun Gothic", 10, "bold")).pack(side="left", pady=8)
    tk.Label(tbar, text="v1", bg="#f4f6fa", fg="#9aa4b0").pack(side="right", padx=10)

    body = tk.Frame(win, bg="#ffffff"); body.pack(fill="both", expand=True)
    sidebar = tk.Frame(body, bg="#f7f9fc", width=170); sidebar.pack(side="left", fill="y")
    sidebar.pack_propagate(False)
    step_labels = {}
    for i, (k, name) in enumerate(STEPS):
        row = tk.Label(sidebar, text="%d  %s" % (i + 1, name), bg="#f7f9fc", fg="#8a94a1",
                       font=("Malgun Gothic", 10), anchor="w", padx=14, pady=9)
        row.pack(fill="x"); step_labels[k] = row

    mainp = tk.Frame(body, bg="#ffffff"); mainp.pack(side="left", fill="both", expand=True, padx=18, pady=16)
    status = tk.Frame(mainp, bg="#f6f8fc", highlightbackground="#e4e8ef", highlightthickness=1)
    status.pack(fill="x")
    lamp = tk.Canvas(status, width=18, height=18, bg="#f6f8fc", highlightthickness=0); lamp.pack(side="left", padx=12, pady=12)
    lampid = lamp.create_oval(2, 2, 16, 16, fill="#c3ccda", outline="")
    stxt = tk.Frame(status, bg="#f6f8fc"); stxt.pack(side="left", pady=8)
    lab = tk.Label(stxt, text="", bg="#f6f8fc", fg="#1b2330", font=("Malgun Gothic", 14, "bold"), anchor="w"); lab.pack(anchor="w")
    sub = tk.Label(stxt, text="", bg="#f6f8fc", fg="#6b7684", font=("Malgun Gothic", 9), anchor="w"); sub.pack(anchor="w")
    pill = tk.Label(status, text="—", bg="#eceff4", fg="#55606d", font=("Consolas", 9)); pill.pack(side="right", padx=12)

    todo = tk.Label(mainp, text="", bg="#ffffff", fg="#1b2330", font=("Malgun Gothic", 11),
                    justify="left", wraplength=520, anchor="w"); todo.pack(fill="x", pady=(14, 6))
    actionbtn = tk.Button(mainp, text="", font=("Malgun Gothic", 12, "bold"), bg="#2f6bff", fg="white",
                          relief="flat", padx=18, pady=10, state="disabled", cursor="hand2")
    actionbtn.pack(anchor="w", pady=6)
    bar = tk.ttk.Progressbar(mainp, length=520, mode="determinate") if hasattr(tk, "ttk") else None

    logbox = tk.Text(mainp, height=8, bg="#0f1622", fg="#cdd6e3", font=("Consolas", 9),
                     relief="flat", padx=8, pady=6); logbox.pack(fill="both", expand=True, pady=(12, 0))
    for t, c in [("t", "#9fb0c6"), ("g", "#7ee0a0"), ("y", "#f2c86b")]:
        logbox.tag_config(t, foreground=c)

    foot = tk.Frame(win, bg="#fafbfd"); foot.pack(fill="x")
    def do_recover():
        if messagebox.askyesno("비상 복구", "순정 백업으로 복원을 시작할까요?\n(로더 모드에서만 동작)"):
            stop_event.clear()
            threading.Thread(target=task_recover, daemon=True).start()

    def do_cancel():
        # 1) 작업 중이면 중단
        if flags["busy"]:
            if flags["flashing"] and not messagebox.askyesno(
                    "설치 중단 주의",
                    "설치(쓰기) 도중 중단하면 기기가 불완전 상태가 될 수 있습니다.\n"
                    "이후 '비상 복구'나 순정 백업으로 되돌릴 수 있습니다.\n\n그래도 중단할까요?"):
                return
            stop_event.set()
            p = proc_box.get("p")
            if p:
                try: p.terminate()
                except Exception: pass
            log(("y", "중단을 요청했습니다…")); return
        # 2) 전원 재투입 대기 취소
        if flags["await_power"]:
            flags["await_power"] = False
            log(("t", "대기를 취소했습니다.")); return
        # 3) 작업은 없지만 기기가 작업 모드면 정상으로 되돌리기
        mode = state_box["mode"]
        if mode == (0x18d1, 0xd00d):
            log(("t", "기기를 정상으로 되돌리는 중(fastboot reboot)…"))
            threading.Thread(target=lambda: run_stream([CFG["fastboot"], "reboot"], {}, log), daemon=True).start()
        elif mode == (0x2207, 0x330c):
            log(("t", "기기를 정상으로 되돌리는 중(로더 리셋)…"))
            threading.Thread(target=lambda: run_stream(py("device_reset.py"), {}, log), daemon=True).start()
        else:
            log(("t", "지금은 되돌릴 작업이 없습니다."))

    tk.Button(foot, text="🆘 비상 복구", command=do_recover, relief="flat", bg="#eef1f6").pack(side="left", padx=8, pady=8)
    cancelbtn = tk.Button(foot, text="취소", command=do_cancel, relief="flat",
                          bg="#fdecec", fg="#b53025", state="disabled")
    cancelbtn.pack(side="left", padx=4, pady=8)
    tk.Label(foot, text="인터넷 연결 금지 · 순정 백업이 복구를 보장", bg="#fafbfd", fg="#6b7684",
             font=("Malgun Gothic", 9)).pack(side="right", padx=10)

    # ---- 작업(스레드) ----
    def guard_busy():
        if flags["busy"]:
            log(("y", "다른 작업이 진행 중입니다.")); return False
        return True

    def task_enter_loader():
        if not guard_busy(): return
        flags["busy"] = True
        run_stream(adb("shell", "reboot", "bootloader"), {}, log)
        log(("t", "fastboot 전환 대기..."))
        flags["busy"] = False

    def task_raw_boot():
        if not guard_busy(): return
        flags["busy"] = True
        run_stream(py("enter_writer_rawboot.py", CFG["writer_uimage"]), {}, log)
        flags["busy"] = False

    def task_backup():
        if not guard_busy(): return
        stop_event.clear()
        flags["busy"] = flags["backing"] = True
        os.makedirs(CFG["backup_dir"], exist_ok=True)
        d1 = os.path.join(CFG["backup_dir"], "stock-dump1.img")
        d2 = os.path.join(CFG["backup_dir"], "stock-dump2.img")
        rc = run_stream(py("backup_full.py", d1), {}, log, proc_box, stop_event)
        if rc == 0:
            rc = run_stream(py("backup_full.py", d2), {}, log, proc_box, stop_event)
        if rc == 0:
            import hashlib
            def sha(p):
                h = hashlib.sha256()
                with open(p, "rb") as f:
                    for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
                return h.hexdigest()
            log(("t", "해시 비교 중..."))
            if sha(d1) == sha(d2):
                log(("g", "백업 2회 해시 일치 — 백업 신뢰 OK")); flags["backup_done"] = True
            else:
                log(("y", "백업 해시 불일치! 다시 시도하세요"))
        flags["backing"] = flags["busy"] = False

    def task_install():
        if not guard_busy(): return
        import tkinter.messagebox as mb
        log(("t", "설치 전 점검(드라이런)..."))
        flags["busy"] = True
        rc = run_stream(py("stage2b_flash.py", "--check"), {}, log)
        flags["busy"] = False
        if rc != 0:
            log(("y", "점검 실패 — 설치를 중단합니다")); return
        if not mb.askyesno("설치 확인",
                "점검을 통과했습니다.\n\n이제 실제 설치를 시작하면 기기 저장소에 쓰기가 되어 되돌릴 수 없습니다.\n"
                "(순정 백업으로 복구는 가능)\n\n설치를 시작할까요?"):
            log(("t", "설치 취소됨")); return
        stop_event.clear()
        flags["busy"] = flags["flashing"] = True
        rc = run_stream(py("stage2b_flash.py"), {"STAGE2B_CONFIRM": "FLASH"}, log, proc_box, stop_event)
        flags["flashing"] = False
        if rc == 0:
            log(("g", "설치 완료 — 재부팅합니다"))
            run_stream(py("device_reset.py"), {}, log)
            flags["await_power"] = True
            log(("y", "전원을 뽑았다 꽂으세요(첫 부팅은 5~15분, 끊지 마세요)"))
        flags["busy"] = False

    def task_recover():
        if not guard_busy(): return
        flags["busy"] = True
        log(("t", "비상 복구: 범위별 순정 복원 시도"))
        run_stream(py("stage2a_vbmeta_security.py", "restore"), {"STAGE2A_CONFIRM": "WRITE"}, log)
        flags["busy"] = False

    ACTIONS = {"enter_loader": task_enter_loader, "raw_boot": task_raw_boot,
               "backup": task_backup, "install": task_install, "finish": lambda: root.destroy()}

    CONFIRM_MSG = {
        "enter_loader": "작업 모드로 들어가면 기기가 재시작됩니다.\n(설치를 시작할 때만 누르세요)\n\n계속할까요?",
        "raw_boot": "writer 로더를 기기에 올립니다.\n\n계속할까요?",
    }
    def on_action():
        a = getattr(actionbtn, "_action", None)
        if a not in ACTIONS: return
        if a == "finish": ACTIONS[a](); return
        if a in CONFIRM_MSG and not messagebox.askyesno("확인", CONFIRM_MSG[a]):
            log(("t", "취소했습니다.")); return
        stop_event.clear()
        threading.Thread(target=ACTIONS[a], daemon=True).start()
    actionbtn.config(command=on_action)

    # ---- 모드 감시 스레드 ----
    state_box = {"mode": "___"}
    def poller():
        while True:
            try:
                key, _ = mode_key()
            except Exception:
                key = None
            # 전원 재투입 감지: await_power 중에 기기가 다시 뜨면 해제
            if flags["await_power"] and key is not None:
                flags["await_power"] = False
            logq.put(("__MODE__", key))
            time.sleep(0.4)
    threading.Thread(target=poller, daemon=True).start()

    # ---- UI 갱신 루프 ----
    def refresh_ui(mode):
        d = derive(mode, flags)
        lamp.itemconfig(lampid, fill=d["lamp"])
        lab.config(text=d["lab"]); sub.config(text=d["sub"]); pill.config(text=d["pill"])
        todo.config(text=d["todo"])
        for k, row in step_labels.items():
            if k == d["step"]: row.config(bg="#e9f0ff", fg="#1b2330", font=("Malgun Gothic", 10, "bold"))
            else: row.config(bg="#f7f9fc", fg="#8a94a1", font=("Malgun Gothic", 10))
        if d["btn"]:
            txt, act, en = d["btn"]
            actionbtn.config(text=txt, state=("normal" if (en and not flags["busy"]) else "disabled"))
            actionbtn._action = act
        else:
            actionbtn.config(text="자동 진행 중…" if flags["busy"] or flags["await_power"] else "대기 중",
                             state="disabled"); actionbtn._action = None
        # 취소/되돌리기 버튼
        if flags["busy"]:
            cancelbtn.config(text=("■ 설치 중단" if flags["flashing"] else "■ 중단"), state="normal")
        elif flags["await_power"]:
            cancelbtn.config(text="취소", state="normal")
        elif mode in ((0x18d1, 0xd00d), (0x2207, 0x330c)):
            cancelbtn.config(text="↩ 정상으로 되돌리기", state="normal")
        else:
            cancelbtn.config(text="취소", state="disabled")

    def pump():
        last_mode = state_box["mode"]
        while not logq.empty():
            item = logq.get()
            if item[0] == "__MODE__":
                state_box["mode"] = item[1]
            else:
                tag, txt = item
                logbox.insert("end", txt + "\n", tag); logbox.see("end")
        if state_box["mode"] != last_mode or True:
            refresh_ui(state_box["mode"])
        root.after(250, pump)

    log(("t", "설치 도우미 시작. 준비물 점검 중..."))
    for ok, msg in prereq_check():
        log(("g" if ok else "y", ("[OK] " if ok else "[필요] ") + msg))
    log(("t", "기기를 USB로 연결하세요."))
    pump()
    root.mainloop()


def selftest():
    print("=== 준비물 점검 ===")
    for ok, msg in prereq_check():
        print(("[OK] " if ok else "[필요] ") + msg)
    print("=== 현재 모드 감지 ===")
    key, info = mode_key()
    print("mode:", key, "-", (info[0] if info else "연결 안 됨"))
    print("=== derive 샘플 ===")
    for m in [None, (0x2207, 0x0006), (0x18d1, 0xd00d), (0x2207, 0x330c), (0x2207, 0x0007)]:
        d = derive(m, {"backup_done": False})
        print("  %-14s -> step=%s btn=%s" % (str(m), d["step"], d["btn"]))
    print("OK")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        main()
