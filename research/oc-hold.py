#!/usr/bin/env python3
# Diagnostic: apply N to the big-core PLL while both big cores are kept busy, then let them go idle
# and log every 5 s for 2 minutes. Shows whether the overclock survives ordinary idle desktop use.
import importlib, mmap, os, struct, subprocess, sys, time
sys.path.insert(0, '/home/radxa')
sw = importlib.import_module('oc-sweep')
sw.LOG = '/home/radxa/oc/hold.log'
fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0x08870000)
def r32(o): return struct.unpack('<I', m[o:o + 4])[0]
def w32(o, v): m[o:o + 4] = struct.pack('<I', v)
def bench():
    os.sched_setaffinity(0, {6}); best = 9
    for _ in range(3):
        t = time.perf_counter(); x = 0
        for i in range(3000000): x += i * i
        best = min(best, time.perf_counter() - t)
    os.sched_setaffinity(0, set(range(8))); return 666.5 / best
N = int(sys.argv[1])
# Keep the big cores out of deep idle (power-down) states, so nothing parks and restores their PLL behind us.
import glob
for st in sorted(glob.glob('/sys/devices/system/cpu/cpu[67]/cpuidle/state[1-9]')):
    sw.wr(st + '/disable', 1); sw.log('disabled idle state %s (%s)' % (st[-18:], sw.rd(st + '/name')))
sw.wr('/sys/devices/system/cpu/cpufreq/policy6/scaling_max_freq', 2236000); time.sleep(3)
v = r32(0x2000); mux = r32(0x201c)
sw.log('=== hold test N=%d: start reg %08x mux %08x rail %s' % (N, v, mux, sw.reg('dcdc3')))
if (v >> 8) & 0xff != 86 or sw.reg('dcdc3') != '1180000': sw.log('not at N=86 / 1.18 V, stopping'); sys.exit(1)
sp = [subprocess.Popen(['taskset', '-c', str(c), 'sh', '-c', 'while :; do :; done']) for c in (6, 7)]
time.sleep(2)
sw.log('switching with both big cores busy')
w32(0x201c, (mux & ~0x07000000) | 0x05000000); time.sleep(0.01)
w32(0x2000, (v & ~0xff00) | (N << 8) | 0x04000000)
t0 = time.time(); time.sleep(0.005)
while (not (r32(0x2000) & 0x10000000) or r32(0x2000) & 0x04000000) and time.time() - t0 < 0.5: pass
time.sleep(0.02); w32(0x201c, mux); time.sleep(0.5)
sw.log('switched: reg %08x, still busy' % r32(0x2000))
time.sleep(10)
sw.log('10 s busy OK; stopping the load, cores go idle now')
for p in sp: p.kill()
for i in range(24):
    time.sleep(5)
    sw.log('idle +%ds: reg %08x temp %s' % (5 * (i + 1), r32(0x2000), sw.rd('/sys/class/thermal/thermal_zone3/temp')))
sw.log('measured %.0f MHz after 2 minutes idle' % bench())
sw.log('=== hold test done')