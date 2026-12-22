# Research scripts

These are the scripts used to work out the overclock in December 2026, copied unchanged from the board's Debian card.
**You don't need any of them:** [`a7z-overclock.py`](../a7z-overclock.py) does everything here, safely, with its own tests.
They are kept to show how the limits were found.

> **Warning.** Most of these scripts write the CPU clock registers directly (through `/dev/mem`), or patch kernel memory,
> device trees or kernel images. They have no guards for other boards and can crash or hang the board.
> Some early ones set **more than 1.15 V** on the CPU rail (marked below). The finished tool never goes above 1.15 V.
> Use them only if you understand them, and at your own risk.

Most expect to run as root on a Cubie A7Z with kernel 6.6.98-8-aw2511, from `/home/radxa`.

## Read only

| Script | What it does |
|---|---|
| `oc-reg.py` | Dumps the CPU clock (PLL) registers while the big cores run at known speeds |
| `oc-state.py` | Big-core PLL registers idle and under load, and a timing check of the real speed |
| `oc-watch.py` | Watches the big-core PLL, CPU rail and cpufreq for 12 s |
| `oc-lstate.py` | Small-core PLL register, clock tree and cpufreq view |
| `oc-kdump.py` | Finds the PLL description structures in the kernel image file |
| `oc-kmem.py` | Compares the big-core PLL structure in the running kernel with the files |
| `oc-kwatch.py` | Watches that structure while asking for different speeds (changes only the cpufreq limit) |
| `oc-linfo.py` | Small-core PLL limits in the kernel image and the running clock state |

## Load tests (speed set through cpufreq, no register writes)

| Script | What it does |
|---|---|
| `oc-little.py` | Self-checking load on chosen cores, logging speed, rails and temperature |
| `oc-lboot.py` | Small cores at the kernel's own top speed under load |
| `oc-lsweep.py` | Small-core sweep over the available cpufreq steps |
| `oc-sweep.py` | Sweep of both clusters, run as a service on a test boot |
| `oc-verify.py` | Checks a finished overclock: register value, measured speed, all-core load |

## Write the clock registers directly

| Script | What it does | Voltage |
|---|---|---|
| `oc-poke.py` | Big-core sweep past the driver's limit, set on the PLL | 1.15 V |
| `oc-exp.py` | Finds the write order that makes the big-core PLL accept a higher multiplier | |
| `oc-hold.py` | Holds a big-core speed under load and logs whether it survives | **1.18 V** |
| `big-oc.py` | Keeps the big cores at 2522 MHz behind the driver's back | **1.18 V** |
| `oc-lpoke.py` | Small-core sweep past 2002 MHz, set on the PLL | 1.15 V |
| `oc-lhold.py` | Holds the small cores at one speed under load | 1.15 V (checks it first) |
| `oc-lhold-patch.py` | Small edit to `oc-lhold.py`: choose the cores, errors per core | |
| `oc-single.py` | Highest clean speed of each small core on its own | 1.15 V (checks it first) |
| `oc-step.py` | Finds the highest clean speed step by step, big then small cores | stops only above **1.20 V** |

## Change the kernel or device tree

| Script | What it does | Voltage |
|---|---|---|
| `oc-nmax.py` | Raises the big-core multiplier limit in the **running** kernel (writes one byte of kernel memory) | |
| `oc-kpatch.py`, `oc-kpatch3.py`, `oc-kpatch-l.py` | Make patched kernel copies with higher PLL limits; the original file is untouched | |
| `oc-gen.py` | Device tree with extra speed steps | **up to 1.20 V** |
| `oc-gen2.py` | The same | **up to 1.18 V** |
| `oc-gen3.py` to `oc-gen8.py` | Later versions of the same | 1.15 V |
