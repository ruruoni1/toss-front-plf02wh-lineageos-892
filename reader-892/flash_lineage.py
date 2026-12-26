#!/usr/bin/env python3
"""검증한 LineageOS 이미지 설치 또는 순정 전체 덤프 복원."""

from __future__ import annotations

import argparse
import os
import re
import struct
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from plf_common import (GPT_BACKUP_LBA, SECTOR, STOCK_PARTITIONS, TOTAL,
                        WR_CHUNK, RockUsbDevice, check_gpt_pair, guard,
                        parse_gpt, stream_hash, write_verify)

GSI_SHA256 = "22b3c069445cc3d54819361a1636f7b27ff455dc547f300b868cecddb1b2e22d"
REQUIRED = ("super.img", "boot.img", "vbmeta.img", "gpt/primary.img",
            "gpt/backup.img", "manifest.txt")


@dataclass(frozen=True)
class Step:
    name: str
    start: int
    count: int
    source: Path | None = None
    source_lba: int = 0
    zero: bool = False
    expected_hash: str | None = None


def _read_region(path: Path, lba: int, count: int) -> bytes:
    with path.open("rb") as source:
        source.seek(lba * SECTOR)
        data = source.read(count * SECTOR)
    if len(data) != count * SECTOR:
        raise ValueError(f"원본 파일 길이가 부족합니다: {path.name}")
    return data


def _check_layout(parts, stock=False):
    if set(parts) != set(STOCK_PARTITIONS):
        raise ValueError("GPT 파티션 이름이 순정 배치와 다릅니다")
    for name, layout in STOCK_PARTITIONS.items():
        if name not in ("super", "userdata") or stock:
            if parts[name] != layout:
                raise ValueError(f"GPT {name} 배치가 순정과 다릅니다")
    if not stock:
        super_start, super_count = parts["super"]
        user_start, user_count = parts["userdata"]
        if super_start != 1986560 or user_start != super_start + super_count or user_start + user_count != 30539712:
            raise ValueError("super/userdata 경계가 잘못되었습니다")
        if super_count <= 0 or user_count < 131072:
            raise ValueError("super/userdata 크기가 잘못되었습니다")


def _check_boot(data: bytes):
    if not data.startswith(b"ANDROID!"):
        raise ValueError("boot 이미지 매직이 잘못되었습니다")


def _check_vbmeta(data: bytes, flags: int):
    if not data.startswith(b"AVB0") or struct.unpack_from(">I", data, 120)[0] != flags:
        raise ValueError("vbmeta 매직 또는 flags가 잘못되었습니다")


def _parse_sums(path: Path):
    sums = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        fields = line.split(None, 1)
        if len(fields) != 2 or len(fields[0]) != 64 or any(c not in "0123456789abcdefABCDEF" for c in fields[0]):
            raise ValueError("SHA256SUMS 형식이 잘못되었습니다")
        name = fields[1].lstrip("*")
        if name in sums or Path(name).is_absolute() or ".." in Path(name).parts or name.startswith("/"):
            raise ValueError("SHA256SUMS 파일명이 잘못되었습니다")
        sums[name] = fields[0].lower()
    if not set(REQUIRED).issubset(sums):
        raise ValueError("SHA256SUMS에 필수 파일이 없습니다")
    return sums


def _parse_manifest(path: Path):
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        if "=" not in line:
            raise ValueError("manifest 형식이 잘못되었습니다")
        key, value = line.split("=", 1)
        if not key or key in values:
            raise ValueError("manifest 항목이 중복되거나 비어 있습니다")
        values[key] = value.strip()
    if values.get("gsi_sha256", "").lower() != GSI_SHA256:
        raise ValueError("구글 포함판이 아닙니다")
    for key, wanted in (("target", "lineageos"), ("lineage", "23.2"), ("stock_build", "892")):
        if values.get(key) != wanted:
            raise ValueError(f"manifest {key} 값이 잘못되었습니다")
    return values


def check_images(directory: Path):
    directory = Path(directory)
    sums = _parse_sums(directory / "SHA256SUMS")
    for name in REQUIRED:
        path = directory / name
        if not path.is_file() or stream_hash(path) != sums[name]:
            raise ValueError(f"이미지 SHA256 불일치: {name}")
    manifest = _parse_manifest(directory / "manifest.txt")
    primary = (directory / "gpt/primary.img").read_bytes()
    backup = (directory / "gpt/backup.img").read_bytes()
    if len(primary) != 34 * SECTOR or len(backup) != 33 * SECTOR:
        raise ValueError("GPT 이미지 크기가 잘못되었습니다")
    parts, _, _ = check_gpt_pair(primary, backup)
    _check_layout(parts)
    super_size = (directory / "super.img").stat().st_size
    try:
        manifest_sectors = int(manifest["super_sectors"])
    except (KeyError, ValueError) as exc:
        raise ValueError("manifest super_sectors가 잘못되었습니다") from exc
    if super_size != parts["super"][1] * SECTOR or manifest_sectors != parts["super"][1]:
        raise ValueError("super 이미지와 GPT 크기가 다릅니다")
    boot = directory / "boot.img"
    if boot.stat().st_size % SECTOR or not 0 < boot.stat().st_size <= STOCK_PARTITIONS["boot"][1] * SECTOR:
        raise ValueError("boot 이미지 크기가 잘못되었습니다")
    _check_boot(_read_region(boot, 0, 1))
    vbmeta = directory / "vbmeta.img"
    if vbmeta.stat().st_size != 2048 * SECTOR:
        raise ValueError("vbmeta 이미지 크기가 잘못되었습니다")
    _check_vbmeta(_read_region(vbmeta, 0, 1), 1)
    return parts, sums


def check_firmware(path: Path):
    """덤프의 super 안 build.prop 값으로 PLF02WH 892 펌웨어인지 확인한다."""
    pattern = re.compile(rb"ro\.(vendor\.build\.version\.incremental|product\.vendor\.device)=([ -~]{1,40})\n")
    start, count = STOCK_PARTITIONS["super"]
    found = {}
    tail = b""
    with path.open("rb") as source:
        source.seek(start * SECTOR)
        remaining = count * SECTOR
        while remaining and len(found) < 2:
            block = source.read(min(16 * 1024 * 1024, remaining))
            if not block:
                break
            remaining -= len(block)
            for match in pattern.finditer(tail + block):
                found[match.group(1)] = match.group(2)
            tail = block[-128:]
    build = found.get(b"vendor.build.version.incremental", b"?").decode()
    device = found.get(b"product.vendor.device", b"?").decode()
    if (device, build) != ("TOSS_Front", "892"):
        raise ValueError(f"순정 892 덤프가 아닙니다 (기기 {device}, 펌웨어 {build})")


def check_dump(path: Path):
    path = Path(path)
    if path.stat().st_size != TOTAL * SECTOR:
        raise ValueError("순정 덤프 크기가 잘못되었습니다")
    primary = _read_region(path, 0, 34)
    backup = _read_region(path, GPT_BACKUP_LBA, 33)
    parts, guid, _ = check_gpt_pair(primary, backup)
    _check_layout(parts, stock=True)
    _check_boot(_read_region(path, STOCK_PARTITIONS["boot"][0], 1))
    _check_vbmeta(_read_region(path, STOCK_PARTITIONS["vbmeta"][0], 1), 0)
    check_firmware(path)
    return parts, guid


def flash_plan(directory: Path, parts, sums):
    directory = Path(directory)
    super_start, super_count = parts["super"]
    user_start, _ = parts["userdata"]
    boot_count = (directory / "boot.img").stat().st_size // SECTOR
    return [
        Step("super", super_start, super_count, directory / "super.img", expected_hash=sums["super.img"]),
        Step("boot", 51200, boot_count, directory / "boot.img", expected_hash=sums["boot.img"]),
        Step("vbmeta", 49152, 2048, directory / "vbmeta.img", expected_hash=sums["vbmeta.img"]),
        Step("security", 8192, 8192, zero=True),
        Step("metadata", 1951744, 32768, zero=True),
        Step("userdata", user_start, 131072, zero=True),
        Step("gpt_backup", GPT_BACKUP_LBA, 33, directory / "gpt/backup.img", expected_hash=sums["gpt/backup.img"]),
        Step("gpt_primary", 0, 34, directory / "gpt/primary.img", expected_hash=sums["gpt/primary.img"]),
    ]


def restore_plan(path: Path):
    path = Path(path)
    return [
        Step("super", 1986560, 4194304, path, 1986560),
        Step("boot", 51200, 81920, path, 51200),
        Step("metadata", 1951744, 32768, path, 1951744),
        Step("userdata", 6180864, 131072, zero=True),
        Step("vbmeta", 49152, 2048, path, 49152),
        Step("security", 8192, 8192, path, 8192),
        Step("gpt_backup", GPT_BACKUP_LBA, 33, path, GPT_BACKUP_LBA),
        Step("gpt_primary", 0, 34, path, 0),
    ]


def step_chunks(step: Step):
    if step.zero:
        zero = bytes(WR_CHUNK * SECTOR)
        for offset in range(0, step.count, WR_CHUNK):
            yield zero[:min(WR_CHUNK, step.count - offset) * SECTOR]
    else:
        with step.source.open("rb") as source:
            source.seek(step.source_lba * SECTOR)
            for offset in range(0, step.count, WR_CHUNK):
                size = min(WR_CHUNK, step.count - offset) * SECTOR
                block = source.read(size)
                if len(block) != size:
                    raise ValueError(f"{step.name} 원본이 중간에 끊겼습니다")
                yield block


def precheck_device(device):
    if "write" not in (device.product or "").lower():
        raise ValueError("기기 product에 'write'가 없습니다")
    # 용량은 아래에서 CRC 가 맞는 GPT 헤더의 위치(현재/상대 LBA)로 확인한다.
    # 한쪽 GPT 를 쓰다 끊겨도 다른 쪽으로 다시 설치·복구할 수 있어야 한다.
    valid = []
    for label, lba, count, offset, current, alternate, entries in (
        ("주", 0, 34, SECTOR, 1, TOTAL - 1, 2),
        ("백업", GPT_BACKUP_LBA, 33, 32 * SECTOR, TOTAL - 1, 1, GPT_BACKUP_LBA),
    ):
        try:
            parts, _, _ = parse_gpt(device.read_lba(lba, count), offset, current, alternate, entries)
            _check_layout(parts)
            valid.append(label)
        except ValueError:
            continue
    if not valid:
        raise ValueError("기기 주 GPT와 백업 GPT가 모두 유효하지 않습니다")
    print(f"[확인] 기기 GPT: {', '.join(valid)}", flush=True)


def _compare_step(device, step: Step, full=False):
    offsets = range(0, step.count, WR_CHUNK) if full else sorted(set((0, ((step.count - 1) // WR_CHUNK) * WR_CHUNK)))
    with (step.source.open("rb") if not step.zero else open(os.devnull, "rb")) as source:
        for offset in offsets:
            count = min(WR_CHUNK, step.count - offset)
            if step.zero:
                expected = bytes(count * SECTOR)
            else:
                source.seek((step.source_lba + offset) * SECTOR)
                expected = source.read(count * SECTOR)
            if len(expected) != count * SECTOR or device.read_lba(step.start + offset, count) != expected:
                raise ValueError(f"최종 확인 불일치: {step.name}, LBA {step.start + offset}")


def _counted(chunks, done, total):
    """기록할 조각을 그대로 넘기면서 전체 진행률만 알린다."""
    shown = time.monotonic()
    for block in chunks:
        yield block
        done += len(block) // SECTOR
        if time.monotonic() - shown >= 1:
            shown = time.monotonic(); print(f"{min(99.0, done * 100 / total):5.1f}%  기록 중", flush=True)


def execute_plan(device, plan):
    done, total = 0, sum(step.count for step in plan)
    device.allowed = [(step.start, step.start + step.count) for step in plan]
    try:
        for step in plan:
            guard(step.start, step.count, device.allowed)
            if step.expected_hash and stream_hash(step.source) != step.expected_hash:
                raise ValueError(f"기록 전 {step.name} SHA256이 달라졌습니다")
            write_verify(device, step.name, step.start, step.count, _counted(step_chunks(step), done, total), step.expected_hash)
            done += step.count
            print(f"[완료] {step.name}", flush=True)
        for step in plan:
            _compare_step(device, step, full=step.name != "super")
        print("[기록 완료] 모든 단계와 최종 되읽기 검증을 마쳤습니다", flush=True)
    finally:
        device.allowed = []


def _mode(args, confirm):
    wanted = "RESTORE" if args.restore else "FLASH"
    if confirm and confirm not in ("FLASH", "RESTORE"):
        raise ValueError("PLF_CONFIRM 값이 잘못되었습니다")
    if confirm and confirm != wanted:
        raise ValueError("PLF_CONFIRM과 실행 모드가 엇갈립니다")
    return bool(confirm == wanted and not args.check and not args.verify_only)


def main(argv=None):
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            raise ValueError(f"명령줄 인자가 잘못되었습니다: {message}")

    parser = Parser(description="LineageOS 이미지 검증, 기록 또는 순정 덤프 복원")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--image-dir", type=Path, help="설치 이미지 폴더")
    group.add_argument("--restore", type=Path, metavar="DUMP", help="순정 전체 덤프")
    parser.add_argument("--check", action="store_true", help="읽기 전용 점검")
    parser.add_argument("--verify-only", action="store_true", help="USB 없이 파일만 점검")
    try:
        args = parser.parse_args(argv)
        do_write = _mode(args, os.environ.get("PLF_CONFIRM", ""))
        if args.restore:
            check_dump(args.restore)
            plan = restore_plan(args.restore)
        else:
            parts, sums = check_images(args.image_dir)
            plan = flash_plan(args.image_dir, parts, sums)
        for step in plan:
            guard(step.start, step.count, [(step.start, step.start + step.count)])
        print("[확인] 원본 파일과 기록 계획 검증 완료", flush=True)
        if args.verify_only:
            print("[점검 완료] USB를 열지 않았습니다", flush=True)
            return 0
        device = RockUsbDevice()
        precheck_device(device)
        if not do_write:
            print("[점검 완료] 기기에 기록하지 않았습니다", flush=True)
            return 0
        execute_plan(device, plan)
        return 0
    except Exception as exc:
        print(f"[중단] {exc}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
