#!/usr/bin/env python3
# Build a test device tree with extra CPU frequency steps above the vendor maximum.
# Starts from the 85 C tree (a7z-oc.dts). Adds steps in 52 MHz increments, voltage capped at 1.10 V.
import re, subprocess, sys
src = open('/home/radxa/oc/a7z-oc.dts').read()

def add_steps(text, table, template_mhz, steps):
    m = re.search(r'\n([ \t]*)' + table + r' \{\n', text)
    assert m, table
    start = m.end()
    end = text.index('\n' + m.group(1) + '};', start)
    block = text[start:end + 1]
    t = re.search(r'[ \t]*opp@%d000000 \{\n.*?\n[ \t]*\};\n' % template_mhz, block, re.S)
    assert t, (template_mhz, block[:300])
    new = ''
    for mhz, uv in steps:
        node = t.group(0).replace('opp@%d000000' % template_mhz, 'opp@%d000000' % mhz)
        hz = mhz * 1000000
        node = re.sub(r'opp-hz = <0x00 0x[0-9a-f]+>;', 'opp-hz = <0x%02x 0x%x>;' % (hz >> 32, hz & 0xffffffff), node)
        node = re.sub(r'(opp-microvolt-[0-9a-z-]+) = <0x[0-9a-f]+>;', lambda k: '%s = <0x%x>;' % (k.group(1), uv), node)
        new += node
    pos = start + t.end()
    return text[:pos] + new + text[pos:]

big    = [(2054, 1020000), (2106, 1050000), (2158, 1070000), (2210, 1100000), (2236, 1150000), (2314, 1150000), (2392, 1150000), (2418, 1150000)]
little = [(1846, 980000), (1898, 1000000), (1950, 1030000), (2002, 1050000)] + [(m, 1150000) for m in range(2028, 2497, 26)]
out = add_steps(src, 'cluster1-opp-table', 2002, big)
out = add_steps(out, 'cluster0-opp-table', 1794, little)
open('/home/radxa/oc/a7z-olsweep.dts', 'w').write(out)
subprocess.check_call(['dtc', '-q', '-I', 'dts', '-O', 'dtb', '-o', '/home/radxa/oc/sun60i-a733-cubie-a7z-olsweep.dtb', '/home/radxa/oc/a7z-olsweep.dts'])
print('big-core steps added   :', big)
print('little-core steps added:', little)