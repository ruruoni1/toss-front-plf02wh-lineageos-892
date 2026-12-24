# -*- coding: utf-8 -*-
"""지금 기기가 어떤 USB 모드인지 한국어로 알려준다.
사용법:
  python reader-892/whatmode.py          # 한 번 확인
  python reader-892/whatmode.py --watch   # 전원 뺐다 꽂을 때 실시간으로 바뀌는 상태 보기
필요: pip install pyusb libusb_package
"""
import sys, time
import usb.core, usb.util, libusb_package

# (VID, PID): (짧은 이름, 설명/다음에 할 일)
KNOWN = {
 (0x2207, 0x0006): ("평소 안드로이드 (adb 켜짐)",
                    "지금은 순정/설치된 OS가 켜진 상태입니다. 여기서 'adb shell reboot loader' 또는 'adb shell reboot bootloader'로 작업 모드에 들어갑니다."),
 (0x2207, 0x0007): ("LineageOS 완전 부팅됨",
                    "설치가 끝나 정상 부팅된 상태입니다(adb 디버깅 꺼짐). 설치 성공의 모습입니다."),
 (0x18d1, 0xd00d): ("fastboot 모드",
                    "writer 로더를 올릴 수 있는 상태입니다. 'enter_writer_rawboot.py'로 진행하세요."),
 (0x2207, 0x330c): ("로더 모드 (rockusb, 읽기/쓰기 창구)",
                    "백업/설치 스크립트를 쓸 수 있는 상태입니다. (순정 로더면 큰 영역 읽기 제한, writer 로더면 전체 가능)"),
 (0x2207, 0x330a): ("MaskROM 모드",
                    "부트롬 다운로드 모드입니다. 이 가이드의 기본 경로에서는 쓰지 않습니다."),
 (0x2207, 0x330b): ("MaskROM 모드",
                    "부트롬 다운로드 모드입니다. 이 가이드의 기본 경로에서는 쓰지 않습니다."),
}

def _pnp_ids():
    """윈도우 장치목록에서 2207/18d1 (VID,PID)들을 읽는다(드라이버 종류와 무관). 윈도우 전용."""
    import subprocess, re
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
             "Where-Object { $_.InstanceId -match 'VID_(2207|18D1)' } | "
             "ForEach-Object { $_.InstanceId }"],
            capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return []
    ids = []
    for m in re.finditer(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", out):
        ids.append((int(m.group(1), 16), int(m.group(2), 16)))
    return ids

def detect():
    be = libusb_package.get_libusb1_backend()
    # 1) libusb (빠름)
    for (vid, pid), info in KNOWN.items():
        if usb.core.find(idVendor=vid, idProduct=pid, backend=be) is not None:
            return (vid, pid), info
    for d in usb.core.find(find_all=True, backend=be):
        if d.idVendor in (0x2207, 0x18d1):
            return (d.idVendor, d.idProduct), ("알 수 없는 모드", "VID:PID = %04x:%04x" % (d.idVendor, d.idProduct))
    # 2) 윈도우 장치목록 (드라이버 교체 전에도 보임)
    for key in _pnp_ids():
        if key in KNOWN:
            return key, KNOWN[key]
        return key, ("알 수 없는 모드", "VID:PID = %04x:%04x" % key)
    return None, None

def line(key, info):
    if key is None:
        return "○ 기기가 PC에 안 보입니다. (전원/USB 케이블 확인, 또는 기기가 꺼짐)"
    vid, pid = key
    name, hint = info
    return "● 현재 모드: %s   [%04x:%04x]\n   → %s" % (name, vid, pid, hint)

def main():
    if "--watch" in sys.argv:
        print("실시간 감시 중... (전원을 뺐다 꽂아 보세요. 멈추려면 Ctrl+C)\n")
        last = "___"
        try:
            while True:
                key, info = detect()
                cur = line(key, info)
                if cur != last:
                    print(time.strftime("[%H:%M:%S] ") + cur + "\n")
                    last = cur
                time.sleep(0.3)
        except KeyboardInterrupt:
            print("\n감시 종료.")
    else:
        key, info = detect()
        print(line(key, info))

if __name__ == "__main__":
    main()
