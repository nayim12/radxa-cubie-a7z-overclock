#!/usr/bin/env python3
# Read-only apart from the cpufreq limit: watch the driver's PLL struct in kernel memory while asking for different speeds.
import mmap, os, struct, subprocess, time
code = [int(l.split('-')[0].strip(), 16) for l in open('/proc/iomem') if 'Kernel code' in l][0]
def kview(va, n):
    phys = code + (va - 0xffff800080010000); pg = phys & ~0xfff
    fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
    m = mmap.mmap(fd, 0x2000, mmap.MAP_SHARED, mmap.PROT_READ, offset=pg); o = phys - pg
    b = bytes(m[o:o + n]); m.close(); os.close(fd); return b
fd2 = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
reg = mmap.mmap(fd2, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ, offset=0x08870000)
P = '/sys/devices/system/cpu/cpufreq/policy6/'
D = '/sys/kernel/debug/clk/'
def rd(p):
    try: return open(p).read().strip()
    except Exception as e: return '?'
def show(tag):
    b = kview(0xffff8000815c96b8, 0xf0); l = kview(0xffff8000815c95c8, 0xf0)
    print('%s\n   big struct +14: %s | +80: %s\n   little struct +14: %s | +80: %s' % (tag, b[0x14:0x24].hex(' '), b[0x80:0x88].hex(' '), l[0x14:0x24].hex(' '), l[0x80:0x88].hex(' ')))
    print('   hw N=%d | clk pll-cpu-b=%s cpu_b=%s | cpufreq cur=%s max=%s cpuinfo_max=%s' % ((struct.unpack('<I', reg[0x2000:0x2004])[0] >> 8) & 0xff, rd(D + 'pll-cpu-b/clk_rate'), rd(D + 'cpu_b/clk_rate'), rd(P + 'scaling_cur_freq'), rd(P + 'scaling_max_freq'), rd(P + 'cpuinfo_max_freq')))
print(subprocess.run("ls /sys/kernel/debug/clk/pll-cpu-b/ | tr '\\n' ' '; echo; ls /sys/kernel/debug/opp/ 2>/dev/null | tr '\\n' ' '; echo; ls /sys/kernel/debug/opp/cpu6 2>/dev/null | tail -n 6 | tr '\\n' ' '", shell=True, capture_output=True, text=True).stdout)
show('now')
sp = [subprocess.Popen(['taskset', '-c', str(c), 'sh', '-c', 'while :; do :; done']) for c in (6, 7)]
try:
    for f in (2002000, 2236000, 2340000, 2522000):
        open(P + 'scaling_max_freq', 'w').write(str(f)); time.sleep(3); show('asked %d under load' % f)
finally:
    for p in sp: p.kill()
    open(P + 'scaling_max_freq', 'w').write('2236000')