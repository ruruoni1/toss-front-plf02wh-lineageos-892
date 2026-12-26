#!/usr/bin/env python3
"""PLF02WH 저장 장치의 공통 검증과 제한된 RockUSB 입출력."""

from __future__ import annotations

import hashlib
import os
import struct
import time
import uuid
import zlib
from pathlib import Path

SECTOR = 512
TOTAL = 30539776
WR_CHUNK = 4096
GPT_BACKUP_LBA = TOTAL - 33
STOCK_PARTITIONS = {
    "security": (8192, 8192),
    "uboot": (16384, 8192),
    "trust": (24576, 8192),
    "misc": (32768, 8192),
    "dtbo": (40960, 8192),
    "vbmeta": (49152, 2048),
    "boot": (51200, 81920),
    "recovery": (133120, 245760),
    "backup": (378880, 786432),
    "cache": (1165312, 786432),
    "metadata": (1951744, 32768),
    "baseparameter": (1984512, 2048),
    "super": (1986560, 4194304),
    "userdata": (6180864, 24358848),
}
FORBIDDEN = ((64, 8192), (16384, 49152), (133120, 1951744), (1984512, 1986560))


def guard(lba: int, count: int, allowed=()) -> None:
    """반열림 구간의 보호 영역과 계획의 정확한 허용 범위를 검사한다."""
    if type(lba) is not int or type(count) is not int or lba < 0 or count <= 0:
        raise ValueError("쓰기 섹터 범위가 잘못되었습니다")
    end = lba + count
    if end > TOTAL or any(lba < stop and start < end for start, stop in FORBIDDEN):
        raise ValueError(f"보호 구간 침범: LBA [{lba}, {end})")
    if not any(start <= lba and end <= stop for start, stop in allowed):
        raise ValueError(f"계획에 없는 쓰기: LBA [{lba}, {end})")


def check_stop() -> None:
    """설치 도우미가 중단을 요청했으면 전송과 전송 사이에서 안전하게 멈춘다."""
    path = os.environ.get("PLF_STOP_FILE")
    if path and os.path.exists(path):
        raise ValueError("사용자 요청으로 중단했습니다")


def stream_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        while block := source.read(4 * 1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def parse_gpt(image: bytes, header_offset: int, current: int,
              alternate: int, entries_lba: int):
    """GPT 헤더와 항목 배열 CRC를 확인하고 파티션 및 디스크 GUID를 돌려준다."""
    header = image[header_offset:header_offset + SECTOR]
    if len(header) != SECTOR or header[:8] != b"EFI PART":
        raise ValueError("GPT 헤더 서명이 잘못되었습니다")
    size = struct.unpack_from("<I", header, 12)[0]
    if not 92 <= size <= SECTOR:
        raise ValueError("GPT 헤더 크기가 잘못되었습니다")
    saved_crc = struct.unpack_from("<I", header, 16)[0]
    copy = bytearray(header[:size])
    struct.pack_into("<I", copy, 16, 0)
    if zlib.crc32(copy) != saved_crc:
        raise ValueError("GPT 헤더 CRC가 일치하지 않습니다")
    actual_current, actual_alternate = struct.unpack_from("<QQ", header, 24)
    actual_entries_lba = struct.unpack_from("<Q", header, 72)[0]
    number, item_size, item_crc = struct.unpack_from("<III", header, 80)
    if (actual_current, actual_alternate, actual_entries_lba) != (current, alternate, entries_lba):
        raise ValueError("GPT 헤더 위치가 잘못되었습니다")
    if not number or item_size < 128 or item_size % 8 or number * item_size > 32 * SECTOR:
        raise ValueError("GPT 항목 배열 크기가 잘못되었습니다")
    base = 0 if current == 1 else GPT_BACKUP_LBA
    offset = (entries_lba - base) * SECTOR
    entries = image[offset:offset + number * item_size]
    if len(entries) != number * item_size or zlib.crc32(entries) != item_crc:
        raise ValueError("GPT 항목 CRC가 일치하지 않습니다")
    parts = {}
    for pos in range(0, len(entries), item_size):
        item = entries[pos:pos + item_size]
        if item[:16] == bytes(16):
            continue
        name = item[56:item_size].decode("utf-16-le").split("\x00", 1)[0]
        first, last = struct.unpack_from("<QQ", item, 32)
        if not name or last < first or first < 34 or last >= TOTAL - 33 or name in parts:
            raise ValueError("GPT 파티션 항목이 잘못되었습니다")
        parts[name] = (first, last - first + 1)
    spans = sorted((start, start + count) for start, count in parts.values())
    if any(spans[i][1] > spans[i + 1][0] for i in range(len(spans) - 1)):
        raise ValueError("GPT 파티션이 겹칩니다")
    return parts, header[56:72], item_crc


def check_gpt_pair(primary: bytes, backup: bytes):
    first = parse_gpt(primary, SECTOR, 1, TOTAL - 1, 2)
    second = parse_gpt(backup, 32 * SECTOR, TOTAL - 1, 1, GPT_BACKUP_LBA)
    if first != second:
        raise ValueError("주 GPT와 백업 GPT가 일치하지 않습니다")
    return first


def disk_guid(raw: bytes) -> str:
    return str(uuid.UUID(bytes_le=raw))


def read_product(dev, util, tries=10, wait=0.3):
    """장치 이름을 읽는다. 작업 모드로 막 들어온 직후에는 첫 읽기가 실패할 수 있다.
    언어 번호를 생략하면 pyusb 가 첫 실패를 '이름 없음'으로 기억해 다시 읽어도 계속 실패하므로 꼭 넘긴다."""
    for k in range(tries):
        try:
            name = util.get_string(dev, dev.iProduct, 0x0409) if dev.iProduct else ""
            if name:
                return name
        except Exception:
            pass
        if k + 1 < tries:
            time.sleep(wait)
    return ""


class RockUsbDevice:
    """USB 모듈은 실제 기기 객체를 만들 때에만 불러온다."""

    def __init__(self):
        import usb.core
        import usb.util
        import libusb_package

        self.allowed = []
        self.usb_util = usb.util
        backend = libusb_package.get_libusb1_backend()
        self.dev = usb.core.find(idVendor=0x2207, idProduct=0x330c, backend=backend)
        if self.dev is None:
            raise ValueError("2207:330C 기록 장치를 찾지 못했습니다")
        try:
            self.dev.set_configuration()
        except Exception:
            pass
        interface = self.dev.get_active_configuration()[(0, 0)]
        self.ep_out = usb.util.find_descriptor(interface, custom_match=lambda ep: not ep.bEndpointAddress & 0x80)
        self.ep_in = usb.util.find_descriptor(interface, custom_match=lambda ep: bool(ep.bEndpointAddress & 0x80))
        if self.ep_out is None or self.ep_in is None:
            raise ValueError("USB 전송 끝점을 찾지 못했습니다")
        try:
            usb.util.claim_interface(self.dev, interface.bInterfaceNumber)
        except Exception:
            pass
        self.product = read_product(self.dev, usb.util)
        self.tag = 0

    def _cbw(self, operation, lba, count, flags):
        if not 0 < count <= 65535:
            raise ValueError("USB 전송 섹터 수가 잘못되었습니다")
        self.tag = (self.tag + 1) & 0xffffffff
        packet = bytearray(31)
        packet[:4] = b"USBC"
        struct.pack_into("<II", packet, 4, self.tag, count * SECTOR)
        packet[12], packet[14], packet[15] = flags, 10, operation
        struct.pack_into(">I", packet, 17, lba)
        struct.pack_into(">H", packet, 22, count)
        return bytes(packet), self.tag

    def _status(self, tag, label):
        status = bytes(self.dev.read(self.ep_in.bEndpointAddress, 13, timeout=15000))
        if len(status) != 13 or status[:4] != b"USBS" or struct.unpack_from("<I", status, 4)[0] != tag or status[12] != 0:
            raise ValueError(f"USB {label} 상태가 잘못되었습니다")

    def read_lba(self, lba, count):
        packet, tag = self._cbw(0x14, lba, count, 0x80)
        self.dev.write(self.ep_out.bEndpointAddress, packet, timeout=15000)
        remaining = count * SECTOR
        data = bytearray()
        while remaining:
            chunk = bytes(self.dev.read(self.ep_in.bEndpointAddress, remaining, timeout=30000))
            if not chunk:
                raise ValueError("USB 읽기 데이터가 끊겼습니다")
            data.extend(chunk)
            remaining -= len(chunk)
        self._status(tag, "읽기")
        return bytes(data)

    def write_lba(self, lba, data):
        if not data or len(data) % SECTOR:
            raise ValueError("쓰기 데이터 정렬이 잘못되었습니다")
        guard(lba, len(data) // SECTOR, self.allowed)
        packet, tag = self._cbw(0x15, lba, len(data) // SECTOR, 0)
        self.dev.write(self.ep_out.bEndpointAddress, packet, timeout=15000)
        offset = 0
        while offset < len(data):
            sent = self.dev.write(self.ep_out.bEndpointAddress, data[offset:offset + 262144], timeout=30000)
            if sent <= 0:
                raise ValueError("USB 쓰기 데이터가 끊겼습니다")
            offset += sent
        self._status(tag, "쓰기")


def write_verify(device, name, start, count, chunks, expected_hash=None):
    """한 단계의 청크를 기록하고 즉시 되읽어 비교한다."""
    guard(start, count, device.allowed)
    digest = hashlib.sha256()
    done = 0
    next_percent = 5
    for block in chunks:
        check_stop()
        sectors = len(block) // SECTOR
        if not block or len(block) % SECTOR or done + sectors > count:
            raise ValueError(f"{name} 원본 청크 크기가 잘못되었습니다")
        lba = start + done
        guard(lba, sectors, device.allowed)
        device.write_lba(lba, block)
        if device.read_lba(lba, sectors) != block:
            raise ValueError(f"되읽기 불일치: {name}, LBA {lba}")
        digest.update(block)
        done += sectors
        if name == "super" and done * 100 >= next_percent * count:
            print(f"  super {done * 100 // count}%", flush=True)
            next_percent = (done * 100 // count // 5 + 1) * 5
    if done != count:
        raise ValueError(f"{name} 원본 길이가 부족합니다")
    result = digest.hexdigest()
    if expected_hash and result != expected_hash:
        raise ValueError(f"기록 중 {name} SHA256이 달라졌습니다")
    return result
