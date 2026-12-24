#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stage 2a (자가서명 vbmeta + security=0 결정적 테스트) — 순정 LOADER + pyusb rockusb.

목적: "unlocked 상태(security=0)에서 자가서명 vbmeta(키 불일치)면 AVB auto-lock 이
      걸리지 않아 재잠금되지 않는다"(U-Boot 정적분석 7.44)를 실기로 확정.

★ 안전 설계 (stage1_security_loader.py 와 동일 사상):
  - security 범위 [8192,16384) 와 vbmeta 범위 [49152,51200) '만' 읽고/쓴다.
    그 밖의 LBA 는 guard() 가 무조건 거부(SystemExit). 두 범위에 걸치는 접근도 거부.
    (순정 Loader 는 바이너리 가드가 없으므로 이 호스트 가드가 유일한 보호선.)
  - super/boot/GPT/idbloader/uboot/trust/misc/dtbo 등은 절대 접촉하지 않는다.
  - apply / restore 는 환경변수 STAGE2A_CONFIRM=WRITE 가 있어야만 쓴다.
  - 모든 쓰기 직후 같은 범위를 read-back 해 기대 sha 와 대조(불일치면 즉시 중단).
  - 부팅/리셋/리부트 명령은 보내지 않는다.

복구: 테스트 부팅이 실패(벽돌)해도 892 U-Boot 는 "Boot failed, fall back to
      rockusb/fastboot"(7.44) → LOADER(2207:330C) 재진입 → 이 스크립트 restore 로 원복.

사용:
  python stage2a_vbmeta_security.py selftest    # 기기 없이 가드 자가시험
  python stage2a_vbmeta_security.py verify       # (Loader) security/vbmeta sha 대조(읽기전용)
  STAGE2A_CONFIRM=WRITE python stage2a_vbmeta_security.py apply    # 자가서명 vbmeta + security=0
  STAGE2A_CONFIRM=WRITE python stage2a_vbmeta_security.py restore  # 순정 vbmeta + 순정 security 원복
"""
import sys, struct, time, hashlib, os

VID, PID = 0x2207, 0x330c
SECSZ = 512
RD_CHUNK = 2048                  # 1 MiB
WR_CHUNK = 1024                  # 512 KiB
RETRY = 6

# 파티션 범위 (GPT 실측)
SEC_START, SEC_COUNT = 8192, 8192         # security 4 MiB  [8192,16384)
VBM_START, VBM_COUNT = 49152, 2048        # vbmeta   1 MiB  [49152,51200)
RANGES = [(SEC_START, SEC_START + SEC_COUNT), (VBM_START, VBM_START + VBM_COUNT)]

# 파일 + 기대 sha
SELF_VBM  = r"D:\Toss\tf-work\output\lineageos-18.1-20261223-230023\vbmeta.img"
SELF_VBM_SHA = "3a9a9bb5b3070b089ac63f36296d2c34f704c75784bb20b01c17206124c32f29"   # flags=1
STOCK_VBM = r"D:\Toss\tf-work\backup\20261221-000000-stock892\vbmeta_stock_49152.img"
STOCK_VBM_SHA = "d70b3c099507c4bb9b9eace558e24e24c60f03f1e70ed7bce2a1d1536f705777"  # flags=0
STOCK_SEC = r"D:\Toss\tf-work\backup\20261221-000000-stock892\security.img"
STOCK_SEC_SHA = "c919e73aa44a113f91a7b09735c24ca569bd40f1d8791056344d6003b9144fb7"
ZERO_SEC_SHA = hashlib.sha256(b"\x00" * (SEC_COUNT * SECSZ)).hexdigest()


def guard(lba, sectors):
    if sectors <= 0:
        raise SystemExit("GUARD: sectors<=0 (%r)" % sectors)
    for lo, hi in RANGES:
        if lba >= lo and lba + sectors <= hi:
            return
    raise SystemExit(
        "GUARD 위반: [%d,%d) 는 허용 범위 %s 안에 온전히 들어가지 않음 — 거부"
        % (lba, lba + sectors, RANGES))


# ---- 기기 접속 (stage1 과 동일) ---------------------------------------------
_dev = _epo = _epi = None
_tag = [1]

def open_dev():
    global _dev, _epo, _epi
    import usb.core, usb.util, libusb_package
    be = libusb_package.get_libusb1_backend()
    _dev = usb.core.find(idVendor=VID, idProduct=PID, backend=be)
    if _dev is None:
        raise SystemExit("2207:330c 없음 — 기기가 LOADER 모드인지 확인 "
                         "(adb shell reboot loader 후, 드라이버 WinUSB)")
    try: _dev.set_configuration()
    except Exception: pass
    cfg = _dev.get_active_configuration(); intf = cfg[(0, 0)]
    _epo = usb.util.find_descriptor(intf, custom_match=lambda e: e.bEndpointAddress & 0x80 == 0)
    _epi = usb.util.find_descriptor(intf, custom_match=lambda e: e.bEndpointAddress & 0x80)
    if _epo is None or _epi is None:
        raise SystemExit("벌크 엔드포인트를 찾지 못함")
    try: usb.util.claim_interface(_dev, intf.bInterfaceNumber)
    except Exception: pass


def _cbw(flags, opcode, lba, sectors):
    cbw = bytearray(31); cbw[0:4] = b'USBC'
    _tag[0] = (_tag[0] + 1) & 0xffffffff
    struct.pack_into('<I', cbw, 4, _tag[0])
    struct.pack_into('<I', cbw, 8, sectors * SECSZ)
    cbw[12] = flags; cbw[13] = 0; cbw[14] = 0x0a; cbw[15] = opcode; cbw[16] = 0
    struct.pack_into('>I', cbw, 17, lba)
    cbw[21] = 0
    struct.pack_into('>H', cbw, 22, sectors)
    return bytes(cbw)

def _csw():
    csw = bytes(_dev.read(_epi.bEndpointAddress, 13, timeout=8000))
    if len(csw) < 13 or csw[0:4] != b'USBS' or csw[12] != 0:
        raise RuntimeError("CSW status=%r" % (csw[12] if len(csw) >= 13 else csw))

def _read(lba, sectors):
    guard(lba, sectors)
    _dev.write(_epo.bEndpointAddress, _cbw(0x80, 0x14, lba, sectors), timeout=8000)
    need = sectors * SECSZ; data = b''
    while len(data) < need:
        data += bytes(_dev.read(_epi.bEndpointAddress, need - len(data), timeout=15000))
    _csw()
    return data

def _write(lba, data):
    sectors = len(data) // SECSZ
    if len(data) % SECSZ: raise SystemExit("데이터가 섹터 배수가 아님")
    guard(lba, sectors)
    _dev.write(_epo.bEndpointAddress, _cbw(0x00, 0x15, lba, sectors), timeout=8000)
    off = 0
    while off < len(data):
        off += _dev.write(_epo.bEndpointAddress, data[off:], timeout=15000)
    _csw()

def _retry(fn, *a):
    last = None
    for i in range(RETRY):
        try: return fn(*a)
        except SystemExit: raise
        except Exception as e:
            last = e
            for ep in (_epi, _epo):
                try: ep.clear_halt()
                except Exception: pass
            time.sleep(0.5 * (i + 1))
    raise RuntimeError("실패: %s" % last)


def read_range(start, count):
    buf = b''; lba = start; end = start + count
    while lba < end:
        n = min(RD_CHUNK, end - lba)
        buf += _retry(_read, lba, n); lba += n
    assert len(buf) == count * SECSZ, len(buf)
    return buf

def write_range(start, count, buf):
    assert len(buf) == count * SECSZ, "쓰기 크기 불일치"
    off = 0
    while off < len(buf):
        n = min(WR_CHUNK * SECSZ, len(buf) - off)
        _retry(_write, start + off // SECSZ, buf[off:off + n]); off += n

def sha(b): return hashlib.sha256(b).hexdigest()

def _load(path, want_sha, count, label, want_flags=None):
    with open(path, "rb") as f: d = f.read()
    if len(d) != count * SECSZ:
        raise SystemExit("%s 크기 불일치 (%d != %d)" % (label, len(d), count * SECSZ))
    if sha(d) != want_sha:
        raise SystemExit("%s sha 불일치 — 중단" % label)
    if want_flags is not None:
        if d[:4] != b'AVB0' or struct.unpack_from('>I', d, 120)[0] != want_flags:
            raise SystemExit("%s AVB0/flags 불일치 — 중단" % label)
    return d

def _ident_vbm(s):
    return {SELF_VBM_SHA: "자가서명(flags=1)", STOCK_VBM_SHA: "순정(flags=0)"}.get(s, "미상")

def _ident_sec(s):
    return {STOCK_SEC_SHA: "순정", ZERO_SEC_SHA: "전부0(unlocked 창)"}.get(s, "미상(기기 자가생성?)")


# ---- 서브커맨드 --------------------------------------------------------------
def cmd_selftest():
    print("[selftest] 허용 범위: security[%d,%d) vbmeta[%d,%d)"
          % (SEC_START, SEC_START + SEC_COUNT, VBM_START, VBM_START + VBM_COUNT))
    cases = [
        (SEC_START, SEC_COUNT, False), (SEC_START, 1, False),
        (VBM_START, VBM_COUNT, False), (VBM_START, 1, False), (VBM_START + VBM_COUNT - 1, 1, False),
        (SEC_START - 1, 1, True), (SEC_START + SEC_COUNT - 1, 2, True),
        (VBM_START - 1, 1, True), (VBM_START + VBM_COUNT - 1, 2, True),
        (16384, 8192, True),            # uboot/trust
        (0, 34, True),                  # GPT
        (1986560, 8192, True),          # super
        (VBM_START, 0, True),           # count 0
        (SEC_START, SEC_COUNT + 1, True),  # security 넘침
    ]
    ok = bad = 0
    for lba, n, should_fail in cases:
        try: guard(lba, n); res = "허용"
        except SystemExit: res = "거부"
        exp = "거부" if should_fail else "허용"
        mark = "OK" if res == exp else "FAIL"
        ok += res == exp; bad += res != exp
        print("  [%s] guard(%d,%d) -> %s (기대 %s)" % (mark, lba, n, res, exp))
    print("[selftest] %d OK / %d FAIL" % (ok, bad))
    sys.exit(1 if bad else 0)

def _require_confirm(what):
    if os.environ.get("STAGE2A_CONFIRM") != "WRITE":
        raise SystemExit("쓰기 게이트: STAGE2A_CONFIRM=WRITE 가 없어 '%s' 를 거부합니다." % what)

def cmd_verify():
    open_dev()
    sv = sha(read_range(VBM_START, VBM_COUNT))
    ss = sha(read_range(SEC_START, SEC_COUNT))
    print("vbmeta   sha=%s  -> %s" % (sv, _ident_vbm(sv)))
    print("security sha=%s  -> %s" % (ss, _ident_sec(ss)))

def cmd_apply():
    _require_confirm("apply")
    vbm = _load(SELF_VBM, SELF_VBM_SHA, VBM_COUNT, "자가서명 vbmeta", want_flags=1)
    open_dev()
    print("쓰기 전: vbmeta=%s security=%s"
          % (_ident_vbm(sha(read_range(VBM_START, VBM_COUNT))),
             _ident_sec(sha(read_range(SEC_START, SEC_COUNT)))))
    print(">>> 자가서명 vbmeta 기록 (LBA %d, 1 MiB)" % VBM_START)
    write_range(VBM_START, VBM_COUNT, vbm)
    b = sha(read_range(VBM_START, VBM_COUNT))
    if b != SELF_VBM_SHA: raise SystemExit("vbmeta read-back 불일치 %s — 중단" % b)
    print("  vbmeta read-back 일치(%s, 자가서명 flags=1)" % b)
    print(">>> security=0 기록 (LBA %d, 4 MiB)" % SEC_START)
    write_range(SEC_START, SEC_COUNT, b"\x00" * (SEC_COUNT * SECSZ))
    b = sha(read_range(SEC_START, SEC_COUNT))
    if b != ZERO_SEC_SHA: raise SystemExit("security read-back 불일치 %s — 중단" % b)
    print("  security read-back 전부0 확인(%s)" % b)
    print("apply 완료. 이제 전원 재투입으로 '일반 부팅'(네트워크 금지) 후 상태 관측.")

def cmd_restore():
    _require_confirm("restore")
    vbm = _load(STOCK_VBM, STOCK_VBM_SHA, VBM_COUNT, "순정 vbmeta", want_flags=0)
    sec = _load(STOCK_SEC, STOCK_SEC_SHA, SEC_COUNT, "순정 security")
    open_dev()
    print("복원 전: vbmeta=%s security=%s"
          % (_ident_vbm(sha(read_range(VBM_START, VBM_COUNT))),
             _ident_sec(sha(read_range(SEC_START, SEC_COUNT)))))
    print(">>> 순정 vbmeta 복원")
    write_range(VBM_START, VBM_COUNT, vbm)
    b = sha(read_range(VBM_START, VBM_COUNT))
    if b != STOCK_VBM_SHA: raise SystemExit("vbmeta read-back 불일치 %s — 중단" % b)
    print("  vbmeta read-back 일치(%s, 순정 flags=0)" % b)
    print(">>> 순정 security 복원")
    write_range(SEC_START, SEC_COUNT, sec)
    b = sha(read_range(SEC_START, SEC_COUNT))
    if b != STOCK_SEC_SHA: raise SystemExit("security read-back 불일치 %s — 중단" % b)
    print("  security read-back 일치(%s, 순정)" % b)
    print("restore 완료. 전원 재투입 시 순정 상태로 부팅.")

CMDS = {"selftest": cmd_selftest, "verify": cmd_verify, "apply": cmd_apply, "restore": cmd_restore}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
        print(__doc__); sys.exit(2)
    CMDS[sys.argv[1]]()
