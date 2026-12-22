#!/usr/bin/env python3
# Small-core sweep past 2002 MHz at 1.15 V, one 26 MHz step at a time, set directly on the small-core PLL.
# usage: oc-lpoke.py <first N> <last N> <secs>     (speed = 26 MHz x N; N=77 is 2002 MHz)
# Each step: start a self-checking load on the six small cores, 2 s in move them onto the backup clock, reprogram
# the PLL, move them back, then let the load run <secs>. Stops at the first failure, wrong clock, or 88 C.
# Every step is logged with fsync BEFORE it is tried, so a freeze still leaves its speed in the log.
import importlib, mmap, os, struct, sys, time
sys.path.insert(0, '/home/radxa')
sw = importlib.import_module('oc-sweep')
sw.LOG = '/home/radxa/oc/lsweep.log'
P0 = '/sys/devices/system/cpu/cpufreq/policy0/'; P6 = '/sys/devices/system/cpu/cpufreq/policy6/'
os.sched_setaffinity(0, {6, 7})                      # this script stays on the big cores
fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0x08870000)
def r32(o): return struct.unpack('<I', m[o:o + 4])[0]
def w32(o, v): m[o:o + 4] = struct.pack('<I', v)
def setn(n):
    v = r32(0x1000); mux = r32(0x101c)
    w32(0x101c, (mux & ~0x07000000) | 0x05000000); time.sleep(0.01)      # small cores onto pll-cpu-back (1924 MHz)
    w32(0x1000, (v & ~0xff00) | (n << 8) | 0x04000000)
    t0 = time.time(); time.sleep(0.005)
    while not (r32(0x1000) & 0x10000000) and time.time() - t0 < 0.5: pass
    time.sleep(0.02)
    w32(0x101c, mux); time.sleep(0.2)
def loop():
    os.sched_setaffinity(0, {0}); best = 9
    for _ in range(3):
        t = time.perf_counter(); x = 0
        for i in range(1500000): x += i * i
        best = min(best, time.perf_counter() - t)
    os.sched_setaffinity(0, {6, 7}); return best
def temp(): return int(sw.rd('/sys/class/thermal/thermal_zone0/temp')) // 1000
first, last, secs = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
sw.wr(P6 + 'scaling_governor', 'powersave')
sw.wr(P0 + 'scaling_governor', 'performance'); sw.wr(P0 + 'scaling_max_freq', '2002000'); sw.wr(P0 + 'scaling_min_freq', '2002000'); time.sleep(1)
v = r32(0x1000); mux = r32(0x101c); rail = sw.reg('dcdc5')
sw.log('=== small-core direct sweep N %d..%d, %d s per step | start: reg %08x (N=%d) mux %08x rail %s uV' % (first, last, secs, v, (v >> 8) & 0xff, mux, rail))
if (v >> 8) & 0xff != 77 or (mux >> 24) & 7 != 3 or rail != '1150000':
    sw.log('unexpected starting state - not sweeping'); sys.exit(1)
k = loop() * 2002.0
sw.SDELAY = 2
best = None
for n in range(first, last + 1):
    sw.log('trying N=%d (%d MHz) ...' % (n, 26 * n))
    box = {}
    def s(n=n):
        setn(n); box['reg'] = r32(0x1000); box['real'] = k / loop(); box['rail'] = sw.reg('dcdc5'); return box
    ok, loops, bad = sw.load([0, 1, 2, 3, 4, 5], secs + 3, s)
    t = temp(); got = (box.get('reg', 0) >> 8) & 0xff
    sw.log('  %d MHz: %s  PLL N=%d, measured %.0f MHz, rail %s uV, %d C, loops=%d errors=%d' % (26 * n, 'PASS' if ok else 'FAIL', got, box.get('real', 0), box.get('rail'), t, loops, bad))
    if not ok or got != n: break
    best = 26 * n
    if t >= 88: sw.log('  88 C reached - stop'); break
    time.sleep(2)
setn(77); sw.wr(P0 + 'scaling_min_freq', '416000')
sw.log('=== highest passing step at %d s: %s MHz (clock put back to 2002 MHz)' % (secs, best))