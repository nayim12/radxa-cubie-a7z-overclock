#!/usr/bin/env python3
# Hold the six small cores at one speed (26 MHz x N, set directly on the PLL) under a self-checking load.
# usage: oc-lhold.py <N> <secs>
# Load starts first, then the clock is raised. Every 5 s it checks the PLL still holds N (the kernel's thermal
# manager may put it back) and the temperature; it stops early at 92 C. Clock goes back to 2002 MHz at the end.
import importlib, mmap, multiprocessing as mp, os, struct, sys, time
sys.path.insert(0, '/home/radxa')
sw = importlib.import_module('oc-sweep')
sw.LOG = '/home/radxa/oc/lsweep.log'
P0 = '/sys/devices/system/cpu/cpufreq/policy0/'
n, secs = int(sys.argv[1]), int(sys.argv[2])
os.sched_setaffinity(0, {6, 7})
fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0x08870000)
def r32(o): return struct.unpack('<I', m[o:o + 4])[0]
def w32(o, v): m[o:o + 4] = struct.pack('<I', v)
def curn(): return (r32(0x1000) >> 8) & 0xff
def setn(k):
    v = r32(0x1000); mux = r32(0x101c)
    w32(0x101c, (mux & ~0x07000000) | 0x05000000); time.sleep(0.01)
    w32(0x1000, (v & ~0xff00) | (k << 8) | 0x04000000)
    t0 = time.time(); time.sleep(0.005)
    while not (r32(0x1000) & 0x10000000) and time.time() - t0 < 0.5: pass
    time.sleep(0.02)
    w32(0x101c, mux); time.sleep(0.2)
def temp(): return int(sw.rd('/sys/class/thermal/thermal_zone0/temp')) // 1000
sw.wr(P0 + 'scaling_governor', 'performance'); sw.wr(P0 + 'scaling_max_freq', '2002000'); sw.wr(P0 + 'scaling_min_freq', '2002000')
sw.log('=== hold test: small cores %d MHz for %d s, loaded cores %s' % (26 * n, secs, sys.argv[3] if len(sys.argv) > 3 else 'all 6'))
q = mp.Queue(); cpus = [int(c) for c in (sys.argv[3] if len(sys.argv) > 3 else '0,1,2,3,4,5').split(',')]
ps = [mp.Process(target=sw.worker, args=(c, secs + 6, q)) for c in cpus]
for p in ps: p.start()
time.sleep(4)
state = 'N=%d mux %08x rail %s' % (curn(), r32(0x101c), sw.reg('dcdc5'))
if curn() != 77 or (r32(0x101c) >> 24) & 7 != 3 or sw.reg('dcdc5') != '1150000':
    sw.log('unexpected state under load (%s) - not raising the clock' % state)
    for p in ps: p.terminate()
    sys.exit(1)
setn(n)
t0 = time.time(); lost = 0; hot = False; tmax = 0; nxt = 0
while any(p.is_alive() for p in ps):
    time.sleep(5); el = time.time() - t0; t = temp(); tmax = max(tmax, t); c = curn()
    if c != n and all(p.is_alive() for p in ps): lost += 1
    if el >= nxt or c != n:
        sw.log('  +%3ds: PLL N=%d (%d MHz), rail %s uV, %d C' % (el, c, 26 * c, sw.reg('dcdc5'), t)); nxt = el + 25
    if c != n and c != 0: 
        if lost > 3: break
    if t >= 92: hot = True; break
early = any(p.is_alive() for p in ps)
for p in ps:
    if p.is_alive(): p.terminate()
for p in ps: p.join(10)
res = []
while not q.empty(): res.append(q.get())
sw.log('  load finished: workers=%d errors=%d, now restoring 2002 MHz' % (len(res), sum(r[2] for r in res)))
setn(77) if curn() == n else None
bad = sum(r[2] for r in res); loops = sum(r[1] for r in res)
dead = [p for p in ps if p.exitcode not in (0,)]
if hot: v = 'STOPPED at 92 C'
elif lost: v = 'INVALID - the kernel changed the clock %d time(s)' % lost
elif early or dead or len(res) != len(cpus): v = 'FAIL (workers died)'
else: v = 'PASS' if bad == 0 else 'FAIL'
sw.log('=== %d MHz for %d s: %s  loops=%d errors=%d, max %d C | errors per core: %s' % (26 * n, secs, v, loops, bad, tmax, ' '.join('cpu%d=%d' % (r[0], r[2]) for r in sorted(res))))