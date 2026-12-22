#!/usr/bin/env python3
"""Highest clean speed of each small core on its own: only that core is loaded, 3 minutes per speed.

usage: sudo python3 oc-single.py [seconds] [cores, e.g. 0,1,2,3,4,5] [first speed, default 2210]

Goes from 2210 MHz down in 26 MHz steps at 1.15 V until the core gives no wrong result. All small cores share
one clock, so the others run at the same speed but have nothing to do. Speeds that the kernel does not know are
set directly on the small-core PLL (26 MHz x N), starting from the kernel's own 2158 MHz / 1.15 V step.
Needs the overclock entry of a7z-overclock.py. Everything is put back at the end, except the heat control
method of the small cores: reboot afterwards to get the normal one back.
"""
import glob, importlib.util, json, mmap, multiprocessing as mp, os, signal, struct, subprocess, sys, time

spec = importlib.util.spec_from_file_location('oc', '/usr/local/sbin/a7z-overclock')
if spec is None:
    from importlib.machinery import SourceFileLoader
    spec = importlib.util.spec_from_loader('oc', SourceFileLoader('oc', '/usr/local/sbin/a7z-overclock'))
sys.dont_write_bytecode = True
oc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oc)

SECS = int(sys.argv[1]) if len(sys.argv) > 1 else 180
CORES = [int(c) for c in (sys.argv[2] if len(sys.argv) > 2 else '0,1,2,3,4,5').split(',')]
FIRST = (int(sys.argv[3]) if len(sys.argv) > 3 else 2210) // 26
BASE, LOWEST, HOTTEST = 83, 77, 92                     # 2158 MHz, 2002 MHz, degrees C
RESULT = '/var/lib/a7z-overclock/single.json'
ZONE = [z for z in glob.glob('/sys/class/thermal/thermal_zone*') if oc.read(z + '/type').strip() == 'cpul_thermal_zone'][0]
if max(FIRST, BASE) > 85:
    sys.exit('2210 MHz is the highest speed this test allows')
if oc.speeds(0)[-1] != 26 * BASE:
    sys.exit('this boot has no 2158 MHz step')

mem = mmap.mmap(os.open('/dev/mem', os.O_RDWR | os.O_SYNC), 0x4000, mmap.MAP_SHARED,
                mmap.PROT_READ | mmap.PROT_WRITE, offset=0x08870000)
r32 = lambda o: struct.unpack('<I', mem[o:o + 4])[0]


def w32(o, v):
    mem[o:o + 4] = struct.pack('<I', v)


def pll():
    return (r32(0x1000) >> 8) & 0xff


def rail():
    for r in glob.glob('/sys/class/regulator/regulator.*'):
        if oc.read(r + '/name').strip().endswith('dcdc5'):
            return int(oc.read(r + '/microvolts', '0') or 0)
    return 0


def set_pll(n):
    """Small cores onto the backup clock, change the PLL, wait for lock, back again."""
    v, mux = r32(0x1000), r32(0x101c)
    w32(0x101c, (mux & ~0x07000000) | 0x05000000)
    time.sleep(0.01)
    w32(0x1000, (v & ~0xff00) | (n << 8) | 0x04000000)
    t0 = time.time()
    time.sleep(0.005)
    while not r32(0x1000) & 0x10000000 and time.time() - t0 < 0.5:
        pass
    time.sleep(0.02)
    w32(0x101c, mux)


def ready():
    """The kernel itself holds 2158 MHz at 1.15 V and the cores run from the PLL."""
    return pll() == BASE and (r32(0x101c) >> 24) & 7 == 3 and rail() == 1150000


def say(text):
    print(time.strftime('%H:%M:%S ') + text, flush=True)
    with open('/var/lib/a7z-overclock/single.log', 'a') as f:
        f.write(time.strftime('%F %T ') + text + '\n')
        f.flush()
        os.fsync(f.fileno())


def load(core, ref, done, q):
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGHUP, signal.SIG_DFL)
    os.sched_setaffinity(0, {core})
    buf = oc.new_buf()
    while True:
        if oc.work(buf) != ref:
            q.put(time.monotonic())
            return
        done.value += 1


def trial(core, n, ref):
    """(clean, seconds held at this speed, loops per second there)"""
    done, q = mp.Value('L', 0), mp.Queue()
    p = mp.Process(target=load, args=(core, ref, done, q), daemon=True)
    p.start()
    held, loops, hottest, last, t0, shown = 0.0, 0, 0, time.monotonic(), time.monotonic(), 0
    count = 0
    try:
        while held < SECS and time.monotonic() - t0 < 2 * SECS + 60 and p.is_alive():
            if pll() != n and ready():
                set_pll(n)
                last, count = time.monotonic(), done.value
            time.sleep(0.5)
            now, c = time.monotonic(), done.value
            if pll() == n and (r32(0x101c) >> 24) & 7 == 3:
                held += now - last
                loops += c - count
            last, count = now, c
            t = oc.temp()
            hottest = max(hottest, t)
            if t >= HOTTEST:
                break
            if held - shown >= 60:
                shown = held
                say('    S%d %d MHz: %d of %d s, %d C' % (core, 26 * n, held, SECS, t))
        time.sleep(0.2)
        bad = not q.empty() or not p.is_alive()
    finally:
        if pll() == n != BASE:
            set_pll(BASE)                              # back to the speed the kernel believes in
        p.kill()
        p.join()
    return not bad, held, loops / held if held else 0, hottest


def stop(*_):
    raise SystemExit('stopped')


for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
    signal.signal(s, stop)
os.sched_setaffinity(0, {6, 7})
was_on = subprocess.run(['systemctl', 'is-active', '-q', oc.LIMIT_UNIT]).returncode == 0
old_policy, old_gov = oc.read(ZONE + '/policy').strip(), oc.read(oc.CPUFREQ % 0 + 'scaling_governor').strip()
result = {}
try:
    if was_on:
        subprocess.run(['systemctl', 'stop', oc.LIMIT_UNIT])
    # system services stay off the small cores, so a wrong result cannot reach them
    subprocess.run(['systemctl', 'set-property', '--runtime', 'system.slice', 'AllowedCPUs=6-7'])
    oc.slow_down()
    buf = oc.new_buf()
    ref = oc.work(buf)
    if oc.work(buf) != ref:
        raise SystemExit('wrong results even at stock speed')
    # Heat control stays on, but with its simple method: the normal one drops a cool chip to 416 MHz at random.
    # The kernel only goes back to the normal one (power_allocator) at the next boot.
    if old_policy != 'step_wise':
        with open(ZONE + '/policy', 'w') as f:
            f.write('step_wise')
    oc.put(0, 'scaling_governor', 'performance')
    oc.put(0, 'scaling_max_freq', 26 * BASE * 1000)
    for _ in range(40):
        time.sleep(0.5)
        if ready():
            break
    say('=== one small core at a time, %d s per speed, rail %.2f V, %d C' % (SECS, rail() / 1e6, oc.temp()))
    if not ready():
        raise SystemExit('2158 MHz / 1.15 V not reached (N=%d, rail %d), not testing' % (pll(), rail()))
    for core in CORES:
        for n in range(FIRST, LOWEST - 1, -1):
            say('S%d at %d MHz ...' % (core, 26 * n))
            clean, held, rate, hottest = trial(core, n, ref)
            text = 'clean' if clean and held >= SECS else 'too hot or clock not held' if clean else 'WRONG RESULT'
            say('S%d at %d MHz: %s after %d s, %d C max, %.2f rounds/s' % (core, 26 * n, text, held, hottest, rate))
            if clean and held >= SECS:
                result[core] = 26 * n
                break
            time.sleep(5)
        with open(RESULT, 'w') as f:
            json.dump(dict(cores=[result.get(c) for c in range(6)], seconds=SECS, when=time.strftime('%d %b %H:%M')), f)
    say('=== RESULT: ' + '  '.join('S%d %s' % (c, result.get(c, 'none')) for c in CORES))
finally:
    if pll() > BASE:
        set_pll(BASE)
    oc.full_speed()
    oc.put(0, 'scaling_governor', old_gov)
    subprocess.run(['systemctl', 'set-property', '--runtime', 'system.slice', 'AllowedCPUs=0-7'])
    if was_on:
        subprocess.run(['systemctl', 'start', oc.LIMIT_UNIT])
    say('done: heat control %s until the next reboot, limiter %s' % (oc.read(ZONE + '/policy').strip(), subprocess.run(
        ['systemctl', 'is-active', oc.LIMIT_UNIT], capture_output=True, text=True).stdout.strip()))
