#!/usr/bin/env python3
# big-oc: holds the big-core (A76) PLL at 26 MHz x 97 = 2522 MHz.
# The kernel driver stops at N=86 (2236 MHz). Whenever the driver has the PLL at N=86 with the rail at 1.18 V,
# this moves the big cores to the backup clock, writes N=97 with the update bit, and moves them back.
# Self-protection: a flag file is written before the first change of each boot and removed after 3 minutes.
# If the flag is still there at start, the previous boot died soon after the change, so nothing is applied.
import mmap, os, struct, sys, time
N_DRV, N_OC, RAIL = 86, 97, 1180000
FLAG = '/var/lib/big-oc/trying'
def log(m): print(m, flush=True)
def rd(p):
    try: return open(p).read().strip()
    except Exception: return ''
reg = None
for d in os.listdir('/sys/class/regulator'):
    if rd('/sys/class/regulator/%s/name' % d).endswith('dcdc3'): reg = '/sys/class/regulator/%s/microvolts' % d
os.makedirs('/var/lib/big-oc', exist_ok=True)
if os.path.exists(FLAG):
    log('previous boot stopped within 3 minutes of applying the overclock; not applying. Delete %s to retry.' % FLAG); sys.exit(0)
time.sleep(60)
fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC)
m = mmap.mmap(fd, 0x4000, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE, offset=0x08870000)
def r32(o): return struct.unpack('<I', m[o:o + 4])[0]
def w32(o, v): m[o:o + 4] = struct.pack('<I', v)
first = None; count = 0
while True:
    time.sleep(0.5)
    if first and os.path.exists(FLAG) and time.time() - first > 180:
        os.remove(FLAG); os.sync(); log('stable for 3 minutes; flag cleared')
    v = r32(0x2000); mux = r32(0x201c)
    if (v >> 8) & 0xff != N_DRV or v & 0x04000000 or (mux >> 24) & 7 != 3: continue
    if rd(reg) != str(RAIL): continue
    if int(rd('/sys/class/thermal/thermal_zone3/temp') or 0) > 80000: continue
    if first is None:
        open(FLAG, 'w').write('1'); os.sync(); first = time.time()
    w32(0x201c, (mux & ~0x07000000) | 0x05000000); time.sleep(0.01)
    w32(0x2000, (v & ~0xff00) | (N_OC << 8) | 0x04000000)
    t0 = time.time(); time.sleep(0.005)
    while (not (r32(0x2000) & 0x10000000) or r32(0x2000) & 0x04000000) and time.time() - t0 < 0.5: pass
    time.sleep(0.02)
    w32(0x201c, mux)
    count += 1
    if count <= 5 or count % 100 == 0: log('applied N=%d (%d MHz), time %d' % (N_OC, 26 * N_OC, count))