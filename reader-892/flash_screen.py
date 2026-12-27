#!/usr/bin/env python3
"""설치한 리니지OS의 켜지는 화면을 바꾼다: 고버스TV(goverse) 또는 원래 화면(original).

바꾸는 곳은 boot 안의 로고 그림 두 장과 그 확인 값, 거기에 맞춰 다시 서명한 vbmeta, OS 안의 움직이는 화면 파일뿐이다.
실제 기록은 PLF_CONFIRM=SCREEN 일 때만 한다. 쓰다가 잘못되면 바로 직전 내용으로 되돌린다.
끝난 값: 0 완료, 1 바꾸지 않음, 2 되돌리지 못함(다시 설치해야 함)
"""
import argparse, base64, hashlib, os, re, struct, sys, zlib
from pathlib import Path
import flash_features as F
from plf_common import SECTOR, STOCK_PARTITIONS, RockUsbDevice, check_stop, guard
from flash_lineage import _check_boot, _check_vbmeta, _parse_manifest, precheck_device

NAMES = {"goverse": "고버스TV", "original": "원래 화면"}
ANIM, PAGE, BS, STEP = "/system/product/media/bootanimation.zip", 2048, 4096, 1024     # STEP: 한 번에 옮기는 섹터
LOGOS, PIXELS = ("logo.bmp", "logo_kernel.bmp"), 800 * 1280 * 3
BOOT, VBMETA = STOCK_PARTITIONS["boot"][0], STOCK_PARTITIONS["vbmeta"][0]
SHA256 = bytes.fromhex("3031300d060960864801650304020105000420")


# ---- 서명 키(설치 파일을 만들 때 이 PC에서 생긴 것) ----
def read_key(path):
    """PEM 개인 키에서 (n, d). PKCS#1 과 PKCS#8 모두 읽는다."""
    text = Path(path).read_text("ascii"); der = base64.b64decode("".join(re.search(r"-----BEGIN (?:RSA )?PRIVATE KEY-----(.*?)-----END", text, re.S).group(1).split()))
    def item(at):
        tag, n, at = der[at], der[at + 1], at + 2
        if n & 0x80: k = n & 0x7F; n = int.from_bytes(der[at:at + k], "big"); at += k
        return tag, at, at + n
    def inside(at, end):
        out = []
        while at < end: out.append(item(at)); at = out[-1][2]
        return out
    top = inside(*item(0)[1:])
    if top[1][0] == 0x30: top = inside(*item(top[2][1])[1:])           # PKCS#8 안의 PKCS#1
    num = lambda k: int.from_bytes(der[top[k][1]:top[k][2]], "big")
    return num(1), num(3)


def sign(data, key, size):
    t = SHA256 + hashlib.sha256(data).digest(); m = b"\0\1" + b"\xff" * (size - 3 - len(t)) + b"\0" + t
    return pow(int.from_bytes(m, "big"), key[1], key[0]).to_bytes(size, "big")


# ---- boot ----
def boot_id(d):
    """boot 머리글에 적히는 내용 확인 값(SHA-1)."""
    h, p = hashlib.sha1(), PAGE
    for at in (8, 16, 24, 1632, 1648):          # kernel, ramdisk, second, dtbo, dtb
        n = struct.unpack_from("<I", d, at)[0]; h.update(d[p:p + n]); h.update(struct.pack("<I", n)); p += (n + PAGE - 1) // PAGE * PAGE
    return h.digest()


def logos(d):
    """boot 안의 로고 두 장: (확인 값 위치, 파일 시작, 파일 크기, 그림 시작)."""
    k, r = struct.unpack_from("<I", d, 8)[0], struct.unpack_from("<I", d, 16)[0]; up = lambda n: (n + PAGE - 1) // PAGE * PAGE
    base = PAGE + up(k) + up(r)
    if d[base:base + 4] != b"RSCE": raise ValueError("boot 안의 그림 자리가 예상과 다릅니다")
    first, size, count = d[base + 9], d[base + 10], struct.unpack_from("<I", d, base + 12)[0]; out = []
    for i in range(count):
        e = base + (first + i * size) * 512
        if d[e:e + 4] != b"ENTR": raise ValueError("boot 안의 그림 목록이 예상과 다릅니다")
        if d[e + 4:e + 224].split(b"\0")[0].decode("ascii", "replace") not in LOGOS: continue
        off, n = struct.unpack_from("<II", d, e + 260); off = base + off * 512
        start = struct.unpack_from("<I", d, off + 10)[0]
        if d[off:off + 2] != b"BM" or struct.unpack_from("<iiHHI", d, off + 18) != (800, -1280, 1, 24, 0) or start + PIXELS > n: raise ValueError("로고 그림의 모양이 예상과 다릅니다")
        out.append((e + 224, off, n, off + start))
    if len(out) != 2: raise ValueError("로고 그림 두 장을 찾지 못했습니다")
    return out


def make_boot(old, pixels):
    d = bytearray(old)
    if len(pixels) != PIXELS or boot_id(d) != d[576:596]: raise ValueError("boot 확인 값이 예상과 다릅니다")
    for at, off, n, start in logos(old):
        if hashlib.sha1(d[off:off + n]).digest() != d[at:at + 20]: raise ValueError("로고 확인 값이 예상과 다릅니다")
        d[start:start + PIXELS] = pixels; d[at:at + 20] = hashlib.sha1(d[off:off + n]).digest()
    d[576:596] = boot_id(d); return bytes(d)


def outside(d, places):
    """로고와 확인 값 자리를 비운 내용의 지문. 이 값이 같으면 로고 말고는 같은 boot 이다."""
    d = bytearray(d); d[576:596] = bytes(20)
    for at, _, _, start in places: d[at:at + 20] = bytes(20); d[start:start + PIXELS] = bytes(PIXELS)
    return hashlib.sha256(d).digest()


# ---- vbmeta ----
def make_vbmeta(old, boot, new, key):
    v = bytearray(old); auth, aux = struct.unpack_from(">QQ", v, 12); ho, hs, so, ss = struct.unpack_from(">4Q", v, 32); o, n = struct.unpack_from(">QQ", v, 96)
    ho, so, aux_at = 256 + ho, 256 + so, 256 + auth; signed = lambda: bytes(v[:256] + v[aux_at:aux_at + aux])
    if hashlib.sha256(signed()).digest() != v[ho:ho + hs] or sign(signed(), key, ss) != v[so:so + ss]: raise ValueError("서명 키가 이 설치 파일의 것이 아닙니다")
    p, end, done = aux_at + o, aux_at + o + n, 0
    while p < end:
        tag, size = struct.unpack_from(">QQ", v, p)
        if tag == 2:
            length, alg, nl, sl, dl = struct.unpack_from(">Q32sIII", v, p + 16); q = p + 132
            if v[q:q + nl] == b"boot":
                salt, at = bytes(v[q + nl:q + nl + sl]), q + nl + sl
                if length != len(boot) or alg.rstrip(b"\0") != b"sha256" or dl != 32 or hashlib.sha256(salt + boot).digest() != v[at:at + 32]: raise ValueError("vbmeta 의 boot 항목이 예상과 다릅니다")
                v[at:at + 32] = hashlib.sha256(salt + new).digest(); done += 1
        p += 16 + size
    if done != 1: raise ValueError("vbmeta 에 boot 항목이 없습니다")
    v[ho:ho + hs] = hashlib.sha256(signed()).digest(); v[so:so + ss] = sign(signed(), key, ss); return bytes(v)


class Screen:
    """설치 파일 폴더에서 두 가지 화면의 내용과 쓸 자리를 정한다. area: {이름: (시작 섹터, {화면: 내용})}"""
    def __init__(self, folder, assets=F.HERE / "features", need=True):
        folder = Path(folder); self.target = F.Target(folder / "super.img"); fs = self.target.fs
        boot, vb = (folder / "boot.img").read_bytes(), (folder / "vbmeta.img").read_bytes(); _check_boot(boot); _check_vbmeta(vb, 1)
        if len(boot) % BS or len(boot) > STOCK_PARTITIONS["boot"][1] * SECTOR or len(vb) != STOCK_PARTITIONS["vbmeta"][1] * SECTOR: raise ValueError("설치 파일 크기가 예상과 다릅니다")
        raw = fs.read(fs.inode_at(fs.lookup(ANIM)), fs.isize); ext = fs.extents(raw); size = struct.unpack_from("<I", raw, 4)[0]
        if len(ext) != 1 or ext[0][0] or raw[1] >> 4 != 8 or not 0 <= ext[0][1] * BS - size < BS: raise ValueError("움직이는 화면의 자리가 예상과 다릅니다")
        self.anim_inode = raw[:8] + raw[40:100]; self.places = logos(boot); self.rest = outside(boot, self.places)
        anim = fs.read(ext[0][3] * BS, ext[0][1] * BS); self.area = {"boot": (BOOT, {"original": boot}), "vbmeta": (VBMETA, {"original": vb}), "움직이는 화면": (F.lba(ext[0][3]), {"original": anim})}
        self.why = ""
        try:
            new_anim = (assets / "bootanimation.zip").read_bytes(); new = make_boot(boot, zlib.decompress((assets / "splash.bin").read_bytes()))
            if len(new_anim) != size: raise ValueError("움직이는 화면 파일의 크기가 다릅니다")
            key = folder.resolve().parent / "avb-key.pem"
            if not key.is_file(): raise ValueError("설치 파일 폴더 옆에 avb-key.pem 이 없습니다")
            for name, d in (("boot", new), ("vbmeta", make_vbmeta(vb, boot, new, read_key(key))), ("움직이는 화면", new_anim.ljust(len(anim), b"\0"))): self.area[name][1]["goverse"] = d
        except (OSError, ValueError, AttributeError, IndexError) as e:
            if need: raise ValueError(f"고버스TV 화면을 준비하지 못했습니다: {e}") from e
            self.why = str(e)


def read(dev, lba, size):
    n = size // SECTOR; return b"".join(dev.read_lba(lba + i, min(STEP, n - i)) for i in range(0, n, STEP))


def inspect(dev, screen):
    """단말기에 이 설치 파일의 OS가 들어 있는지 확인하고, 지금 내용을 읽는다."""
    F.inspect(dev, screen.target); fs = screen.target.fs; at = fs.inode_at(fs.lookup(ANIM))
    raw = dev.read_lba(F.lba(at // BS), 8)[at % BS:at % BS + fs.isize]
    if raw[:8] + raw[40:100] != screen.anim_inode: raise ValueError("움직이는 화면의 자리가 예상과 다릅니다")
    now = {name: read(dev, lba, len(v["original"])) for name, (lba, v) in screen.area.items()}
    if outside(now["boot"], screen.places) != screen.rest: raise ValueError("단말기의 boot 이 설치 파일과 다릅니다")
    _check_vbmeta(now["vbmeta"], 1); return now


def state(screen, now):
    for k in NAMES:
        if all(now[name] == v.get(k) for name, (_, v) in screen.area.items()): return NAMES[k]
    return "다른 화면"


def runs(a, b):
    """두 내용이 다른 4KB 칸을 이어 붙인 (시작 바이트, 길이) 목록."""
    out = []
    for o in range(0, len(a), BS):
        if a[o:o + BS] != b[o:o + BS]:
            if out and sum(out[-1]) == o and out[-1][1] < STEP * SECTOR: out[-1][1] += BS
            else: out.append([o, BS])
    return out


class Unfinished(Exception): pass


def write(dev, screen, want, now):
    todo = [(name, lba, o, n) for name, (lba, v) in screen.area.items() for o, n in runs(now[name], v[want])]
    dev.allowed = [(lba + o // SECTOR, lba + (o + n) // SECTOR) for _, lba, o, n in todo]
    def put(source, items):
        for name, lba, o, n in items:
            at, d = lba + o // SECTOR, source(name)[o:o + n]; guard(at, n // SECTOR, dev.allowed); dev.write_lba(at, d)
            if dev.read_lba(at, n // SECTOR) != d: raise ValueError("되읽기 불일치")
    try:
        check_stop()                                   # 시작한 뒤에는 몇 초 안에 끝나므로 중간에 멈추지 않는다
        try:
            put(lambda name: screen.area[name][1][want], todo)
            if any(read(dev, lba, len(v[want])) != v[want] for lba, v in screen.area.values()): raise ValueError("최종 확인 불일치")
        except Exception as why:
            try: put(lambda name: now[name], todo)
            except Exception as e: raise Unfinished(f"{why} / 되돌리기 실패: {e}") from e
            raise ValueError(f"{why} — 직전 화면으로 되돌렸습니다") from why
    finally: dev.allowed = []
    return sum(n for *_, n in todo)


def main(argv=None):
    p = argparse.ArgumentParser(description="켜지는 화면 바꾸기"); p.add_argument("--image-dir", type=Path, required=True); p.add_argument("--screen", choices=tuple(NAMES), default="goverse")
    p.add_argument("--check", action="store_true", help="읽기 전용 점검"); p.add_argument("--verify-only", action="store_true", help="USB 없이 파일만 점검")
    try:
        a = p.parse_args(argv); _parse_manifest(a.image_dir / "manifest.txt"); screen = Screen(a.image_dir, need=a.screen == "goverse" and not a.check)
        if a.verify_only: print("[점검 완료] 켜지는 화면 파일과 넣을 자리 확인", flush=True); return 0
        dev = RockUsbDevice(); precheck_device(dev); now = inspect(dev, screen); print("[켜지는 화면]", state(screen, now), flush=True)
        if a.check or os.environ.get("PLF_CONFIRM") != "SCREEN": print("[점검 완료] 기기에 기록하지 않았습니다", flush=True); return 0
        n = write(dev, screen, a.screen, now); print(f"[완료] 켜지는 화면 {NAMES[a.screen]} — {n // 1024}KB 기록과 되읽기 일치", flush=True); return 0
    except Unfinished as exc: print(f"[중단] {exc}", flush=True); return 2
    except Exception as exc: print(f"[중단] {exc}", flush=True); return 1


if __name__ == "__main__": sys.exit(main())
