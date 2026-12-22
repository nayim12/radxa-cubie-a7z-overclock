#!/usr/bin/env python3
# Frequency sweep, run as root by oc-sweep.service on a test boot only.
# Steps each cluster up one frequency at a time, checks the clock really changed,
# runs a self-checking load, and logs every step (synced to disk) to /home/radxa/oc/sweep.log.
import os, sys, time, hashlib, zlib, subprocess, multiprocessing as mp

LOG = '/home/radxa/oc/sweep.log'
def log(msg):
    line = '%s %s' % (time.strftime('%H:%M:%S'), msg)
    with open(LOG, 'a') as f:
        f.write(line + '\n'); f.flush(); os.fsync(f.fileno())
    os.sync()

def rd(p):
    try: return open(p).read().strip()
    except Exception as e: return 'ERR'
def wr(p, v):
    with open(p, 'w') as f: f.write(str(v))

def reg(name):
    for d in os.listdir('/sys/class/regulator'):
        b = '/sys/class/regulator/' + d
        if rd(b + '/name').endswith(name): return rd(b + '/microvolts')
    return '?'

def worker(cpu, secs, q):
    os.sched_setaffinity(0, {cpu})
    buf = bytes(range(256)) * (4 * 1024 * 16)          # 16 MiB
    ref_h = hashlib.sha256(buf).hexdigest(); ref_c = zlib.crc32(buf)
    x = 1.0000001; acc = 0.0
    for i in range(200000): acc += (x ** (i % 7)) / (i + 1)
    ref_f = repr(acc)
    end = time.time() + secs; n = 0; bad = 0
    while time.time() < end:
        if hashlib.sha256(buf).hexdigest() != ref_h: bad += 1
        if zlib.crc32(buf) != ref_c: bad += 1
        acc = 0.0
        for i in range(200000): acc += (x ** (i % 7)) / (i + 1)
        if repr(acc) != ref_f: bad += 1
        n += 1
    q.put((cpu, n, bad))

SAMPLE = {}
SDELAY = 10
def load(cpus, secs, sample=None):
    q = mp.Queue(); ps = [mp.Process(target=worker, args=(c, secs, q)) for c in cpus]
    for p in ps: p.start()
    if sample:
        time.sleep(SDELAY); SAMPLE['v'] = sample()
    for p in ps: p.join(secs + 60)
    res = []
    while not q.empty(): res.append(q.get())
    dead = [p for p in ps if p.exitcode != 0]
    bad = sum(r[2] for r in res)
    return len(res) == len(cpus) and not dead and bad == 0, sum(r[1] for r in res), bad

def sweep(name, policy, cpus, regname, zone, stock):
    pol = '/sys/devices/system/cpu/cpufreq/policy%d/' % policy
    freqs = [int(f) for f in rd(pol + 'scaling_available_frequencies').split()]
    todo = [f for f in freqs if f >= (FIRST if name == 'BIG' and FIRST else stock)]
    log('%s: available steps %s' % (name, freqs))
    wr(pol + 'scaling_max_freq', stock); wr(pol + 'scaling_governor', 'performance')
    best = None
    for f in todo:
        log('%s TRY %d kHz' % (name, f))
        try: wr(pol + 'scaling_max_freq', f)
        except Exception as e:
            log('%s cannot set %d: %s' % (name, f, e)); break
        # The idle cluster parks at 416 MHz, so the real clock is sampled 10 s into the load.
        ok, loops, bad = load(cpus, 60, lambda: (rd(pol + 'cpuinfo_cur_freq'), reg(regname)))
        cur, uv = SAMPLE['v']
        log('%s   under load: clock reads %s kHz, rail %s uV' % (name, cur, uv))
        if cur != str(f):
            log('%s   clock did not follow the request - stopping here' % name); break
        t = rd('/sys/class/thermal/thermal_zone%d/temp' % zone)
        log('%s   %s loops=%d errors=%d temp=%s' % (name, 'PASS' if ok else 'FAIL', loops, bad, t))
        if not ok: break
        best = (f, loops)
    wr(pol + 'scaling_max_freq', stock)
    log('%s RESULT highest passing step: %s' % (name, best))
    return best

if __name__ == '__main__':
    log('=== sweep start, kernel cmdline has octest: %s' % ('octest' in rd('/proc/cmdline')))
    which = sys.argv[1] if len(sys.argv) > 1 else 'both'
    globals()['FIRST'] = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    if which != 'both' and len(sys.argv) > 2: time.sleep(45)
    if which == 'both': time.sleep(45)
    b = sweep('BIG', 6, [6, 7], 'dcdc3', 3, 2002000) if which in ('both', 'big') else 'skipped'
    l = sweep('LITTLE', 0, [0, 1, 2, 3, 4, 5], 'dcdc5', 0, 1794000) if which in ('both', 'little') else 'skipped'
    log('=== DONE big=%s little=%s (limits back at stock)' % (b, l))