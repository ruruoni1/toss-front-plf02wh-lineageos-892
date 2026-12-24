import subprocess, time, ctypes, os, shutil, hashlib
from ctypes import wintypes

user32 = ctypes.windll.user32
rk_dir = r"D:\Toss\RKDevTool_Release_v2.96_zh\RKDevTool_Release_v2.96"
out_img = os.path.join(rk_dir, "Output", "ExportImage.img")
log_file = os.path.join(rk_dir, "Log", "Log2026-12-21.txt")
backup_dir = r"D:\Toss\PLF02WH-892-local-backup"

BM_CLICK = 0x00F5
WM_SETTEXT = 0x000C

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
        res[user32.GetDlgCtrlID(h)] = h
        return True
    user32.EnumChildWindows(parent, EnumChildProc(cb), 0)
    return res

p = subprocess.Popen([os.path.join(rk_dir, "RKDevTool.exe")], cwd=rk_dir)
try:
    time.sleep(2.5)
    hwnd = user32.FindWindowW(None, "RKDevTool v2.96")
    ctrls = find_all_ctrls(hwnd)
    status = get_text(ctrls[1004])
    print("Status:", repr(status))
    if "LOADER" not in status:
        raise RuntimeError(f"Not in LOADER mode: {status}")

    h_start = ctrls[1035]
    h_count = ctrls[1039]
    h_export = ctrls[1033]
    h_reset = ctrls[1031]
    assert get_text(h_export) == "ExportImage"
    assert get_text(h_reset) == "ResetDevice"

    def export_part(label, start_hex, count_hex, save_name, timeout_s=30.0):
        if os.path.exists(out_img):
            os.remove(out_img)
        log_sz = os.path.getsize(log_file) if os.path.exists(log_file) else 0
        set_text(h_start, start_hex)
        set_text(h_count, count_hex)
        time.sleep(0.15)
        user32.SendMessageW(h_export, BM_CLICK, 0, 0)
        expected = int(count_hex, 16) * 512
        deadline = time.time() + timeout_s
        ok = False
        err = ""
        while time.time() < deadline:
            time.sleep(0.5)
            if os.path.exists(log_file) and os.path.getsize(log_file) > log_sz:
                with open(log_file, "r", encoding="utf-8", errors="replace") as lf:
                    lf.seek(log_sz)
                    added = lf.read().strip()
                if "ExportImageProc" in added or "Error:" in added:
                    err = added
                    break
            if os.path.exists(out_img):
                s1 = os.path.getsize(out_img)
                time.sleep(0.5)
                s2 = os.path.getsize(out_img)
                if s1 == s2 and s2 >= expected:
                    ok = True
                    break
        if ok:
            dst = os.path.join(backup_dir, save_name)
            shutil.copy2(out_img, dst)
            sha = hashlib.sha256(open(dst, "rb").read()).hexdigest()
            print(f"[OK]   {label:16s} ({expected} B) -> {save_name} sha256={sha}")
            return True
        else:
            print(f"[FAIL] {label:16s} -> {err or 'timeout'}")
            return False

    export_part("trust", "0x6000", "0x2000", "stock-trust-892.img", 25.0)
    export_part("vbmeta", "0xC000", "0x800", "stock-vbmeta-892.img", 15.0)
    export_part("prefix-32MiB", "0x0", "0x10000", "stock-prefix-32MiB-892.img", 45.0)
    export_part("boot-40MiB", "0xC800", "0x14000", "stock-boot-892.img", 45.0)

    # Reset device back to normal Android
    print("Clicking ResetDevice to return to normal Android...")
    user32.SendMessageW(h_reset, BM_CLICK, 0, 0)
    time.sleep(2.5)
finally:
    p.terminate()
    try:
        p.wait(timeout=5)
    except Exception:
        p.kill()
