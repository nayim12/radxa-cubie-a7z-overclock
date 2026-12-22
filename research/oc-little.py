#!/usr/bin/env python3
# Small-core test: self-checking load on chosen CPUs, logging small-core speed, both CPU rails and temperatures.
# usage: oc-little.py <secs> <cpus e.g. 0,1,2,3,4,5>
import importlib, sys, time
sys.path.insert(0, '/home/radxa')
sw = importlib.import_module('oc-sweep')
sw.LOG = '/home/radxa/oc/verify.log'
P0 = '/sys/devices/system/cpu/cpufreq/policy0/'; P6 = '/sys/devices/system/cpu/cpufreq/policy6/'
secs = int(sys.argv[1]); cpus = [int(c) for c in sys.argv[2].split(',')]
for p in (P0, P6):
    sw.wr(p + 'scaling_governor', 'performance'); sw.wr(p + 'scaling_max_freq', sw.rd(p + 'cpuinfo_max_freq'))
time.sleep(2)
def state(): return 'small %s kHz (rail %s uV), big %s kHz (rail %s uV), small %s C, big %s C' % (sw.rd(P0 + 'scaling_cur_freq'), sw.reg('dcdc5'), sw.rd(P6 + 'scaling_cur_freq'), sw.reg('dcdc3'), sw.rd('/sys/class/thermal/thermal_zone0/temp')[:2], sw.rd('/sys/class/thermal/thermal_zone3/temp')[:2])
sw.log('=== small-core test: steps ' + sw.rd(P0 + 'scaling_available_frequencies'))
t0 = time.time()
def sample():
    out = []
    while time.time() - t0 < secs - 5:
        out.append(state()); sw.log('  load +%ds: %s' % (time.time() - t0, out[-1])); time.sleep(30)
    return out
ok, loops, bad = sw.load(cpus, secs, sample)
sw.log(('cpus %s ' % ','.join(map(str, cpus))) + '%ds: %s loops=%d errors=%d' % (secs, 'PASS' if ok else 'FAIL', loops, bad))