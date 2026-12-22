#!/usr/bin/env python3
# Patched kernel copy for a 2392 MHz big-core limit. Three changes, original kernel file untouched:
#  1. pll_cpu_b_clk max_rate 2256 MHz -> 2610 MHz
#  2. the driver's start-up code sets the multiplier range to 26..86 for the big-core and DSU PLLs: 86 -> 92 (2392 MHz)
#  3. the same limit in the static table (overwritten by 2 at start-up, changed for consistency)
import hashlib, struct
SRC = '/boot/vmlinuz-6.6.98-8-aw2511'; DST = '/home/radxa/oc/vmlinuz-6.6.98-8-aw2511-bigoc'
d = bytearray(open(SRC, 'rb').read())
assert hashlib.sha256(d).hexdigest() == '6514f599a1b9849bb58d6774d5b3e827a772a1c0f17b37047690c9ad8874745d', 'kernel image differs from the one analysed'
B = 0x15c96b8
assert d[B + 0x18:B + 0x1b] == bytes([0x08, 0x1c, 0x5e]) and struct.unpack_from('<I', d, B + 0x84)[0] == 2256000000
d[B + 0x1a] = 93
struct.pack_into('<I', d, B + 0x84, 2610000000)
lo, hi = 0xc3bfa0, 0xc3c308                      # sun60iw2_cpupll_probe
old = struct.pack('<I', 0x52800001 | (0x561a << 5)); new = struct.pack('<I', 0x52800001 | (0x5d1a << 5))
hits = [i for i in range(lo, hi, 4) if d[i:i + 4] == old]
assert len(hits) == 1, hits
d[hits[0]:hits[0] + 4] = new
open(DST, 'wb').write(d)
print('patched kernel written (start-up limit at 0x%x: N 86 -> 93):' % hits[0], hashlib.sha256(d).hexdigest()[:16])