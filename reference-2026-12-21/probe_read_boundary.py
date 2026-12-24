import subprocess, time, ctypes, os, shutil, hashlib
from ctypes import wintypes

user32 = ctypes.windll.user32
rk_dir = r"D:\Toss\RKDevTool_Release_v2.96_zh\RKDevTool_Release_v2.96"
out_img = os.path.join(rk_dir, "Output", "ExportImage.img")
log_file = os.path.join(rk_dir, "Log", "Log2026-12-21.txt")
backup_dir = r"D:\Toss\PLF02WH-892-local-backup"

BM_CLICK = 0x00F5
WM_SETTEXT = 0x000C
TCM_SETCURSEL = 0x130C
WM_NOTIFY = 0x004E

def get_text(h):
    buf = ctypes.create_unicode_buffer(4096)
    user32.GetWindowTextW(h, buf, 4096)
    return buf.value

def set_text(h, s):
    user32.SendMessageW(h, WM_SETTEXT, 0, ctypes.c_wchar_p(s))

def find_all_ctrls(parent):
    EnumChildProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    res = {}
    def cb(h, lp):
        cid = user32.GetDlgCtrlID(h)
        res[cid] = h
        return True
    user32.EnumChildWindows(parent, EnumChildProc(cb), 0)
    return res

def get_rect(h):
    r = wintypes.RECT()
    user32.GetWindowRect(h, ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)

p = subprocess.Popen([os.path.join(rk_dir, "RKDevTool.exe")], cwd=rk_dir)
try:
    time.sleep(2.5)
    hwnd = user32.FindWindowW(None, "RKDevTool v2.96")
    if not hwnd:
        raise RuntimeError("RKDevTool window not found")

    ctrls = find_all_ctrls(hwnd)
    status = get_text(ctrls[1004])
    print("Status:", repr(status))
    if "LOADER" not in status:
        raise RuntimeError(f"Not in LOADER mode: {status}")

    # Verify Start/Count controls
    h_start = ctrls[1035]
    h_count = ctrls[1039]
    h_export = ctrls[1033]
    h_lbl_start = ctrls[1042]
    h_lbl_count = ctrls[1043]
    print("Export btn text:", repr(get_text(h_export)))
    print("Start label rect:", get_rect(h_lbl_start), "Edit 1035 rect:", get_rect(h_start))
    print("Count label rect:", get_rect(h_lbl_count), "Edit 1039 rect:", get_rect(h_count))
    if get_text(h_export) != "ExportImage":
        raise RuntimeError("Control 1033 is not ExportImage!")

    def probe(label, start_hex, count_hex, save_name=None):
        # Remove previous output image so we can detect fresh write cleanly
        if os.path.exists(out_img):
            os.remove(out_img)
        log_size_before = os.path.getsize(log_file) if os.path.exists(log_file) else 0

        set_text(h_start, start_hex)
        set_text(h_count, count_hex)
        time.sleep(0.15)
        # Double-check text was set
        s_val = get_text(h_start)
        c_val = get_text(h_count)
        user32.SendMessageW(h_export, BM_CLICK, 0, 0)

        # Wait up to 20s for either file creation or log error
        ok = False
        err_msg = ""
        deadline = time.time() + 20.0
        while time.time() < deadline:
            time.sleep(0.4)
            # Check if log grew with Error
            if os.path.exists(log_file) and os.path.getsize(log_file) > log_size_before:
                with open(log_file, "r", encoding="utf-8", errors="replace") as lf:
                    lf.seek(log_size_before)
                    added = lf.read().strip()
                if "ExportImageProc" in added or "Error:" in added:
                    err_msg = added
                    break
            # Check if output file exists and stopped growing
            if os.path.exists(out_img):
                sz1 = os.path.getsize(out_img)
                time.sleep(0.5)
                sz2 = os.path.getsize(out_img)
                expected = int(count_hex, 16) * 512
                if sz1 == sz2 and sz2 >= expected:
                    ok = True
                    break

        if ok:
            data = open(out_img, "rb").read()
            sha = hashlib.sha256(data).hexdigest()[:16]
            magic = data[:16]
            print(f"[SUCCESS] {label:16s} Start={s_val} Count={c_val} -> {len(data)} bytes, sha256={sha}..., head={magic!r}")
            if save_name:
                dst = os.path.join(backup_dir, save_name)
                shutil.copy2(out_img, dst)
                print(f"          Saved to {dst}")
            return True
        else:
            print(f"[FAIL]    {label:16s} Start={s_val} Count={c_val} -> {err_msg or 'timeout/no output'}")
            return False

    # Probe key partition starts
    tests = [
        ("prefix-sanity", "0x0", "0x20", None),
        ("at-1MiB",       "0x800", "0x20", None),
        ("at-2MiB",       "0x1000", "0x20", None),
        ("at-4MiB",       "0x2000", "0x20", None),
        ("uboot-start",   "0x4000", "0x20", None),
        ("trust-start",   "0x6000", "0x20", None),
        ("misc-start",    "0x8000", "0x20", None),
        ("vbmeta-start",  "0xC000", "0x20", None),
        ("boot-start",    "0xC800", "0x20", None),
        ("recovery-start","0x20800", "0x20", None),
        ("super-start",   "0x1E5000", "0x20", None),
    ]
    results = {}
    for label, st, cnt, sv in tests:
        results[label] = probe(label, st, cnt, sv)

    # If uboot-start succeeded, also dump full uboot (4 MiB) and full 32 MiB prefix!
    if results.get("uboot-start"):
        probe("uboot-full", "0x4000", "0x2000", "stock-uboot-892.img")

finally:
    p.terminate()
    try:
        p.wait(timeout=5)
    except Exception:
        p.kill()
