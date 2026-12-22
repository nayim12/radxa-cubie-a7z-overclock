# Radxa Cubie A7Z overclock (Allwinner A733)

One Python program that overclocks the Cubie A7Z, tests the board, and keeps the overclock only if the test finds no errors.

| | Stock | Overclock in daily use | Voltage |
|---|---|---|---|
| 2x Cortex-A76 (big) | 2002 MHz | **2418 MHz** | 1.15 V (stock 1.00 V) |
| 6x Cortex-A55 (small) | 1794 MHz | **2002 to 2106 MHz** | 1.05 V at 2002, 1.15 V above |

These are results from two boards. Every chip is different, so yours may reach less.

![The clock limits window](window.png)

## Read this first

- **At your own risk.** This raises the CPU voltage above the 1.05 V that we found as Allwinner's limit. It can crash the board, damage files on the card, or shorten the life of the chip.
- **Back up your card first**, and have a card reader ready.
- **Cooling decides the gain.** With all 8 cores busy the big cores throttle from 2418 to about 1800 MHz within a few minutes. The full speed is for short bursts and light loads.
- **Only for the Cubie A7Z.** The program refuses other models, such as the A7A and A7S.

## What you need

- Kernel `6.6.98-8-aw2511`, the unmodified one. The program compares its checksum and stops if it differs.
- A system that starts with systemd-boot, with the boot partition at `/boot/efi`. One entry in `/boot/efi/loader/entries/` must have `linux /vmlinuz-6.6.98-8-aw2511`, `devicetree` and `options` lines. I have not checked which Radxa images are set up this way. The dry run in step 3 tells you.
- About 50 MB free on the boot partition.
- A fan or a good heatsink.

## Instructions

**1. Install the tools and get the files**

```sh
sudo apt install git device-tree-compiler i2c-tools python3-gi gir1.2-gtk-3.0
git clone https://github.com/nayim12/radxa-cubie-a7z-overclock
cd radxa-cubie-a7z-overclock
```

**2. Install the reboot fix**

On our boards a normal `reboot` switched the power off completely, also with stock settings. `pmic-restart` lets the power chip restart the board instead. The overclock test needs a working reboot.

```sh
sudo install -m 755 pmic-restart /usr/lib/systemd/system-shutdown/pmic-restart
echo i2c-dev | sudo tee /etc/modules-load.d/i2c-dev.conf
sudo modprobe i2c-dev
```

A reboot normally takes about one to two minutes. Two of the first eight took more than eight minutes, so wait ten minutes before you pull the power.

**3. Dry run.** This builds and checks everything, but writes nothing to the boot partition.

```sh
sudo python3 a7z-overclock.py install --top-small 2002 --dry-run
```

**4. Install and test.** Save your work first, because the board restarts.

```sh
sudo python3 a7z-overclock.py install --top-small 2002 --reboot
```

The board starts once with the overclock and tests itself for about 30 minutes. With 0 errors the overclock becomes the default. With any error the board goes back to the old setting by itself.

**5. Look at the result**

```sh
sudo a7z-overclock status
```

**6. Optional: faster small cores.** Only after step 4 has passed:

```sh
sudo a7z-overclock install --top-small 2106 --reboot
```

Do not leave out `--top-small`: without it the program offers 2158 MHz, and that failed on both of our boards.

**7. Optional: the window.** Open "A7Z Clock Limits" from the menu, or run `a7z-overclock gui`. It shows the clock and load of every core and sets:

- **Load limit:** the highest speed of each core.
- **Sequence:** which core is used first. Put your weakest core last.
- **Small cores while all 8 cores work:** leave this at 2002 MHz.
- **Find:** searches for the highest clean speed of a core. This can crash the board, so save your work first.
- **Error guard:** checks the cores while the board works and goes one step down after a wrong result.

## Go back to stock

```sh
sudo a7z-overclock remove
sudo reboot
```

**If the board freezes during the test:** pull the power and plug it in again. It then starts with the old setting.

**If it does not start at all:** put the card in a PC and open `loader/loader.conf` on the `efi` partition. Set the `default` line to the entry named in `loader/a7z-fallback.txt`.

## How it works

1. **Device tree:** adds faster steps with their voltages to a copy of the A7Z device tree. CPU throttling starts at 85 °C instead of 60 °C. The critical limit stays at 110 °C.
2. **Kernel copy:** Allwinner's clock driver refuses more than 2236 MHz for the big cores. The program changes four places in a copy of the kernel and compares the result with the version we tested. The original kernel stays untouched.
3. **Own boot entry:** the overclock gets its own entry, and the old one stays as the fallback.
4. **Test boot:** right after the test start, the old entry becomes the default again. A freeze therefore cannot lock you out. Then every core calculates things with known answers, and one wrong answer ends the test.
5. **Clock limits:** the small cores share one clock and the big cores another, so real per-core speeds are not possible. A service keeps slower cores unused until they are needed.

## Test results

**Big cores**

| Speed | Voltage | Result |
|---|---|---|
| 2236 MHz | 1.15 V | pass |
| 2392 MHz | 1.15 V | pass, 5 min with all cores |
| **2418 MHz** | **1.15 V** | pass, 5 min, on both boards |
| 2418 MHz | 1.17 V | board 2 failed after 201 s at 88 °C |
| 2496 MHz | 1.18 V | froze during start |
| 2522 MHz | 1.18 V | passed 60 s, then froze on an idle desktop |
| 2548 MHz | 1.18 to 1.20 V | failed within seconds |

More voltage did not help: it mostly made the cores hotter.

**Small cores**

| Speed | Voltage | Board 1 | Board 2 |
|---|---|---|---|
| **2002 MHz** | 1.05 V | pass, all 8 cores | pass in the 30 min test |
| 2106 MHz | 1.15 V | not tested alone | pass, 5 min with all 6 |
| 2158 MHz | 1.15 V | 6 cores pass, **all 8 failed with 2084 errors** | failed after 54 s |
| 2184 MHz | 1.15 V | failed within 5 min | failed at once |
| 2210 MHz | 1.15 V | failed within 5 min | crashed the board |

**30 minute test on board 2 (2106 / 2418 MHz setting):** 0 errors, 87 °C at most. The small cores ran at 2002 MHz while all 8 were busy. Because of the heat, the big cores held 2418 MHz only 8 % of the time with 7 cores busy, and never with all 8. Long full load at 2418 MHz is therefore not proven.

## Good to know

- Always test with all 8 cores. Passing with 6 does not mean it works in real use.
- The results in `/var/lib/a7z-overclock` belong to one chip. Do not copy them to another board.
- If you see errors later, use slower limits: `sudo a7z-overclock limits --load 2002 2392`
- A kernel update may replace the stock kernel. The program only knows `6.6.98-8-aw2511`.

## Android

The same overclock is available for **Android 17** on the Cubie A7Z, in [a7z-android17](https://github.com/nayim12/a7z-android17). That build includes:
- the same kernel clock patch (big cores up to 2418 MHz);
- extra speed steps (small cores up to 2106 MHz), all at 1.15 V or less, locked by default.

The preinstalled **A7Z Clock** app sets the limits, shows temperature and per-core load, keeps three editable profiles and has a 2- or 10-minute stability test.

On the Android test board:
- small 2002 / big 2392 MHz passed with all 8 cores loaded;
- small 2106 MHz and big 2418 MHz gave wrong results within a minute.

## Research scripts

The scripts used to find these limits are in [`research`](research/README.md). They are not needed to overclock, and some of the early ones go above 1.15 V.

## Licence

[MIT](LICENSE): you may use, change and share this, also commercially, if you keep the licence text. There is no warranty.
