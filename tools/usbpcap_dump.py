"""Dump control/interrupt transfers of one device from a USBPcap .pcap file.

usage: python usbpcap_dump.py file.pcap DEVICE_ADDR [--ctrl-only]
Output lines: time  dir  stage  data(hex)
  dir '->' host to device, '<-' device to host. Setup packets are printed as 'SETUP <8 bytes>'.
Interrupt IN on keyboard/mouse input endpoints is skipped with --ctrl-only (keeps keystrokes out).
"""
import struct, sys

def packets(path):
    with open(path, 'rb') as f:
        gh = f.read(24)
        endian = '<' if gh[:4] == b'\xd4\xc3\xb2\xa1' else '>'
        t0 = None
        while True:
            h = f.read(16)
            if len(h) < 16:
                return
            ts, tus, incl, _ = struct.unpack(endian + 'IIII', h)
            data = f.read(incl)
            t = ts + tus / 1e6
            t0 = t if t0 is None else t0
            yield t - t0, data

def main():
    path, dev = sys.argv[1], int(sys.argv[2])
    ctrl_only = '--ctrl-only' in sys.argv
    for t, d in packets(path):
        hlen, irp, status, func, info, bus, addr, ep, xfer, dlen = struct.unpack_from('<HQIHBHHBBI', d)
        if addr != dev:
            continue
        payload = d[hlen:]
        to_host = bool(info & 1)
        if xfer == 2:  # control
            stage = d[27] if hlen >= 28 else None
            if stage == 0:
                print(f'{t:8.3f} -> SETUP {payload[:8].hex()}')
                if len(payload) > 8:
                    print(f'{t:8.3f} -> DATA  {payload[8:].hex()}')
            elif payload:
                print(f'{t:8.3f} {"<-" if to_host else "->"} DATA  {payload.hex()}')
        elif not ctrl_only and payload:
            print(f'{t:8.3f} {"<-" if to_host else "->"} EP{ep:02x}  {payload.hex()}')

if __name__ == '__main__':
    main()
