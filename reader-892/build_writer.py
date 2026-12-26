#!/usr/bin/env python3
"""본인 기기의 순정 892 U-Boot 로 '메모리에서만 도는' 백업·설치용 로더(reader-892-writer.uImage)를 만든다.

사용법: python build_writer.py <stock-uboot-892.img>   (결과는 이 스크립트 옆에 생긴다)

순정 U-Boot 에서 두 곳만 바꾼다: (A) 32MiB 뒤쪽 읽기 제한 해제, (B) USB 이름을 'PLF02 RAM write' 로.
쓰기 함수는 순정 그대로 둔다. 이 파일은 PC 에서만 일하고 기기에는 아무것도 쓰지 않는다.
"""
import hashlib, os, struct, sys, zlib

LABEL = b"PLF02 RAM write    "          # 정확히 19바이트
STP = bytes.fromhex("fd7bbca9")          # stp x29, x30, [sp, #-0x40]!  (쓰기·지우기 함수 첫 명령)
# U-Boot 본문을 제자리로 복사하고 캐시를 비운 뒤 점프하는 144바이트 코드
stub = bytes.fromhex(
    '8004001001b089d20102a0f2a90100100ac0a0d2eb030aaa0c0a80d22d4540b8'
    '6d4500b88c1100f1a1ffff549f3f03d51f7508d59f3f03d5df3f03d540011fd6'
    '0204a0d2e30302aa0414c1a8441481a8214000f1a1ffff549f3f03d51f7508d5'
    '9f3f03d5df3f03d5086080d248e6bff2296098524948aa72090100b99f3f03d5'
    'e0031faae1031faae2031faa60001fd6'
)
RAMDISK = bytes.fromhex('1f8b08000000000002ff33303730373034200e10ab0e1d24c11821418e9e3eae418a8a8a0c400000d6e9ec357c000000')


def make_writer(u):
    """uboot 파티션 앞부분(bytes) → uImage(bytes). 892 가 아니면 ValueError."""
    size = struct.unpack_from("<I", u, 20)[0]
    orig = u[2048:2048 + size]
    same = (size == 1068416 and orig[0xFD94:0xFD98] == bytes.fromhex("49010054")
            and orig[0xB7180:0xB7193] == b'USB download gadget' and orig[0x40C60:0x40C64] == STP
            and orig[0x40CD4:0x40CD8] == STP and orig[0x102360:0x102364] == bytes.fromhex("d00dfeed"))
    if not same:
        raise ValueError("이 단말기의 U-Boot 는 892 판이 아닙니다. 맞지 않는 로더를 만들지 않고 멈춥니다")
    payload = bytearray(orig)
    payload[0xFD94:0xFD98] = struct.pack("<I", 0x1400000A)      # b 0x20fdbc : 읽기 제한 건너뛰기
    payload[0xB7180:0xB7193] = LABEL
    payload = bytes(payload)
    dtb = orig[0x102360:0x102360 + 10779]
    img_end = (0x1000 + size + 0xFFF) & ~0xFFF
    head = struct.pack("<IIQQQ", 0x14000000 | (0x40 // 4), 0xD503201F, 0x80000, img_end, 0xA) + bytes(24)
    head += struct.pack("<II", 0x644D5241, 0)
    kernel = bytearray(head + stub)
    kernel += bytes(0x1000 - len(kernel))
    kernel += payload
    kernel += bytes(-len(kernel) % 0x1000)
    imm = 0x1000 - 0x40
    struct.pack_into("<I", kernel, 0x40, 0x10000000 | ((imm & 3) << 29) | (((imm >> 2) & 0x7FFFF) << 5))
    data = struct.pack(">4I", len(kernel), len(RAMDISK), len(dtb), 0xFFFFFFFF)
    for part in (bytes(kernel), RAMDISK):
        data += part + bytes(-len(part) % 4)
    data += dtb
    header = struct.pack(">7I4B32s", 0x27051956, 0, 0, len(data), 0x06080000, 0x06080000,
                         zlib.crc32(data), 5, 22, 4, 0, b"RAM ONLY own U-Boot writer")
    return header[:4] + struct.pack(">I", zlib.crc32(header)) + header[8:] + data


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("사용법: python build_writer.py <stock-uboot-892.img>")
    with open(sys.argv[1], "rb") as f:
        image = make_writer(f.read())
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reader-892-writer.uImage")
    with open(out, "wb") as f:
        f.write(image)
    print("[완료]", out, len(image), "B sha256", hashlib.sha256(image).hexdigest())
