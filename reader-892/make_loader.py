#!/usr/bin/env python3
"""순정 로더(2207:330C)에서 uboot 4MiB 를 읽어 본인 기기용 writer 로더를 만든다. 기기에는 쓰지 않는다.

사용법: python make_loader.py <만들 파일.uImage>
"""
import os, sys, time
from build_writer import make_writer
from plf_common import STOCK_PARTITIONS, RockUsbDevice, check_stop


def read_uboot(device):
    start, count = STOCK_PARTITIONS["uboot"]
    return b"".join(device.read_lba(start + i, 32) for i in range(0, count, 32))


def main(out):
    last = None
    for _ in range(4):
        check_stop()
        device = None
        try:
            device = RockUsbDevice()
            first = read_uboot(device)
            if first != read_uboot(device):
                raise ValueError("두 번 읽은 내용이 서로 다릅니다")
            break
        except Exception as exc:
            last = exc; time.sleep(1.5)
        finally:
            if device is not None: device.usb_util.dispose_resources(device.dev)
    else:
        raise ValueError("단말기에서 읽지 못했습니다: %s" % last)
    image = make_writer(first)
    with open(out + ".part", "wb") as f: f.write(image)
    os.replace(out + ".part", out)
    print("[완료] 임시 프로그램을 만들었습니다 (%d바이트)" % len(image), flush=True)


if __name__ == "__main__":
    try: main(sys.argv[1])
    except Exception as exc:
        print("[중단] %s" % exc, flush=True); sys.exit(1)
