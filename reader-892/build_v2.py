#!/usr/bin/env python3
"""reader v2 빌드: v1 스텁(_stub.bin) 재사용 + 쓰기/소거 핸들러 무력화 패치."""
import struct, zlib, hashlib

bk = "D:/Toss/PLF02WH-892-local-backup"
out = "D:/Toss/tossGPT/reader-892"
u = open(bk + '/stock-uboot-892.img', 'rb').read()
size = struct.unpack_from('<I', u, 20)[0]
orig = u[2048:2048 + size]
RET = bytes.fromhex('d65f03c0')

payload = bytearray(orig)
payload[0xFD94:0xFD98] = bytes.fromhex('0a000014')      # v1: 읽기제한 해제
payload[0xB7180:0xB7180 + 19] = b'PLF02 RAM backup   '  # v1: USB 식별자
assert payload[0x72658:0x7265C] == bytes.fromhex('fd7bb9a9')  # cb_flash
assert payload[0x72D94:0x72D98] == bytes.fromhex('fd7bbaa9')  # cb_erase
payload[0x72658:0x7265C] = RET   # v2: fastboot flash 무력화
payload[0x72D94:0x72D98] = RET   # v2: fastboot erase 무력화
payload = bytes(payload)
dtb = orig[0x102360:0x102360 + 10779]

stub = open(out + '/_stub.bin', 'rb').read()
assert len(stub) == 144

hdr = struct.pack('<I', 0x14000000 | (0x40 // 4)) + struct.pack('<I', 0xd503201f)
img_end = (0x1000 + size + 0xFFF) & ~0xFFF
hdr += struct.pack('<Q', 0x80000) + struct.pack('<Q', img_end) + struct.pack('<Q', 0xa) + struct.pack('<Q', 0) * 3
hdr += struct.pack('<I', 0x644d5241) + struct.pack('<I', 0)
kernel = bytearray(hdr + stub)
kernel += bytes(0x1000 - len(kernel))
kernel += payload
kernel += bytes((-len(kernel)) % 0x1000)
# adr x0, payload(@0x1000) 재인코딩 (스텁 선두 @0x40)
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
open(out + '/reader-892-v2.uImage', 'wb').write(image)

magic, hcrc, _, _, load, ep, dcrc = struct.unpack('>7I', image[:28])
hh = bytearray(image[:64]); struct.pack_into('>I', hh, 4, 0)
print("reader-892-v2.uImage:", len(image), "B")
print("  sha256:", hashlib.sha256(image).hexdigest())
print("  magic %08x os/arch/type %d/%d/%d load 0x%08x" % (magic, image[28], image[29], image[30], load))
print("  hcrc", hcrc == zlib.crc32(bytes(hh)) & 0xffffffff, " dcrc", dcrc == zlib.crc32(image[64:]) & 0xffffffff)
print("  payload@4096 일치:", kernel[4096:4096 + size] == payload)
print("  cb_flash@0x72658:", payload[0x72658:0x7265C].hex(), " cb_erase@0x72D94:", payload[0x72D94:0x72D98].hex())
print("  읽기제한@0xFD94:", payload[0xFD94:0xFD98].hex(), "(보존)")
