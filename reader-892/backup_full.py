import os, sys, struct, time, hashlib
import usb.core, usb.util, libusb_package

TOTAL = 30539776          # 총 섹터 (14.56 GiB), FLASH_INFO/GPT 일치
CHUNK = 8192              # 섹터/청크 (4 MiB)
RETRY = 6

out = sys.argv[1]
be = libusb_package.get_libusb1_backend()
dev = usb.core.find(idVendor=0x2207, idProduct=0x330c, backend=be)
assert dev is not None, "2207:330c 없음 (reader 꺼짐?)"
try: dev.set_configuration()
except Exception: pass
cfg = dev.get_active_configuration(); intf = cfg[(0, 0)]
epo = usb.util.find_descriptor(intf, custom_match=lambda e: e.bEndpointAddress & 0x80 == 0)
epi = usb.util.find_descriptor(intf, custom_match=lambda e: e.bEndpointAddress & 0x80)
try: usb.util.claim_interface(dev, intf.bInterfaceNumber)
except Exception: pass

tag = [1]
def _read(lba, sectors):
    tag[0] = (tag[0] + 1) & 0xffffffff
    cbw = bytearray(31); cbw[0:4] = b'USBC'
    struct.pack_into('<I', cbw, 4, tag[0]); struct.pack_into('<I', cbw, 8, sectors * 512)
    cbw[12] = 0x80; cbw[13] = 0; cbw[14] = 0x0a
    cbw[15] = 0x14; cbw[16] = 0
    struct.pack_into('>I', cbw, 17, lba); cbw[21] = 0
    struct.pack_into('>H', cbw, 22, sectors)
    dev.write(epo.bEndpointAddress, bytes(cbw), timeout=8000)
    data = b''
    need = sectors * 512
    while len(data) < need:
        got = bytes(dev.read(epi.bEndpointAddress, need - len(data), timeout=15000))
        if not got:
            raise RuntimeError("USB 읽기 데이터가 끊김")
        data += got
    csw = bytes(dev.read(epi.bEndpointAddress, 13, timeout=8000))
    if len(csw) != 13 or csw[0:4] != b'USBS' or struct.unpack_from('<I', csw, 4)[0] != tag[0] or csw[12] != 0:
        raise RuntimeError("CSW status=%r" % (csw[12] if len(csw) >= 13 else csw))
    return data

def read_retry(lba, sectors):
    last = None
    for a in range(RETRY):
        try:
            return _read(lba, sectors)
        except Exception as e:
            last = e
            try: epi.clear_halt()
            except Exception: pass
            try: epo.clear_halt()
            except Exception: pass
            time.sleep(0.5 * (a + 1))
    raise RuntimeError("LBA %d x%d 실패: %s" % (lba, sectors, last))

def check_stock():
    """이미 개조된 기기를 '순정 백업'으로 저장하지 않도록 파티션 표와 vbmeta 를 확인한다."""
    gpt = read_retry(0, 34)
    if gpt[512:520] != b'EFI PART':
        sys.exit("[중단] 파티션 표를 읽지 못했습니다. writer 로더가 올라가 있는지 확인하세요")
    parts = {}
    for off in range(1024, len(gpt), 128):
        e = gpt[off:off + 128]
        if e[:16] != bytes(16):
            first, last = struct.unpack_from('<QQ', e, 32)
            parts[e[56:].decode('utf-16-le').split('\0')[0]] = (first, last - first + 1)
    vb = read_retry(49152, 1)
    if parts.get('super') != (1986560, 4194304) or vb[:4] != b'AVB0' or struct.unpack_from('>I', vb, 120)[0] != 0:
        sys.exit("[중단] 이 기기는 이미 개조되어 순정 백업을 만들 수 없습니다. "
                 "처음 설치할 때 만든 stock-dump1.img 와 stock-dump2.img 를 backup 폴더에 넣으세요")

if "--require-stock" in sys.argv[2:]:
    check_stock()

h = hashlib.sha256()
lba = 0; t0 = shown = time.time()
stop_file = os.environ.get("PLF_STOP_FILE")
if os.path.exists(out):
    sys.exit("[중단] 같은 이름의 파일이 이미 있어 덮어쓰지 않습니다: %s" % out)
with open(out, 'xb') as f:
    while lba < TOTAL:
        if stop_file and os.path.exists(stop_file):
            sys.exit("[중단] 사용자 요청으로 중단했습니다")
        n = min(CHUNK, TOTAL - lba)
        d = read_retry(lba, n)
        f.write(d); h.update(d); lba += n
        if time.time() - shown >= 1 or lba >= TOTAL:      # 화면의 진행률이 멈춘 것처럼 보이지 않게 1초마다
            shown = time.time()
            el = time.time() - t0
            sp = lba * 512 / 1024**2 / el if el else 0
            eta = (TOTAL - lba) * 512 / 1024**2 / sp if sp else 0
            print("%5.1f%%  %d/%d sec  %.1f MiB/s  ETA %.0fs" % (lba*100/TOTAL, lba, TOTAL, sp, eta), flush=True)
usb.util.dispose_resources(dev)
print("DONE size=%d sha256=%s" % (lba * 512, h.hexdigest()), flush=True)
