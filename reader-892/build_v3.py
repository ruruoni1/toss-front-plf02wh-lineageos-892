#!/usr/bin/env python3
"""reader v3: 근본 차단 — blk_dwrite/blk_derase를 'mov x0,#0; ret'로 무력화.
읽기(blk_dread 0x240C0C)는 보존. fastboot/Rockusb/부팅중 자동쓰기가 단일 병목에서 모두 차단.
이번 빌드는 모든 패치 지점을 capstone으로 '명령 의미'까지 재검증한다(v2 바이트순서 버그 재발 방지)."""
import struct, zlib, hashlib
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

bk = "D:/Toss/PLF02WH-892-local-backup"
out = "D:/Toss/tossGPT/reader-892"
u = open(bk + '/stock-uboot-892.img', 'rb').read()
size = struct.unpack_from('<I', u, 20)[0]
orig = u[2048:2048 + size]
md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)

RET = struct.pack('<I', 0xD65F03C0)        # ret  -> 파일 c0035fd6
MOV0 = struct.pack('<I', 0xD2800000)       # mov x0,#0 -> 파일 000080d2
KILL = MOV0 + RET                          # mov x0,#0; ret (8B, "0블록 기록=실패" 반환)

payload = bytearray(orig)
# v1: 읽기제한 해제 + USB 식별자
payload[0xFD94:0xFD98] = struct.pack('<I', 0x1400000A)   # b (읽기 전구간 개방)
payload[0xB7180:0xB7180 + 19] = b'PLF02 RAM backup   '
# v3 근본차단: blk_dwrite / blk_derase
assert payload[0x40C60:0x40C64] == bytes.fromhex('fd7bbca9'), payload[0x40C60:0x40C64].hex()  # blk_dwrite stp
assert payload[0x40CD4:0x40CD8] == bytes.fromhex('fd7bbca9'), payload[0x40CD4:0x40CD8].hex()  # blk_derase stp
payload[0x40C60:0x40C68] = KILL
payload[0x40CD4:0x40CDC] = KILL
# 이중방어: fastboot flash/erase 핸들러 선두 ret (올바른 바이트순서)
assert payload[0x72658:0x7265C] == bytes.fromhex('fd7bb9a9')
assert payload[0x72D94:0x72D98] == bytes.fromhex('fd7bbaa9')
payload[0x72658:0x7265C] = RET
payload[0x72D94:0x72D98] = RET
payload = bytes(payload)
dtb = orig[0x102360:0x102360 + 10779]

# ---- 명령 의미 검증 ----
def chk(poff, vaddr, want, label, n):
    code = payload[poff:poff + n * 4]
    got = [(i.mnemonic + ' ' + i.op_str).strip() for i in md.disasm(code, vaddr)]
    ok = got == want
    print(f"  [{'OK' if ok else 'FAIL'}] {label} @0x{vaddr:X}: {got}")
    assert ok, (label, got, want)

print("패치 지점 명령 의미 검증:")
chk(0x40C60, 0x240C60, ['mov x0, #0', 'ret'], 'blk_dwrite', 2)
chk(0x40CD4, 0x240CD4, ['mov x0, #0', 'ret'], 'blk_derase', 2)
chk(0x72658, 0x272658, ['ret'], 'cb_flash', 1)
chk(0x72D94, 0x272D94, ['ret'], 'cb_erase', 1)
chk(0xFD94, 0x20FD94, ['b #0x20fdbc'], 'read-unlock', 1)
# 읽기 경로 보존 확인 (원본과 동일해야)
assert payload[0x240C0C - 0x200000:0x240C0C - 0x200000 + 4] == orig[0x240C0C - 0x200000:0x240C0C - 0x200000 + 4]
print("  [OK] blk_dread(0x240C0C) 원본 그대로 보존")

# ---- 조립 (스텁 재사용) ----
stub = open(out + '/_stub.bin', 'rb').read(); assert len(stub) == 144
hdr = struct.pack('<I', 0x14000000 | (0x40 // 4)) + struct.pack('<I', 0xd503201f)
img_end = (0x1000 + size + 0xFFF) & ~0xFFF
hdr += struct.pack('<Q', 0x80000) + struct.pack('<Q', img_end) + struct.pack('<Q', 0xa) + struct.pack('<Q', 0) * 3
hdr += struct.pack('<I', 0x644d5241) + struct.pack('<I', 0)
kernel = bytearray(hdr + stub); kernel += bytes(0x1000 - len(kernel)); kernel += payload
kernel += bytes((-len(kernel)) % 0x1000)
imm = 0x1000 - 0x40
struct.pack_into('<I', kernel, 0x40, 0x10000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5))
assert kernel[4096:4096 + size] == payload
kernel = bytes(kernel)

RAMDISK = bytes.fromhex('1f8b08000000000002ff33303730373034200e10ab0e1d24c11821418e9e3eae418a8a8a0c400000d6e9ec357c000000')
data = struct.pack('>4I', len(kernel), len(RAMDISK), len(dtb), 0xffffffff)
for i, part in enumerate((kernel, RAMDISK, dtb)):
    data += part
    if i < 2:
        data += bytes((-len(part)) % 4)
header = struct.pack('>7I4B32s', 0x27051956, 0, 0, len(data), 0x06080000, 0x06080000,
                     zlib.crc32(data), 5, 22, 4, 0, b'RAM ONLY own U-Boot reader')
image = header[:4] + struct.pack('>I', zlib.crc32(header)) + header[8:] + data
open(out + '/reader-892-v3.uImage', 'wb').write(image)

magic, hcrc, _, _, load, ep, dcrc = struct.unpack('>7I', image[:28])
hh = bytearray(image[:64]); struct.pack_into('>I', hh, 4, 0)
print("\nreader-892-v3.uImage:", len(image), "B")
print("  sha256:", hashlib.sha256(image).hexdigest())
print("  magic %08x os/arch/type %d/%d/%d load 0x%08x" % (magic, image[28], image[29], image[30], load))
print("  hcrc", hcrc == zlib.crc32(bytes(hh)) & 0xffffffff, " dcrc", dcrc == zlib.crc32(image[64:]) & 0xffffffff)
print("  payload@4096 일치:", kernel[4096:4096 + size] == payload)
