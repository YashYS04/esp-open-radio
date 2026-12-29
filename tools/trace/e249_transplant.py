#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright 2026 The esp-open-radio contributors
"""E249, a control: is the vendor's test tone a matter of register contents alone, and of which registers?
The S3 sends the vendor's tone (x o 6 50, our frequency word 8000: 2445 MHz). What the analog registers, the front-end page, the RF page, the
page at 0x6001D000, 64 SYSCON words, the Wi-Fi MAC page and the page at 0x60035000 hold is read into this program's memory. The S3 is then put in another state (STEP...
of e249_tx.py: "cold gate" is our cold start with no vendor PHY call, "rx" the vendor's receive test, "idle" its bring-up alone)
and the remembered contents are written there group by group, the C6 reading 2445 MHz after each. If the tone comes, the groups
are halved until the words that are enough are known. Printed: levels and word addresses. No word's content is printed or
stored: what the vendor's code wrote stays in memory for the length of the run. This is a control: a carrier made this way is
made with the vendor's values and is not a carrier from our own cold start.
usage: e249_transplant.py S3PORT C6PORT STEP..."""
import sys, time
sys.path.insert(0, __file__.rsplit("/", 1)[0]); sys.path.insert(0, __file__.rsplit("/", 2)[0])
import e247_freq as e7, e248_cold as e8, e249_tx as x

def main(s3p, c6p, st):
    c = e7.fw(c6p, "esp32c6"); lvl = lambda: x.ed(c, 19, 8)
    def tone():
        s = x.steps(s3p, ["tone"]); return s
    PAGES = (("front-end words", e8.FE, 128), ("RF words +0x000 to +0x3FC", e8.RF, 256), ("RF words +0x400 to +0xFFC", e8.RF + 0x400, 768), ("words at 0x6001D000", e8.BB, 256),
             ("SYSCON words 0x60026000", 0x60026000, 64), ("Wi-Fi MAC page 0x60033000", 0x60033000, 1024), ("page 0x60035000", 0x60035000, 1024))
    def snap(s):
        m, g = {}, {"analog registers": []}
        for name, base, n in PAGES:
            g[name] = [base + 4 * i for i in range(n)]
            for i in range(0, n, 32): m.update({base + 4 * (i + k): v for k, v in enumerate(s.r(base + 4 * i, 32))})
        for b, nreg in e8.BLOCKS.items():
            for r in range(nreg):
                if (b, r) not in e8.STOPS and (b, r) != (0x6a, 7): m[(b, r)] = e8.ana(s, b, r); g["analog registers"].append((b, r))
        return m, g
    def put(s, m, keys):
        for k in keys:
            if k not in (0x60033d5c, 0x60033d90, 0x6002600c, 0x600c101c): x.wrw(s, k, m[k])
    s = tone(); on = lvl(); m, groups = snap(s); s = x.steps(s3p, st); off = lvl()
    print(f"## vendor tone: {on} dBm on 2445 MHz; S3 then put in the state: {' '.join(st)}: {off} dBm; {len(m)} words and registers remembered")
    try:
        for name, keys in list(groups.items()) + [("front-end words, again", groups["front-end words"])]:
            put(s, m, keys); time.sleep(0.05); print(f"  written: {name} ({len(keys)}): {lvl()} dBm", flush=True)
    except e8.ERR as e: print(f"  the S3 stops answering ({type(e).__name__})", flush=True)
    back = lvl() > off + 8
    print("## the tone " + ("is there: register contents are enough" if back else "is not there: the contents of these pages are not enough"))
    if not back: return e7.fw(s3p, "esp32s3")
    def enough(keys):   # the state made again, these alone
        s = x.steps(s3p, st); put(s, m, keys); time.sleep(0.05); return lvl() > off + 8
    need = [k for ks in groups.values() for k in ks]
    for name, keys in groups.items():   # whole groups first
        rest = [k for k in need if k not in keys]
        if enough(rest): need = rest; print(f"  not needed: {name}", flush=True)
    step = len(need) // 2
    while step >= 1:   # then halves, quarters, .. single words
        i = 0
        while i < len(need):
            rest = need[:i] + need[i + step:]
            if rest and enough(rest): need = rest
            else: i += step
        print(f"  pieces of {step}: {len(need)} left", flush=True); step //= 2
    print("## enough to make the tone in that state, written in this order: " + " ".join(x.nm(k) for k in need)); e7.fw(s3p, "esp32s3")

if __name__ == "__main__":
    if len(sys.argv) < 4: sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2], sys.argv[3:])
