#!/usr/bin/env python3
# Read-only: watch the big-core PLL, rail and cpufreq view for 12 s while idle, 4 times a second.
import mmap, os, struct, time, collections
fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x08870000)
P = '/sys/devices/system/cpu/cpufreq/policy6/'
def rd(p): return open(p).read().strip()
reg = [d for d in os.listdir('/sys/class/regulator') if rd('/sys/class/regulator/%s/name' % d).endswith('dcdc3')][0]
print('governor', rd(P + 'scaling_governor'), 'max', rd(P + 'scaling_max_freq'), 'idle states disabled:', [rd('/sys/devices/system/cpu/cpu6/cpuidle/state%d/disable' % i) for i in (0, 1, 2)])
print('related:', rd(P + 'related_cpus'), '| driver', rd(P + 'scaling_driver'))
c = collections.Counter()
for i in range(48):
    v = struct.unpack('<I', m[0x2000:0x2004])[0]; x = struct.unpack('<I', m[0x201c:0x2020])[0]
    c['N=%d mux=%08x rail=%s cur=%s' % ((v >> 8) & 0xff, x, rd('/sys/class/regulator/%s/microvolts' % reg), rd(P + 'scaling_cur_freq'))] += 1
    time.sleep(0.25)
for k, n in c.most_common(): print('%3d x %s' % (n, k))
print('trans', rd(P + 'stats/total_trans'))