#!/usr/bin/env python3
# Read-only: show the small-core PLL limits inside the kernel image (file and running clock state).
import struct, re
d = open('/boot/vmlinuz-6.6.98-8-aw2511', 'rb').read()
for name, B in (('back', 0x15c94d8), ('little', 0x15c95c8), ('big', 0x15c96b8), ('dsu', 0x15c97a8)):
    print('%-6s shift/width/min/max = %s  min_rate=%d max_rate=%d reg=0x%x' % (name, list(d[B + 0x17:B + 0x1b]), struct.unpack_from('<I', d, B + 0x80)[0], struct.unpack_from('<I', d, B + 0x84)[0], struct.unpack_from('<I', d, B + 0x90)[0]))
lo, hi = 0xc3bfa0, 0xc3c308
for i in range(lo, hi, 4):
    w = struct.unpack_from('<I', d, i)[0]
    if (w & 0xffe00000) == 0x52800000:      # movz wN, #imm16
        imm = (w >> 5) & 0xffff
        if imm & 0xff == 0x1a and imm >> 8 in range(60, 110): print('probe 0x%x: mov w%d, #0x%04x  (min %d, max %d)' % (i, w & 31, imm, imm & 0xff, imm >> 8))