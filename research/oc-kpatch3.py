#!/usr/bin/env python3
# Patched kernel copy: big-core PLL limit N 86 -> 93 (2418 MHz, as before) and small-core PLL limit N 84 -> 96 (2496 MHz).
# The device tree decides which speeds are actually used. Original kernel file untouched.
import hashlib, struct
SRC = '/boot/vmlinuz-6.6.98-8-aw2511'; DST = '/home/radxa/oc/vmlinuz-6.6.98-8-aw2511-bigoc'
d = bytearray(open(SRC, 'rb').read())
assert hashlib.sha256(d).hexdigest() == '6514f599a1b9849bb58d6774d5b3e827a772a1c0f17b37047690c9ad8874745d', 'kernel image differs from the one analysed'
for B, n in ((0x15c96b8, 93), (0x15c95c8, 96)):
    assert d[B + 0x18:B + 0x1b] == bytes([0x08, 0x1c, 0x5e]) and struct.unpack_from('<I', d, B + 0x84)[0] == 2256000000
    d[B + 0x1a] = n; struct.pack_into('<I', d, B + 0x84, 2610000000)
def mov(reg, imm): return struct.pack('<I', 0x52800000 | (imm << 5) | reg)
for off, reg, old, new in ((0xc3c26c, 1, 0x561a, 0x5d1a), (0xc3c274, 6, 0x541a, 0x601a)):
    assert d[off:off + 4] == mov(reg, old), hex(off)
    d[off:off + 4] = mov(reg, new)
open(DST, 'wb').write(d)
print('patched kernel written: big N limit 93, small N limit 96:', hashlib.sha256(d).hexdigest()[:16])