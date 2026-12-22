#!/usr/bin/env python3
"""Find the highest clean clock step by step: 5 s per step until the first wrong result, then hold only the best
step for longer. First both big cores, then all six small cores, then every small core on its own.

Needs a boot entry that offers the steps (a7z-oc-sweep.conf). Run it in its own slice:
  sudo systemd-run --unit=oc-step --slice=a7z.slice --collect python3 /home/radxa/oc-step.py
A step that crashed the board counts as failed: start the tool again and it goes on below it.
"""
import json, multiprocessing as mp, os, signal, subprocess, sys, time
from importlib.machinery import SourceFileLoader
import importlib.util

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_loader('oc', SourceFileLoader('oc', '/usr/local/sbin/a7z-overclock'))
oc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oc)

DIR = '/var/lib/a7z-overclock'
STATE, LOG = DIR + '/step.json', DIR + '/step.log'
SMALL, BIG, HOTTEST = list(range(6)), [6, 7], 92
BIG_ONLY = sys.argv[1:2] == ['big']                    # "big 1170000": only both big cores, from 2418 MHz
UV = int(sys.argv[-1]) if len(sys.argv) > 1 else 0       # e.g. 1170000: only all small cores, at this voltage
TOP_ALONE = 2158                                       # MHz; holding 2210 crashed two boards
ZONES = ['/sys/class/thermal/' + z for z in os.listdir('/sys/class/thermal') if z.startswith('thermal_zone')]
ZONES = [z for z in ZONES if oc.read(z + '/type').strip() in ('cpul_thermal_zone', 'cpub_thermal_zone')]


def say(text):
    line = time.strftime('%F %T ') + text
    print(line, flush=True)
    with open(LOG, 'a') as f:
        f.write(line + '\n')
        f.flush()
        os.fsync(f.fileno())


def keep():
    oc.write_safe(STATE, json.dumps(S, indent=1) + '\n')


def rail(policy):
    for d in os.listdir('/sys/class/regulator'):
        if oc.read('/sys/class/regulator/%s/name' % d).strip() == 'axp8191-dcdc%d' % (3 if policy else 5):
            return int(oc.read('/sys/class/regulator/%s/microvolts' % d, '0') or 0)
    return 0


def names(cores):
    return 'all small cores' if cores == SMALL else 'both big cores' if cores == BIG else oc.core_name(cores[0])


def load(core, ref, q):
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, signal.SIG_DFL)
    os.sched_setaffinity(0, {core})
    buf = oc.new_buf()
    while True:
        if oc.work(buf) != ref:
            q.put(core)


def trial(key, cores, mhz, secs):
    """'clean', 'bad' or 'hot' (no wrong result, but heat control did not allow the speed long enough)"""
    policy = 0 if cores[0] < 6 else 6
    os.sched_setaffinity(0, SMALL if policy else BIG)  # this tool itself stays off the cores being tested
    oc.slow_down()
    for _ in range(90):
        if oc.temp() < 60:
            break
        time.sleep(1)
    S['now'] = dict(key=key, mhz=mhz, secs=secs)       # still there at the next start = the board crashed here
    keep()
    q = mp.Queue()
    ps = [mp.Process(target=load, args=(c, ref, q), daemon=True) for c in cores]
    for p in ps:
        p.start()
    time.sleep(1)
    oc.put(policy, 'scaling_max_freq', mhz * 1000)
    errors, held, hottest, t0, shown = {}, 0.0, 0, time.monotonic(), 0
    last, volts = t0, 0
    while held < secs and time.monotonic() - t0 < 2 * secs + 20:
        time.sleep(0.25)
        now = time.monotonic()
        if int(oc.read(oc.CPUFREQ % policy + 'scaling_cur_freq', '0') or 0) // 1000 == mhz:
            held += now - last
            volts = max(volts, rail(policy))
        last = now
        if volts > 1200000:
            raise SystemExit('rail above 1.20 V, stopping')
        hottest = max(hottest, oc.temp())
        while not q.empty():
            c = q.get()
            errors[c] = errors.get(c, 0) + 1
        if errors or hottest >= HOTTEST or any(not p.is_alive() for p in ps):
            break
        if held - shown >= 60:
            shown = held
            say('      %d of %d s, %d C' % (held, secs, oc.temp()))
    dead = [c for c, p in zip(cores, ps) if not p.is_alive()]
    time.sleep(0.3)
    oc.slow_down()
    for p in ps:
        p.kill()
        p.join()
    while not q.empty():
        c = q.get()
        errors[c] = errors.get(c, 0) + 1
    for c in dead:
        errors[c] = errors.get(c, 0) + 1
    S.pop('now', None)
    keep()
    out = 'bad' if errors else 'clean' if held >= secs else 'hot'
    say('  %s  %d MHz  %3d s: %s, %d C' % (names(cores), mhz, held, 'clean' if out == 'clean' else 'too hot to hold it'
        if out == 'hot' else 'WRONG RESULT on ' + ', '.join(oc.core_name(c) for c in sorted(errors)), hottest) + ('  %.2f V' % (volts / 1e6) if UV or policy == 0 else ''))
    return out


def fail(st, levels, mhz):
    st['bad'] = min(st['bad'], mhz)
    below = [x for x in levels if x < st['bad']]
    st['ok'], st['held'] = min(st['ok'], below[-1]) if below else 0, 0


def climb(key, cores, levels, first, holds):
    st = S['steps'].setdefault(key, dict(ok=0, bad=9999, held=0, hot=False))
    if st.get('done'):
        return st['ok']
    st['ok'] = min(st['ok'], levels[-1])
    say('=== %s: 5 s per step, then %s s at the best one' % (names(cores), ' and '.join(map(str, holds))))
    for mhz in [x for x in levels if x >= first]:
        if mhz <= st['ok']:
            continue
        if mhz >= st['bad']:
            break
        out = trial(key, cores, mhz, 5)
        if out == 'bad':
            st['bad'] = mhz
        if out != 'clean':
            st['hot'] = st['hot'] or out == 'hot'
            break
        st['ok'] = mhz
        keep()
    if not st['ok']:                                   # not even the first step: go down from there
        fail(st, levels, min(st['bad'], first))
        st['ok'] = max([x for x in levels if x < st['bad']], default=0)
    while st['ok'] and st['held'] < holds[-1]:
        secs = [h for h in holds if h > st['held']][0]
        mhz = st['ok']
        out = trial(key, cores, mhz, secs)
        if out == 'bad':
            fail(st, levels, mhz)
        else:
            st['held'], st['hot'] = secs, st['hot'] or out == 'hot'
        keep()
    st['done'] = True
    keep()
    say('=== %s: %s' % (names(cores), '%d MHz%s' % (st['ok'], ' (heat limited it)' if st['hot'] else '') if st['ok'] else 'NOT clean at any step'))
    return st['ok']


def stop(*_):
    raise SystemExit('stopped')


S = oc.load_json(STATE) or {}
S.setdefault('steps', {})
for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
    signal.signal(s, stop)
was_on = subprocess.run(['systemctl', 'is-active', '-q', oc.LIMIT_UNIT]).returncode == 0
gov = {p: oc.read(oc.CPUFREQ % p + 'scaling_governor').strip() for p in (0, 6)}
heat = {z: oc.read(z + '/policy').strip() for z in ZONES}
try:
    if was_on:
        subprocess.run(['systemctl', 'stop', oc.LIMIT_UNIT])
    for p in (0, 6):                                   # unlocking lifts the limit for a moment: stay at the lowest speed
        oc.put(p, 'scaling_governor', 'powersave')
    with open('/sys/devices/system/cpu/cpufreq/boost', 'w') as f:
        f.write('1')
    oc.slow_down()
    levels = {p: [x for x in oc.speeds(p) if x >= (oc.STOCK_SMALL if p == 0 else oc.STOCK_BIG)] for p in (0, 6)}
    if levels[6][-1] < (2522 if BIG_ONLY else 2418) or (levels[0][-1] < 2158 and not BIG_ONLY):
        raise SystemExit('this boot entry does not offer the steps: %s' % levels)
    for z in ZONES:                                    # the normal method drops a cool chip to 416 MHz at random
        with open(z + '/policy', 'w') as f:
            f.write('step_wise')
    for p in (0, 6):
        oc.put(p, 'scaling_governor', 'performance')
    buf = oc.new_buf()
    ref = oc.work(buf)
    if oc.work(buf) != ref:
        raise SystemExit('wrong results even at normal speed')
    was = S.pop('now', None)
    if was:
        say('!!! the board crashed at %s %d MHz after less than %d s: counted as failed' % (was['key'], was['mhz'], was['secs']))
        st = S['steps'][was['key']]
        fail(st, [x for x in levels[6 if was['key'].startswith('big') else 0] if x >= (2054 if UV else 0)], was['mhz'])
        keep()
    say('steps: small %s  big %s' % (levels[0], levels[6]))
    if BIG_ONLY:
        oc.allow_cores(SMALL)
        best = climb('big %.2f V' % (UV / 1e6), BIG, [x for x in levels[6] if x >= 2418], 2418, (30, 300))
        say('=== RESULT: both big cores at %.2f V: %d MHz' % (UV / 1e6, best))
        raise SystemExit(0)
    if UV:
        oc.allow_cores(BIG)
        best = climb('small %.2f V' % (UV / 1e6), SMALL, [x for x in levels[0] if x >= 2054], 2106, (30, 300))
        say('=== RESULT: all six small cores at %.2f V: %d MHz' % (UV / 1e6, best))
        raise SystemExit(0)
    oc.allow_cores(SMALL)                              # the system stays off the cores being tested
    climb('big', BIG, levels[6], 2054, (30, 300))
    oc.allow_cores(BIG)
    best = climb('small', SMALL, levels[0], 1846, (30, 300))
    for c in SMALL:
        climb(oc.core_name(c), [c], [x for x in levels[0] if x <= TOP_ALONE], max(best, oc.STOCK_SMALL), (180,))
    say('=== RESULT: both big %d, all six small %d, alone: %s' % (S['steps']['big']['ok'], best, '  '.join(
        '%s %d' % (oc.core_name(c), S['steps'][oc.core_name(c)]['ok']) for c in SMALL)))
finally:
    oc.slow_down()
    if S.pop('now', None):                             # stopped by hand, not a crash
        keep()
    oc.allow_cores(range(8))
    for p in (0, 6):
        oc.put(p, 'scaling_governor', gov[p])
    for z in heat:
        try:
            with open(z + '/policy', 'w') as f:
                f.write(heat[z])
        except OSError:
            pass
    if was_on:
        subprocess.run(['systemctl', 'start', oc.LIMIT_UNIT])
    say('done, back to normal limits')
