#!/usr/bin/env python3
# Small cores at the kernel's own top speed (no register writes). usage: oc-lboot.py <secs> [cores]
import importlib, mmap, multiprocessing as mp, os, struct, sys, time
sys.path.insert(0, '/home/radxa')
sw = importlib.import_module('oc-sweep'); sw.LOG = '/home/radxa/oc/lsweep.log'
P0 = '/sys/devices/system/cpu/cpufreq/policy0/'
secs = int(sys.argv[1]); cores = sys.argv[2] if len(sys.argv) > 2 else '0,1,2,3,4,5'
cpus = [int(c) for c in cores.split(',')]
fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x08870000)
def n(): return (struct.unpack('<I', m[0x1000:0x1004])[0] >> 8) & 0xff
def t(): return int(sw.rd('/sys/class/thermal/thermal_zone0/temp')) // 1000
sw.wr(P0 + 'scaling_governor', 'performance')
sw.log('=== kernel-set top speed %s kHz, load on cores %s for %d s' % (sw.rd(P0 + 'cpuinfo_max_freq'), cores, secs))
q = mp.Queue(); ps = [mp.Process(target=sw.worker, args=(c, secs, q)) for c in cpus]
for p in ps: p.start()
t0 = time.monotonic(); seen = {}; tmax = 0; nxt = 5
while time.monotonic() - t0 < secs - 1:
    time.sleep(1); k = n(); seen[k] = seen.get(k, 0) + 1; tmax = max(tmax, t())
    if time.monotonic() - t0 >= nxt: sw.log('  +%3ds: PLL %d MHz, rail %s uV, %d C' % (nxt, 26 * k, sw.reg('dcdc5'), t())); nxt += 25
for p in ps: p.join(60)
res = []
while not q.empty(): res.append(q.get())
bad = sum(r[2] for r in res)
ok = bad == 0 and len(res) == len(cpus)
sw.log('=== KERNEL-RUN %s: errors=%d max %d C | seconds at each speed: %s | errors per core: %s' % ('PASS' if ok else 'FAIL', bad, tmax,
    ' '.join('%dMHz=%d' % (26 * k, v) for k, v in sorted(seen.items())), ' '.join('cpu%d=%d' % (r[0], r[2]) for r in sorted(res))))