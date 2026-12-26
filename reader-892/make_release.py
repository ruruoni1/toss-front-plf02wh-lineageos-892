# -*- coding: utf-8 -*-
"""릴리스에 올릴 파일 만들기: zip, update.json, update.json.sig (만든 사람용)

사용: python make_release.py "바뀐 점 한 줄" ["바뀐 점 한 줄" ...]
서명 키는 저장소 밖(~/.plf02wh-installer/update-key.pem)에 있다. 절대 공개하지 말 것. 세 파일을 모두 올려야 자동 업데이트가 된다.
"""
import hashlib, json, os, shutil, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import installer_engine as E, updater

def make(dist, notes, key):
    name = "%s-%s.zip" % (updater.APP, E.VERSION); path = os.path.join(dist, name)
    shutil.make_archive(path[:-4], "zip", dist, updater.APP)
    with open(path, "rb") as f: digest = hashlib.sha256(f.read()).hexdigest()
    info = os.path.join(dist, "update.json")
    with open(info, "wb") as f: f.write(json.dumps(dict(version=E.VERSION, file=name, size=os.path.getsize(path), sha256=digest, notes=notes), ensure_ascii=False, indent=1).encode("utf-8"))
    subprocess.run(["openssl", "dgst", "-sha256", "-sign", key, "-out", info + ".sig", info], check=True)
    with open(info, "rb") as a, open(info + ".sig", "rb") as b: updater.parse(a.read(), b.read())
    print("[완료]", name, digest)

if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    make(os.path.join(HERE, "..", "dist"), sys.argv[1:], os.path.expanduser("~/.plf02wh-installer/update-key.pem"))
