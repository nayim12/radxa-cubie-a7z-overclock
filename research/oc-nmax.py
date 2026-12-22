#!/usr/bin/env python3
# Raise the big-core PLL multiplier limit in the running kernel (pll_cpu_b_clk.n.max, set to 86 by the driver at boot).
# Checks the surrounding bytes first and writes one byte. After this the kernel driver itself can set up to 26 MHz x N.
import mmap, os, struct, sys
N = int(sys.argv[1]); assert 86 <= N <= 100
code = [int(l.split('-')[0].strip(), 16) for l in open('/proc/iomem') if 'Kernel code' in l][0]
phys = code + (0xffff8000815c96b8 - 0xffff800080010000)
fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC)
pg = phys & ~0xfff
m = mmap.mmap(fd, 0x2000, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=pg)
o = phys - pg
before = bytes(m[o + 0x14:o + 0x1c])
if before[0:5] != bytes([0x1c, 0x20, 0x00, 0x08, 0x08]) or before[6] not in range(86, 101) or struct.unpack('<I', m[o + 0x90:o + 0x94])[0] != 0x2000:
    print('unexpected kernel data, nothing written:', before.hex(' ')); sys.exit(1)
m[o + 0x1a:o + 0x1b] = bytes([N])
print('multiplier limit %d -> %d (max %d MHz); max_rate field %d' % (before[6], m[o + 0x1a], 26 * N, struct.unpack('<I', m[o + 0x84:o + 0x88])[0]))