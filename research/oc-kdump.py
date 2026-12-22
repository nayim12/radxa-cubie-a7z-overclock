#!/usr/bin/env python3
# Read-only: find the kernel image format and dump the big/little PLL description structs from the image file.
import gzip, struct, subprocess, sys
K = '/boot/vmlinuz-6.6.98-8-aw2511'
print(subprocess.run('file -L %s /boot/efi/vmlinuz-6.6.98-8-aw2511; ls -lL %s /boot/efi/vmlinuz-6.6.98-8-aw2511; sha256sum %s /boot/efi/vmlinuz-6.6.98-8-aw2511' % (K, K, K), shell=True, capture_output=True, text=True).stdout)
d = open(K, 'rb').read()
print('magic', d[:4], 'arm64 magic at 0x38:', d[0x38:0x3c], 'size', len(d))
if d[:2] == b'\x1f\x8b': d = gzip.decompress(d); print('gunzipped size', len(d))
if d[0x38:0x3c] != b'ARMd': print('not a plain arm64 Image'); sys.exit(0)
text = 0xffff800080000000
for name, a in (('pll_cpu_back_clk', 0xffff8000815c94d8), ('pll_cpu_l_clk', 0xffff8000815c95c8), ('pll_cpu_b_clk', 0xffff8000815c96b8), ('pll_cpu_dsu_clk', 0xffff8000815c97a8)):
    o = a - text; s = d[o:o + 0xf0]
    print('--- %s file offset 0x%x' % (name, o))
    for i in range(0, 0xf0, 16): print('  +%03x: %s' % (i, ' '.join('%02x' % b for b in s[i:i + 16])))