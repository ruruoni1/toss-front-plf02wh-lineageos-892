#!/usr/bin/env python3
"""설치된 리니지OS에 선택 기능만 넣거나 뺀다.

OS 안의 쓰지 않는 파일 세 개(원격 접속 스크립트와 그 설정, 퀄컴 통신칩용 앱)의 자리만 바꾼다.
앱과 저장된 내용, 부팅 영역은 쓰지 않는다. 실제 기록은 PLF_CONFIRM=FEATURES 일 때만 한다.
"""
import argparse, io, os, re, struct, sys, zipfile
from pathlib import Path
from plf_common import SECTOR, RockUsbDevice, check_stop, guard
from flash_lineage import precheck_device, _parse_manifest

FEATURES = ("led", "volume", "quiet", "fast", "nolock")
DEFAULTS = ("quiet", "fast", "nolock")      # 앱이 아니라 도우미가 처음 한 번 바꾸는 설정
SUPER, SYSTEM, BS = 1986560, 2048 * SECTOR, 4096       # super 시작 섹터, super 안 system 위치, ext4 칸 크기
# 구글 포함판(GSI_SHA256)에서 확인한 위치: 경로, 아이노드, 시작 칸, 칸 수, 원래 크기
RC = ("/system/etc/init/phh-remotectl.rc", 321)
SH = ("/system/bin/phh-remotectl.sh", 187)
APK = ("/system/app/QcRilAm/QcRilAm.apk", 46732)
APK_DIR = "/system/app/QcRilAm"
FUTURE = 2114380800   # 2037-01-01. 폴더 날짜가 앞서야 안드로이드가 기억해 둔 옛 앱 정보를 쓰지 않는다.
HERE = Path(__file__).resolve().parent


class Ext4:
    """super 안 system 파일 시스템에서 파일 위치만 찾는 읽기 전용 도구."""
    def __init__(self, read):
        self.read = read
        s = read(1024, 1024); u = lambda o: struct.unpack_from("<I", s, o)[0]
        if s[56:58] != b"\x53\xef" or 1024 << u(24) != BS or u(100) & 0x4400:
            raise ValueError("OS 파일 시스템 종류가 예상과 다릅니다")
        self.ipg, self.first, self.isize = u(40), u(20), struct.unpack_from("<H", s, 88)[0]
        self.dsize = struct.unpack_from("<H", s, 254)[0] if u(96) & 0x80 else 32
        self.id = s[104:120] + s[40:44] + s[88:90]
    def inode_at(self, ino):
        group, index = divmod(ino - 1, self.ipg)
        table = struct.unpack("<I", self.read((self.first + 1) * BS + group * self.dsize + 8, 4))[0]
        return table * BS + index * self.isize
    def extents(self, raw):
        magic, n, _, depth = struct.unpack_from("<4H", raw, 40)
        if magic != 0xF30A or depth or n > 4: raise ValueError("파일 배치가 예상과 다릅니다")
        return [struct.unpack_from("<IHHI", raw, 52 + 12 * i) for i in range(n)]
    def lookup(self, path):
        ino = 2
        for part in path.strip("/").split("/"):
            raw = self.read(self.inode_at(ino), self.isize); found = None
            for _, count, _, start in self.extents(raw):
                data = self.read(start * BS, count * BS)
                for o in range(0, len(data), BS):       # 큰 폴더의 색인 칸도 항목 형식을 지키므로 그대로 훑는다
                    p = o
                    while p < o + BS:
                        i, ln, nl = struct.unpack_from("<IHB", data, p)
                        if ln < 8: break
                        if i and data[p + 8:p + 8 + nl] == part.encode(): found = i
                        p += ln
            if found is None: raise ValueError(f"OS 안에 파일이 없습니다: {path}")
            ino = found
        return ino


def parse(text):
    chosen = tuple(f for f in (text or "").split(",") if f)
    if any(f not in FEATURES for f in chosen) or len(set(chosen)) != len(chosen): raise ValueError("기능 이름이 잘못되었습니다")
    return tuple(f for f in FEATURES if f in chosen)


def payload(chosen, folder=HERE / "features"):
    """고른 기능에 맞는 파일 세 개. 앱이 필요 없으면 apk 는 None(원래 앱)."""
    sh = (folder / "helper.sh").read_bytes(); rc = (folder / "helper.rc").read_bytes()
    if sh.count(b"@OPTS@") != 1 or b"\r" in sh + rc: raise ValueError("도우미 파일이 잘못되었습니다")
    sh = sh.replace(b"@OPTS@", " ".join(f for f in chosen if f in DEFAULTS).encode())
    ui = [f for f in chosen if f in ("led", "volume")]
    apk = (folder / f"tools-{'both' if len(ui) == 2 else ui[0]}.apk").read_bytes() if ui else None
    return rc, sh, apk


class Target:
    """원본 super.img 에서 위치를 정하고, 쓸 칸 목록을 만든다."""
    def __init__(self, image):
        f = self.f = open(image, "rb")
        def read(off, n): f.seek(SYSTEM + off); return f.read(n)
        self.read = read; fs = self.fs = Ext4(read); self.files = {}; self.fields = {}   # fields: 우리가 바꾸는 아이노드 칸
        for path, size in (RC, SH, APK):
            ino = fs.lookup(path); at = fs.inode_at(ino); raw = read(at, fs.isize); ext = fs.extents(raw)
            if struct.unpack_from("<I", raw, 4)[0] != size or raw[1] >> 4 != 8 or len(ext) != 1 or ext[0][0]:
                raise ValueError(f"OS 파일이 예상과 다릅니다: {path}")
            self.files[path] = (at, ext[0][3], ext[0][1]); self.fields[at + 4] = 4
        d = fs.inode_at(fs.lookup(APK_DIR)); self.fields[d + 16] = 4; self.dir = d; self.fields[self.files[APK[0]][0] + 16] = 4
        self.data = {b for _, s, n in self.files.values() for b in range(s, s + n)}
        self.meta = {o // BS for o in self.fields}
        if self.data & self.meta: raise ValueError("OS 배치가 예상과 다릅니다")
    def blocks(self, chosen, original=False):
        """{칸 번호: 4KB 내용}. original 은 처음 설치한 상태(앱 폴더 날짜만 예외)로 되돌린다."""
        out = {b: bytearray(self.read(b * BS, BS)) for b in self.data | self.meta}
        def field(off, value): struct.pack_into("<I", out[off // BS], off % BS, value)
        if not original:
            for (path, _), new in zip((RC, SH, APK), payload(chosen)):
                if new is None: continue
                at, start, count = self.files[path]
                if len(new) > count * BS: raise ValueError(f"자리보다 큽니다: {path}")
                new_all = new.ljust(count * BS, b"\0")
                for i in range(count): out[start + i][:] = new_all[i * BS:i * BS + BS]
                field(at + 4, len(new))
        field(self.dir + 16, FUTURE); field(self.files[APK[0]][0] + 16, FUTURE)
        return {b: bytes(v) for b, v in out.items()}
    def masked(self, block, data):
        data = bytearray(data)
        for off, n in self.fields.items():
            if off // BS == block: data[off % BS:off % BS + n] = bytes(n)
        return bytes(data)


def lba(block): return SUPER + (SYSTEM + block * BS) // SECTOR


def inspect(device, target):
    """단말기의 OS가 원본과 같은 배치인지 확인한다. 바꿀 자리 밖이 다르면 멈춘다."""
    with_head = device.read_lba(SUPER, 2048)
    target.f.seek(0)
    if with_head != target.f.read(2048 * SECTOR): raise ValueError("OS 영역 배치가 다릅니다. 이 프로그램으로 설치한 리니지OS인지 확인하세요")
    def read(off, n):
        first = off // SECTOR; last = (off + n - 1) // SECTOR
        data = device.read_lba(SUPER + SYSTEM // SECTOR + first, last - first + 1); return data[off - first * SECTOR:off - first * SECTOR + n]
    fs = Ext4(read)
    if fs.id != target.fs.id: raise ValueError("단말기의 OS가 설치 이미지와 다른 판입니다")
    for path, (at, _, _) in target.files.items():
        if fs.inode_at(fs.lookup(path)) != at: raise ValueError(f"단말기의 OS 배치가 다릅니다: {path}")
    now = {b: device.read_lba(lba(b), 8) for b in sorted(target.data | target.meta)}
    for b in target.meta:
        if target.masked(b, now[b]) != target.masked(b, target.read(b * BS, BS)): raise ValueError("단말기의 OS 파일 정보가 예상과 다릅니다")
    return now


def current(target, now):
    """지금 들어 있는 기능. 이 프로그램의 예전 판이 넣은 것도 알아본다. 모르는 내용이면 None."""
    if all(now[b] == target.read(b * BS, BS) for b in target.data): return ()
    def content(path):
        at, start, count = target.files[path]; size = struct.unpack_from("<I", now[(at + 4) // BS], (at + 4) % BS)[0]
        return b"".join(now[start + i] for i in range(count))[:size]
    found = set(); at, start, count = target.files[APK[0]]
    if any(now[start + i] != target.read((start + i) * BS, BS) for i in range(count)):
        try: text = zipfile.ZipFile(io.BytesIO(content(APK[0]))).read("AndroidManifest.xml").replace(b"\0", b"")
        except (zipfile.BadZipFile, KeyError, ValueError, OSError): return None
        if b"kr.goverse.fronttools" not in text: return None
        found |= {f for f, name in (("led", b"LedActivity"), ("volume", b"VolumeActivity")) if name in text}
    m = re.search(rb'^OPTS="([a-z ]*)"$', content(SH[0]), re.M)
    if m: found |= set(m.group(1).decode().split()) & set(DEFAULTS)
    return tuple(f for f in FEATURES if f in found)


def describe(target, now):
    if all(now[b] == target.read(b * BS, BS) for b in target.data): return "기본 OS"
    for bits in range(1 << len(FEATURES)):
        chosen = tuple(f for i, f in enumerate(FEATURES) if bits >> i & 1)
        want = target.blocks(chosen)
        if all(now[b] == want[b] for b in want): return "기능: " + (", ".join(chosen) or "없음")
    return "다른 판의 기능"


def write(device, target, want, now):
    """내용을 먼저, 파일 정보를 나중에 쓴다. 중간에 끊겨도 다시 실행하면 이어진다."""
    todo = [b for b in sorted(target.data) + sorted(target.meta) if now[b] != want[b]]
    device.allowed = [(lba(b), lba(b) + 8) for b in todo]
    try:
        for b in todo:
            check_stop(); guard(lba(b), 8, device.allowed); device.write_lba(lba(b), want[b])
            if device.read_lba(lba(b), 8) != want[b]: raise ValueError("되읽기 불일치")
        for b in want:
            if device.read_lba(lba(b), 8) != want[b]: raise ValueError("최종 확인 불일치")
    finally: device.allowed = []
    return len(todo)


def main(argv=None):
    p = argparse.ArgumentParser(description="리니지OS 선택 기능 넣기·빼기")
    p.add_argument("--image-dir", type=Path, required=True); g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--features", help="쉼표로 구분: led,volume,quiet,fast,nolock (빈 값이면 모두 빼기)"); g.add_argument("--original", action="store_true")
    p.add_argument("--check", action="store_true", help="읽기 전용 점검"); p.add_argument("--verify-only", action="store_true", help="USB 없이 파일만 점검")
    try:
        a = p.parse_args(argv); chosen = () if a.original else parse(a.features)
        _parse_manifest(a.image_dir / "manifest.txt"); target = Target(a.image_dir / "super.img"); want = target.blocks(chosen, a.original)
        if a.verify_only: print("[점검 완료] 기능 파일과 넣을 자리 확인", flush=True); return 0
        device = RockUsbDevice(); precheck_device(device); now = inspect(device, target); print("[확인] 지금 상태 —", describe(target, now), flush=True)
        have = current(target, now); print("[들어 있는 기능]", "모름" if have is None else ",".join(have) or "없음", flush=True)
        if a.check or os.environ.get("PLF_CONFIRM") != "FEATURES": print("[점검 완료] 기기에 기록하지 않았습니다", flush=True); return 0
        n = write(device, target, want, now); print(f"[완료] 기능 {', '.join(chosen) or '없음'} — {n * 4}KB 기록과 되읽기 일치", flush=True); return 0
    except Exception as exc:
        print(f"[중단] {exc}", flush=True); return 1


if __name__ == "__main__":
    sys.exit(main())
