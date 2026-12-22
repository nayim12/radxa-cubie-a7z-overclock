#!/usr/bin/env python3
# Verify the permanent overclock: register value, measured speed on a big core, then an all-core self-checking load.
import importlib, mmap, os, struct, sys, time
sys.path.insert(0, '/home/radxa')
sw = importlib.import_module('oc-sweep')
sw.LOG = '/home/radxa/oc/verify.log'
fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x08870000)
def n(): return (struct.unpack('<I', m[0x2000:0x2004])[0] >> 8) & 0xff
def bench():
    os.sched_setaffinity(0, {6}); best = 9
    for _ in range(3):
        t = time.perf_counter(); x = 0
        for i in range(3000000): x += i * i
        best = min(best, time.perf_counter() - t)
    os.sched_setaffinity(0, set(range(8))); return 666.5 / best
def state(): return 'big PLL %d MHz, rail %s uV, big %s C, little %s C' % (26 * n(), sw.reg('dcdc3'), sw.rd('/sys/class/thermal/thermal_zone3/temp')[:2], sw.rd('/sys/class/thermal/thermal_zone0/temp')[:2])
secs = int(sys.argv[1])
P6 = '/sys/devices/system/cpu/cpufreq/policy6/'
for p in ('/sys/devices/system/cpu/cpufreq/policy0/', P6): sw.wr(p + 'scaling_governor', 'performance')
sw.log('big-core steps: ' + sw.rd(P6 + 'scaling_available_frequencies'))
sw.wr(P6 + 'scaling_max_freq', sys.argv[2]); time.sleep(3)
sw.log('=== verify: bigoc in cmdline %s, governor %s' % ('bigoc' in sw.rd('/proc/cmdline'), sw.rd('/sys/devices/system/cpu/cpufreq/policy6/scaling_governor')))
sw.log('idle: %s, measured %.0f MHz' % (state(), bench()))
t0 = time.time()
def sample():
    out = []
    while time.time() - t0 < secs - 5:
        out.append(state()); sw.log('  load +%ds: %s' % (time.time() - t0, out[-1])); time.sleep(30)
    return out
CPUS = [int(c) for c in sys.argv[3].split(',')] if len(sys.argv) > 3 else list(range(8))
ok, loops, bad = sw.load(CPUS, secs, sample)
sw.log(('cpus %s ' % ','.join(map(str, CPUS))) + '%ds: %s loops=%d errors=%d | after: %s' % (secs, 'PASS' if ok else 'FAIL', loops, bad, state()))