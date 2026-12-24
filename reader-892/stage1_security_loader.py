#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stage 1 (security 가역 왕복) — 순정 LOADER 모드 + pyusb rockusb.

backup_full.py 로 이 기기에서 검증된 rockusb READ_LBA(0x14) 구현을 재사용하고,
WRITE_LBA(0x15, 방향만 OUT) 를 추가한다.

★ 안전 설계:
  - security 파티션 범위 [8192, 16384) (LBA, = 4 MiB) 만 읽고/쓴다. 그 밖의 LBA 는
    guard() 가 무조건 거부(SystemExit). 순정 Loader 는 바이너리 가드가 없으므로
    이 호스트 가드가 유일한 보호선이다.
  - zero / restore 는 환경변수 STAGE1_CONFIRM=WRITE 가 있어야만 쓴다.
  - 모든 쓰기 직후 같은 LBA 를 read-back 해 기대값과 대조(불일치면 즉시 중단).
  - 부팅/리셋/리부트 명령은 보내지 않는다(가역 유지). super(>32MiB) 는 건드리지 않는다.

사용:
  python stage1_security_loader.py selftest     # 기기 없이 가드만 자가시험
  python stage1_security_loader.py verify        # (기기 Loader) security 읽어 sha 대조(읽기전용)
  STAGE1_CONFIRM=WRITE python stage1_security_loader.py zero     # security=0 + readback
  STAGE1_CONFIRM=WRITE python stage1_security_loader.py restore  # 순정 security 복원 + readback
"""
import sys, struct, time, hashlib, os

VID, PID = 0x2207, 0x330c
SEC_START = 8192                 # security 시작 LBA (GPT 실측)
SEC_COUNT = 8192                 # security 섹터 수 (4 MiB)
SEC_END   = SEC_START + SEC_COUNT # 16384 (exclusive)
RD_CHUNK  = 2048                 # 읽기 청크 (1 MiB)
WR_CHUNK  = 1024                 # 쓰기 청크 (512 KiB)
RETRY     = 6
SECSZ     = 512

STOCK = r"D:\Toss\tf-work\backup\20261221-000000-stock892\security.img"
STOCK_SHA = "c919e73aa44a113f91a7b09735c24ca569bd40f1d8791056344d6003b9144fb7"
ZERO_SHA  = hashlib.sha256(b"\x00" * (SEC_COUNT * SECSZ)).hexdigest()


def guard(lba, sectors):
    if sectors <= 0:
        raise SystemExit("GUARD: sectors<=0 (%r)" % sectors)
    if lba < SEC_START or lba + sectors > SEC_END:
        raise SystemExit(
            "GUARD 위반: [%d,%d) 는 security 범위 [%d,%d) 밖 — 거부"
            % (lba, lba + sectors, SEC_START, SEC_END))


# ---- 기기 접속 (backup_full.py 와 동일) --------------------------------------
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
    try:
        usb.util.claim_interface(_dev, intf.bInterfaceNumber)
    except Exception: pass


def _cbw(flags, opcode, lba, sectors):
    cbw = bytearray(31); cbw[0:4] = b'USBC'
    _tag[0] = (_tag[0] + 1) & 0xffffffff
    struct.pack_into('<I', cbw, 4, _tag[0])
    struct.pack_into('<I', cbw, 8, sectors * SECSZ)
    cbw[12] = flags           # 0x80 IN, 0x00 OUT
    cbw[13] = 0               # LUN
    cbw[14] = 0x0a            # CB length
    cbw[15] = opcode          # 0x14 READ_LBA / 0x15 WRITE_LBA
    cbw[16] = 0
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


def read_security():
    buf = b''; lba = SEC_START
    while lba < SEC_END:
        n = min(RD_CHUNK, SEC_END - lba)
        buf += _retry(_read, lba, n); lba += n
    assert len(buf) == SEC_COUNT * SECSZ, len(buf)
    return buf

def write_security(buf):
    assert len(buf) == SEC_COUNT * SECSZ, "security 는 정확히 4 MiB 여야 함"
    off = 0
    while off < len(buf):
        n = min(WR_CHUNK * SECSZ, len(buf) - off)
        _retry(_write, SEC_START + off // SECSZ, buf[off:off + n]); off += n


def sha(b): return hashlib.sha256(b).hexdigest()

# ---- 서브커맨드 --------------------------------------------------------------
def cmd_selftest():
    print("[selftest] security 범위 [%d, %d)  ZERO_SHA=%s" % (SEC_START, SEC_END, ZERO_SHA[:16]))
    ok = 0; bad = 0
    for lba, n, should_fail in [
        (SEC_START, SEC_COUNT, False),      # 정확히 security
        (SEC_START, 1, False),              # 앞 1섹터
        (SEC_END - 1, 1, False),            # 끝 1섹터
        (SEC_START - 1, 1, True),           # 앞 1섹터 밖
        (SEC_END - 1, 2, True),             # 끝 넘어감
        (0, 2000000, True),                 # GPT/부트로더 (치명)
        (1986560, 8192, True),              # super 시작
        (SEC_START, 0, True),               # count 0
    ]:
        try:
            guard(lba, n); res = "허용"
        except SystemExit:
            res = "거부"
        exp = "거부" if should_fail else "허용"
        mark = "OK" if res == exp else "FAIL"
        if res == exp: ok += 1
        else: bad += 1
        print("  [%s] guard(%d, %d) -> %s (기대 %s)" % (mark, lba, n, res, exp))
    print("[selftest] %d OK / %d FAIL" % (ok, bad))
    sys.exit(1 if bad else 0)

def _require_confirm(what):
    if os.environ.get("STAGE1_CONFIRM") != "WRITE":
        raise SystemExit("쓰기 게이트: STAGE1_CONFIRM=WRITE 가 없어 '%s' 를 거부합니다." % what)

def cmd_verify():
    open_dev()
    data = read_security()
    s = sha(data)
    print("security 읽음 4 MiB  sha256=%s" % s)
    print("  순정 기대 sha=%s  -> %s" % (STOCK_SHA, "일치(순정)" if s == STOCK_SHA else
          ("전부 0(이미 zero 상태)" if s == ZERO_SHA else "불일치(?)")))

def cmd_zero():
    _require_confirm("zero")
    open_dev()
    base = read_security(); print("쓰기 전 security sha=%s" % sha(base))
    print(">>> security 범위 [%d,%d) 에 0 기록" % (SEC_START, SEC_END))
    write_security(b"\x00" * (SEC_COUNT * SECSZ))
    back = read_security(); bs = sha(back)
    if bs != ZERO_SHA:
        raise SystemExit("read-back 불일치! sha=%s (기대 전부0 %s) — 중단" % (bs, ZERO_SHA))
    print("security=0 완료, read-back 전부 0 확인(sha=%s)" % bs)

def cmd_restore():
    _require_confirm("restore")
    with open(STOCK, "rb") as f: stock = f.read()
    if len(stock) != SEC_COUNT * SECSZ or sha(stock) != STOCK_SHA:
        raise SystemExit("순정 security.img 크기/sha 불일치 — 중단")
    open_dev()
    base = read_security(); print("복원 전 security sha=%s" % sha(base))
    print(">>> 순정 security 복원")
    write_security(stock)
    back = read_security(); bs = sha(back)
    if bs != STOCK_SHA:
        raise SystemExit("read-back 불일치! sha=%s (기대 순정 %s) — 중단" % (bs, STOCK_SHA))
    print("순정 security 복원 완료, read-back 일치(sha=%s)" % bs)

CMDS = {"selftest": cmd_selftest, "verify": cmd_verify, "zero": cmd_zero, "restore": cmd_restore}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in CMDS:
        print(__doc__); sys.exit(2)
    CMDS[sys.argv[1]]()
