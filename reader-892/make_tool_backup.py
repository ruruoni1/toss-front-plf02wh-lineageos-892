#!/usr/bin/env python3
"""검증한 순정 전체 덤프를 tf-fw-tool 백업 폴더로 분할한다."""

from __future__ import annotations

import argparse
import datetime
import hashlib
import shutil
import sys
from pathlib import Path

from flash_lineage import check_dump
from plf_common import GPT_BACKUP_LBA, SECTOR, STOCK_PARTITIONS, WR_CHUNK, disk_guid


def copy_region(source, target: Path, start: int, count: int):
    digest = hashlib.sha256()
    source.seek(start * SECTOR)
    with target.open("wb") as output:
        remaining = count
        while remaining:
            sectors = min(remaining, WR_CHUNK)
            block = source.read(sectors * SECTOR)
            if len(block) != sectors * SECTOR:
                raise ValueError(f"덤프 읽기 길이가 부족합니다: {target.name}")
            output.write(block)
            digest.update(block)
            remaining -= sectors
    return digest.hexdigest()


def make_backup(dump: Path, outdir: Path):
    parts, guid = check_dump(dump)
    if outdir.exists() and (not outdir.is_dir() or any(outdir.iterdir())):
        raise ValueError("출력 폴더가 비어 있지 않습니다")
    existing = outdir
    while not existing.exists():
        existing = existing.parent
    free = shutil.disk_usage(existing).free
    if free < 4 * 1024 ** 3:
        raise ValueError("디스크 여유 공간이 4GiB 미만입니다")
    outdir.mkdir(parents=True, exist_ok=True)
    sums = []
    regions = [("EFI_part.img", 0, 8192)]
    regions.extend((f"{name}.img", start, count) for name, (start, count) in parts.items() if name != "userdata")
    regions.append(("gpt_tail.img", GPT_BACKUP_LBA, 33))
    with dump.open("rb") as source:
        for filename, start, count in regions:
            digest = copy_region(source, outdir / filename, start, count)
            sums.append(f"{digest}  {filename}\n")
            print(f"[완료] {filename}", flush=True)
    with (outdir / "partitions.tsv").open("w", encoding="utf-8", newline="\n") as output:
        for name, (start, count) in parts.items():
            output.write(f"{name}\t{start}\t{count}\n")
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    (outdir / "info.txt").write_text(
        f"created={now}\n"
        "tool=assembled-from-full-dump\n"
        f"disk_guid={disk_guid(guid)}\n"
        "userdata=skipped\n"
        "stock_build=892\n"
        "vendor_device=TOSS_Front\n"
        "vendor_sepolicy=30.0\n"
        "stock_super=yes\n", encoding="utf-8")
    (outdir / "SHA256SUMS").write_text("".join(sums), encoding="utf-8", newline="\n")
    print("[변환 완료] 백업 폴더와 해시 목록을 만들었습니다", flush=True)


def main(argv=None):
    class Parser(argparse.ArgumentParser):
        def error(self, message):
            raise ValueError(f"명령줄 인자가 잘못되었습니다: {message}")

    parser = Parser(description="순정 전체 덤프를 도구 백업 폴더로 변환")
    parser.add_argument("dump", type=Path, metavar="DUMP")
    parser.add_argument("outdir", type=Path, metavar="OUTDIR")
    try:
        args = parser.parse_args(argv)
        make_backup(args.dump, args.outdir)
        return 0
    except Exception as exc:
        print(f"[중단] {exc}", flush=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
