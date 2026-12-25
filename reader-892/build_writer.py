#!/usr/bin/env python3
"""reader-892-WRITER: build_v3 와 동일 파이프라인이되 '쓰기차단 패치를 적용하지 않는다'.
목적: Stage 2b 설치용 — 전체 eMMC 읽기(읽기잠금 해제 유지) + 쓰기(blk_dwrite/blk_derase 원본 보존)를
      rockusb 로 할 수 있는 RAM 전용 U-Boot. fastboot boot 로 적재(이 PC에서 검증된 경로), pyusb 로 R/W.
안전: RAM 에서만 실행(eMMC 미기록). 실제 eMMC 쓰기는 상위 pyusb 플래셔의 guard 가 대상 LBA만 허용.
      idbloader/uboot/trust 영역은 플래셔가 절대 쓰지 않는다. 이 U-Boot 자체는 기기 순정 U-Boot 그대로.
USB 라벨 'PLF02 RAM write' 로 reader(backup)·순정 Loader 와 구분한다.
"""
import os, struct, sys, zlib, hashlib
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

# 사용법: python build_writer.py <stock-uboot-892.img>   (결과는 이 스크립트 옆에 생긴다)
if len(sys.argv) != 2:
    sys.exit("사용법: python build_writer.py <stock-uboot-892.img>")
out = os.path.dirname(os.path.abspath(__file__))
u = open(sys.argv[1], 'rb').read()
size = struct.unpack_from('<I', u, 20)[0]
orig = u[2048:2048 + size]
md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)

payload = bytearray(orig)
# (A) 읽기제한 해제 — 전체 eMMC 읽기(super 되읽기 검증에 필요). build_v3 와 동일.
payload[0xFD94:0xFD98] = struct.pack('<I', 0x1400000A)       # b 0x20fdbc
# (B) USB 식별자 — writer 전용 라벨 (정확히 19바이트)
label = b'PLF02 RAM write    '
assert len(label) == 19, len(label)
payload[0xB7180:0xB7180 + 19] = label
# (C) 쓰기차단 패치는 적용하지 않는다. 원본 stp 가 그대로인지 '확인만' 한다(기록은 안 함).
assert payload[0x40C60:0x40C64] == bytes.fromhex('fd7bbca9'), payload[0x40C60:0x40C64].hex()  # blk_dwrite stp 보존
assert payload[0x40CD4:0x40CD8] == bytes.fromhex('fd7bbca9'), payload[0x40CD4:0x40CD8].hex()  # blk_derase stp 보존
payload = bytes(payload)
dtb = orig[0x102360:0x102360 + 10779]

# ---- 명령 의미 검증 (capstone) ----
def chk(poff, vaddr, want, label_, n):
    code = payload[poff:poff + n * 4]
    got = [(i.mnemonic + ' ' + i.op_str).strip() for i in md.disasm(code, vaddr)]
    ok = got == want
    print(f"  [{'OK' if ok else 'FAIL'}] {label_} @0x{vaddr:X}: {got}")
    assert ok, (label_, got, want)

print("패치/보존 지점 명령 의미 검증:")
chk(0xFD94, 0x20FD94, ['b #0x20fdbc'], 'read-unlock(적용)', 1)
chk(0x40C60, 0x240C60, ['stp x29, x30, [sp, #-0x40]!'], 'blk_dwrite(원본 보존=쓰기 가능)', 1)
chk(0x40CD4, 0x240CD4, ['stp x29, x30, [sp, #-0x40]!'], 'blk_derase(원본 보존)', 1)
# 읽기 경로(0x240C0C) 원본 보존
assert payload[0x240C0C - 0x200000:0x240C0C - 0x200000 + 4] == orig[0x240C0C - 0x200000:0x240C0C - 0x200000 + 4]
print("  [OK] blk_dread(0x240C0C) 원본 그대로 보존")
# USB 라벨 확인
assert payload[0xB7180:0xB7180 + 19] == label
print("  [OK] USB 라벨 =", label.decode().strip())

# ---- 조립 (build_v3 와 동일) ----
# U-Boot 본문을 제자리로 복사하고 캐시를 비운 뒤 점프하는 144바이트 코드
stub = bytes.fromhex(
    '8004001001b089d20102a0f2a90100100ac0a0d2eb030aaa0c0a80d22d4540b8'
    '6d4500b88c1100f1a1ffff549f3f03d51f7508d59f3f03d5df3f03d540011fd6'
    '0204a0d2e30302aa0414c1a8441481a8214000f1a1ffff549f3f03d51f7508d5'
    '9f3f03d5df3f03d5086080d248e6bff2296098524948aa72090100b99f3f03d5'
    'e0031faae1031faae2031faa60001fd6'
)
assert len(stub) == 144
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
                     zlib.crc32(data), 5, 22, 4, 0, b'RAM ONLY own U-Boot writer')
image = header[:4] + struct.pack('>I', zlib.crc32(header)) + header[8:] + data
open(out + '/reader-892-writer.uImage', 'wb').write(image)

magic, hcrc, _, _, load, ep, dcrc = struct.unpack('>7I', image[:28])
hh = bytearray(image[:64]); struct.pack_into('>I', hh, 4, 0)
print("\nreader-892-writer.uImage:", len(image), "B")
print("  sha256:", hashlib.sha256(image).hexdigest())
print("  magic %08x os/arch/type %d/%d/%d load 0x%08x ep 0x%08x" % (magic, image[28], image[29], image[30], load, ep))
print("  hcrc", hcrc == zlib.crc32(bytes(hh)) & 0xffffffff, " dcrc", dcrc == zlib.crc32(image[64:]) & 0xffffffff)
print("  payload@4096 일치:", kernel[4096:4096 + size] == payload)
