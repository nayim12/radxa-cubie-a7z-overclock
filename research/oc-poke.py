#!/usr/bin/env python3
# Big-core sweep past the driver cap, at 1.15 V. The big-core PLL register is at 0x08872000:
# frequency = 26 MHz x N, N in bits 15:8. The driver stops at N=86 (2236 MHz); this writes N directly.
# Each step: start the self-checking load, raise N by one 10 s in, let the load finish (50 s at the new speed).
import importlib, mmap, os, struct, sys, time
sys.path.insert(0, '/home/radxa')
sw = importlib.import_module('oc-sweep')
P = '/sys/devices/system/cpu/cpufreq/policy6/'
fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0x08870000)
def r32(o): return struct.unpack('<I', m[o:o + 4])[0]
def w32(o, v): m[o:o + 4] = struct.pack('<I', v)
def poke(n):
    def f():
        v = r32(0x2000); cur = (v >> 8) & 0xff
        if cur != 86 and cur != n - 1 and cur != n: return ('unexpected N=%d' % cur, sw.reg('dcdc3'))
        mux = r32(0x201c)
        w32(0x201c, (mux & ~0x07000000) | 0x05000000); time.sleep(0.01)   # big cores onto pll-cpu-back (1924 MHz)
        w32(0x2000, (v & ~0xff00) | (n << 8) | 0x04000000)                             # reprogram the big-core PLL
        t0 = time.time(); time.sleep(0.005)
        while not (r32(0x2000) & 0x10000000) and time.time() - t0 < 0.5: pass   # wait for lock
        time.sleep(0.02)
        w32(0x201c, mux); time.sleep(0.2)                                 # back onto the big-core PLL
        return ('reg=%08x shadow=%08x' % (r32(0x2000), r32(0x202c)), sw.reg('dcdc3'))
    return f
first, last = int(sys.argv[1]), int(sys.argv[2])
SECS = int(sys.argv[3]) if len(sys.argv) > 3 else 60
sw.SDELAY = 2
sw.wr(P + 'scaling_governor', 'performance'); sw.wr(P + 'scaling_max_freq', 2262000)
sw.log('=== direct PLL sweep, big cores, N %d..%d' % (first, last))
best = None
for n in range(first, last + 1):
    sw.log('BIG TRY N=%d (%d MHz)' % (n, 26 * n))
    ok, loops, bad = sw.load([6, 7], SECS + 2, poke(n))
    info, uv = sw.SAMPLE['v']
    t = sw.rd('/sys/class/thermal/thermal_zone3/temp')
    sw.log('BIG   %s rail %s uV | %s loops=%d errors=%d temp=%s' % (info, uv, 'PASS' if ok else 'FAIL', loops, bad, t))
    if not ok or 'unexpected' in info or ('%02x00' % n) not in info.split()[0]: break
    best = 26 * n
    if int(t) >= 85000: sw.log('BIG   too hot, stopping'); break
sw.wr(P + 'scaling_max_freq', 2002000)
sw.log('=== DONE direct sweep: highest passing %s MHz' % best)