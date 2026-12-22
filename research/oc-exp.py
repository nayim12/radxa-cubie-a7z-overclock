#!/usr/bin/env python3
# Experiment: find the write sequence that makes the big-core PLL accept N above 86.
# Big cores sit on the backup clock during every write. Real speed is measured by timing a fixed loop on cpu6
# (loop time x MHz is constant at about 666.5, so MHz = 666.5 / time).
import importlib, mmap, os, struct, subprocess, sys, time
sys.path.insert(0, '/home/radxa')
sw = importlib.import_module('oc-sweep')
P = '/sys/devices/system/cpu/cpufreq/policy6/'
fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0x08870000)
def r32(o): return struct.unpack('<I', m[o:o + 4])[0]
def w32(o, v): m[o:o + 4] = struct.pack('<I', v)
def regs(): return '00:%08x 1c:%08x 20:%08x 28:%08x 2c:%08x' % (r32(0x2000), r32(0x201c), r32(0x2020), r32(0x2028), r32(0x202c))
def bench():
    os.sched_setaffinity(0, {6}); best = 9
    for _ in range(3):
        t = time.perf_counter(); x = 0
        for i in range(3000000): x += i * i
        best = min(best, time.perf_counter() - t)
    os.sched_setaffinity(0, set(range(8))); return 666.5 / best
N = int(sys.argv[1]); which = sys.argv[2]
sw.wr(P + 'scaling_governor', 'performance'); sw.wr(P + 'scaling_max_freq', 2262000)
sp = subprocess.Popen(['taskset', '-c', '7', 'sh', '-c', 'while :; do :; done'])
time.sleep(3)
sw.log('EXP %s N=%d start: %s measured %.0f MHz rail %s' % (which, N, regs(), bench(), sw.reg('dcdc3')))
mux = r32(0x201c); v = r32(0x2000); new = (v & ~0xff00) | (N << 8)
w32(0x201c, (mux & ~0x07000000) | 0x05000000); time.sleep(0.01)
sw.log('EXP on backup clock: %s measured %.0f MHz' % (regs(), bench()))
if which == 'A':                       # N plus bit 26 in one write
    w32(0x2000, new | 0x04000000)
elif which == 'B':                     # N first, then bit 26
    w32(0x2000, new); time.sleep(0.005); w32(0x2000, new | 0x04000000)
elif which == 'C':                     # N, then pulse the register at +0x20
    w32(0x2000, new); time.sleep(0.005); w32(0x2020, 0); time.sleep(0.005); w32(0x2020, 1)
elif which == 'D':                     # PLL off, N, PLL on
    w32(0x2000, new & ~0x80000000); time.sleep(0.005); w32(0x2000, new)
for d in (0.001, 0.02, 0.2, 1.0):
    time.sleep(d); sw.log('EXP   +%.3fs %s' % (d, regs()))
locked = bool(r32(0x2000) & 0x10000000)
w32(0x201c, mux); time.sleep(0.2)
sw.log('EXP back on PLL (lock=%s): %s measured %.0f MHz temp %s' % (locked, regs(), bench(), sw.rd('/sys/class/thermal/thermal_zone3/temp')))
sp.kill()
sw.log('EXP %s end' % which)