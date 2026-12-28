#!/usr/bin/env python3
"""PLF02WH ab892 RAM reader(v3) 진입 검증/실행 — 기기 소유자 본인용, Windows.

소유자 본인 PLF02WH(ab892)의 순정 펌웨어 전체 백업을 위해, 오프라인으로 빌드한
reader-892-v3.uImage 를 Fastboot 를 거쳐 RAM 에서만 실행한다. eMMC 에 flash 하지 않고
MASKROM db 로도 쓰지 않는다. reader 의 패치 U-Boot 는 blk_dwrite/blk_derase 가 무력화돼
있어, RAM 에서 실행 중에도 eMMC 쓰기/소거가 물리적으로 차단된다(읽기만 가능).

기본값은 '검증만'. 실제 기기 부팅은 --execute 가 필요하고, misc BCB 는 쓰지 않는다
(adb reboot bootloader 로 휘발성 레지스터만 사용). 전체 읽기는 읽기전용 래퍼로만 수행한다.

    python enter_892_reader.py --verify
    python enter_892_reader.py --execute --serial <SERIAL>           # 소유자 승인 후
    python enter_892_reader.py --dump --serial <SERIAL> --rk <rkdeveloptool.exe>   # reader 모드에서 읽기전용 덤프
"""
import argparse
import hashlib
import subprocess
import sys
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
PT = Path("D:/Toss/platform-tools-latest-windows/platform-tools")
ADB = PT / "adb.exe"
FASTBOOT = PT / "fastboot.exe"
READER = HERE / "reader-892-v3.uImage"
READER_SHA = "ac3557d617240ca5dd75568565e50d0a83009fd4c619a10e49f8ef84ec14487a"

# reader 모드에서만 허용하는 읽기전용 Rockusb 명령.
# 주의: 'rd'(리셋/재부팅)는 제외한다 — 리셋하면 순정 OS가 부팅돼 eMMC를 자동 기록(ext4 저널·
# 부트카운터)하여 비트 단위 무결성이 깨진다. 백업 완료 후에는 리셋 대신 전원을 차단한다.
RK_READONLY = {"rl", "rfi", "ppt", "rci", "rcb"}  # 'rd'(reset) 의도적 제외
READER_PRODUCT = "PLF02 RAM backup"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def need(cond, msg):
    print(("  [ OK ] " if cond else "  [FAIL] ") + msg)
    if not cond:
        sys.exit(1)


def run(args, timeout=120):
    print("    $", " ".join(str(a) for a in args))
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=timeout)


def verify_inputs():
    print("[1] 입력 파일/도구 점검 (기기 변경 없음)")
    need(ADB.is_file(), f"adb.exe: {ADB}")
    need(FASTBOOT.is_file(), f"fastboot.exe: {FASTBOOT}")
    need(READER.is_file(), f"reader: {READER.name}")
    data = READER.read_bytes()
    h = sha(data)
    need(h == READER_SHA, f"reader SHA 고정값 일치 ({h[:16]}…)")
    import struct, zlib
    magic, hcrc, _, _, load, ep, dcrc = struct.unpack(">7I", data[:28])
    hh = bytearray(data[:64]); struct.pack_into(">I", hh, 4, 0)
    need(magic == 0x27051956, "uImage magic")
    need((data[28], data[29], data[30], data[31]) == (5, 22, 4, 0), "os/arch/type/comp")
    need((load, ep) == (0x06080000, 0x06080000), "load/ep 0x06080000")
    need(hcrc == zlib.crc32(bytes(hh)) & 0xffffffff, "헤더 CRC")
    need(dcrc == zlib.crc32(data[64:]) & 0xffffffff, "데이터 CRC")
    return h


def usb_product_of(serial):
    """Windows: fastboot/rockusb 열거 중인 기기의 USB Product 문자열을 PnP 로 조회(읽기 전용)."""
    ps = (r"Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match '%s' } "
          r"| Select-Object -ExpandProperty FriendlyName") % re.escape(serial)
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=30)
    return (r.stdout or "").strip()


def check_device():
    print("[2] 기기 연결 상태 (읽기 전용)")
    print("    adb:", run([ADB, "devices"]).stdout.strip().replace("\n", " | "))
    print("    fastboot:", (run([FASTBOOT, "devices"]).stdout.strip() or "(없음)"))


def execute(serial):
    print("[3] *** Fastboot 진입 + RAM boot (소유자 승인 하) — eMMC 쓰기 없음 ***")
    print("    reader v3: 패치 U-Boot 의 blk_dwrite/blk_derase 가 무력화돼 RAM 실행 중 쓰기 불가.")
    r = run([ADB, "-s", serial, "shell", "reboot", "bootloader"])
    print("    adb reboot bootloader rc=", r.returncode, (r.stderr or "").strip())
    print("    소유자가 재열거 확인 후 직접 실행 권장:")
    print(f"      {FASTBOOT} getvar version-bootloader")
    print(f"      {FASTBOOT} getvar max-download-size   # download 버퍼가 0x06080000~0x06186000 와 겹치지 않는지 확인")
    print(f"      {FASTBOOT} boot {READER}")
    print(f"    실행 성공 관측: USB Product 가 '{READER_PRODUCT}' 로 재열거(아래 --dump 가 게이트로 재확인)")


def dump(serial, rk, lba, count, name):
    """reader 모드에서만, 읽기전용 명령으로만 덤프. USB product 게이트 통과 필수."""
    rk = Path(rk)
    need(rk.is_file(), f"rkdeveloptool: {rk}")
    prod = usb_product_of(serial)
    print(f"[게이트] USB Product = {prod!r}")
    need(READER_PRODUCT in prod, f"reader 모드('{READER_PRODUCT}') 확인 — 순정 Loader 에는 덤프 금지")
    argv = ["rl", str(lba), str(count), str((HERE / name))]
    need(argv[0] in RK_READONLY, f"읽기전용 명령만 허용: {argv[0]}")
    out = HERE / name
    need(not out.exists(), f"출력 파일 미존재: {name}")
    r = subprocess.run([str(rk), *argv], capture_output=True, timeout=600)
    need(r.returncode == 0, f"rl 실행 rc={r.returncode}")
    print(f"    덤프 저장: {out}  ({out.stat().st_size} B)")
    print("    [중요] 백업 완료 후: 'rd'(리셋) 금지. 리셋하면 순정 OS 부팅으로 eMMC가 기록된다.")
    print("           전원을 차단(또는 MASKROM 진입)해 비트 단위 순정 상태를 유지할 것.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--serial")
    ap.add_argument("--rk", help="rkdeveloptool.exe 경로 (--dump 필수)")
    ap.add_argument("--lba", type=int, default=0)
    ap.add_argument("--count", type=int, default=64)
    ap.add_argument("--name", default="dump.img")
    a = ap.parse_args()
    h = verify_inputs()
    check_device()
    if a.execute:
        need(bool(a.serial), "--execute 에는 --serial 필요")
        execute(a.serial)
    elif a.dump:
        need(bool(a.serial and a.rk), "--dump 에는 --serial 과 --rk 필요")
        dump(a.serial, a.rk, a.lba, a.count, a.name)
    else:
        print("\n[검증 완료] 기기 쓰기/boot 없음. reader SHA:", h)


if __name__ == "__main__":
    main()
