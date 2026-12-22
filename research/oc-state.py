#!/usr/bin/env python3
# Read-only: big-core PLL registers now, idle and under load, plus a timing check of real speed on cpu6.
import mmap, os, struct, subprocess, time
fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x08870000)
P = '/sys/devices/system/cpu/cpufreq/policy6/'
def show(tag):
    v = [struct.unpack('<I', m[0x2000 + i * 4:0x2004 + i * 4])[0] for i in range(13)]
    print(tag, ' '.join('%02x:%08x' % (i * 4, x) for i, x in enumerate(v) if x), 'hw', open(P + 'cpuinfo_cur_freq').read().strip())
def bench():
    os.sched_setaffinity(0, {6}); t = time.perf_counter(); x = 0
    for i in range(3000000): x += i * i
    os.sched_setaffinity(0, set(range(8))); return time.perf_counter() - t
show('idle     ')
ps = [subprocess.Popen(['taskset', '-c', '7', 'sh', '-c', 'while :; do :; done'])]
try:
    for f in (2002000, 2210000, 2236000, 2262000):
        open(P + 'scaling_max_freq', 'w').write(str(f)); time.sleep(3)
        b = min(bench() for _ in range(3))
        show('ask %d bench %.4fs (x MHz = %.0f)' % (f, b, b * f / 1000))
finally:
    for p in ps: p.kill()
    open(P + 'scaling_max_freq', 'w').write('2002000')
print('STATE-DONE')