#!/usr/bin/env python3
"""실제 USB 없이 GPT, 파일 검증, 기록 보호를 시험한다."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import struct
import tempfile
import unittest
import uuid
import zlib
from pathlib import Path
from unittest.mock import patch

import flash_lineage as flash
from plf_common import (FORBIDDEN, GPT_BACKUP_LBA, SECTOR, STOCK_PARTITIONS,
                        TOTAL, RockUsbDevice, check_gpt_pair, guard)


def synthetic_gpt(super_count=4, stock=False):
    parts = dict(STOCK_PARTITIONS)
    if not stock:
        user_start = 1986560 + super_count
        parts["super"] = (1986560, super_count)
        parts["userdata"] = (user_start, 30539712 - user_start)
    entries = bytearray(32 * SECTOR)
    for index, (name, (start, count)) in enumerate(parts.items()):
        offset = index * 128
        entries[offset:offset + 16] = uuid.UUID(int=index + 1).bytes_le
        entries[offset + 16:offset + 32] = uuid.UUID(int=index + 100).bytes_le
        struct.pack_into("<QQ", entries, offset + 32, start, start + count - 1)
        label = name.encode("utf-16-le")
        entries[offset + 56:offset + 56 + len(label)] = label
    entry_crc = zlib.crc32(entries)
    disk = uuid.UUID("12345678-1234-5678-9abc-def012345678").bytes_le

    def header(current, alternate, entry_lba):
        data = bytearray(SECTOR)
        data[:8] = b"EFI PART"
        struct.pack_into("<III", data, 8, 0x10000, 92, 0)
        struct.pack_into("<QQQQ", data, 24, current, alternate, 34, TOTAL - 34)
        data[56:72] = disk
        struct.pack_into("<QIII", data, 72, entry_lba, 128, 128, entry_crc)
        struct.pack_into("<I", data, 16, zlib.crc32(data[:92]))
        return bytes(data)

    primary = bytes(SECTOR) + header(1, TOTAL - 1, 2) + bytes(entries)
    backup = bytes(entries) + header(TOTAL - 1, 1, GPT_BACKUP_LBA)
    return parts, primary, backup


def fixture_images(root, bad_hash=False, bad_gsi=False, bad_flags=False):
    parts, primary, backup = synthetic_gpt()
    (root / "gpt").mkdir()
    boot = b"ANDROID!" + bytes(SECTOR - 8)
    vbmeta = bytearray(2048 * SECTOR)
    vbmeta[:4] = b"AVB0"
    struct.pack_into(">I", vbmeta, 120, 0 if bad_flags else 1)
    files = {
        "super.img": b"S" * (4 * SECTOR),
        "boot.img": boot,
        "vbmeta.img": vbmeta,
        "gpt/primary.img": primary,
        "gpt/backup.img": backup,
        "manifest.txt": (
            "target=lineageos\nlineage=23.2\nstock_build=892\n"
            f"gsi_sha256={'0' * 64 if bad_gsi else flash.GSI_SHA256}\n"
            "super_sectors=4\n").encode(),
    }
    for name, contents in files.items():
        (root / name).write_bytes(contents)
    lines = []
    for name, contents in files.items():
        value = hashlib.sha256(contents).hexdigest()
        if bad_hash and name == "super.img":
            value = "0" * 64
        lines.append(f"{value}  {name}\n")
    (root / "SHA256SUMS").write_text("".join(lines), encoding="utf-8")
    return parts, primary, backup


class SparseDevice:
    def __init__(self, corrupt=False):
        self.product = "PLF02 RAM write"
        self.allowed = []
        self.blocks = {}
        self.writes = []
        self.corrupt = corrupt

    def load(self, lba, data):
        for offset in range(0, len(data), SECTOR):
            self.blocks[lba + offset // SECTOR] = data[offset:offset + SECTOR]

    def write_lba(self, lba, data):
        guard(lba, len(data) // SECTOR, self.allowed)
        self.writes.append(lba)
        self.load(lba, data)

    def read_lba(self, lba, count):
        data = b"".join(self.blocks.get(lba + i, bytes(SECTOR)) for i in range(count))
        if self.corrupt and self.writes and lba == self.writes[-1]:
            return bytes([data[0] ^ 1]) + data[1:]
        return data


class FlashTests(unittest.TestCase):
    def test_gpt_and_images(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            parts, primary, backup = fixture_images(root)
            self.assertEqual(check_gpt_pair(primary, backup)[0], parts)
            self.assertEqual(flash.check_images(root)[0], parts)
            self.assertEqual([s.name for s in flash.flash_plan(root, parts, flash.check_images(root)[1])],
                             ["super", "boot", "vbmeta", "security", "metadata", "userdata", "gpt_backup", "gpt_primary"])

    def test_guard_boundaries_and_default(self):
        for start, stop in FORBIDDEN:
            for lba in (start, stop - 1):
                with self.subTest(lba=lba), self.assertRaises(ValueError):
                    guard(lba, 1, [(0, TOTAL)])
            guard(start - 1, 1, [(start - 1, start)])
            guard(stop, 1, [(stop, stop + 1)])
            with self.assertRaises(ValueError):
                guard(start - 1, 2, [(start - 1, start + 1)])
        with self.assertRaises(ValueError):
            guard(0, 1)
        raw = RockUsbDevice.__new__(RockUsbDevice)
        raw.allowed = []
        with self.assertRaises(ValueError):
            raw.write_lba(0, bytes(SECTOR))

    def test_bad_inputs(self):
        for options, expected in (({"bad_hash": True}, "SHA256"),
                                  ({"bad_gsi": True}, "구글 포함판"),
                                  ({"bad_flags": True}, "vbmeta")):
            with self.subTest(options=options), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                fixture_images(root, **options)
                with self.assertRaisesRegex(ValueError, expected):
                    flash.check_images(root)

    def test_confirmation_mismatch(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixture_images(root)
            output = io.StringIO()
            with patch.dict(os.environ, {"PLF_CONFIRM": "RESTORE"}), contextlib.redirect_stdout(output):
                self.assertEqual(flash.main(["--image-dir", str(root), "--verify-only"]), 1)
            self.assertTrue(output.getvalue().splitlines()[-1].startswith("[중단]"))
            with patch.dict(os.environ, {"PLF_CONFIRM": "FLASH"}), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(flash.main(["--image-dir", str(root), "--verify-only"]), 0)

    def test_precheck_one_valid_gpt(self):
        _, primary, backup = synthetic_gpt()
        device = SparseDevice()
        device.load(0, primary)
        device.load(GPT_BACKUP_LBA, backup)
        damaged = bytearray(primary)
        damaged[SECTOR + 16] ^= 1
        device.load(0, damaged)
        with contextlib.redirect_stdout(io.StringIO()):
            flash.precheck_device(device)
        damaged_backup = bytearray(backup)
        damaged_backup[-SECTOR + 16] ^= 1
        device.load(GPT_BACKUP_LBA, damaged_backup)
        with self.assertRaises(ValueError):
            flash.precheck_device(device)

    def test_plan_order_and_readback_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.img"
            source.write_bytes(b"A" * SECTOR)
            plan = [flash.Step("super", 1986560, 1, source),
                    flash.Step("gpt_backup", GPT_BACKUP_LBA, 1, source),
                    flash.Step("gpt_primary", 0, 1, source)]
            device = SparseDevice()
            with contextlib.redirect_stdout(io.StringIO()):
                flash.execute_plan(device, plan)
            self.assertEqual(device.writes, [1986560, GPT_BACKUP_LBA, 0])
            self.assertEqual(device.allowed, [])
            failing = SparseDevice(corrupt=True)
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "되읽기"):
                flash.execute_plan(failing, plan)
            self.assertEqual(failing.writes, [1986560])
            self.assertEqual(failing.allowed, [])
            wrong_hash = [flash.Step("super", 1986560, 1, source, expected_hash="0" * 64),
                          plan[1], plan[2]]
            changed = SparseDevice()
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "SHA256"):
                flash.execute_plan(changed, wrong_hash)
            self.assertEqual(changed.writes, [])

    def test_stop_between_transfers(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "s.img"
            source.write_bytes(b"A" * SECTOR)
            device = SparseDevice()
            with patch.dict(os.environ, {"PLF_STOP_FILE": str(source)}), \
                    contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "중단"):
                flash.execute_plan(device, [flash.Step("super", 1986560, 1, source)])
            self.assertEqual(device.writes, [])

    def test_precheck_survives_torn_backup_header(self):
        _, primary, _ = synthetic_gpt()
        device = SparseDevice()
        device.load(0, primary)
        with contextlib.redirect_stdout(io.StringIO()):
            flash.precheck_device(device)

    def test_firmware_check(self):
        with tempfile.TemporaryDirectory() as folder:
            dump = Path(folder) / "d.img"
            for build, ok in ((b"892", True), (b"799", False)):
                dump.write_bytes(bytes(100) + b"ro.product.vendor.device=TOSS_Front\n"
                                 b"ro.vendor.build.version.incremental=" + build + b"\n")
                with patch.dict(flash.STOCK_PARTITIONS, {"super": (0, 8)}):
                    if ok:
                        flash.check_firmware(dump)
                    else:
                        self.assertRaises(ValueError, flash.check_firmware, dump)

    def test_restore_order(self):
        names = [step.name for step in flash.restore_plan(Path("dump.img"))]
        self.assertEqual(names, ["super", "boot", "metadata", "userdata", "vbmeta",
                                 "security", "gpt_backup", "gpt_primary"])


if __name__ == "__main__":
    unittest.main()
