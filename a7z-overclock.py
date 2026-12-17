#!/usr/bin/env python3
"""
a7z-overclock.py - overclock a Radxa Cubie A7Z (Allwinner A733) safely.

  sudo python3 a7z-overclock.py install [--top-small 2158] [--big 2418] [--minutes 30] [--reboot]
        Build the overclock and select it for ONE trial boot. After the reboot the board
        puts the old boot entry back first, then tests itself. 0 errors: the overclock
        becomes the default. Any error: it goes back to stock speed and reboots to the
        old entry. If it freezes: pull the power, it starts on the old entry.
        --top-small: highest speed offered for the small cores, up to 2210. --big: the same for the big ones.
        --minutes 0: no test. The overclock is kept if the board runs normally for 3 minutes.
  python3 a7z-overclock.py gui              window with a table of clock limits per core (no sudo)
  sudo python3 a7z-overclock.py limits --load max max max 2002 max max max max [--idle 780 2418]
        The same limits without the window: 2 values (small big) or 8 (S0..S5 B0 B1), each in MHz or "max".
        max = what "find" found for that core. --auto sets all cores to max. --off removes the limits.
        --idle applies while nothing is going on, --load the rest of the time.
        --order B0 B1 S0 S1 S2 S4 S5 S3: which core is used first, second and so on. --order auto: big cores
        first, then the fastest, and cores with a lower speed last.
        --all-cores 2002: highest speed of the small cores while all 8 cores are in use.
        The small cores share one clock and the big cores another. A group runs at the speed of its slowest
        core in use, so a core with a lower speed slows its group down only while it is in use.
        Limits only ever lower the clocks. They are kept after a reboot.
        --guard on (the default): while the board works, every core keeps calculating something
        with a known answer. A wrong answer lowers the limit of those cores by one step, for good.
        --guard reset: forget the lowered limits and start from the top again. --guard off: no checks.
        --work S0..S5 B0 B1: how much work each core may do, 10 to 100 %. The core is made to rest the
        remaining time. Its clock stays the same. This is the only setting that is really per core.
        With all eight cores working, small cores above 2002 MHz gave wrong results on the first board. So
        --all-cores is 2002 unless you change it: the last small core then stays at that speed.
  sudo python3 a7z-overclock.py find [--core S3]     highest clean speed of every core, or of one core
        This runs speeds that can give wrong results. Save your work and close other programs first.
  sudo python3 a7z-overclock.py status      speeds, temperatures, default entry, test result
  sudo python3 a7z-overclock.py test [--minutes 30]     test the speeds running now
  sudo python3 a7z-overclock.py remove      undo everything

  --dry-run (with install) builds and checks the files but does not touch the boot partition.

Works on both cards (Radxa Debian, Raspberry Pi OS on Radxa's kernel), only with kernel
6.6.98-8-aw2511. Needs: apt install device-tree-compiler

Another Cubie A7Z: copy this file to it and run "install --reboot", after the test "find", then set the limits
in the window. Every board keeps its own results and limits, do not copy those: each chip is different.

If a trial does not start at all: put the card in a PC, open loader/loader.conf on the "efi"
partition and set the "default" line back to the entry named in loader/a7z-fallback.txt.
"""
import argparse, glob, hashlib, json, multiprocessing as mp, os, pwd, random, re, shutil, signal, struct
import subprocess, sys, tempfile, threading, time, zlib

KVER = '6.6.98-8-aw2511'
KERNEL_SHA = '6514f599a1b9849bb58d6774d5b3e827a772a1c0f17b37047690c9ad8874745d'
PATCHED_SHA = '05fd24489f08b74d'                       # first 16 digits of the tested patched copy
ESP = '/boot/efi'
ENTRIES = ESP + '/loader/entries'
LOADER = ESP + '/loader/loader.conf'
DTBS = '/dtb/allwinner'
DTB = 'sun60i-a733-cubie-a7z'
STATE_DIR = '/var/lib/a7z-overclock'
STATE = STATE_DIR + '/state.json'
LOG = STATE_DIR + '/test.log'
SELF = '/usr/local/sbin/a7z-overclock'
UNITS = '/etc/systemd/system'
LIMITS = '/etc/a7z-overclock/limits.json'
LIMIT_UNIT = 'a7z-limits.service'
FOUND = STATE_DIR + '/found.json'                      # result of "find"
FINDING = '/run/a7z-find.json'                         # its progress
FIND_STOP = '/run/a7z-find.stop'
TESTING = '/run/a7z-test.pid'                          # a test is running: process id and the cores it wants
GUARD = STATE_DIR + '/guard.json'                      # limits lowered by the guard, kept after a reboot
LIVE = '/run/a7z-limits.json'                          # what the limiter is doing right now
MENU = '/usr/share/applications/a7z-overclock.desktop'
CPUFREQ = '/sys/devices/system/cpu/cpufreq/policy%d/'
SMALL, BIG = [0, 1, 2, 3, 4, 5], [6, 7]

# Speeds (MHz) and voltages (uV) in use on the test board. Nothing above these: big cores froze
# from 2496 MHz. Small cores at 2158 MHz were clean with all six loaded, but gave thousands of wrong
# results with all eight loaded, and one at light load. So anything above HEAVY_SMALL is only for
# use with at least one small core closed: the limiter service keeps the weakest small core at
# HEAVY_SMALL or less and slows the group down before it opens that core. Without the limiter the
# small cores never go above HEAVY_SMALL: the faster steps are "turbo" steps, which the kernel keeps locked
# until unlock() is called. 2184 and 2210 MHz failed with all six small cores loaded, and the board crashed
# and froze with 2210 in daily use. They are only offered after "install --top-small 2184" or 2210.
STOCK_SMALL, STOCK_BIG = 1794, 2002
SMALL_STEPS = [(1846, 980000), (1898, 1000000), (1950, 1030000), (2002, 1050000),
               (2054, 1150000), (2106, 1150000), (2158, 1150000), (2184, 1150000), (2210, 1150000)]
TOP_SMALL = 2158                                       # offered by "install" unless --top-small says otherwise
HEAVY_SMALL = 2002
MODES = ('idle', 'load')
MODE_NAMES = {'idle': 'Idle', 'load': 'Load'}
BIG_STEPS = [(2054, 1020000), (2106, 1050000), (2158, 1070000), (2210, 1100000),
             (2236, 1150000), (2314, 1150000), (2392, 1150000), (2418, 1150000)]
MAX_UV = 1150000
STOP_TEMP = 95                                         # C, the test gives up here


def die(msg):
    sys.exit('ERROR: ' + msg)


def read(path, default=''):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def write_safe(path, data):
    """Write next to the target, flush to the card, then rename over it."""
    if isinstance(data, str):
        data = data.encode()
    tmp = path + '.new'
    with open(tmp, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    os.sync()
    with open(path, 'rb') as f:
        if f.read() != data:
            die('%s did not read back correctly' % path)


def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(st):
    os.makedirs(STATE_DIR, exist_ok=True)
    write_safe(STATE, json.dumps(st, indent=1) + '\n')


def log(msg):
    line = time.strftime('%Y-%m-%d %H:%M:%S ') + msg
    print(line, flush=True)
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(LOG, 'a') as f:
        f.write(line + '\n')
        f.flush()
        os.fsync(f.fileno())


# ---------------------------------------------------------------- boot entries

def get_default():
    m = re.search(r'^default\s+(\S+)', read(LOADER), re.M)
    return m.group(1) if m else ''


def set_default(entry):
    if not os.path.isfile('%s/%s' % (ENTRIES, entry)):
        die('boot entry %s does not exist, default not changed' % entry)
    text = read(LOADER) + '\n'
    if re.search(r'^default\s', text, re.M):
        text = re.sub(r'^default\s.*$', 'default ' + entry, text, count=1, flags=re.M)
    else:
        text = 'default %s\n%s' % (entry, text)
    write_safe(LOADER, text)


def is_ours(entry):
    return entry.startswith('a7z-oc-')


def find_base():
    """A boot entry of this system that uses the untouched Radxa kernel."""
    found = []
    for path in sorted(glob.glob(ENTRIES + '/*.conf')):
        t = read(path)
        if is_ours(os.path.basename(path)) or 'octest' in t or 'octrial' in t:
            continue
        if re.search(r'^linux\s+/vmlinuz-%s$' % re.escape(KVER), t, re.M) and \
           re.search(r'^devicetree\s', t, re.M) and re.search(r'^options\s', t, re.M):
            stock_dt = bool(re.search(r'^devicetree\s+%s/%s\.dtb$' % (DTBS, DTB), t, re.M))
            found.append((not stock_dt, os.path.basename(path)))
    if not found:
        die('no boot entry with the stock kernel %s found in %s' % (KVER, ENTRIES))
    return sorted(found)[0][1]


# ---------------------------------------------------------------- building

def patched_kernel(src):
    """Raise the clock limits: big cores from 86 to 93 steps of 26 MHz (2418 MHz), small from 84 to 85 (2210)."""
    d = bytearray(src)

    def swap(off, old, new):
        if d[off:off + len(old)] != old:
            die('kernel differs at 0x%x, not patching' % off)
        d[off:off + len(old)] = new

    clk = 0x15c96b8                                    # pll_cpu_b_clk
    swap(clk + 0x18, b'\x08\x1c\x5e', b'\x08\x1c' + bytes([93]))
    swap(clk + 0x84, struct.pack('<I', 2256000000), struct.pack('<I', 2610000000))
    mov = lambda imm: struct.pack('<I', 0x52800001 | (imm << 5))      # mov w1, #imm
    swap(0xc3c26c, mov(0x561a), mov(0x5d1a))           # sun60iw2_cpupll_probe
    swap(0xc3c274, struct.pack('<I', 0x52800006 | (0x541a << 5)), struct.pack('<I', 0x52800006 | (0x551a << 5)))
    out = bytes(d)
    if not hashlib.sha256(out).hexdigest().startswith(PATCHED_SHA):
        die('patched kernel is not identical to the tested one')
    return out


def add_steps(text, table, template, steps):
    m = re.search(r'\n([ \t]*)' + table + r' \{\n', text)
    if not m:
        die('%s not found in the device tree' % table)
    start = m.end()
    end = text.index('\n' + m.group(1) + '};', start)
    t = re.search(r'[ \t]*opp@%d000000 \{\n.*?\n[ \t]*\};\n' % template, text[start:end + 1], re.S)
    if not t:
        die('%d MHz step not found in %s' % (template, table))
    new = ''
    for mhz, uv in steps:
        if uv > MAX_UV:
            die('voltage above the limit')
        node = t.group(0).replace('opp@%d000000' % template, 'opp@%d000000' % mhz)
        node = re.sub(r'opp-hz = <0x00 0x[0-9a-f]+>;', 'opp-hz = <0x00 0x%x>;' % (mhz * 1000000), node)
        node = re.sub(r'(opp-microvolt-[0-9a-z-]+) = <0x[0-9a-f]+>;',
                      lambda k: '%s = <0x%x>;' % (k.group(1), uv), node)
        new += node
    pos = start + t.end()
    return text[:pos] + new + text[pos:]


def throttle_at_85(text):
    """CPU zones: start slowing down at 85 C instead of 60 C (critical stays at 110 C)."""
    for zone in ('cpul_thermal_zone', 'cpub_thermal_zone'):
        pat = r'(\n[ \t]*%s \{.*?trip-point@1 \{\s*temperature = )<0xea60>(;\s*type = "passive")' % zone
        text, n = re.subn(pat, r'\g<1><0x14c08>\2', text, count=1, flags=re.S)
        if n != 1:
            die('60 C trip point not found in %s' % zone)
    return text


def idle_for_all(text):
    """Copy the "thermal-idle" node of core 2 to cores 0 and 1, so their work can be limited too."""
    node = re.search(r'\n([ \t]*)cpu@200 \{.*?(\n[ \t]*thermal-idle \{.*?\n[ \t]*\};)', text, re.S)
    if not node:
        die('thermal-idle of core 2 not found in the device tree')
    copy = re.sub(r'\n[ \t]*phandle = <[^>]*>;', '', node.group(2))
    for name in ('cpu@0', 'cpu@100'):
        m = re.search(r'\n([ \t]*)%s \{\n' % name, text)
        if not m:
            die('%s not found in the device tree' % name)
        end = text.index('\n' + m.group(1) + '};', m.end())
        if 'thermal-idle' not in text[m.end():end]:
            text = text[:end] + copy + text[end:]
    return text


def build_dtb(small, big):
    if not shutil.which('dtc'):
        die('dtc is missing. Run: sudo apt install device-tree-compiler')
    src = ESP + DTBS + '/' + DTB + '.dtb'
    if not os.path.isfile(src):
        die('%s is missing' % src)
    with tempfile.TemporaryDirectory() as tmp:
        dts, dtb = tmp + '/a.dts', tmp + '/a.dtb'
        subprocess.run(['dtc', '-q', '-I', 'dtb', '-O', 'dts', '-o', dts, src], check=True)
        text = idle_for_all(throttle_at_85(read(dts) + '\n'))
        text = add_steps(text, 'cluster1-opp-table', STOCK_BIG, [s for s in BIG_STEPS if s[0] <= big])
        text = add_steps(text, 'cluster0-opp-table', STOCK_SMALL, [s for s in SMALL_STEPS if s[0] <= small])
        at = text.index('cluster0-opp-table {')        # locked until the limiter runs
        head, tail = text[:at], text[at:]
        for mhz, _ in SMALL_STEPS:
            if HEAVY_SMALL < mhz <= small:
                tail, n = re.subn(r'(opp@%d000000 \{\n)([ \t]*)' % mhz, r'\1\2turbo-mode;\n\2', tail, count=1)
                if n != 1:
                    die('could not lock the %d MHz step' % mhz)
        text = head + tail
        with open(dts, 'w') as f:
            f.write(text)
        subprocess.run(['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-o', dtb, dts], check=True)
        with open(dtb, 'rb') as f:
            return f.read()


RESET_UNIT = """[Unit]
Description=A7Z overclock trial: put the old boot entry back first
ConditionKernelCommandLine=a7ztrial
DefaultDependencies=no
RequiresMountsFor=/boot/efi /var/lib /usr/local
After=local-fs.target
Conflicts=shutdown.target
Before=shutdown.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/python3 %s _reset

[Install]
WantedBy=sysinit.target
""" % SELF

TEST_UNIT = """[Unit]
Description=A7Z overclock trial: test, then keep or undo
ConditionKernelCommandLine=a7ztrial
Requires=a7z-overclock-reset.service
After=a7z-overclock-reset.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 %s _trial

[Install]
WantedBy=multi-user.target
""" % SELF


def shortcut():
    """(user, path) of the icon on the desktop of the person who runs this with sudo."""
    try:
        user = pwd.getpwnam(os.environ['SUDO_USER']) if os.environ.get('SUDO_USER', 'root') != 'root' else pwd.getpwuid(1000)
    except KeyError:
        return None, ''
    m = re.search(r'^XDG_DESKTOP_DIR="\$HOME/?(.*?)"', read(user.pw_dir + '/.config/user-dirs.dirs'), re.M)
    return user, os.path.join(user.pw_dir, (m.group(1) if m else '') or 'Desktop', 'a7z-overclock.desktop')


def install_self():
    os.makedirs(os.path.dirname(SELF), exist_ok=True)
    if os.path.realpath(__file__) != SELF:
        with open(os.path.realpath(__file__), 'rb') as f:
            write_safe(SELF, f.read())
    os.chmod(SELF, 0o755)
    if os.path.isdir(os.path.dirname(MENU)):
        write_safe(MENU, """[Desktop Entry]
Type=Application
Name=A7Z Clock Limits
Comment=Set the CPU clock limits for idle and load
Exec=%s gui
Icon=cpu
Categories=System;Settings;
Terminal=false
""" % SELF)
        os.chmod(MENU, 0o644)
        user, icon = shortcut()
        if user and os.path.isdir(os.path.dirname(icon)):
            write_safe(icon, read(MENU) + '\n')        # double-click to open the window
            os.chown(icon, user.pw_uid, user.pw_gid)
            os.chmod(icon, 0o755)                      # the desktop only starts icons marked as executable


def cmd_install(a):
    if 'cubie-a7z' not in read('/proc/device-tree/compatible'):
        die('this is not a Radxa Cubie A7Z')
    if not os.path.isfile(LOADER):
        die('%s not found (is the efi partition mounted?)' % LOADER)
    with open('%s/vmlinuz-%s' % (ESP, KVER), 'rb') as f:
        kernel = f.read()
    if hashlib.sha256(kernel).hexdigest() != KERNEL_SHA:
        die('the kernel on this card is not the one this script was made for')

    base = find_base()
    table = a.top_small
    if table > TOP_SMALL:
        print('CAREFUL: small cores above %d MHz crashed the first board.' % TOP_SMALL)
    name = 'a7z-oc-t%d-b%d' % (table, a.big)
    print('Small cores: %d -> %d MHz (with all cores working %d)   Big cores: %d -> %d MHz'
          % (STOCK_SMALL, table, min(table, HEAVY_SMALL), STOCK_BIG, a.big))
    dtb = build_dtb(table, a.big)
    print('device tree built:', hashlib.sha256(dtb).hexdigest()[:16])
    kfile = 'vmlinuz-%s-a7zoc%d' % (KVER, table)       # own name: an older entry keeps its own kernel copy
    patched = patched_kernel(kernel)
    print('kernel copy patched:', hashlib.sha256(patched).hexdigest()[:16])

    entry = read('%s/%s' % (ENTRIES, base)) + '\n'
    entry = re.sub(r'^title\s.*$', 'title   %s small, %s big MHz' % (a.small, a.big), entry, flags=re.M)
    entry = re.sub(r'^linux\s.*$', 'linux   /' + kfile, entry, flags=re.M)
    entry = re.sub(r'^devicetree\s.*$', 'devicetree %s/%s.dtb' % (DTBS, name), entry, flags=re.M)
    trial = re.sub(r'^(options\s.*?)[ \t]*$', r'\1 a7ztrial', entry, flags=re.M)

    st = load_state()
    current = get_default()
    passed = current == '%s.conf' % st.get('name') and str(st.get('result')).startswith('PASS') and current != name + '.conf'
    if not current or (is_ours(current) and not passed) or not os.path.isfile('%s/%s' % (ENTRIES, current)):
        current = st.get('fallback') or base           # an overclock of ours only if it passed its test
    print('based on: %s   fallback: %s' % (base, current))
    if a.dry_run:
        print('--- trial entry ---\n%s--- dry run: nothing was written to the boot partition ---' % trial)
        return

    need = len(dtb) + len(patched)
    if shutil.disk_usage(ESP).free < need + 5000000:
        die('not enough space on %s' % ESP)
    write_safe('%s/%s' % (ESP, kfile), patched)
    write_safe('%s%s/%s.dtb' % (ESP, DTBS, name), dtb)
    write_safe('%s/%s.conf' % (ENTRIES, name), entry)
    write_safe('%s/%s-trial.conf' % (ENTRIES, name), trial)
    write_safe(ESP + '/loader/a7z-fallback.txt', current + '\n')

    install_self()
    write_safe(UNITS + '/a7z-overclock-reset.service', RESET_UNIT)
    write_safe(UNITS + '/a7z-overclock-test.service', TEST_UNIT)
    subprocess.run(['systemctl', 'daemon-reload'], check=True)
    subprocess.run(['systemctl', 'enable', '-q', 'a7z-overclock-reset.service',
                    'a7z-overclock-test.service'], check=True)
    save_state({'name': name, 'table': table, 'small': a.small, 'big': a.big, 'fallback': current,
                'minutes': a.minutes, 'result': 'trial not started yet'})
    cfg = load_limits()                                # idle speeds, work limits and guard stay as they were
    if not cfg['on']:
        cfg['idle'] = eight([a.small, a.big])
    store_limits(cfg)
    if os.path.exists(GUARD):
        os.remove(GUARD)
    set_default(name + '-trial.conf')                  # last step: from here the next boot is the trial

    print('\nReady. The next boot is the trial; %s.' % ('it is kept if the board runs normally for 3 minutes, without a test'
                                                   if not a.minutes else 'its test takes about %d minutes' % a.minutes))
    print('Check it with: sudo a7z-overclock status')
    if not os.path.exists('/usr/lib/systemd/system-shutdown/pmic-restart'):
        print('NOTE: the reboot fix is not installed, the board may need a re-plug after rebooting.')
    if a.reboot:
        subprocess.run(['systemctl', 'reboot'])
    else:
        print('Start it with: sudo reboot')


# ---------------------------------------------------------------- testing

def temp():
    t = [int(read(z + '/temp', '0') or 0) for z in glob.glob('/sys/class/thermal/thermal_zone*')
         if read(z + '/type').startswith('cpu')]
    return max(t or [0]) // 1000


def group_temps():
    """[small, big] in C. The chip has one sensor per group, not one per core."""
    found = {read(z + '/type').strip(): int(read(z + '/temp', '0') or 0) // 1000
             for z in glob.glob('/sys/class/thermal/thermal_zone*')}
    return [found.get('cpul_thermal_zone', 0), found.get('cpub_thermal_zone', 0)]


def put(policy, name, value):
    try:
        with open(CPUFREQ % policy + name, 'w') as f:
            f.write(str(value))
    except OSError:
        pass


def unlock():
    """Make the small-core steps above HEAVY_SMALL usable. Unlocking raises the speed limit for a moment, so
    meanwhile a governor is used that does not jump to the top, and the old limit is put back at once."""
    path = '/sys/devices/system/cpu/cpufreq/boost'
    if read(path).strip() != '0':                      # no locked steps, or unlocked already
        return
    old = {p: (read(CPUFREQ % p + 'scaling_governor').strip(), read(CPUFREQ % p + 'scaling_max_freq').strip())
           for p in (0, 6)}
    for p in old:
        put(p, 'scaling_governor', 'ondemand')
    try:
        with open(path, 'w') as f:
            f.write('1')
    except OSError:
        pass
    for p, (gov, top) in old.items():
        put(p, 'scaling_max_freq', top)
        put(p, 'scaling_governor', gov)


def slow_down():
    put(0, 'scaling_max_freq', STOCK_SMALL * 1000)
    put(6, 'scaling_max_freq', STOCK_BIG * 1000)
    time.sleep(0.5)


def full_speed():
    put(0, 'scaling_max_freq', min(HEAVY_SMALL * 1000, int(read(CPUFREQ % 0 + 'cpuinfo_max_freq', '0') or 0)))
    put(6, 'scaling_max_freq', read(CPUFREQ % 6 + 'cpuinfo_max_freq'))
    time.sleep(0.5)


def work(buf):
    acc, x = 0.0, 1.0000001
    for i in range(200000):
        acc += (x ** (i % 7)) / (i + 1)
    return hashlib.sha256(buf).hexdigest(), zlib.crc32(buf), repr(acc)


def new_buf():
    return bytes(range(256)) * 65536                   # 16 MiB


def worker(cpu, secs, ref, burst, stop, q):
    os.sched_setaffinity(0, {cpu})
    buf = new_buf()
    rnd = random.Random(cpu)
    end, n, bad = time.monotonic() + secs, 0, 0
    while time.monotonic() < end and not stop.is_set():
        if work(buf) != ref:
            bad += 1
            stop.set()                                 # one wrong result is enough
        n += 1
        if burst:
            time.sleep(rnd.uniform(0.1, 1.5))
    q.put((cpu, n, bad))


def phase(title, cpus, secs, ref, burst=False):
    """True if every core finished without a wrong result."""
    log('%s: %d s on cores %s' % (title, secs, ','.join(map(str, cpus))))
    govs = {p: read(CPUFREQ % p + 'scaling_governor') for p in (0, 6)}
    for p in (0, 6):
        avail = read(CPUFREQ % p + 'scaling_available_governors').split()
        want = next((g for g in ('ondemand', 'schedutil') if g in avail), None) if burst else 'performance'
        if want:
            put(p, 'scaling_governor', want)
    stop, q = mp.Event(), mp.Queue()
    ps = [mp.Process(target=worker, args=(c, secs, ref, burst, stop, q)) for c in cpus]
    for p in ps:
        p.start()
    t0, hot, top, seen, nxt = time.monotonic(), False, 0, {0: {}, 6: {}}, 10
    while any(p.is_alive() for p in ps) and time.monotonic() - t0 < secs + 60:
        time.sleep(1)
        t = temp()
        top = max(top, t)
        for p in (0, 6):
            f = int(read(CPUFREQ % p + 'scaling_cur_freq', '0') or 0) // 1000
            seen[p][f] = seen[p].get(f, 0) + 1
        if time.monotonic() - t0 >= nxt:
            log('  +%4d s  small %s  big %s MHz  %d C' % (nxt, *[int(read(CPUFREQ % p + 'scaling_cur_freq', '0') or 0) // 1000
                                                               for p in (0, 6)], t))
            nxt += 60
        if t >= STOP_TEMP:
            hot = True
            stop.set()
    for p in ps:
        p.join(10)
        if p.is_alive():
            p.kill()
    res = []
    while len(res) < len(cpus):
        try:
            res.append(q.get(timeout=2))
        except Exception:
            break
    for p in (0, 6):
        put(p, 'scaling_governor', govs[p])
    bad = sorted(c for c, n, b in res if b)
    ok = not hot and not bad and len(res) == len(cpus)
    why = 'PASS' if ok else 'FAIL: ' + ('reached %d C' % STOP_TEMP if hot else 'wrong result on core %s'
                                        % ','.join(map(str, bad)) if bad else 'a test process died')
    tops = ' '.join('%s max %d MHz (%d%% of the time)' % (lbl, max(seen[p]), 100 * seen[p][max(seen[p])] // sum(seen[p].values()))
                    for lbl, p in (('small', 0), ('big', 6)) if seen[p])
    log('  %s  %d loops, %d C max, %s' % (why, sum(r[1] for r in res), top, tops))
    return ok


def run_test(minutes, small=None, big=None):
    """Up to 2002 MHz small: every speed must survive every load, so the limiter is paused.
    Above that: tested the way it is used, with the limiter opening and closing the slower cores."""
    unlock()
    for p, want in ((0, small), (6, big)):
        have = int(read(CPUFREQ % p + 'cpuinfo_max_freq', '0') or 0) // 1000
        if want and have != want:
            log('FAIL: top speed is %d MHz, expected %d MHz' % (have, want))
            return False
    def use(cores):
        """Ask the limiter to open exactly these cores."""
        with open(TESTING, 'w') as f:
            f.write(' '.join(map(str, [os.getpid(), *cores])))
        time.sleep(2)
        return True
    use(range(8))
    active = subprocess.run(['systemctl', 'is-active', '-q', LIMIT_UNIT]).returncode == 0
    with_limiter = speeds(0)[-1] > HEAVY_SMALL
    if with_limiter and not active:
        log('FAIL: small cores above %d MHz need the limiter, and it is not running' % HEAVY_SMALL)
        slow_down()
        return False
    if active:
        subprocess.run(['systemctl', 'stop', LIMIT_UNIT])
    slow_down()                                        # correct answers are worked out at stock speed
    buf = new_buf()
    ref = work(buf)
    if work(buf) != ref:
        log('FAIL: wrong results even at stock speed')
        return False
    total, everyone = minutes * 60, SMALL + BIG
    part = max(10, total // 6)
    errors = load_json(GUARD).get('errors', 0)
    if with_limiter:
        subprocess.run(['systemctl', 'start', LIMIT_UNIT])
        time.sleep(5)
        cfg = load_limits()
        order, top, fast = plan(caps('load', cfg), cfg['order'])
        log('limiter on: %d / %d MHz on cores %s, %d / %d MHz with all cores'
            % (*[max([top[c] for c in order[:fast] if policy_of(c) == p] or [0]) for p in (0, 6)],
               ','.join(map(str, order[:fast])), *lowest(top)))
        ok = (use(order[:fast]) and phase('top speed, all cores that allow it', order[:fast], 2 * part, ref) and
              use(SMALL) and phase('small cores', SMALL, part, ref) and
              use(everyone) and phase('short bursts (speed changes)', everyone, part, ref, burst=True) and
              phase('all cores', everyone, max(10, total - 4 * part), ref))
        if ok and load_json(GUARD).get('errors', 0) != errors:
            log('FAIL: the error guard found: ' + load_json(GUARD).get('last', ''))
            ok = False
    else:
        if active:
            log('clock limits paused during the test')
        full_speed()
        ok = (phase('big cores', BIG, part, ref) and
              phase('small cores', SMALL, part, ref) and
              phase('short bursts (speed changes)', everyone, part, ref, burst=True) and
              phase('all cores', everyone, max(10, total - 3 * part), ref))
    if not ok:
        subprocess.run(['systemctl', 'stop', LIMIT_UNIT], stderr=subprocess.DEVNULL)
        slow_down()
    elif active and not with_limiter:
        subprocess.run(['systemctl', 'start', LIMIT_UNIT])
    return ok


def cmd_test(a):
    if min(load_limits()['work']) < 100:
        die('set all work limits to 100 % first, otherwise the test is too easy')
    log('=== manual test, %d minutes' % a.minutes)
    ok = run_test(a.minutes)
    log('=== RESULT: ' + ('PASS, 0 errors' if ok else 'FAIL (now limited to stock speed until the next boot)'))
    sys.exit(0 if ok else 1)


def cmd_reset(a):
    st = load_state()
    set_default(st['fallback'])
    st['result'] = 'trial started but did not finish (freeze, power loss, or still running)'
    save_state(st)


def runs_normally(st):
    """Trial without a test: the speeds are there, and the limiter works for 3 minutes without a guard error."""
    for p, want in ((0, st['table']), (6, st['big'])):
        if speeds(p)[-1] != want or int(read(CPUFREQ % p + 'cpuinfo_max_freq', '0') or 0) // 1000 != want:
            log('FAIL: %d MHz is not available' % want)
            return False
    for _ in range(18):
        time.sleep(10)
        if subprocess.run(['systemctl', 'is-active', '-q', LIMIT_UNIT]).returncode:
            log('FAIL: the limiter is not running')
            return False
        if load_json(GUARD).get('errors', 0):
            log('FAIL: the error guard found: ' + load_json(GUARD).get('last', ''))
            return False
    return True


def cmd_trial(a):
    st = load_state()
    time.sleep(60)                                     # let the desktop finish loading
    log('=== trial: small %d MHz, big %d MHz, %d minutes' % (st['small'], st['big'], st['minutes']))
    if (run_test(st['minutes'], st.get('table', st['small']), st['big']) if st['minutes'] else runs_normally(st)):
        set_default(st['name'] + '.conf')
        os.remove('%s/%s-trial.conf' % (ENTRIES, st['name']))
        st['result'] = 'PASS, 0 errors: the overclock is now the default' if st['minutes'] else \
            'started normally, NOT tested: the overclock is now the default'
        save_state(st)
        log('=== RESULT: ' + st['result'])
        return
    st['result'] = 'FAIL: default is %s, see %s' % (st['fallback'], LOG)
    save_state(st)
    log('=== RESULT: %s. Rebooting to stock in 15 s.' % st['result'])
    subprocess.run(['wall', 'Overclock test failed. Rebooting to the old boot entry in 15 seconds.'])
    time.sleep(15)
    subprocess.run(['systemctl', 'reboot'])


# ---------------------------------------------------------------- clock limits

def speeds(policy):
    """Available speeds in MHz, lowest first, without the crawling ones."""
    f = sorted({int(x) // 1000 for name in ('scaling_available_frequencies', 'scaling_boost_frequencies')
                for x in read(CPUFREQ % policy + name).split()})
    return [x for x in f if x >= 780] or [int(read(CPUFREQ % policy + 'cpuinfo_max_freq', '0') or 0) // 1000]


def snap(mhz, policy):
    """Highest available speed that is not above the wish."""
    return max([x for x in speeds(policy) if x <= mhz] or [speeds(policy)[0]])


def policy_of(core):
    return 0 if core < 6 else 6


def core_name(core):
    return 'S%d' % core if core < 6 else 'B%d' % (core - 6)


def eight(values):
    """Eight usable speeds, one per core, from eight values or from two (small, big)."""
    v = [int(x) for x in values]
    if len(v) == 2:
        v = [v[0]] * 6 + [v[1]] * 2
    if len(v) != 8:
        raise ValueError('2 or 8 speeds are needed')
    return [snap(x, policy_of(c)) for c, x in enumerate(v)]


def found_speeds():
    best = load_json(FOUND).get('cores') or []
    return [v or 0 for v in best] if len(best) == 8 else [0] * 8


def resolve(cfg):
    """Load speed of every core: the limit set for it, or for "max" (0) the highest available speed that is not
    above what "find" found. Without a result that is 2002 MHz for a small core and the top for a big one.
    If all small cores end up above the all-cores speed, the last one to be used gets that speed."""
    best = found_speeds()
    load = eight([v or best[c] or (HEAVY_SMALL if c < 6 else 9999) for c, v in enumerate(cfg['want'])])
    if min(load[:6]) > cfg['all']:
        last = [c for c in cfg['order'] if c < 6][-1] if cfg['order'] else min(SMALL, key=lambda c: (load[c], best[c], -c))
        load[last] = snap(cfg['all'], 0)
    return load


def plan(top, order=None):
    """(order, top, fast): order in which cores are opened, the speed each one allows, and how many at the front
    of the order can be open without slowing a group down. The others are opened only when really needed."""
    if not order:
        best = found_speeds()
        slow = [top[c] < max(top[:6] if c < 6 else top[6:]) for c in range(8)]
        order = sorted(range(8), key=lambda c: (slow[c], c < 6, -top[c], -best[c], c))
    fast = 2                                           # at least two cores are always open
    while fast < 8 and clocks(top, order[:fast + 1]) == clocks(top, order[:2]):
        fast += 1
    return list(order), top, fast


def clocks(top, cores):
    """[small, big] speed that is right while these cores are open."""
    return [min([top[c] for c in cores if c in group] or [max(top[c] for c in group)]) for group in (SMALL, BIG)]


def lowest(values):
    """The cores of a group share one clock, so its lowest value counts: [small, big]."""
    return [min(values[:6]), min(values[6:])]


def load_limits():
    cfg = dict(idle=eight([HEAVY_SMALL, 9999]), guard=True, work=[100] * 8, want=[0] * 8, order=[], all=snap(HEAVY_SMALL, 0))
    try:
        with open(LIMITS) as f:
            got = json.load(f)
        cfg['idle'] = eight(got['idle'])
        want = got['want'] if 'want' in got else [0] * 8 if got.get('auto', True) else got['load']     # older file
        if len(want) == 8:
            cfg['want'] = [v and snap(int(v), policy_of(c)) for c, v in enumerate(want)]
        if sorted(got.get('order') or []) == list(range(8)):
            cfg['order'] = got['order']
        cfg['all'] = snap(int(got.get('all', HEAVY_SMALL)), 0)
        cfg['guard'] = bool(got.get('guard', True))
        if len(got.get('work') or []) == 8:
            cfg['work'] = [min(100, max(10, int(v))) for v in got['work']]
        cfg['on'] = True
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        cfg['on'] = False
    cfg['load'] = resolve(cfg)
    return cfg


def idle_devices():
    """Core -> its forced-idle control. Cores 0 and 1 only have one after "install" and a reboot."""
    out = {}
    for d in glob.glob('/sys/class/thermal/cooling_device*'):
        m = re.fullmatch(r'idle-cpu(\d+)', read(d + '/type').strip())
        if m:
            out[int(m.group(1))] = d + '/cur_state'
    return out


def rest(devices, work, force=True):
    """Make each core rest (100 - work) % of the time. Without force never below what is set already,
    because heat control uses the same switch."""
    for c, path in devices.items():
        want = 100 - work[c]
        if force or int(read(path, '0') or 0) < want:
            try:
                with open(path, 'w') as f:
                    f.write(str(want))
            except OSError:
                pass


def load_json(path):
    try:
        with open(path) as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def caps(mode, cfg=None, fresh=()):
    """Maximum of each core in this mode: what was set, or less if the guard lowered it (not for fresh cores)."""
    low = load_json(GUARD).get('cores') or {}
    return [v if c in fresh else min(v, snap(int(low.get(str(c), 9999)), policy_of(c)))
            for c, v in enumerate((cfg or load_limits())[mode])]


def per_core(values):
    return '  '.join('%s %d' % (core_name(c), v) for c, v in enumerate(values))


class Usage:
    """Share of time each core was busy since the last call."""
    def __init__(self):
        self.old = {}

    def get(self):
        out = [0.0] * 8
        for line in read('/proc/stat').splitlines():
            m = re.match(r'cpu(\d+) (.*)', line)
            if not m or int(m.group(1)) > 7:
                continue
            c, v = int(m.group(1)), [int(x) for x in m.group(2).split()[:8]]
            total, idle = sum(v), v[3] + v[4]
            t0, i0 = self.old.get(c, (total, idle))
            if total > t0:
                out[c] = min(1.0, max(0.0, 1 - (idle - i0) / (total - t0)))
            self.old[c] = (total, idle)
        return out


def program_time():
    """CPU seconds used so far by the programs of the logged-in user. The guard's checks are not in it."""
    m = re.search(r'usage_usec (\d+)', read('/sys/fs/cgroup/user.slice/cpu.stat'))
    return int(m.group(1)) / 1e6 if m else 0.0


def allow_cores(cores):
    """Cores that programs, system services and loose kernel work may use. The limiter has its own slice."""
    for unit in ('user.slice', 'system.slice'):
        subprocess.run(['systemctl', 'set-property', '--runtime', unit,
                        'AllowedCPUs=' + ','.join(map(str, sorted(cores)))], stderr=subprocess.DEVNULL)
    try:
        with open('/sys/devices/virtual/workqueue/cpumask', 'w') as f:
            f.write('%x' % sum(1 << c for c in cores))
    except OSError:
        pass


LIMITER_UNIT_TEXT = """[Unit]
Description=A7Z clock limits for idle and load
After=cpu-performance.service

[Service]
Type=simple
Slice=a7z.slice
ExecStart=/usr/bin/python3 %s _limiter
Restart=on-failure

[Install]
WantedBy=multi-user.target
""" % SELF


def store_limits(cfg):
    os.makedirs(os.path.dirname(LIMITS), exist_ok=True)
    write_safe(LIMITS, json.dumps({k: cfg[k] for k in MODES + ('guard', 'work', 'want', 'order', 'all')}) + '\n')
    os.chmod(LIMITS, 0o644)
    install_self()
    write_safe(UNITS + '/' + LIMIT_UNIT, LIMITER_UNIT_TEXT)
    subprocess.run(['systemctl', 'daemon-reload'], check=True)
    subprocess.run(['systemctl', 'enable', '-q', LIMIT_UNIT], check=True)


def describe(cfg):
    order, top, fast = plan(caps('load', cfg), cfg['order'])
    full, every = clocks(top, order[:fast]), lowest(top)
    out = ['Idle        small cores %d, big cores %d MHz' % tuple(lowest(caps('idle', cfg))),
           'Load        small cores %d, big cores %d MHz' % tuple(full)]
    if fast < 8:
        out.append('            with %s in use: small cores %d, big cores %d MHz'
                   % (' and '.join(core_name(c) for c in order[fast:]), *every))
    return out + ['Limits      ' + '  '.join('%s %s' % (core_name(c), v or 'max') for c, v in enumerate(cfg['want'])),
                  'All cores   small cores %d MHz at most' % cfg['all'],
                  'Order       %s (%s)' % (' > '.join(core_name(c) for c in order), 'yours' if cfg['order'] else 'automatic')]


def cmd_limits(a):
    if a.off:
        subprocess.run(['systemctl', 'disable', '-q', '--now', LIMIT_UNIT], stderr=subprocess.DEVNULL)
        for path in (LIMITS, LIVE):
            if os.path.exists(path):
                os.remove(path)
        full_speed()
        rest(idle_devices(), [100] * 8)
        allow_cores(range(8))
        print('Limits off: full speed is allowed.')
        return
    cfg = load_limits()
    if a.idle:
        try:
            cfg['idle'] = eight(a.idle)
        except ValueError as e:
            die('--idle: %s' % e)
    if a.auto or a.load:
        want = a.load or [0] * 8
        if len(want) == 2:
            want = [want[0]] * 6 + [want[1]] * 2
        if len(want) != 8:
            die('--load: 2 or 8 values are needed')
        want = [v and snap(v, policy_of(c)) for c, v in enumerate(want)]
        saved = load_json(GUARD)                       # a new limit replaces what the guard lowered on that core
        if any((saved.get('cores') or {}).pop(str(c), None) for c in range(8) if want[c] != cfg['want'][c]):
            write_safe(GUARD, json.dumps(saved) + '\n')
        cfg['want'] = want
    if a.order:
        names = [core_name(c) for c in range(8)]
        if a.order != ['AUTO'] and sorted(a.order) != sorted(names):
            die('--order needs every core once (%s) or "auto"' % ' '.join(names))
        cfg['order'] = [] if a.order == ['AUTO'] else [names.index(n) for n in a.order]
    if a.all_cores:
        cfg['all'] = snap(a.all_cores, 0)
        if cfg['all'] > HEAVY_SMALL:
            print('CAREFUL: small cores above %d MHz gave wrong results on the first board with all 8 cores working.' % HEAVY_SMALL)
    cfg['load'] = resolve(cfg)
    if a.work:
        if any(not 10 <= v <= 100 for v in a.work):
            die('--work must be 10 to 100 for each core')
        missing = [core_name(c) for c, v in enumerate(a.work) if v < 100 and c not in idle_devices()]
        if missing:
            die('no work limit for %s yet: run "install --reboot" once' % ', '.join(missing))
        cfg['work'] = a.work
    if a.guard:
        cfg['guard'] = a.guard != 'off'
    if a.guard == 'reset' and os.path.exists(GUARD):
        os.remove(GUARD)
    if a.idle or a.load or a.guard or a.work or a.auto or a.order or a.all_cores:
        store_limits(cfg)
        subprocess.run(['systemctl', 'restart', LIMIT_UNIT], check=True)
        cfg['on'] = True
    if not cfg['on']:
        print('No limits set.')
        return
    print('\n'.join(describe(cfg)))
    print('Work limit  ' + '  '.join('%s %d%%' % (core_name(c), v) for c, v in enumerate(cfg['work'])))
    print('Error guard ' + ('on' if cfg['guard'] else 'off'))


def guard_buf():
    return bytes(range(256)) * 16384                   # 4 MiB


def guard_worker(cpu, ref, working, counts, q, allowed, busy):
    """Known-answer checks on one core, at low priority and about 5 % of its time."""
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    os.sched_setaffinity(0, {cpu})
    os.nice(15)
    while True:
        while not allowed[cpu]:                        # closed, and the clock is too high for it
            time.sleep(0.5)
        began, cpu_time = time.monotonic(), time.process_time()
        busy[cpu] = 1
        good = work(guard_buf()) == ref
        busy[cpu] = 0
        if not good:
            q.put((cpu, began))
            time.sleep(2)
        counts[cpu] += 1
        pause = max(0.5, 19 * (time.process_time() - cpu_time))
        end = time.monotonic() + pause
        while time.monotonic() < end:
            time.sleep(min(1, pause))
        idle_since = time.monotonic()                  # nothing to do: one check a minute is enough
        while not working.value and time.monotonic() - idle_since < 60:
            time.sleep(1)


def cmd_limiter(a):
    """Service. Idle: the idle speeds. Load: each group runs at its highest speed. Cores set lower are closed
    until there are more running programs than other cores; the clock goes down before such a core is opened
    and up again after it is closed. Guard: a wrong answer lowers that core by one step."""
    cfg = load_limits()
    if not cfg['on']:
        return

    unlock()
    devices = idle_devices()

    def leave(*_):
        full_speed()
        rest(devices, [100] * 8)
        allow_cores(range(8))
        os._exit(0)
    signal.signal(signal.SIGTERM, leave)
    limits = {k: caps(k, cfg) for k in MODES}
    workers = []
    working, counts, q = mp.Value('b', 0), mp.Array('L', 8), mp.Queue()
    allowed, checking = mp.Array('b', [1] * 8), mp.Array('b', 8)
    if cfg['guard']:
        slow_down()                                    # correct answer worked out at stock speed
        ref = work(guard_buf())
        if work(guard_buf()) != ref:
            log('guard: wrong results even at stock speed, staying there')
            limits = {k: eight([STOCK_SMALL, STOCK_BIG]) for k in MODES}
        else:
            workers = [mp.Process(target=guard_worker, args=(c, ref, working, counts, q, allowed, checking),
                                  daemon=True)
                       for c in range(8)]
            for w in workers:
                w.start()
    usage, mode, since, changed, written = Usage(), 'load', time.monotonic(), time.monotonic(), 0.0
    usage.get()
    rest(devices, cfg['work'])
    order, top, fast = plan(limits['load'], cfg['order'])
    opened, needed, running, now_at = set(range(8)), time.monotonic(), 0.0, None
    last_spent, last_time, full = program_time(), time.monotonic(), 0.0
    allow_cores(opened)

    def set_clocks(want):
        """Change the speeds. Checks that were running meanwhile do not count."""
        nonlocal now_at, changed, written
        for c in range(8):
            allowed[c] = limits['load'][c] >= want[c // 6]
        if want != now_at or time.monotonic() - written > 10:      # repeat now and then, something else may change it
            put(0, 'scaling_max_freq', want[0] * 1000)
            put(6, 'scaling_max_freq', want[1] * 1000)
            rest(devices, cfg['work'], force=False)
            if want != now_at:
                changed = time.monotonic() + 0.05
            now_at, written = want, time.monotonic()

    while True:
        time.sleep(0.5)
        # a core that may only work half the time is fully busy at 50 %
        now, use = time.monotonic(), [min(1.0, u * 100 / w) for u, w in zip(usage.get(), cfg['work'])]
        working.value = any(u > 0.5 for u in use)
        busy = max(use) > (0.2 if mode == 'load' else 0.35)
        if busy:
            mode, since = 'load', now
        elif now - since > 3:
            mode = 'idle'

        failed = set()
        while not q.empty():
            core, began = q.get()
            if began >= changed:                       # older checks ran at another speed
                failed.add(core)
        if failed:
            saved, msgs = load_json(GUARD), []
            for c in sorted(failed):
                at = now_at[c // 6]
                lower = [x for x in speeds(policy_of(c)) if (STOCK_SMALL if c < 6 else STOCK_BIG) <= x < at]
                if lower:
                    for k in MODES:
                        limits[k][c] = min(limits[k][c], lower[-1])
                    saved.setdefault('cores', {})[str(c)] = lower[-1]
                    msgs.append('wrong result on %s at %d MHz, it is now limited to %d MHz' % (core_name(c), at, lower[-1]))
                else:
                    msgs.append('wrong result on %s at %d MHz, already at stock speed' % (core_name(c), at))
            saved['errors'] = int(saved.get('errors', 0)) + len(failed)
            saved['last'] = time.strftime('%d %b %H:%M  ') + '; '.join(msgs)
            order, top, fast = plan(limits['load'], cfg['order'])
            set_clocks([min(a, b) for a, b in zip(now_at, clocks(top, opened))])       # slow down first

        # how many cores are needed: programs running now, without this service and its checks
        m = re.search(r'procs_running (\d+)', read('/proc/stat'))
        running += 0.4 * (max(0, int(m.group(1)) - 1 - sum(checking)) - running)
        spent = program_time()
        loaded, last_spent, last_time = (spent - last_spent) / (now - last_time), spent, now
        room = lambda n: sum(cfg['work'][c] for c in order[:n]) / 100
        test = read(TESTING).split()
        if test and os.path.exists('/proc/' + test[0]):
            target, needed = {int(c) for c in test[1:]} or set(range(8)), -9.0
        else:
            if len(opened) <= fast and loaded > room(len(opened)) - 0.4:
                n = fast                               # full: open all fast ones at once, nobody should wait
            else:
                n = next((n for n in range(2, fast) if room(n) >= loaded + 1.5), fast)     # keep some in reserve
            # a slower core only helps when the fast ones are really full and programs are still waiting;
            # a video player with many short tasks is not that
            full = full + 0.4 * ((loaded > room(fast) - 0.5) - full)
            if running > fast + 0.6 and full > 0.6:
                n = min(8, int(running + 0.4))
            target = set(order[:n])
            if n >= len(opened):
                needed = now
        if target != opened and (len(target) >= len(opened) or failed or now - needed > 5):
            both = clocks(top, opened | target)        # right for the old and the new set
            if now_at:
                set_clocks([min(a, b) for a, b in zip(now_at, both)])
            allow_cores(target)
            opened = target
        want = clocks(top, opened)
        if mode == 'idle':
            want = [min(a, b) for a, b in zip(want, lowest(limits['idle']))]
        set_clocks(want)
        if failed:                                     # writing to the card comes last
            os.makedirs(STATE_DIR, exist_ok=True)
            write_safe(GUARD, json.dumps(saved) + '\n')
            log('guard: ' + '; '.join(msgs))
        with open(LIVE + '.new', 'w') as f:
            json.dump({'mode': mode, 'open': sorted(opened), 'limit': want, 'checks': sum(counts),
                       'running': round(running, 1), 'guard': bool(workers) and all(w.is_alive() for w in workers)}, f)
        os.replace(LIVE + '.new', LIVE)


def find_worker(cpu, ref, full, stop, q):
    """Known-answer checks: all the time on loaded cores, now and then on the others."""
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    os.sched_setaffinity(0, {cpu})
    buf = new_buf()
    while not stop.is_set():
        t = time.process_time()
        if work(buf) != ref:
            q.put(cpu)
            return                                     # this core has its answer, do no more harm
        if not full:
            stop.wait(max(0.5, 15 * (time.process_time() - t)))


def cmd_find(a):
    """Highest speed a core holds for a.seconds at light load. Starts at the top and goes down.
    A speed that heat control does not allow is not a result: it is skipped and noted as heat."""
    if a.stop:
        open(FIND_STOP, 'w').close()
        return
    if load_json(FINDING).get('running') and os.path.exists('/proc/%d' % load_json(FINDING).get('pid', 0)):
        die('the finder is already running')
    if os.path.exists(FIND_STOP):
        os.remove(FIND_STOP)
    unlock()
    was_on = subprocess.run(['systemctl', 'is-active', '-q', LIMIT_UNIT]).returncode == 0
    old = load_json(FOUND)
    if not all(isinstance(old.get(k), list) and len(old[k]) == 8 for k in ('cores', 'heat', 'when')):
        old = {'trying': old.get('trying')}
    froze = old.get('trying') or {}                    # still there = the board died at this speed
    small = [x for x in speeds(0) if x >= min(HEAVY_SMALL, speeds(0)[-1])][::-1]
    big = [x for x in speeds(6) if x >= STOCK_BIG][::-1]
    if froze:
        small = [x for x in small if froze.get('group') != 'small' or x < froze['mhz']] or [STOCK_SMALL]
        big = [x for x in big if froze.get('group') != 'big' or x < froze['mhz']] or [STOCK_BIG]
        log('find: the last run stopped at %s cores %d MHz, starting below that' % (froze['group'], froze['mhz']))
    only = None if a.core is None else [core_name(c) for c in range(8)].index(a.core)
    targets = [only] if a.core else list(range(8))
    result, hot, began = {}, set(), time.monotonic()

    def tell(text, running=True, **more):
        with open(FINDING + '.new', 'w') as f:
            json.dump(dict(text=text, running=running, pid=os.getpid(), core=only, **more), f)
        os.replace(FINDING + '.new', FINDING)

    def finish(text, ok):
        for p in mp.active_children():
            p.kill()
        full_speed()
        new = {k: list(old.get(k) or [None] * 8) for k in ('cores', 'heat', 'when')}
        if ok:                                         # other cores keep what was found before
            for c in targets:
                before = new['cores'][c] or 0
                new['cores'][c], new['heat'][c] = result.get(c), c in hot
                if result.get(c) == speeds(policy_of(c))[-1] < before:
                    new['cores'][c] = before           # passed the top speed offered now, was tested higher before
                new['when'][c] = time.strftime('%d %b %H:%M')
        os.makedirs(STATE_DIR, exist_ok=True)
        write_safe(FOUND, json.dumps(new) + '\n')
        if was_on:
            subprocess.run(['systemctl', 'start', LIMIT_UNIT])
        log('find: ' + text)
        tell(text, running=False, ok=ok)

    def halt(*_):
        finish('Stopped. Nothing was changed.', False)
        os._exit(1)
    signal.signal(signal.SIGTERM, halt)

    tell('Preparing...')
    if was_on:
        subprocess.run(['systemctl', 'stop', LIMIT_UNIT])
    slow_down()
    buf = new_buf()
    ref = work(buf)
    if work(buf) != ref:
        finish('Wrong results even at stock speed.', False)
        sys.exit(1)

    def trial(group, mhz, pair, loaded):
        """Cores that gave a wrong answer while the group ran at mhz, and whether it really got there."""
        wanted = {c for c in targets if policy_of(c) == (0 if group == 'small' else 6)}
        bad = set()
        policy = 0 if group == 'small' else 6
        label = '%s cores at %d MHz, %s loaded' % (group.capitalize(), mhz, ' '.join(core_name(c) for c in loaded))
        slow_down()
        for left in range(90, 0, -1):                  # start cool, or the heat limit spoils the result
            if temp() < 62 or os.path.exists(FIND_STOP):
                break
            tell('%s: cooling down first (%d C)' % (label, temp()))
            time.sleep(1)
        write_safe(FOUND, json.dumps(dict(old, trying={'group': group, 'mhz': mhz})) + '\n')
        stop, q = mp.Event(), mp.Queue()
        ps = [mp.Process(target=find_worker, args=(c, ref, c in loaded, stop, q), daemon=True) for c in range(8)]
        for p in ps:
            p.start()
        time.sleep(1)
        put(0, 'scaling_max_freq', pair[0] * 1000)
        put(6, 'scaling_max_freq', pair[1] * 1000)
        t0, held = time.monotonic(), 0
        while held < a.seconds and time.monotonic() - t0 < 3 * a.seconds:
            time.sleep(1)
            while not q.empty():
                bad.add(q.get())
            if wanted <= bad or (held < 5 and time.monotonic() - t0 > 40):
                break                                  # answered, or heat control does not allow this speed
            if os.path.exists(FIND_STOP):
                halt()
            if temp() >= STOP_TEMP:
                break
            held += int(read(CPUFREQ % policy + 'scaling_cur_freq', '0') or 0) // 1000 == mhz
            tell('%s: %d of %d s, %d C' % (label, held, a.seconds, temp()))
        stop.set()
        slow_down()
        for p in ps:
            p.join(5)
            if p.is_alive():
                p.kill()
        while not q.empty():
            bad.add(q.get())
        reached = held >= a.seconds / 2
        log('find: %s: %s, held %d s, %d C' % (label, 'wrong result on ' + ', '.join(core_name(c) for c in sorted(bad))
                                               if bad else 'clean', held, temp()))
        return bad, reached

    govs = {p: read(CPUFREQ % p + 'scaling_governor') for p in (0, 6)}
    for p in (0, 6):
        put(p, 'scaling_governor', 'performance')
    # the group that is not being tested stays at a speed that is right for all its cores
    safe_small, safe_big = min(min(caps('load')[:6]), snap(HEAVY_SMALL, 0)), min(caps('load')[6:])
    # one big core at a time: two at full speed are more than heat control allows
    for group, members, levels, rounds in (('big', BIG, big, [(6, 0, 1), (7, 0, 1)]),
                                           ('small', SMALL, small, [(6, 7, 0, 1, 2), (6, 7, 3, 4, 5)])):
        cores, failed = [c for c in members if c in targets], set()
        for mhz in levels:
            todo = [c for c in cores if c not in result]
            if not todo:
                break
            bad_here, warm = set(), set()
            for loaded in rounds:
                if group == 'big' and not set(todo) & set(loaded):
                    continue
                if set(todo) <= bad_here:
                    break
                bad, reached = trial(group, mhz, (safe_small, mhz) if group == 'big' else (mhz, safe_big), loaded)
                bad_here |= bad
                if not reached:
                    warm |= set(todo) if group == 'small' else set(todo) & set(loaded)
            failed |= bad_here
            for c in members:
                if c in bad_here:
                    result.pop(c, None)
                elif c in warm:
                    hot.add(c)                         # no error seen, but too hot to really run this speed
                elif c in todo:
                    result[c] = mhz
        stock = STOCK_SMALL if group == 'small' else STOCK_BIG
        below = [x for x in speeds(policy_of(members[0])) if stock <= x < levels[-1]] or [stock]
        for c in cores:
            if c not in result and c in failed:
                result[c] = below[-1]                  # not even clean at the lowest level tried
    for p in (0, 6):
        put(p, 'scaling_governor', govs[p])
    finish('Finished in %d min: %s' % (max(1, round((time.monotonic() - began) / 60)), '  '.join(
        '%s %s' % (core_name(c), '%d MHz' % result[c] if c in result else 'too hot to tell') +
        (' (higher speeds blocked by heat)' if c in hot and c in result else '') for c in targets)), True)



def cmd_gui(a):
    try:
        import gi
        gi.require_version('Gdk', '3.0')
        gi.require_version('Gtk', '3.0')
        from gi.repository import Gdk, GLib, Gtk
    except (ImportError, ValueError):
        die('the window needs GTK. Run: sudo apt install python3-gi gir1.2-gtk-3.0')
    if not Gtk.init_check(None)[0]:
        die('no screen found. Start this on the board\'s own desktop.')

    css = Gtk.CssProvider()
    css.load_from_data(b"""
        .head { font-weight: 700; font-size: 15px; }
        .dim { opacity: 0.7; }
        .card { border: 1px solid alpha(currentColor, 0.2); border-radius: 8px; padding: 14px; }
        .mode { padding: 6px 10px; border-radius: 6px; }
        .active { background: #2f7de1; color: #ffffff; }
        .warn { color: #c9480a; }
        .num { font-weight: 700; }
        levelbar block { min-width: 12px; min-height: 5px; border-radius: 3px; }
    """)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def label(text, *classes, x=0.0, wrap=False):
        w = Gtk.Label(label=text, xalign=x)
        w.set_line_wrap(wrap)
        for c in classes:
            w.get_style_context().add_class(c)
        return w

    def box(vertical, gap, *children):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=gap)
        for c in children:
            b.pack_start(c, not vertical, True, 0)
        return b

    steps = {0: speeds(0), 6: speeds(6)}
    cfg = load_limits()
    win = Gtk.Window(title='A7Z Clock Limits')
    win.set_size_request(1060, -1)
    win.set_resizable(False)
    win.set_border_width(16)
    win.set_icon_name('cpu')
    win.connect('destroy', Gtk.main_quit)

    # live readings
    clock_now, temp_now = [[label('-', x=1.0) for _ in range(8)] for _ in range(2)]
    bars = [Gtk.LevelBar() for _ in range(8)]
    for b in bars:
        b.set_size_request(90, -1)
        b.set_valign(Gtk.Align.CENTER)
        for name in ('low', 'high', 'full'):
            b.remove_offset_value(name)
    # one row per core: the limit and the place in the sequence can be chosen, the speed follows from them
    loading, finding = [False], [False]
    speed = [label('-', x=0.5) for _ in range(8)]
    group_txt = [label('', 'num'), label('', 'num')]
    choices = [[0] + speeds(policy_of(c))[::-1] for c in range(8)]
    limit, place = [Gtk.ComboBoxText() for _ in range(8)], [Gtk.ComboBoxText() for _ in range(8)]
    own = Gtk.CheckButton(label='Choose the core sequence myself')
    all_box, all_steps = Gtk.ComboBoxText(), speeds(0)[::-1]
    for c in range(8):
        for v in choices[c]:
            limit[c].append_text('%d MHz' % v if v else 'Max')
        for n in range(8):
            place[c].append_text(str(n + 1))
        limit[c].get_accessible().set_name('Load limit of ' + core_name(c))
        place[c].get_accessible().set_name('Place of %s in the sequence' % core_name(c))
    for v in all_steps:
        all_box.append_text('%d MHz' % v)
    all_box.get_accessible().set_name('Small cores while all 8 cores work')

    def choice():
        """Limits, sequence and all-cores speed as they are in the window now."""
        places = [w.get_active() for w in place]
        return dict(want=[choices[c][max(0, limit[c].get_active())] for c in range(8)],
                    order=sorted(range(8), key=lambda c: places[c]) if own.get_active() else [],
                    all=all_steps[max(0, all_box.get_active())])

    def planned():
        new = dict(cfg, **choice())
        new['load'] = resolve(new)
        return (*plan(caps('load', new, [c for c in range(8) if new['want'][c] != cfg['want'][c]]), new['order']), new)

    def show_places(order):
        loading[0] = True
        for n, c in enumerate(order):
            place[c].set_active(n)
            place[c].set_sensitive(own.get_active() and not finding[0])
        loading[0] = False

    def show_choice():
        loading[0] = True
        for c in range(8):
            limit[c].set_active(choices[c].index(cfg['want'][c]))
        own.set_active(bool(cfg['order']))
        all_box.set_active(all_steps.index(cfg['all']))
        loading[0] = False
        show_places(plan(caps('load', cfg), cfg['order'])[0])

    def show_speeds():
        order, top, fast, new = planned()
        if not own.get_active():
            show_places(order)
        idle, full = lowest(caps('idle', cfg)), clocks(top, order[:fast])
        for c, v in enumerate(top):
            speed[c].set_text('%d MHz' % v)
        for g, cores in enumerate((SMALL, BIG)):
            slow = [c for c in order[fast:] if c in cores and top[c] < full[g]]
            group_txt[g].set_text('%s cores:  %d MHz idle,  %d MHz under load%s' % (
                ('Small', 'Big')[g], min(idle[g], full[g]), full[g], ',  %d MHz while %s is in use' % (
                    min(top[c] for c in slow), ' or '.join(core_name(c) for c in slow)) if slow else ''))

    def picked(*_):
        if not loading[0]:
            show_speeds()
            dirty()

    def picked_place(_, c):
        """Swap with the core that had this place."""
        if loading[0]:
            return
        n, free = place[c].get_active(), set(range(8)) - {w.get_active() for w in place}
        loading[0] = True
        for d in range(8):
            if d != c and free and place[d].get_active() == n:
                place[d].set_active(free.pop())
        loading[0] = False
        picked()

    table = Gtk.Grid(column_spacing=14, row_spacing=5)
    table.get_style_context().add_class('card')
    table.attach(label('Core', 'head'), 0, 0, 1, 1)
    table.attach(label('Busy', 'head'), 1, 0, 1, 1)
    table.attach(label('Clock now', 'head', x=1.0), 2, 0, 1, 1)
    table.attach(label('Temp', 'head', x=1.0), 3, 0, 1, 1)
    load_txt = label('', x=0.5)
    load_head = box(True, 0, label('Load speed', 'head', x=0.5), load_txt)
    load_head.get_style_context().add_class('mode')
    table.attach(label('Load limit', 'head', x=0.5), 4, 0, 1, 1)
    table.attach(load_head, 5, 0, 1, 1)
    table.attach(label('Sequence', 'head', x=0.5), 6, 0, 1, 1)
    for c in range(8):
        table.attach(limit[c], 4, c + 1 + (c >= 6), 1, 1)
        table.attach(speed[c], 5, c + 1 + (c >= 6), 1, 1)
        table.attach(place[c], 6, c + 1 + (c >= 6), 1, 1)
    percent, can_rest = list(range(100, 0, -10)), idle_devices()
    work_head = box(True, 0, label('Work limit', 'head', x=0.5), label('per core', x=0.5))
    work_head.set_valign(Gtk.Align.CENTER)
    table.attach(work_head, 8, 0, 1, 1)
    work = []
    for c in range(8):
        cb = Gtk.ComboBoxText()
        for v in percent:
            cb.append_text('%d %%' % v)
        cb.get_accessible().set_name('Work limit of ' + core_name(c))
        if c not in can_rest:
            cb.set_tooltip_text('Available after "install" and a reboot.')
        work.append(cb)
        table.attach(cb, 8, c + 1 + (c >= 6), 1, 1)

    def show_work():
        loading[0] = True
        for c, cb in enumerate(work):
            cb.set_active(min(range(10), key=lambda i: abs(percent[i] - cfg['work'][c])))
            cb.set_sensitive(c in can_rest)
        loading[0] = False
    show_work()
    table.attach(label('Max found', 'head', x=0.5), 9, 0, 1, 1)
    table.attach(label('Find', 'head', x=0.5), 10, 0, 1, 1)
    table.attach(label('Used', 'head', x=0.5), 7, 0, 1, 1)
    rank = [label('-', x=0.5) for _ in range(8)]
    best, find_one = [label('-', x=0.5) for _ in range(8)], [Gtk.Button(label='Find') for _ in range(8)]
    for c in range(8):
        best[c].set_width_chars(9)
        find_one[c].set_size_request(70, -1)
        find_one[c].get_accessible().set_name('Find the maximum of ' + core_name(c))
        rank[c].set_width_chars(9)
        table.attach(rank[c], 7, c + 1 + (c >= 6), 1, 1)
        table.attach(best[c], 9, c + 1 + (c >= 6), 1, 1)
        table.attach(find_one[c], 10, c + 1 + (c >= 6), 1, 1)
        table.attach(label('%s  %s' % (core_name(c), 'small' if c < 6 else 'big')), 0, c + 1 + (c >= 6), 1, 1)
        table.attach(bars[c], 1, c + 1 + (c >= 6), 1, 1)
        clock_now[c].set_width_chars(9)
        temp_now[c].set_width_chars(6)
        table.attach(clock_now[c], 2, c + 1 + (c >= 6), 1, 1)
        table.attach(temp_now[c], 3, c + 1 + (c >= 6), 1, 1)
    for g, row in enumerate((7, 10)):
        table.attach(group_txt[g], 0, row, 11, 1)

    status = label('', 'dim', wrap=True)
    apply_btn, off_btn = Gtk.Button(label='Apply limits'), Gtk.Button(label='Remove limits')
    apply_btn.get_style_context().add_class('suggested-action')
    guard_sw, guard_txt = Gtk.Switch(), label('', 'dim', wrap=True)
    guard_sw.set_active(cfg['guard'])
    guard_sw.set_valign(Gtk.Align.CENTER)
    guard_sw.get_accessible().set_name('Error guard')
    again_btn = Gtk.Button(label='Start from the top again')
    again_btn.set_valign(Gtk.Align.CENTER)

    def wanted():
        w = dict(guard=guard_sw.get_active(), work=[percent[max(0, cb.get_active())] for cb in work])
        w.update(choice())
        return w

    def dirty(*_):
        if finding[0]:
            return
        w = wanted()
        changed = not cfg['on'] or any(w[k] != cfg[k] for k in ('guard', 'work', 'want', 'order', 'all'))
        apply_btn.set_sensitive(changed)
        off_btn.set_sensitive(cfg['on'])
        risky = w['all'] > HEAVY_SMALL
        all_note.set_text('Above %d MHz gave wrong results on the first board.' % HEAVY_SMALL if risky else '')
        status.get_style_context().remove_class('warn')
        status.set_text('Not applied yet.' if changed and cfg['on'] else
                        'Limits are active and stay on after a reboot.' if cfg['on'] else
                        'No limits are set' + (': small cores stay at %d MHz.' % HEAVY_SMALL if steps[0][-1] > HEAVY_SMALL
                                               else ': the cores may use full speed.'))

    all_note = label('', 'warn')
    max_btn = Gtk.Button(label='All to Max')
    option_row = Gtk.Box(spacing=10)
    for w in (max_btn, own, label('      Small cores while all 8 cores work:'), all_box, all_note):
        option_row.pack_start(w, False, False, 0)
    show_choice()
    show_speeds()
    for c in range(8):
        limit[c].connect('changed', picked)
        place[c].connect('changed', picked_place, c)
    all_box.connect('changed', picked)

    def on_own(_):
        if not loading[0]:
            show_places(plan(planned()[1], cfg['order'] if own.get_active() else None)[0])
            picked()
    own.connect('toggled', on_own)

    def on_max(_):
        loading[0] = True
        for w in limit:
            w.set_active(0)
        loading[0] = False
        picked()
    max_btn.connect('clicked', on_max)
    for cb in work:
        cb.connect('changed', lambda _: None if loading[0] else dirty())
    guard_sw.connect('notify::active', dirty)
    guard_row = Gtk.Box(spacing=12)
    guard_row.pack_start(guard_sw, False, False, 0)
    guard_row.pack_start(box(True, 2, label('Error guard: check while working, go one step down on an error', 'head', wrap=True),
                             guard_txt), True, True, 0)
    guard_row.pack_end(again_btn, False, False, 0)
    guard_row.get_style_context().add_class('card')

    def run(args):
        """Change the settings as root without freezing the window."""
        for b in (apply_btn, off_btn):
            b.set_sensitive(False)
        status.set_text('Applying...')
        def finish(r):
            if r.returncode == 0:
                cfg.update(load_limits())
                show_choice()
                show_speeds()
                show_work()
                dirty()
            else:
                dirty()
                status.get_style_context().add_class('warn')
                status.set_text('Not changed: ' + ((r.stderr or r.stdout).strip().splitlines() or ['no permission'])[-1])
        root(['limits'] + args, finish)

    def on_apply(_):
        w, args = wanted(), []
        args += ['--load', *(str(v or 'max') for v in w['want']), '--all-cores', str(w['all'])]
        args += ['--order', *([core_name(c) for c in w['order']] or ['auto'])]
        if w['work'] != cfg['work']:
            args += ['--work', *map(str, w['work'])]
        run(args + ['--guard', 'on' if w['guard'] else 'off'])
    apply_btn.connect('clicked', on_apply)
    off_btn.connect('clicked', lambda _: run(['--off']))

    again_btn.connect('clicked', lambda _: run(['--guard', 'reset']))

    find_btn = Gtk.Button(label='Find all')
    find_btn.set_valign(Gtk.Align.CENTER)
    find_txt = label('', 'dim', wrap=True)
    note = label('Load limit: "Max" follows "Max found", up to the highest speed this system offers (small %d, big %d). '
                 'All small cores (S) share one clock, the big cores (B) another: a group runs at the speed of its '
                 'slowest core in use. So give a core with a low limit a late place in the sequence, then it slows '
                 'the group down only when all cores are needed.' % (steps[0][-1], steps[6][-1]), 'dim', wrap=True)
    note.set_max_width_chars(120)
    find_row = Gtk.Box(spacing=12)
    find_row.pack_start(find_txt, True, True, 0)
    find_row.pack_end(find_btn, False, False, 0)
    find_row.get_style_context().add_class('card')

    def root(args, after):
        me = [sys.executable, os.path.realpath(__file__)] + args

        def job():
            r = subprocess.run(['sudo', '-n'] + me, capture_output=True, text=True)
            if r.returncode and 'password' in r.stderr and shutil.which('pkexec'):
                r = subprocess.run(['pkexec'] + me, capture_output=True, text=True)
            GLib.idle_add(after, r)
        threading.Thread(target=job, daemon=True).start()

    def find_over(r, targets):
        res = load_json(FOUND)
        if r.returncode == 0 and len(res.get('cores') or []) == 8:
            cfg.update(load_limits())                  # the limiter has already started with the new speeds
            show_speeds()
        elif not load_json(FINDING).get('text', '').startswith('Stopped'):
            find_txt.set_text('Not finished: ' + ((r.stderr or r.stdout).strip().splitlines() or ['no permission'])[-1])
        tick()
        dirty()

    def on_find(_, core=None):
        if finding[0]:
            root(['find', '--stop'], lambda r: None)
            for b in (find_btn, *find_one):
                b.set_sensitive(False)
            return
        ask = Gtk.MessageDialog(transient_for=win, modal=True, message_type=Gtk.MessageType.WARNING,
                                buttons=Gtk.ButtonsType.NONE, text='Find the maximum clock of every core?'
                                if core is None else 'Find the maximum clock of %s?' % core_name(core))
        ask.format_secondary_text('This takes %s minutes and runs speeds that can give wrong results or freeze '
                                  'the board. Save your work and close other programs first.'
                                  % ('15 to 60' if core is None else '4 to 20'))
        ask.add_button('Cancel', Gtk.ResponseType.CANCEL)
        ask.add_button('Start', Gtk.ResponseType.OK)
        yes = ask.run() == Gtk.ResponseType.OK
        ask.destroy()
        if yes:
            targets = range(8) if core is None else [core]
            root(['find'] + ([] if core is None else ['--core', core_name(core)]), lambda r: find_over(r, targets))
    find_btn.connect('clicked', on_find)
    for c, b in enumerate(find_one):
        b.connect('clicked', on_find, c)

    buttons = Gtk.Box(spacing=8)
    buttons.pack_start(status, True, True, 0)
    buttons.pack_end(apply_btn, False, False, 0)
    buttons.pack_end(off_btn, False, False, 0)
    win.add(box(True, 12, table, option_row, note, find_row, guard_row, buttons))

    usage = Usage()
    usage.get()

    def tick():
        u = usage.get()
        for b, v in zip(bars, u):
            b.set_value(v)
        heat = group_temps()
        for c in range(8):
            mhz = int(read('/sys/devices/system/cpu/cpu%d/cpufreq/scaling_cur_freq' % c, '0') or 0) // 1000
            clock_now[c].set_text('%d MHz' % mhz)
            t = heat[c // 6]
            temp_now[c].set_text('%d \u00b0C' % t)
            style = temp_now[c].get_style_context()
            (style.add_class if t >= 85 else style.remove_class)('warn')
        now, saved = load_json(LIVE) if cfg['on'] else {}, load_json(GUARD)
        if now.get('guard'):
            text = 'Watching, %d checks done.' % now.get('checks', 0)
        else:
            text = 'Off.' if cfg['on'] and not cfg['guard'] else 'Starts when you press Apply.'
        if saved.get('last'):
            text += '\nLast error: ' + saved['last']
        guard_txt.set_text(text)
        again_btn.set_visible(bool(saved.get('last')))
        show_speeds()                                  # the guard may have lowered a core
        job = load_json(FINDING)
        busy_now = bool(job.get('running')) and os.path.exists('/proc/%s' % job.get('pid'))
        if busy_now != finding[0]:
            finding[0] = busy_now
            who = job.get('core')
            find_btn.set_label('Stop' if busy_now and who is None else 'Find all')
            find_btn.set_sensitive(not busy_now or who is None)
            for c, b in enumerate(find_one):
                b.set_label('Stop' if busy_now and who == c else 'Find')
                b.set_sensitive(not busy_now or who == c)
            for w in (apply_btn, off_btn, again_btn, guard_sw, max_btn, own, all_box, *limit):
                w.set_sensitive(not busy_now)
            for w in place:
                w.set_sensitive(not busy_now and own.get_active())
            for c, cb in enumerate(work):
                cb.set_sensitive(not busy_now and c in can_rest)
            dirty()
        res = load_json(FOUND)
        if busy_now:
            find_txt.set_text(job.get('text', ''))
        elif job.get('text'):
            find_txt.set_text(job['text'])
        elif not find_txt.get_text():
            find_txt.set_text('Tests from the top speed down, about 3 minutes per speed.')
        opened = now.get('open') or list(range(8))
        order, _, fast = plan(caps('load', cfg), cfg['order'])
        for n, c in enumerate(order):
            rank[c].set_text('-' if not cfg['on'] else 'in use' if c in opened else 'last' if n >= fast else 'waiting')
        for c, w in enumerate(best):
            v, hot = [(res.get(k) or [None] * 8)[c] for k in ('cores', 'heat')]
            w.set_text(('%d%s' % (v, ' (heat)' if hot else '')) if v else 'too hot' if hot else '-')
        loaded = cfg['on'] and now.get('mode') == 'load'
        load_txt.set_text('in use now' if loaded else 'idle now' if cfg['on'] else 'off')
        (load_head.get_style_context().add_class if loaded else load_head.get_style_context().remove_class)('active')
        return True

    tick()
    dirty()
    GLib.timeout_add(1000, tick)
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    win.show_all()
    tick()
    Gtk.main()


# ---------------------------------------------------------------- status and undo

def cmd_status(a):
    st = load_state()
    for label, p in (('small cores', 0), ('big cores  ', 6)):
        print('%s  now %4d MHz, top %4d MHz, limit %4d MHz, %s' % (label, *[
            int(read(CPUFREQ % p + f, '0') or 0) // 1000 for f in
            ('scaling_cur_freq', 'cpuinfo_max_freq', 'scaling_max_freq')], read(CPUFREQ % p + 'scaling_governor')))
    print('temperature  %d C' % temp())
    lim = load_limits()
    if lim['on']:
        print('\n'.join(x[:12].lower() + ' ' + x[12:] for x in describe(lim)))
        print('work limit   ' + '  '.join('%s %d%%' % (core_name(c), v) for c, v in enumerate(lim['work'])))
        print('error guard  %s' % ('on' if lim['guard'] else 'off'))
        if load_json(GUARD).get('last'):
            print('             last error: ' + load_json(GUARD)['last'])
    print('next boot    %s' % get_default())
    print('this boot    %s' % ('TRIAL' if 'a7ztrial' in read('/proc/cmdline').split() else 'normal'))
    if st:
        print('overclock    small %(small)d, big %(big)d MHz, fallback %(fallback)s\nresult       %(result)s' % st)
        tail = read(LOG).splitlines()[-12:]
        if tail:
            print('--- %s\n%s' % (LOG, '\n'.join(tail)))
    else:
        print('overclock    not installed by this script')


def cmd_remove(a):
    st = load_state()
    if is_ours(get_default()):
        back = st.get('fallback', '')
        if not back or is_ours(back) or not os.path.isfile('%s/%s' % (ENTRIES, back)):
            back = find_base()
        set_default(back)
    for unit in ('a7z-overclock-reset.service', 'a7z-overclock-test.service', LIMIT_UNIT):
        if os.path.exists(UNITS + '/' + unit):
            subprocess.run(['systemctl', 'disable', '-q'] + (['--now'] if unit == LIMIT_UNIT else []) + [unit])
            os.remove(UNITS + '/' + unit)
    subprocess.run(['systemctl', 'daemon-reload'])
    for path in (glob.glob(ENTRIES + '/a7z-oc-*.conf') + glob.glob(ESP + DTBS + '/a7z-oc-*.dtb') +
                 glob.glob(ESP + '/vmlinuz-' + KVER + '-a7zoc*') + [ESP + '/loader/a7z-fallback.txt', STATE, LIMITS, GUARD, LIVE, FOUND, FINDING, FIND_STOP, MENU, shortcut()[1], SELF]):
        if os.path.exists(path):
            os.remove(path)
    os.sync()
    print('Removed. Next boot: %s. Reboot to return to the old speeds. (Test log kept: %s)' % (get_default(), LOG))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True, metavar='gui | limits | find | install | status | test | remove')
    p = sub.add_parser('install')
    p.add_argument('--small', type=int, default=2002, choices=[STOCK_SMALL] + [s[0] for s in SMALL_STEPS])
    p.add_argument('--top-small', type=int, default=TOP_SMALL, choices=[x[0] for x in SMALL_STEPS if x[0] >= HEAVY_SMALL])
    p.add_argument('--big', type=int, default=2418, choices=[STOCK_BIG] + [s[0] for s in BIG_STEPS])
    p.add_argument('--minutes', type=int, default=30)
    p.add_argument('--reboot', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    p.set_defaults(fn=cmd_install)
    p = sub.add_parser('find')
    p.add_argument('--seconds', type=int, default=180)   # one core passed 60 s and failed at 77 s
    p.add_argument('--stop', action='store_true')
    p.add_argument('--core', type=str.upper, choices=[core_name(c) for c in range(8)], help='only this core')
    p.set_defaults(fn=cmd_find)
    p = sub.add_parser('limits')
    p.add_argument('--idle', type=int, nargs='+', metavar='MHZ', help='2 values (small big) or 8 (S0..S5 B0 B1)')
    p.add_argument('--load', type=lambda x: 0 if x.lower() == 'max' else int(x), nargs='+', metavar='MHZ|max',
                   help='2 values (small big) or 8 (S0..S5 B0 B1)')
    p.add_argument('--auto', action='store_true', help='all cores to max, the results of "find"')
    p.add_argument('--order', type=str.upper, nargs='+', metavar='CORE', help='all 8 cores, first used first, or "auto"')
    p.add_argument('--all-cores', type=int, metavar='MHZ', help='small cores while all 8 cores are in use')
    p.add_argument('--work', type=int, nargs=8, metavar='%', help='work limit of S0..S5 B0 B1 in percent')
    p.add_argument('--guard', choices=['on', 'off', 'reset'])
    p.add_argument('--off', action='store_true')
    p.set_defaults(fn=cmd_limits)
    p = sub.add_parser('test')
    p.add_argument('--minutes', type=int, default=30)
    p.set_defaults(fn=cmd_test)
    for name, fn in (('status', cmd_status), ('remove', cmd_remove), ('_reset', cmd_reset), ('_trial', cmd_trial),
                     ('gui', cmd_gui), ('_limiter', cmd_limiter)):
        sub.add_parser(name).set_defaults(fn=fn)
    a = ap.parse_args(sys.argv[1:] or ['gui'])           # started without a command: open the window
    if os.geteuid() != 0 and a.cmd != 'gui':
        die('run it with sudo')
    if getattr(a, 'minutes', 1) < (0 if a.cmd == 'install' else 1):
        die('--minutes is too low')
    a.fn(a)


if __name__ == '__main__':
    main()
