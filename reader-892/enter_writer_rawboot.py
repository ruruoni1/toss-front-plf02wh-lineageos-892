# fastboot(18D1:D00D, WinUSB)에 원본 uImage를 감싸지 않고 download+boot 로 직접 전송(raw boot).
# fastboot.exe 의 'boot'는 Android boot 헤더로 재포장해 892 bootm이 Legacy uImage로 인식 못 함 → 일반부팅.
# 이 스크립트는 Legacy uImage(0x27051956) 그대로 보내 패치 U-Boot(rockusb 330C)로 진입.
# 이후 330C를 붙잡아 GPT/super 를 읽어 전체 읽기 가능(=writer 로더 작동) 확인. 읽기전용.
import os, sys, time, struct
import usb.core, usb.util, libusb_package
be = libusb_package.get_libusb1_backend()
IMG = sys.argv[1] if len(sys.argv)>1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "reader-892-writer.uImage")
data = open(IMG,"rb").read()
assert data[:4]==b'\x56\x19\x05\x27' or struct.unpack(">I",data[:4])[0]==0x27051956, "uImage 매직 아님"
print("IMG %s  %d B  magic=%08x" % (IMG, len(data), struct.unpack(">I",data[:4])[0]))

# --- fastboot 장치 열기 ---
fb = usb.core.find(idVendor=0x18d1, idProduct=0xd00d, backend=be)
if fb is None:
    print("18d1:d00d(fastboot) 없음 — 기기가 fastboot가 아님"); sys.exit(3)
try: fb.set_configuration()
except Exception: pass
cfg=fb.get_active_configuration(); intf=cfg[(0,0)]
out=usb.util.find_descriptor(intf, custom_match=lambda e:e.bEndpointAddress&0x80==0)
inp=usb.util.find_descriptor(intf, custom_match=lambda e:e.bEndpointAddress&0x80)
try: usb.util.claim_interface(fb, intf.bInterfaceNumber)
except Exception: pass
print("fastboot EP out=0x%02x in=0x%02x" % (out.bEndpointAddress, inp.bEndpointAddress))

def resp(t=5000):
    # fastboot 응답: 4바이트 상태(OKAY/FAIL/DATA/INFO)+페이로드, INFO는 반복 가능
    while True:
        r = bytes(fb.read(inp.bEndpointAddress, 256, timeout=t))
        tag=r[:4]; rest=r[4:].decode('latin1')
        print("   <",tag.decode('latin1'),rest)
        if tag==b'INFO': continue
        return tag,rest
def cmd(s,t=5000):
    fb.write(out.bEndpointAddress, s.encode('latin1'), timeout=t)
    return resp(t)

# getvar max-download-size (버퍼 확인, 실패해도 진행)
try:
    fb.write(out.bEndpointAddress,b"getvar:max-download-size",timeout=3000); resp(3000)
except Exception as e: print("   (getvar 생략:",e,")")

# download:<size>
tag,rest = cmd("download:%08x" % len(data))
if tag!=b'DATA': print("download 거부:",tag,rest); sys.exit(4)
want=int(rest,16); print("   DATA want=%d" % want)
# 이미지 전송
off=0; CH=262144
while off<len(data):
    n=fb.write(out.bEndpointAddress, data[off:off+CH], timeout=20000); off+=n
tag,rest = resp(8000)
if tag!=b'OKAY': print("download 데이터 OKAY 아님:",tag,rest); sys.exit(5)
print("   download OKAY")
# boot (점프 — OKAY 후 바로 재열거될 수 있음)
try:
    fb.write(out.bEndpointAddress, b"boot", timeout=5000)
    try: resp(5000)
    except Exception as e: print("   (boot 응답 없음=점프 가능,", e, ")")
except Exception as e:
    print("   boot write 예외(점프 가능):", e)
usb.util.dispose_resources(fb)

# --- 330C 재열거 붙잡기 + 읽기 확인 ---
print("rockusb 330C 재열거 대기...")
dev=None; t0=time.time()
while time.time()-t0<30:
    dev=usb.core.find(idVendor=0x2207, idProduct=0x330c, backend=be)
    if dev is not None: break
    time.sleep(0.2)
if dev is None:
    print("330C 안 뜸 — raw boot 실패 또는 일반부팅으로 넘어감");
    others=[hex(d.idProduct) for d in usb.core.find(find_all=True,idVendor=0x2207,backend=be)]
    print("   현재 2207 PID:",others); sys.exit(6)
print("330C 발견 (%.1fs)" % (time.time()-t0))
try: dev.set_configuration()
except Exception: pass
cfg=dev.get_active_configuration(); intf=cfg[(0,0)]
epo=usb.util.find_descriptor(intf, custom_match=lambda e:e.bEndpointAddress&0x80==0)
epi=usb.util.find_descriptor(intf, custom_match=lambda e:e.bEndpointAddress&0x80)
try: usb.util.claim_interface(dev, intf.bInterfaceNumber)
except Exception: pass
try: prod=usb.util.get_string(dev,dev.iProduct) if dev.iProduct else "?"
except Exception: prod="?"
print("product:", repr(prod))
tag=[1]
def rd(lba,n):
    tag[0]=(tag[0]+1)&0xffffffff
    c=bytearray(31); c[0:4]=b'USBC'; struct.pack_into('<I',c,4,tag[0]); struct.pack_into('<I',c,8,n*512)
    c[12]=0x80; c[14]=0x0a; c[15]=0x14; struct.pack_into('>I',c,17,lba); struct.pack_into('>H',c,22,n)
    dev.write(epo.bEndpointAddress,bytes(c),timeout=8000)
    need=n*512; d=b''
    while len(d)<need: d+=bytes(dev.read(epi.bEndpointAddress,need-len(d),timeout=15000))
    csw=bytes(dev.read(epi.bEndpointAddress,13,timeout=8000))
    return d,(csw[0:4]==b'USBS' and csw[12]==0)
for name,lba in [("GPT",0),("vbmeta",49152),("super",1986560),("super+1G",1986560+2097152),("userdata",8278016),("high",20000000)]:
    try:
        d,ok=rd(lba,8); cc=sum(1 for b in d if b==0xcc)/len(d)
        print("  %-9s ok=%s cc=%.2f head=%s" % (name,ok,cc,d[:16].hex()))
    except Exception as e:
        print("  %-9s ERROR %s" % (name,e))
usb.util.dispose_resources(dev)
print("RAW BOOT + READ DONE")
