#!/usr/bin/env python3
# Read-only: dump the CPU PLL controller registers (0x08870000) while the big cores run at known speeds.
import mmap, os, struct, subprocess, sys, time
BASE = 0x08870000
P = '/sys/devices/system/cpu/cpufreq/policy6/'
def rd(p): return open(p).read().strip()
def wr(p, v): open(p, 'w').write(str(v))
fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ, offset=BASE)
LAST = {}
def dump(tag):
    vals = struct.unpack('<4096I', m[0:0x4000])
    print(tag)
    for i, v in enumerate(vals):
        if not LAST and v: print('  +0x%04x: %08x' % (i * 4, v))
        elif LAST and LAST.get(i) != v: print('  +0x%04x: %08x -> %08x' % (i * 4, LAST.get(i), v))
    LAST.update(enumerate(vals))
print('cmdline octest:', 'octest' in rd('/proc/cmdline'), ' steps:', rd(P + 'scaling_available_frequencies'))
dump('idle')
ps = [subprocess.Popen(['taskset', '-c', str(c), 'sh', '-c', 'while :; do :; done']) for c in (6, 7)]
try:
    for f in (1898000, 2002000, 2106000, 2210000, 2236000, 2262000):
        try: wr(P + 'scaling_max_freq', f)
        except Exception as e: print('cannot set', f, e); continue
        time.sleep(4)
        dump('asked %d -> hw %s kHz' % (f, rd(P + 'cpuinfo_cur_freq')))
finally:
    for p in ps: p.kill()
    wr(P + 'scaling_max_freq', 2002000)
print('REG-DONE')