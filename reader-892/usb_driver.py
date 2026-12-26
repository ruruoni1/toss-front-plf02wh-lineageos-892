"""토스 프론트(코드 2207:330C, 18D1:D00D)에만 윈도우 기본 WinUSB 드라이버를 지정한다.

    python usb_driver.py status            지금 상태만 읽는다

설치 도우미가 helper 를 관리자 권한으로 부른다. 위 두 코드가 아닌 장치는 절대 바꾸지 않는다.
"""
import ctypes as C, os, sys, winreg
from ctypes import wintypes as W

ALLOWED = ("2207:330C", "18D1:D00D")
HWID = r"USB\Class_ff&SubClass_42&Prot_01"     # winusb.inf 의 'ADB Device' 항목
USBDEVICE = "{88BAE032-5A81-49F0-BC3D-A4FF138216D6}"   # winusb.inf 의 장치 종류
INF = os.path.join(os.environ["windir"], "INF", "winusb.inf")
PTR = C.sizeof(C.c_void_p)


class GUID(C.Structure): _fields_ = [("a", W.DWORD), ("b", W.WORD), ("c", W.WORD), ("d", C.c_ubyte * 8)]
class DevInfo(C.Structure): _fields_ = [("cb", W.DWORD), ("guid", GUID), ("inst", W.DWORD), ("res", C.c_size_t)]
class Params(C.Structure):
    _fields_ = [("cb", W.DWORD), ("Flags", W.DWORD), ("FlagsEx", W.DWORD), ("hwnd", W.HWND), ("h", C.c_void_p),
                ("ctx", C.c_void_p), ("queue", C.c_void_p), ("res", C.c_size_t), ("reserved", W.DWORD), ("path", W.WCHAR * 260)]
class DrvInfo(C.Structure):
    _fields_ = [("cb", W.DWORD), ("type", W.DWORD), ("res", C.c_size_t), ("desc", W.WCHAR * 256), ("mfg", W.WCHAR * 256),
                ("prov", W.WCHAR * 256), ("date", W.FILETIME), ("ver", C.c_ulonglong)]
class Detail(C.Structure):
    _fields_ = [("cb", W.DWORD), ("date", W.FILETIME), ("off", W.DWORD), ("len", W.DWORD), ("res", C.c_size_t),
                ("sect", W.WCHAR * 256), ("inf", W.WCHAR * 260), ("desc", W.WCHAR * 256), ("hwid", W.WCHAR * 2048)]


S = C.WinDLL("setupapi", use_last_error=True)
N = C.WinDLL("newdev", use_last_error=True)
S.SetupDiGetClassDevsW.restype = S.SetupDiCreateDeviceInfoList.restype = C.c_void_p
S.SetupDiGetClassDevsW.argtypes = [C.c_void_p, W.LPCWSTR, W.HWND, W.DWORD]
V, P = C.c_void_p, C.POINTER
S.SetupDiEnumDeviceInfo.argtypes = [V, W.DWORD, P(DevInfo)]
S.SetupDiGetDeviceInstanceIdW.argtypes = [V, P(DevInfo), W.LPWSTR, W.DWORD, V]
S.SetupDiGetDeviceRegistryPropertyW.argtypes = [V, P(DevInfo), W.DWORD, V, V, W.DWORD, V]
S.SetupDiSetDeviceRegistryPropertyW.argtypes = [V, P(DevInfo), W.DWORD, V, W.DWORD]
S.SetupDiGetDeviceInstallParamsW.argtypes = S.SetupDiSetDeviceInstallParamsW.argtypes = [V, P(DevInfo), P(Params)]
S.SetupDiBuildDriverInfoList.argtypes = [V, P(DevInfo), W.DWORD]
S.SetupDiEnumDriverInfoW.argtypes = [V, P(DevInfo), W.DWORD, W.DWORD, P(DrvInfo)]
S.SetupDiGetDriverInfoDetailW.argtypes = [V, P(DevInfo), P(DrvInfo), P(Detail), W.DWORD, V]
S.SetupDiSetSelectedDriverW.argtypes = [V, P(DevInfo), P(DrvInfo)]
S.SetupDiDestroyDeviceInfoList.argtypes = [V]
N.DiInstallDevice.argtypes = [W.HWND, V, P(DevInfo), P(DrvInfo), W.DWORD, P(W.BOOL)]


def ok(result, what):
    if not result:
        raise OSError(f"{what} 실패: {C.FormatError(C.get_last_error()).strip()} ({C.get_last_error() & 0xffffffff:#x})")


def prop(h, d, code):
    b = C.create_unicode_buffer(1024)
    return b.value if S.SetupDiGetDeviceRegistryPropertyW(h, C.byref(d), code, None, b, 2048, None) else ""


def devices():
    """연결된 단말기 장치만. (핸들, [(코드, 인스턴스, DevInfo)])"""
    h = S.SetupDiGetClassDevsW(None, "USB", None, 0x2 | 0x4)   # 지금 연결된 것만, 모든 종류
    ok(h not in (None, C.c_void_p(-1).value), "장치 목록 읽기")
    found, i = [], 0
    while True:
        d = DevInfo(); d.cb = C.sizeof(d)
        if not S.SetupDiEnumDeviceInfo(h, i, C.byref(d)): break
        i += 1
        b = C.create_unicode_buffer(400); S.SetupDiGetDeviceInstanceIdW(h, C.byref(d), b, 400, None)
        part = b.value.upper().split("\\")
        for code in ALLOWED:
            if len(part) > 1 and part[1] == "VID_%s&PID_%s" % tuple(code.split(":")): found.append((code, b.value, d))
    return h, found


def guids(inst):
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SYSTEM\CurrentControlSet\Enum\{inst}\Device Parameters") as k:
            return list(winreg.QueryValueEx(k, "DeviceInterfaceGUIDs")[0])
    except OSError: return []


def status():
    h, found = devices()
    out = [dict(code=c, name=prop(h, d, 0), service=prop(h, d, 4), guids=guids(i), ready=prop(h, d, 4).lower() == "winusb" and bool(guids(i))) for c, i, d in found]
    S.SetupDiDestroyDeviceInfoList(h)
    return out


def choose(h, d):
    p = Params(); p.cb = C.sizeof(p); ok(S.SetupDiGetDeviceInstallParamsW(h, C.byref(d), C.byref(p)), "설치 정보 읽기")
    p.Flags |= 0x10000; p.FlagsEx |= 0x800; p.path = INF       # winusb.inf 한 파일만, 숨은 항목 포함
    ok(S.SetupDiSetDeviceInstallParamsW(h, C.byref(d), C.byref(p)), "드라이버 위치 지정")
    ok(S.SetupDiBuildDriverInfoList(h, C.byref(d), 1), "드라이버 목록 만들기")
    i, seen = 0, []
    while True:
        r = DrvInfo(); r.cb = C.sizeof(r)
        if not S.SetupDiEnumDriverInfoW(h, C.byref(d), 1, i, C.byref(r)): break
        i += 1
        t = Detail(); t.cb = (Detail.hwid.offset + 2 + PTR - 1) // PTR * PTR
        S.SetupDiGetDriverInfoDetailW(h, C.byref(d), C.byref(r), C.byref(t), C.sizeof(t), None)
        ids = C.wstring_at(C.addressof(t) + Detail.hwid.offset, 2000).split("\0")
        seen.append((r.desc, r.prov, t.inf, [x for x in ids if x][:2]))
        if any(x.lower() == HWID.lower() for x in ids) and os.path.basename(t.inf).lower() == "winusb.inf":
            return r, seen
    raise OSError(f"윈도우 기본 드라이버를 찾지 못했습니다: {seen}")


def ready(code):
    """연결된 장치가 한 대이고 드라이버까지 준비됐는지."""
    found = [x for x in status() if x["code"] == code.upper()]
    return len(found) == 1 and found[0]["ready"]


def known(code):
    """전에 이 PC 에서 드라이버를 준비한 적이 있는지(지금 연결되어 있지 않아도 됨)."""
    base = r"SYSTEM\CurrentControlSet\Enum\USB\VID_%s&PID_%s" % tuple(code.split(":"))
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
            for i in range(winreg.QueryInfoKey(k)[0]):
                name = winreg.EnumKey(k, i)
                with winreg.OpenKey(k, name) as d:
                    if winreg.QueryValueEx(d, "Service")[0].lower() == "winusb" and guids(base.split("Enum\\")[1] + "\\" + name): return True
    except OSError: pass
    return False


def present():
    """지금 연결된 2207/18D1 장치의 (VID, PID). 드라이버가 없어도 보인다."""
    h = S.SetupDiGetClassDevsW(None, "USB", None, 0x2 | 0x4)
    out, i = [], 0
    while True:
        d = DevInfo(); d.cb = C.sizeof(d)
        if not S.SetupDiEnumDeviceInfo(h, i, C.byref(d)): break
        i += 1
        b = C.create_unicode_buffer(400); S.SetupDiGetDeviceInstanceIdW(h, C.byref(d), b, 400, None)
        t = b.value.upper().split("\\")[1] if "\\" in b.value else ""
        if t[:8] in ("VID_2207", "VID_18D1") and len(t) == 17: out.append((int(t[4:8], 16), int(t[13:17], 16)))
    S.SetupDiDestroyDeviceInfoList(h)
    return out


def one(code):
    code = code.upper()
    if code not in ALLOWED: raise OSError("토스 프론트 코드가 아니어서 바꾸지 않습니다")
    h, found = devices(); found = [x for x in found if x[0] == code]
    if len(found) != 1: raise OSError(f"{code} 단말기가 한 대만 연결되어 있어야 합니다 (지금 {len(found)}대). 바꾸지 않습니다")
    return h, found[0][1], found[0][2]


def set_class(h, d, guid):
    b = C.create_unicode_buffer(guid) if guid else None
    ok(S.SetupDiSetDeviceRegistryPropertyW(h, C.byref(d), 8, b, C.sizeof(b) if b else 0), "장치 종류 지정")


def install(code):
    """관리자 권한에서만. 연결된 그 단말기 한 대의 드라이버만 바꾼다."""
    if not C.windll.shell32.IsUserAnAdmin(): raise OSError("관리자 권한이 필요합니다")
    h, _, d = one(code)
    before = prop(h, d, 8)
    changed = before.upper() != USBDEVICE.upper()
    if changed:          # 드라이버가 없거나 다른 종류로 등록된 PC: 윈도우 '직접 선택'처럼 종류부터 맞춘다
        set_class(h, d, USBDEVICE); S.SetupDiDestroyDeviceInfoList(h); h, _, d = one(code)
    try:
        r, _ = choose(h, d)
        ok(S.SetupDiSetSelectedDriverW(h, C.byref(d), C.byref(r)), "드라이버 고르기")
        reboot = W.BOOL(); ok(N.DiInstallDevice(None, h, C.byref(d), C.byref(r), 0, C.byref(reboot)), "드라이버 설치")
    except Exception:
        if changed:
            try: set_class(h, d, before)
            except OSError: pass
        raise
    finally: S.SetupDiDestroyDeviceInfoList(h)


def helper(log, stop, codes):
    """허용 창 한 번으로 필요한 장치를 차례로 준비한다. 장치가 나타나기를 기다리다 stop 파일이 생기면 끝낸다."""
    import time
    left, end = [c for c in codes if c in ALLOWED], time.time() + 1500
    with open(log, "a", encoding="utf-8", buffering=1) as f:
        try:
            f.write("[시작]\n")
            while left and time.time() < end and not os.path.exists(stop):
                here = {x["code"] for x in status()}
                for code in [c for c in left if c in here]:
                    if not ready(code): time.sleep(1); install(code)
                    left.remove(code); f.write("[완료] %s\n" % code)
                time.sleep(0.5)
        except Exception as e: f.write("[실패] %s\n" % e)


def start_helper(log, stop, codes, command):
    """윈도우 허용 창을 띄운다. 사용자가 '아니요'를 누르면 False."""
    import subprocess
    args = subprocess.list2cmdline(list(command[1:]) + ["helper", log, stop] + list(codes))
    shell = C.WinDLL("shell32"); shell.ShellExecuteW.restype = C.c_void_p
    shell.ShellExecuteW.argtypes = [W.HWND, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_int]
    return (shell.ShellExecuteW(None, "runas", command[0], args, None, 0) or 0) > 32


if __name__ == "__main__":
    a = sys.argv[1:] or ["status"]
    if a[0] == "status": print(status(), {c: known(c) for c in ALLOWED})
    elif a[0] == "helper" and len(a) >= 4: helper(a[1], a[2], a[3:])
    else: raise SystemExit(__doc__)
