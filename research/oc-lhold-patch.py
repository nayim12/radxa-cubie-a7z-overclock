#!/usr/bin/env python3
# Add to oc-lhold.py: optional third argument = cores to load (default all six), and errors listed per core.
p = '/home/radxa/oc-lhold.py'; s = open(p).read()
def sub(a, b):
    global s
    assert s.count(a) == 1, (a, s.count(a)); s = s.replace(a, b)
sub("cpus = [0, 1, 2, 3, 4, 5]", "cpus = [int(c) for c in (sys.argv[3] if len(sys.argv) > 3 else '0,1,2,3,4,5').split(',')]")
sub("sw.log('=== hold test: small cores %d MHz for %d s' % (26 * n, secs))", "sw.log('=== hold test: small cores %d MHz for %d s, loaded cores %s' % (26 * n, secs, sys.argv[3] if len(sys.argv) > 3 else 'all 6'))")
sub("len(res) != 6", "len(res) != len(cpus)")
sub("sw.log('=== %d MHz for %d s: %s  loops=%d errors=%d, max %d C' % (26 * n, secs, v, loops, bad, tmax))",
    "sw.log('=== %d MHz for %d s: %s  loops=%d errors=%d, max %d C | errors per core: %s' % (26 * n, secs, v, loops, bad, tmax, ' '.join('cpu%d=%d' % (r[0], r[2]) for r in sorted(res))))")
import ast; ast.parse(s); open(p, 'w').write(s); print('patched')