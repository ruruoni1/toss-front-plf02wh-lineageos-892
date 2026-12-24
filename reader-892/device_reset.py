# 순정 LOADER(rockusb)에 DeviceReset(0xFF, 서브코드 0=Reset) 전송 → 일반 재부팅. eMMC 무변경.
import struct
import usb.core, usb.util, libusb_package
be = libusb_package.get_libusb1_backend()
dev = usb.core.find(idVendor=0x2207, idProduct=0x330c, backend=be)
assert dev is not None, "2207:330c 없음"
try: dev.set_configuration()
except Exception: pass
cfg = dev.get_active_configuration(); intf = cfg[(0,0)]
epo = usb.util.find_descriptor(intf, custom_match=lambda e: e.bEndpointAddress & 0x80 == 0)
epi = usb.util.find_descriptor(intf, custom_match=lambda e: e.bEndpointAddress & 0x80)
try: usb.util.claim_interface(dev, intf.bInterfaceNumber)
except Exception: pass
cbw = bytearray(31); cbw[0:4]=b'USBC'
struct.pack_into('<I', cbw, 4, 0x12345678)   # tag
struct.pack_into('<I', cbw, 8, 0)            # transfer_length 0
cbw[12]=0x00; cbw[13]=0; cbw[14]=0x06; cbw[15]=0xFF; cbw[16]=0x00  # DeviceReset, opcode Reset=0
dev.write(epo.bEndpointAddress, bytes(cbw), timeout=5000)
try:
    csw = bytes(dev.read(epi.bEndpointAddress, 13, timeout=3000))
    print("CSW:", csw.hex())
except Exception as e:
    print("CSW 없음(리셋되며 끊김, 정상):", e)
print("RESET 전송 완료 — 기기가 일반 부팅으로 재시작합니다.")
