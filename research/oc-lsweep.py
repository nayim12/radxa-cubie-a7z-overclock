#!/usr/bin/env python3
# Small-core frequency sweep. usage: oc-lsweep.py <secs per step> <first kHz> <last kHz>
# For each available step in range, ascending: set it, check the real clock (PLL register and a timing loop on cpu0),
# then run a self-checking load on the six small cores. Stops at the first failure, clock mismatch or 90 C.
# Every step is logged (with fsync) BEFORE it is tried, so a freeze still leaves its speed in the log.
import importlib, mmap, os, struct, sys, time
sys.path.insert(0, '/home/radxa')
sw = importlib.import_module('oc-sweep')
sw.LOG = '/home/radxa/oc/lsweep.log'
secs, first, last = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
P0 = '/sys/devices/system/cpu/cpufreq/policy0/'; P6 = '/sys/devices/system/cpu/cpufreq/policy6/'
fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x08870000)
def pll(): return 26 * ((struct.unpack('<I', m[0x1000:0x1004])[0] >> 8) & 0xff)
def loop():
    os.sched_setaffinity(0, {0}); best = 9
    for _ in range(3):
        t = time.perf_counter(); x = 0
        for i in range(1500000): x += i * i
        best = min(best, time.perf_counter() - t)
    os.sched_setaffinity(0, set(range(8))); return best
def temp(): return int(sw.rd('/sys/class/thermal/thermal_zone0/temp')) // 1000
sw.wr(P6 + 'scaling_governor', 'powersave')
sw.wr(P0 + 'scaling_governor', 'performance')
sw.wr(P0 + 'scaling_max_freq', '1794000'); time.sleep(1)
k = loop() * 1794.0                                   # calibration at the stock top speed
steps = [int(f) for f in sw.rd(P0 + 'scaling_available_frequencies').split() if first <= int(f) <= last]
sw.log('=== small-core sweep %d s per step, %d..%d kHz, %d steps' % (secs, first, last, len(steps)))
best = None
for f in steps:
    sw.log('trying %d kHz ...' % f)
    sw.wr(P0 + 'scaling_max_freq', str(f)); time.sleep(1)
    real = k / loop(); n = pll(); rail = sw.reg('dcdc5')
    if abs(n * 1000 - f) > 1000 or abs(real - f / 1000) > f / 1000 * 0.04:
        sw.log('  %d kHz: clock not applied (PLL %d MHz, measured %.0f MHz, rail %s uV) - stop' % (f, n, real, rail)); break
    ok, loops, bad = sw.load([0, 1, 2, 3, 4, 5], secs)
    t = temp()
    sw.log('  %d kHz: %s  PLL %d MHz, measured %.0f MHz, rail %s uV, %d C, loops=%d errors=%d' % (f, 'PASS' if ok else 'FAIL', n, real, rail, t, loops, bad))
    if not ok: break
    best = f
    if t >= 90: sw.log('  90 C reached - stop'); break
    time.sleep(2)
sw.wr(P0 + 'scaling_max_freq', '1794000')
sw.log('=== highest passing step at %d s: %s kHz' % (secs, best))