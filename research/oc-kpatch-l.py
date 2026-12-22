#!/usr/bin/env python3
# Patched kernel copy for the small-core sweep (original kernel file untouched):
#  big cores : multiplier limit 86 -> 93 (2418 MHz), as already tested
#  small cores: multiplier limit 84 -> 100 (2600 MHz), max rate 2256 -> 2610 MHz
import hashlib, struct
SRC = '/boot/vmlinuz-6.6.98-8-aw2511'; DST = '/home/radxa/oc/vmlinuz-6.6.98-8-aw2511-ocsweep'
d = bytearray(open(SRC, 'rb').read())
assert hashlib.sha256(d).hexdigest() == '6514f599a1b9849bb58d6774d5b3e827a772a1c0f17b37047690c9ad8874745d', 'kernel image differs from the one analysed'
for B, nmax in ((0x15c96b8, 93), (0x15c95c8, 100)):
    assert d[B + 0x18:B + 0x1b] == bytes([0x08, 0x1c, 0x5e]) and struct.unpack_from('<I', d, B + 0x84)[0] == 2256000000
    d[B + 0x1a] = nmax
    struct.pack_into('<I', d, B + 0x84, 2610000000)
def mov(rd, imm): return struct.pack('<I', 0x52800000 | (imm << 5) | rd)
assert d[0xc3c26c:0xc3c270] == mov(1, 0x561a) and d[0xc3c274:0xc3c278] == mov(6, 0x541a)
d[0xc3c26c:0xc3c270] = mov(1, 0x5d1a)          # big + DSU: 26..93
d[0xc3c274:0xc3c278] = mov(6, 0x641a)          # small: 26..100
open(DST, 'wb').write(d)
print('sweep kernel written:', hashlib.sha256(d).hexdigest()[:16])