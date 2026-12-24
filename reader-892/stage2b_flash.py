#!/usr/bin/env python3
"""Stage 2b: writer RAM 로더(2207:330C, product 'PLF02 RAM write')로 LineageOS 23.2 설치 플래시.

- 쓰기 경로: pyusb rockusb WRITE_LBA(0x15) + 매 청크 READ_LBA(0x14) 되읽기 SHA 대조(전체 eMMC 읽기 가능).
- 보호영역 절대 미접촉: idbloader(LBA 64), uboot(16384), trust(24576). guard()가 허용 범위 외 쓰기를 전부 거부.
- 순서(tf-fw-tool main.rs flash 이식): gpt_backup→gpt_primary→super→boot→vbmeta→security(0)→metadata(0)→userdata 앞64MiB(0).
- 기본 --check(읽기전용). 실제 쓰기는 환경변수 STAGE2B_CONFIRM=FLASH 필수.
- 복구: 순정 전체 백업(dump1/2) + gpt_tail 보유. 실패 시 restore 로 복원 가능.
"""
import os, sys, struct, hashlib, time
import usb.core, usb.util, libusb_package

OUT = r"D:\Toss\tf-work\output\lineageos-23.2-20261224-020822"
TOTAL = 30539776                      # 전체 eMMC 섹터(순정 GPT 기준)
GPT_BACKUP_LBA = TOTAL - 33           # 30539743

# 산출물 해시(SHA256SUMS, 권위값)
SUMS = {
 "super.img":      "44412084a913565b6ad7413ae7a826c898e1ce20c187df6541d77fa41ecb7c17",
 "boot.img":       "0997d05739452b25b64345b03e806f69c2bd795063ecc5b175f6ef2b93674d43",
 "vbmeta.img":     "3a9a9bb5b3070b089ac63f36296d2c34f704c75784bb20b01c17206124c32f29",
 "gpt/primary.img":"7a40bbe594e7dbce175c899e857aeed665648ec4c2e6f19e556145c892241fa6",
 "gpt/backup.img": "5abfaef70633d7859bf15175f03dee89910a8a0b96141fff9396d41ac8fe0144",
}

# 허용 쓰기 범위 [start, end) (섹터). 이 밖의 LBA 쓰기는 guard가 전부 거부.
ALLOWED = {
 "gpt_primary": (0, 34),
 "security":    (8192, 16384),
 "vbmeta":      (49152, 51200),
 "boot":        (51200, 51200 + 76744),        # 127944
 "metadata":    (1951744, 1951744 + 32768),    # 1984512
 "super":       (1986560, 1986560 + 6291456),  # 8278016
 "userdata":    (8278016, 8278016 + 131072),   # 8409088 (앞 64MiB만)
 "gpt_backup":  (GPT_BACKUP_LBA, TOTAL),        # [30539743, 30539776)
}
# 명시적 금지(방어적 2중 확인): idbloader / uboot / trust / misc
FORBIDDEN = [(64, 8192), (16384, 24576), (24576, 32768), (32768, 40960)]

WR_CHUNK = 4096   # 2 MiB
RD_CHUNK = 8192   # 4 MiB

def _overlap(a0,a1,b0,b1): return a0 < b1 and b0 < a1

def guard(lba, n):
    end = lba + n
    for f0,f1 in FORBIDDEN:
        if _overlap(lba,end,f0,f1):
            raise SystemExit("[GUARD] 금지영역 침범 LBA[%d,%d) ∩ [%d,%d) — 중단" % (lba,end,f0,f1))
    for name,(a0,a1) in ALLOWED.items():
        if a0 <= lba and end <= a1:
            return
    raise SystemExit("[GUARD] 허용되지 않은 쓰기 LBA[%d,%d) — 중단" % (lba,end))

def open_writer():
    be = libusb_package.get_libusb1_backend()
    dev = usb.core.find(idVendor=0x2207, idProduct=0x330c, backend=be)
    if dev is None: raise SystemExit("2207:330C 없음 — writer 로더 미동작(raw boot 먼저)")
    try: dev.set_configuration()
    except Exception: pass
    cfg=dev.get_active_configuration(); intf=cfg[(0,0)]
    epo=usb.util.find_descriptor(intf, custom_match=lambda e:e.bEndpointAddress&0x80==0)
    epi=usb.util.find_descriptor(intf, custom_match=lambda e:e.bEndpointAddress&0x80)
    try: usb.util.claim_interface(dev, intf.bInterfaceNumber)
    except Exception: pass
    try: prod=usb.util.get_string(dev,dev.iProduct) if dev.iProduct else "?"
    except Exception: prod="?"
    return dev, epo.bEndpointAddress, epi.bEndpointAddress, prod

_tag=[0]
def _cbw(op, lba, n, flags):
    _tag[0]=(_tag[0]+1)&0xffffffff
    c=bytearray(31); c[0:4]=b'USBC'; struct.pack_into('<I',c,4,_tag[0])
    struct.pack_into('<I',c,8,n*512); c[12]=flags; c[14]=0x0a; c[15]=op
    struct.pack_into('>I',c,17,lba); struct.pack_into('>H',c,22,n)
    return bytes(c)

def rd(dev,epo,epi,lba,n):
    dev.write(epo,_cbw(0x14,lba,n,0x80),timeout=15000)
    need=n*512; d=b''
    while len(d)<need: d+=bytes(dev.read(epi,need-len(d),timeout=30000))
    csw=bytes(dev.read(epi,13,timeout=15000))
    if not (csw[:4]==b'USBS' and csw[12]==0): raise SystemExit("READ CSW 실패 LBA %d" % lba)
    return d

def wr(dev,epo,epi,lba,buf):
    n=len(buf)//512
    dev.write(epo,_cbw(0x15,lba,n,0x00),timeout=15000)
    off=0
    while off<len(buf):
        off+=dev.write(epo,buf[off:off+262144],timeout=30000)
    csw=bytes(dev.read(epi,13,timeout=15000))
    if not (csw[:4]==b'USBS' and csw[12]==0): raise SystemExit("WRITE CSW 실패 LBA %d" % lba)

def _src_chunks(step, start, count):
    """(lba, buf) 청크를 순서대로 yield. count 섹터."""
    if step in ("security","metadata","userdata"):
        zero=b'\x00'*(WR_CHUNK*512); done=0
        while done<count:
            m=min(WR_CHUNK, count-done)
            yield start+done, (zero if m==WR_CHUNK else b'\x00'*(m*512)); done+=m
    else:
        fp = {"gpt_backup":"gpt/backup.img","gpt_primary":"gpt/primary.img",
              "super":"super.img","boot":"boot.img","vbmeta":"vbmeta.img"}[step]
        f=open(os.path.join(OUT,fp),"rb"); done=0
        while done<count:
            m=min(WR_CHUNK, count-done)
            buf=f.read(m*512)
            if len(buf)<m*512: buf=buf+b'\x00'*(m*512-len(buf))
            yield start+done, buf; done+=m
        f.close()

def write_verify(dev,epo,epi, step, start, count):
    guard(start, count)   # 전체 범위 가드
    hw=hashlib.sha256(); hr=hashlib.sha256(); t0=time.time(); wrote=0
    for lba,buf in _src_chunks(step,start,count):
        guard(lba, len(buf)//512)   # 청크 단위 2중 가드
        wr(dev,epo,epi,lba,buf)
        back=rd(dev,epo,epi,lba,len(buf)//512)
        if back!=buf:
            raise SystemExit("[검증실패] %s LBA %d 되읽기 불일치 — 중단" % (step,lba))
        hw.update(buf); hr.update(back); wrote+=len(buf)
        if step in ("super","userdata","boot") and wrote % (128*1024*1024) < WR_CHUNK*512:
            print("    %s %.0f%%  %.1fMiB/s" % (step, 100*wrote/(count*512), wrote/1e6/(time.time()-t0+1e-9)))
    assert hw.digest()==hr.digest()
    print("  [OK] %-11s LBA %8d x %7d  sha=%s  %.1fs" % (step,start,count,hw.hexdigest()[:16],time.time()-t0))

def precheck(dev,epo,epi,prod):
    print("product:", repr(prod))
    if "write" not in prod.lower():
        raise SystemExit("writer 로더 아님(product에 'write' 없음) — 중단")
    # 총섹터 확인: 순정 GPT 헤더(LBA1) backup LBA
    h=rd(dev,epo,epi,1,1)
    if h[0:8]!=b'EFI PART': raise SystemExit("LBA1 GPT 헤더 아님")
    alt=struct.unpack('<Q',h[32:40])[0]
    print("GPT backup LBA(현재)=%d → total=%d (기대 %d)" % (alt, alt+1, TOTAL))
    if alt+1 != TOTAL: raise SystemExit("총섹터 불일치 — 기대 %d, 실제 %d" % (TOTAL, alt+1))
    # 이미지 해시 검증
    for rel,want in SUMS.items():
        got=hashlib.sha256(open(os.path.join(OUT,rel),"rb").read()).hexdigest()
        if got!=want: raise SystemExit("이미지 해시 불일치: %s" % rel)
        print("  [OK] 해시 %s" % rel)
    print("[사전점검 통과] 총섹터·writer·이미지 해시 모두 일치")

def main():
    dev,epo,epi,prod = open_writer()
    precheck(dev,epo,epi,prod)
    if "--check" in sys.argv or os.environ.get("STAGE2B_CONFIRM")!="FLASH":
        print("\n[CHECK 모드] 쓰기 없음. 실제 플래시는 STAGE2B_CONFIRM=FLASH 로 재실행.")
        return
    print("\n*** STAGE2B FLASH 시작 — eMMC 쓰기(되돌릴 수 없음) ***")
    write_verify(dev,epo,epi,"gpt_backup", GPT_BACKUP_LBA, 33)
    write_verify(dev,epo,epi,"gpt_primary", 0, 34)
    write_verify(dev,epo,epi,"super", 1986560, 6291456)
    write_verify(dev,epo,epi,"boot", 51200, 76744)
    write_verify(dev,epo,epi,"vbmeta", 49152, 2048)
    write_verify(dev,epo,epi,"security", 8192, 8192)
    write_verify(dev,epo,epi,"metadata", 1951744, 32768)
    write_verify(dev,epo,epi,"userdata", 8278016, 131072)
    print("\n[STAGE2B 완료] 모든 파티션 쓰기+되읽기 검증 통과. 재부팅 전 인터넷 연결 금지.")

if __name__=="__main__":
    main()
