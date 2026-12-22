#!/usr/bin/env python3
# Read-only: look at pll_cpu_b_clk in the RUNNING kernel's memory (through /dev/mem) and compare with the files.
import mmap, os, struct, subprocess
print(subprocess.run("grep -iE 'Kernel (code|data)|System RAM' /proc/iomem | head -n 6; cat /proc/cmdline | cut -c1-80; sha256sum /boot/efi/vmlinuz-6.6.98-8-aw2511-bigoc | cut -c1-16", shell=True, capture_output=True, text=True).stdout)
code = None
for l in open('/proc/iomem'):
    if 'Kernel code' in l: code = int(l.split('-')[0].strip(), 16)
text = 0xffff800080010000   # _stext
B = 0xffff8000815c96b8
phys = code + (B - text)
print('kernel code phys %x -> struct phys %x' % (code, phys))
for path in ('/boot/vmlinuz-6.6.98-8-aw2511', '/boot/efi/vmlinuz-6.6.98-8-aw2511-bigoc'):
    d = open(path, 'rb').read(); o = B - 0xffff800080000000
    print('%-45s +14: %s  +80: %s' % (path[-28:], d[o + 0x14:o + 0x1c].hex(' '), d[o + 0x80:o + 0x88].hex(' ')))
try:
    fd = os.open('/dev/mem', os.O_RDONLY | os.O_SYNC)
    pg = phys & ~0xfff
    m = mmap.mmap(fd, 0x2000, mmap.MAP_SHARED, mmap.PROT_READ, offset=pg)
    o = phys - pg
    print('%-45s +14: %s  +80: %s' % ('running kernel memory', m[o + 0x14:o + 0x1c].hex(' '), m[o + 0x80:o + 0x88].hex(' ')))
except Exception as e:
    print('cannot read kernel memory:', e)