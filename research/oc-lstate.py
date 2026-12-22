#!/usr/bin/env python3
# Read-only: small-core PLL register, clock tree view and cpufreq view.
import mmap, os, struct, time
fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x08870000)
def r(o): return struct.unpack('<I', m[o:o + 4])[0]
P = '/sys/devices/system/cpu/cpufreq/policy0/'
for i in range(3):
    v = r(0x1000)
    print('reg %08x N=%d mux %08x | gov %s min %s max %s cur %s' % (v, (v >> 8) & 0xff, r(0x101c), *[open(P + f).read().strip() for f in ('scaling_governor', 'scaling_min_freq', 'scaling_max_freq', 'scaling_cur_freq')]))
    time.sleep(1)
for l in open('/sys/kernel/debug/clk/clk_summary'):
    if 'pll-cpu-l' in l or 'cpu_l' in l: print(l.rstrip()[:100])