#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright 2026 The esp-open-radio contributors
"""E269, ESP32-S3: the analog side as a ladder of stages, each with something we can read ourselves
(docs/open-phy-register-map.md, Section 5.6.6.9). A single bit against one fixed state cannot find a bring-up: a bit
can act only after the stages before it are in place. So each bit that matters is knocked out of a working state with every
stage read, not only the last, and the sweeps from our own cold start are run again in each state reached.
usage: e269_ladder.py S3PORT C6PORT PART [ARG...]
  knocktx FILE...            vendor test tone on 2445 MHz; each bit named in the raw files inverted and put back. Read: the
                             synthesiser's own registers, the tone's level, the other fifteen channels, and whether it returns.
                             The C6 is the energy meter (fw/poke built with sdkconfig.ed).
  knockrx FILE...            vendor receive test, the C6 sends its tone (default build): the synthesiser's registers and the
                             tone in the S3's samples: lost, moved in frequency, or changed in level.
  pairs FILE                 from a knocktx file: the bits that take the tone away and give it back. Each pair inverted, then
                             put back in both orders: does the tone return either way?
  restart FILE...            the tone stopped by front end +0x104 [0] inverted and put back; then each named bit inverted and
                             put back: does one of them start it again?
  coldsynth TARGET... [-- WRITE...]   our cold start, the synthesiser set for 2475 MHz. Each holding bit inverted alone, the
                             search let go and held again: the bits that move the code the search settles on.
  snap [idle]                E270: which bits differ between the vendor's tone running and stopped by front end +0x104 [0] (idle:
                             and the bring-up alone, before the tone call; then no pulse test). Pages read:
                             PAGES and the four swept areas. Two cycles, each state read twice; a bit is listed when it differs the
                             same way in both cycles and is steady within each state. Only address and bit position are printed.
                             Then, stopped: each listed bit that holds a write inverted and put back, then left inverted, then all
                             together: does the tone come back?
  coldpairs                  E270: our cold start, target 2475 MHz: the 22 synthesiser bits that move the held code and the five
                             stage-3 bits, alone and two at a time: held code, and energy on the C6's sixteen 802.15.4 channels.
  course                     E270: the two events (+0x104 [0], 0x67.2 [5]) as timed series of the C6's energy readings on 2445 MHz.
  ladder TXFILE RXFILE       no hardware: each bit put on the earliest stage it breaks.
FILE is a raw file of an earlier sweep; E269_KEEP (a regular expression) picks its lines. Every value written is ours. What a
register held while vendor code ran is kept in memory to put it back and to compare, and is never printed or stored."""
import sys, os, re, time, statistics, itertools, collections
sys.path.insert(0, __file__.rsplit("/", 1)[0])
import e247_freq as e7, e248_cold as e8
from e249_tx import ed, rdw, wrw, nm, ZB, zmhz, steps, s3_cold

CH = 19   # 2445 MHz: where our frequency word 8000 puts the vendor's tone
NAME = re.compile(r"(?:^|\s)(?:(fe|rf) \+0x([0-9a-f]{3})|([0-9a-f]{8})|([0-9a-f]{2}\.\d+))\[(\d+)\]")
SYN = [(0x62, r) for r in range(13)] + [(0x63, r) for r in range(6)]

def bits(files):
    """The bits the raw files name, in order, once each."""
    keep = re.compile(os.environ.get("E269_KEEP", "")); out = []
    for f in files:
        for l in open(f):
            m = NAME.search(l)
            if not m or not keep.search(l): continue
            w = {"fe": e8.FE, "rf": e8.RF}[m[1]] + int(m[2], 16) if m[1] else int(m[3], 16) if m[3] else (int(m[4].split(".")[0], 16), int(m[4].split(".")[1]))
            if (w, int(m[5])) not in out: out.append((w, int(m[5])))
    return out

def synth(s, skip):
    """Blocks 0x62 and 0x63 as the chip reports them, the written register left out; the code in use read six times. In memory only."""
    return tuple(None if w == skip else e8.ana(s, *w) for w in SYN) + (frozenset(e8.ana(s, 0x62, 5) for _ in range(6)),)

def same(a, b, steady): return all(x == y for x, y, ok in zip(a, b, steady) if ok)

def part_knocktx(s3p, c6p, a):
    c = e7.fw(c6p, "esp32c6"); up = lambda: steps(s3p, ["tone"]); s = up(); todo = bits(a)
    base = statistics.median(ed(c, CH, 4) for _ in range(9)); rest = {ch: max(ed(c, ch, 4) for _ in range(3)) for ch in ZB}
    print(f"## S3: vendor test tone, our word 8000; C6 on 2445 MHz reads {base:.0f} dBm; {len(todo)} bits from {' '.join(x.rsplit('/', 1)[-1] for x in a)}", flush=True)
    for w, k in todo:
        try:
            b0 = ed(c, CH, 4)
            if abs(b0 - base) > 4: s = up(); b0 = ed(c, CH, 4)
            s0 = synth(s, w); s0b = synth(s, w); steady = [x == y for x, y in zip(s0, s0b)]; was = rdw(s, w)
            wrw(s, w, was ^ 1 << k); time.sleep(0.02); t1 = ed(c, CH, 4); s1 = synth(s, w)
            away = [(ch, p) for ch in ZB if ch != CH for p in [ed(c, ch, 4)] if p >= rest[ch] + 10 and p >= -75] if t1 <= b0 - 6 else []
            wrw(s, w, was); time.sleep(0.02); t2 = ed(c, CH, 8); s2 = synth(s, w); back = "returns"
            if abs(t2 - b0) > 4:
                back = "does not return"
                for what, do in (("our frequency word written again", lambda: (e8.ana(s, 0x63, 4, 0x80), e8.ana(s, 0x63, 5, 0))),
                                 ("front end +0x104 [0] inverted and put back", lambda: [s.w(e8.FE + 0x104, s.r(e8.FE + 0x104)[0] ^ 1) for _ in range(2)]),
                                 ("the vendor's tone call again", lambda: (s.cmd("x o 6 50", 20), time.sleep(0.5), e8.ana(s, 0x63, 4, 0x80), e8.ana(s, 0x63, 5, 0)))):
                    do(); time.sleep(0.1)
                    if abs(ed(c, CH, 8) - b0) <= 4: back += f"; comes back after {what}"; break
                else: back += " after any of three steps; tone started from reset"; s = up()
            print(f"  {nm(w)}[{k}]: tone {t1 - b0:+.0f} dB; synthesiser status {'same' if same(s0, s1, steady) else 'CHANGES'}"
                  + (f"; elsewhere: {', '.join(f'{zmhz(ch)} MHz {p} dBm' for ch, p in away) or 'not found'}" if t1 <= b0 - 6 else "")
                  + f"; put back: tone {back}, status {'as before' if same(s0, s2, steady) else 'NOT as before'}", flush=True)
        except e8.ERR as e: print(f"  {nm(w)}[{k}]: the S3 stops answering ({type(e).__name__}); tone started from reset", flush=True); s = up()
    e7.fw(s3p, "esp32s3")

def part_knockrx(s3p, c6p, a):
    rig = e7.Rig(s3p, c6p, "s3"); base = e7.med(rig.s, 9); todo = bits(a)
    print(f"## S3: vendor receive test on Wi-Fi channel {e7.CH}; C6 test tone on channel {e7.TCH}; baseline {e7.fmt(base)}; {len(todo)} bits", flush=True)
    for w, k in todo:
        try:
            b0 = e7.med(rig.s, 3)
            if e7.lost(b0, base): rig.up(); b0 = e7.med(rig.s, 3)
            s = rig.s; s0 = synth(s, w); s0b = synth(s, w); steady = [x == y for x, y in zip(s0, s0b)]; was = rdw(s, w)
            wrw(s, w, was ^ 1 << k); time.sleep(0.02); m = e7.med(s, 3); s1 = synth(s, w); wrw(s, w, was); time.sleep(0.05); back = e7.med(s, 3); s2 = synth(s, w)
            seen = "tone LOST" if e7.lost(m, b0) else f"tone moves {abs(m['f'] - b0['f']) / 1e3:.1f} kHz, level {m['tone'] - b0['tone']:+.1f} dB, gain index {m['gain'] - b0['gain']:+.1f}"
            print(f"  {nm(w)}[{k}]: {seen}; synthesiser status {'same' if same(s0, s1, steady) else 'CHANGES'}; put back: tone "
                  + ("does not return" if e7.lost(back, b0) or abs(back['f'] - b0['f']) > 3e3 else "returns") + f", status {'as before' if same(s0, s2, steady) else 'NOT as before'}", flush=True)
            if e7.lost(back, b0): rig.up()
        except e8.ERR as e: print(f"  {nm(w)}[{k}]: the S3 stops answering ({type(e).__name__}); boards restarted", flush=True); rig.up()
    e7.fw(c6p, "esp32c6"); e7.fw(s3p, "esp32s3")

def part_pairs(s3p, c6p, a):
    """A pair fails when the tone is not back within 4 dB after both bits are put back, in the order named."""
    kill = [(w, k) for (w, k), l in zip(bits(a), [l for l in open(a[0]) if NAME.search(l)]) if "tone returns" in l and int(re.search(r"tone ([+-]\d+) dB", l)[1]) <= -20]
    c = e7.fw(c6p, "esp32c6"); up = lambda: steps(s3p, ["tone"]); s = up(); base = statistics.median(ed(c, CH, 4) for _ in range(9)); n = bad = 0
    print(f"## S3: vendor test tone; C6 on 2445 MHz reads {base:.0f} dBm; {len(kill)} bits that take 20 dB or more and give it back; every pair, put back in both orders", flush=True)
    for (A, B) in itertools.combinations(kill, 2):
        for first, second in ((A, B), (B, A)):
            try:
                cur = {x: rdw(s, x) for x in {A[0], B[0]}}
                def flip(b): cur[b[0]] ^= 1 << b[1]; wrw(s, b[0], cur[b[0]])
                flip(A); flip(B); time.sleep(0.01); flip(first); flip(second); time.sleep(0.02); n += 1
                if abs(ed(c, CH, 4) - base) > 4 and abs(ed(c, CH, 8) - base) > 4:
                    bad += 1; print(f"  {nm(A[0])}[{A[1]}] and {nm(B[0])}[{B[1]}] inverted in that order, {nm(first[0])}[{first[1]}] put back first: the tone does not return", flush=True); s = up()
            except e8.ERR as e: print(f"  {nm(A[0])}[{A[1]}], {nm(B[0])}[{B[1]}]: the S3 stops answering ({type(e).__name__})", flush=True); s = up()
    print(f"## {n} ordered pairs, {bad} where the tone does not return"); e7.fw(s3p, "esp32s3")

def part_restart(s3p, c6p, a):
    """restart TARGET...: with the vendor's tone running, front end +0x104 [0] inverted gives a burst about 18 dB stronger that ends by
    itself, and nothing more comes from that bit. From there each holding bit of the targets is inverted and put back, then
    +0x104 [0] inverted and put back: a bit after which either gives 8 dB or more over the dead level is printed."""
    c = e7.fw(c6p, "esp32c6"); P = e8.FE + 0x104; n = hits = 0
    def up():
        s = steps(s3p, ["tone"]); on = ed(c, CH, 4); p = s.r(P)[0]; s.w(P, p ^ 1); time.sleep(0.3); s.w(P, p); time.sleep(0.05); return s, on, ed(c, CH, 8), p
    s, on, off, p = up(); print(f"## S3: vendor test tone ({on} dBm on 2445 MHz); front end +0x104 [0] inverted and put back ({off} dBm); targets: {' '.join(a)}", flush=True)
    for t in e8.targets(a):
        x = (t[1], t[2]) if t[0] == "ana" else t[1]
        if x in ((0x6a, 7), 0x60033d5c, 0x60033d90, 0x6002600c): continue
        try:
            was = rdw(s, x)
            for k in range(8 if t[0] == "ana" else 32):
                if (x, k) == (P, 0): continue
                def go(q):
                    wrw(s, x, was ^ 1 << k); r1 = ed(c, CH, q); wrw(s, x, was); r2 = ed(c, CH, q); s.w(P, p ^ 1); r3 = ed(c, CH, q); s.w(P, p); return r1, r2, r3, ed(c, CH, q)
                wrw(s, x, was ^ 1 << k); ok = rdw(s, x) == was ^ 1 << k; wrw(s, x, was)
                if not ok: continue
                r = go(2); n += 1
                if max(r) >= off + 8:   # somebody's packet gives one high reading; ours has to come again, with four readings each
                    s, on, off, p = up(); r = go(4)
                    if max(r) >= off + 8: hits += 1; print(f"  {nm(x)}[{k}]: {r[0]} dBm while inverted, {r[1]} dBm put back; then +0x104 [0] inverted {r[2]} dBm, put back {r[3]} dBm (second time, from a new start)", flush=True)
                    s, on, off, p = up(); was = rdw(s, x)
        except e8.ERR as e: print(f"  {nm(x)}: the S3 stops answering ({type(e).__name__})", flush=True); s, on, off, p = up()
    print(f"## {n} holding bits, {hits} listed"); e7.fw(s3p, "esp32s3")

def held(s, r0):
    """Let the search go, hold it again, read the code in use: the value read most often of eight, and how many values came."""
    e8.ana(s, 0x62, 0, r0 & 0x7f); time.sleep(0.03); e8.ana(s, 0x62, 0, r0 | 0x80); time.sleep(0.01)
    v = [e8.ana(s, 0x62, 5) for _ in range(8)]; return statistics.mode(v), len(set(v))

def part_coldsynth(s3p, c6p, a):
    """The target is ours: 0x63.3 [1:0] = 2, 0x63.4 = 80, 0x63.5 = 00: 30 MHz x 82.5 = 2475 MHz (E269_TARGET: 0x63.3 low bits and 0x63.4, hex)."""
    tg, w = (a[:a.index("--")], a[a.index("--") + 1:]) if "--" in a else (a, []); n3, hi = (int(x, 16) for x in os.environ.get("E269_TARGET", "2 80").split())
    def up():
        s = s3_cold(s3p, w); e8.ana(s, 0x63, 3, 0x28 | n3); e8.ana(s, 0x63, 4, hi); e8.ana(s, 0x63, 5, 0); return s, e8.ana(s, 0x62, 0)
    s, r0 = up(); base = [held(s, r0)[0] for _ in range(8)]; lo, hi_ = min(base), max(base); ref = base[-1]; n = hits = 0
    print(f"## S3: cold start, our writes: {' '.join(w) or 'none'}; target 30 MHz x {80 + n3 + hi / 256:.3f}; the held code reads {lo:02x}..{hi_:02x} over eight searches; targets: {' '.join(tg)}", flush=True)
    for t in e8.targets(tg):
        x = (t[1], t[2]) if t[0] == "ana" else t[1]
        if x in ((0x62, 0), (0x62, 5), (0x6a, 7), 0x60033d5c, 0x60033d90, 0x6002600c): continue
        try:
            was = rdw(s, x)
            for k in range(8 if t[0] == "ana" else 32):
                wrw(s, x, was ^ 1 << k); ok = rdw(s, x) == was ^ 1 << k; got = held(s, r0) if ok else None; wrw(s, x, was)
                if not ok: continue
                n += 1
                if abs(got[0] - ref) >= 2:   # against the code of the last search with nothing inverted: the code drifts a step as the chip warms
                    wrw(s, x, was ^ 1 << k); again = held(s, r0); wrw(s, x, was); after = held(s, r0); ref2 = after[0]
                    if abs(again[0] - ref2) >= 2 and abs(got[0] - ref2) >= 2:
                        hits += 1; print(f"  {nm(x)}[{k}] {'cleared' if was >> k & 1 else 'set'}: held code {got[0]:02x}, again {again[0]:02x}; put back {after[0]:02x}", flush=True)
                    if abs(ref2 - ref) >= 8: print(f"  {nm(x)}[{k}]: the code does not return with the bit put back ({after[0]:02x}, before {ref:02x}); cold start again", flush=True); s, r0 = up(); ref2 = held(s, r0)[0]
                    ref = ref2
        except e8.ERR as e: print(f"  {nm(x)}: the S3 stops answering ({type(e).__name__}); cold start again", flush=True); s, r0 = up()
    print(f"## {n} holding bits tested, {hits} move the held code by 2 or more, twice of twice"); e7.fw(s3p, "esp32s3")

def part_ladder(s3p, c6p, a):
    """Stage 2: the synthesiser's status changes, or the bit is in blocks 0x62 or 0x63 and acts. Stage 3 (what both paths share after the
    synthesiser): the tone is lost in both tests with the status the same. Stage 4: only the receive test. Stage 5: only the tone."""
    tx, rx = ({(w, k): l for (w, k), l in zip(bits([f]), [l for l in open(f) if NAME.search(l)])} for f in a[:2]); out = {}
    for b in list(tx) + [x for x in rx if x not in tx]:
        t, r = tx.get(b, ""), rx.get(b, ""); dt = int(m[1]) if (m := re.search(r"tone ([+-]\d+) dB", t)) else 0; mv = float(m[1]) if (m := re.search(r"moves ([\d.]+) kHz", r)) else 0.0
        lv = float(m[1]) if (m := re.search(r"level ([+-][\d.]+) dB", r)) else 0.0; gi = float(m[1]) if (m := re.search(r"gain index ([+-][\d.]+)", r)) else 0.0
        txhit, rxhit = abs(dt) >= 6 or "does not return" in t, "LOST" in r or abs(lv) >= 3 or abs(gi) >= 2 or "does not return" in r
        syn = isinstance(b[0], tuple) and b[0][0] in (0x62, 0x63); far = "elsewhere: 2" in t or mv >= 20   # under 20 kHz the estimate of a clipped tone moves by itself
        st = ("2" if "CHANGES" in t or "CHANGES" in r or syn and (far or txhit or rxhit) else "2 (frequency moves, status same: digital side)" if far else "3" if txhit and rxhit else "4" if rxhit else "5" if txhit else "")
        out.setdefault(st, []).append((b, ("step" if "does not return" in t + r else "level")))
    for st in sorted(out):
        print(f"stage {st or 'none (no effect in either test this time)'}: {len(out[st])} bits: " + ", ".join(f"{nm(w)}[{k}]" + ("*" if kind == "step" else "") for (w, k), kind in out[st]))
    print("* the signal does not return when the bit is put back")

RAIL = (0x00, 0x7f)   # the held code at either end of its range
def cold_up(s3p):
    s = s3_cold(s3p); e8.ana(s, 0x63, 3, 0x28 | 2); e8.ana(s, 0x63, 4, 0x80); e8.ana(s, 0x63, 5, 0); return s, e8.ana(s, 0x62, 0)


# Pages outside the four swept areas (words). Published ESP-IDF bases; the UARTs, the flash controllers and the eFuse page are left out.
PAGES = [("SYSTEM: clock gates and resets", 0x600c0000, 0x30), ("SYSCON", 0x60026000, 0x40), ("RTC_CNTL", 0x60008000, 0x60),
         ("RTC_IO", 0x60008400, 0x40), ("SENS: the low-power converter", 0x60008800, 0x50), ("APB_SARADC", 0x60040000, 0x20),
         ("analog bus master", 0x6000e000, 0x40), ("GPIO", 0x60004000, 0x60), ("IO_MUX", 0x60009000, 0x40),
         ("second front-end page", 0x60005000, 0x400), ("front-end page from +0x200", 0x60006200, 0x380),
         ("RF page from +0x400", 0x6001c400, 0x300), ("page 0x6001D000 from +0x100", 0x6001d100, 0x3c0),
         ("Bluetooth page", 0x60011000, 0x400), ("Wi-Fi MAC page", 0x60033000, 0x400),
         ("front-end page (swept)", e8.FE, 0x80), ("RF page (swept)", e8.RF, 0x100), ("page 0x6001D000 (swept)", e8.BB, 0x40)]

def snapshot(s, skip):
    """{word: value}, in memory only. A page that stops the chip is put in skip and raises."""
    out = {}
    for name, base, n in PAGES:
        if base in skip: continue
        try:
            for o in range(0, n, 16):
                for i, v in enumerate(s.r(base + 4 * o, min(16, n - o))): out[base + 4 * (o + i)] = v
        except e8.ERR: skip.add(base); raise
    for b, n in e8.BLOCKS.items():
        for r in range(n): out[(b, r)] = e8.ana(s, b, r)
    return out

def part_snap(s3p, c6p, a):
    c = e7.fw(c6p, "esp32c6"); P = e8.FE + 0x104; skip = set(); cyc = []; idle = a[:1] == ["idle"]
    while len(cyc) < 2:
        try:
            s = steps(s3p, ["tone"]); on = ed(c, CH, 4); A = [snapshot(s, skip) for _ in range(2)]
            if idle: s = steps(s3p, ["idle"]); e8.ana(s, 0x63, 4, 0x80); e8.ana(s, 0x63, 5, 0)
            else: p = s.r(P)[0]; s.w(P, p ^ 1); time.sleep(0.3); s.w(P, p); time.sleep(0.05)
            off = ed(c, CH, 8); D = [snapshot(s, skip) for _ in range(2)]
            cyc.append((A, D)); print(f"## cycle {len(cyc)}: tone running {on} dBm on 2445 MHz; {'the bring-up alone, before the tone call' if idle else 'stopped by +0x104 [0] inverted and put back'}: {off} dBm", flush=True)
        except e8.ERR as e: print(f"## a page stops the chip ({type(e).__name__}); left out: {', '.join(f'{b:08x}' for b in sorted(skip))}", flush=True)
    diff = []
    for w in cyc[0][0][0]:
        if not all(A[0].get(w) == A[1].get(w) and D[0].get(w) == D[1].get(w) and w in A[0] and w in D[0] for A, D in cyc): continue
        x0, x1 = (A[0][w] ^ D[0][w] for A, D in cyc)
        diff += [(w, k) for k in range(8 if isinstance(w, tuple) else 32) if x0 >> k & 1 and x1 >> k & 1 and (cyc[0][0][0][w] ^ cyc[1][0][0][w]) >> k & 1 == 0]
    unsteady = sum(1 for w in cyc[0][0][0] if not all(A[0].get(w) == A[1].get(w) and D[0].get(w) == D[1].get(w) for A, D in cyc))
    print(f"## {len(cyc[0][0][0])} words read per state ({len(skip)} pages left out); {unsteady} words not steady within a state; {len(diff)} bits differ between the two states, both cycles")
    page = lambda w: "analog block" if isinstance(w, tuple) else next(n for n, b, k in PAGES if b <= w < b + 4 * k)
    for w, k in diff: print(f"  {nm(w)}[{k}]: differs between the tone running and {'the bring-up alone' if idle else 'stopped'} ({page(w)})")
    per = collections.Counter(page(w) for w, _ in diff); print("## per page: " + "; ".join(f"{n}: {k}" for n, k in per.items()))
    # the same bits from our own cold start: as in which of the two states? Compared in memory; only the counts are printed.
    s = s3_cold(s3p); C = snapshot(s, skip); A, D = cyc[0][0][0], cyc[0][1][0]
    asA = sum(1 for w, k in diff if (C[w] ^ A[w]) >> k & 1 == 0)
    print(f"## our cold start: of the {len(diff)} bits, {asA} read as with the tone running, {len(diff) - asA} as in the other state", flush=True)
    for name, base, n in PAGES:
        q = [(w, k) for w, k in diff if not isinstance(w, tuple) and base <= w < base + 4 * n]
        if q: print(f"##   {name}: {sum(1 for w, k in q if (C[w] ^ A[w]) >> k & 1 == 0)} of {len(q)} as with the tone running")
    if idle: e7.fw(s3p, "esp32s3"); return
    # in the stopped state: each listed bit that holds a write
    def dead():
        s = steps(s3p, ["tone"]); p = s.r(P)[0]; s.w(P, p ^ 1); time.sleep(0.3); s.w(P, p); time.sleep(0.05); return s, ed(c, CH, 8), p
    s, off, p = dead(); n = hits = 0; holds = []
    print(f"## stopped state ({off} dBm): each listed bit inverted and put back, then +0x104 [0] inverted and put back; then the bit inverted and left, and +0x104 [0] again", flush=True)
    for w, k in diff:
        if (w, k) == (P, 0) or w in ((0x6a, 7), 0x60033d5c, 0x60033d90, 0x6002600c): continue
        try:
            was = rdw(s, w); wrw(s, w, was ^ 1 << k); ok = rdw(s, w) == was ^ 1 << k; r = [ed(c, CH, 4)]
            if not ok: wrw(s, w, was); continue
            n += 1; holds.append((w, k)); wrw(s, w, was); r.append(ed(c, CH, 4)); s.w(P, p ^ 1); r.append(ed(c, CH, 4)); s.w(P, p); r.append(ed(c, CH, 4))
            wrw(s, w, was ^ 1 << k); s.w(P, p ^ 1); r.append(ed(c, CH, 4)); s.w(P, p); r.append(ed(c, CH, 4)); wrw(s, w, was)
            if max(r) >= off + 8:
                hits += 1; print(f"  {nm(w)}[{k}]: {' '.join(str(x) for x in r)} dBm (inverted, put back, +0x104 [0] inverted, put back; left inverted: +0x104 [0] inverted, put back)", flush=True)
                s, off, p = dead()
        except e8.ERR as e: print(f"  {nm(w)}[{k}]: the S3 stops answering ({type(e).__name__})", flush=True); s, off, p = dead()
    print(f"## {n} of the {len(diff)} bits hold a write ({', '.join(f"{nm(w)}[{k}]" for w, k in holds)}); {hits} give 8 dB or more over the stopped level", flush=True)
    for label, sel in (("all that hold a write", holds), ("those outside the four swept areas", [b for b in holds if not isinstance(b[0], tuple) and "swept" not in page(b[0])])):
        try:
            s, off, p = dead(); cur = {}
            for w, k in sel: cur[w] = cur.get(w, rdw(s, w)) ^ 1 << k
            for w, v in cur.items(): wrw(s, w, v)
            r1 = ed(c, CH, 8); s.w(P, p ^ 1); r2 = ed(c, CH, 4); s.w(P, p); r3 = ed(c, CH, 8)
            print(f"## {label}, {len(sel)} bits inverted together in the stopped state ({off} dBm): {r1} dBm; +0x104 [0] inverted {r2} dBm, put back {r3} dBm", flush=True)
        except e8.ERR as e: print(f"## {label} inverted together: the S3 stops answering ({type(e).__name__})", flush=True)
    e7.fw(s3p, "esp32s3")

SYN22 = [((0x62, 2), 4), ((0x62, 2), 7), ((0x62, 3), 5), ((0x62, 4), 5), ((0x62, 8), 6), ((0x62, 9), 4), ((0x62, 9), 5), ((0x62, 11), 6),
         ((0x63, 0), 3), ((0x63, 0), 4), ((0x63, 1), 0), ((0x63, 1), 1), ((0x63, 2), 0), ((0x63, 3), 0), ((0x63, 3), 1), ((0x63, 3), 2),
         ((0x63, 3), 3), ((0x63, 3), 4), ((0x63, 3), 6), ((0x63, 3), 7), ((0x63, 4), 6), ((0x63, 4), 7)]
ST3 = [((0x65, 0), 4), ((0x65, 0), 5), ((0x65, 0), 6), (e8.FE + 0x104, 0), ((0x67, 2), 5)]

def part_coldpairs(s3p, c6p, a):
    """First pass: each bit alone and each pair once, two readings a channel. A pair goes to the second pass when a channel reads 8 dB over
    its rest level or the code is off the rails and differs from both single codes. Second pass, per pair: the code with nothing, A, B and
    both inverted, one after the other; then three rounds of sixteen channels put back and inverted, eight readings each. Energy counts when
    one channel is 8 dB up in all three rounds. (Other people's Wi-Fi fills two readings often and does not come three times of three.)"""
    c = e7.fw(c6p, "esp32c6"); s, r0 = cold_up(s3p); ref = statistics.mode(held(s, r0)[0] for _ in range(8))
    scan = lambda q=2: {ch: ed(c, ch, q) for ch in ZB}
    rest = [scan() for _ in range(4)]; rest = {ch: max(r[ch] for r in rest) for ch in ZB}; one = {}; flag = []; n = sat = 0
    print(f"## S3: cold start, target 2475 MHz, held code {ref:02x}; C6: sixteen channels at rest {min(rest.values())}..{max(rest.values())} dBm; 27 bits alone, then every pair", flush=True)
    name = lambda b: f"{nm(b[0])}[{b[1]}]"
    def put(bs):
        cur = {}
        for w, k in bs: cur[w] = cur.get(w, rdw(s, w)) ^ 1 << k
        was = {w: rdw(s, w) for w in cur}
        for w, v in cur.items(): wrw(s, w, v)
        return was
    def code(bs):
        nonlocal s, r0
        was = put(bs); x = held(s, r0)[0]
        for w, v in was.items(): wrw(s, w, v)
        if bs and abs(held(s, r0)[0] - ref) >= 4: s, r0 = cold_up(s3p)   # the code did not come back
        return x
    def first(bs):
        was = put(bs); x = held(s, r0)[0]; e = scan(); hot = [ch for ch, p in e.items() if p >= rest[ch] + 8 and p >= -90]
        for w, v in was.items(): wrw(s, w, v)
        return x, hot
    for b in SYN22 + ST3:
        try: one[b] = code([b]); print(f"  {name(b)} alone: held code {one[b]:02x}", flush=True)
        except e8.ERR: one[b] = None; print(f"  {name(b)} alone: the S3 stops answering", flush=True); s, r0 = cold_up(s3p)
    for A, B in itertools.combinations(SYN22 + ST3, 2):
        try:
            x, hot = first([A, B]); n += 1; sat += x in RAIL
            if hot or x not in RAIL and x not in (one[A], one[B]) and abs(x - ref) >= 2: flag.append((A, B))
            if abs(held(s, r0)[0] - ref) >= 4: s, r0 = cold_up(s3p)
        except e8.ERR: print(f"  {name(A)} and {name(B)}: the S3 stops answering", flush=True); s, r0 = cold_up(s3p)
    print(f"## {n} pairs, {sat} end on a rail (00 or 7f); {len(flag)} go to the second pass", flush=True); up = syn = 0
    for A, B in flag:
        try:
            x0, xa, xb, xab = code([]), code([A]), code([B]), code([A, B]); rounds = []
            for _ in range(3):
                off = scan(8); was = put([A, B]); on = scan(8)
                for w, v in was.items(): wrw(s, w, v)
                rounds.append({ch for ch in ZB if on[ch] >= off[ch] + 8})
            hot = set.intersection(*rounds); more = abs(xab - x0) > abs(xa - x0) + abs(xb - x0) + 2 and xab not in RAIL
            up += bool(hot); syn += more
            print(f"  {name(A)} and {name(B)}: held code nothing {x0:02x}, first {xa:02x}, second {xb:02x}, both {xab:02x}" + ("  MORE THAN THE TWO ALONE" if more else "")
                  + f"; energy three times of three: {', '.join(f'{zmhz(ch)} MHz' for ch in sorted(hot)) or 'none'}", flush=True)
        except e8.ERR: print(f"  {name(A)} and {name(B)}: the S3 stops answering", flush=True); s, r0 = cold_up(s3p)
    print(f"## second pass, {len(flag)} pairs: {up} with energy on a channel three times of three; {syn} move the code by more than the two alone and 2")
    e7.fw(s3p, "esp32s3")

def part_course(s3p, c6p, a):
    """One C6 command takes N readings in a row; the S3 write is sent while it runs. The time of a reading is its place in the row
    times the row's measured duration over N; the write's time is the host's clock, so it is good to a few milliseconds."""
    c = e7.fw(c6p, "esp32c6"); N = 200
    for label, w, k in (("front end +0x104 [0]", e8.FE + 0x104, 0), ("0x67.2 [5]", (0x67, 2), 5)):
        for rep in range(3):
            s = steps(s3p, ["tone"]); ed(c, CH, 2); was = rdw(s, w); marks = []
            for what, v in (("inverted", was ^ 1 << k), ("put back", was)):
                c.s.reset_input_buffer(); t0 = time.time(); c.s.write(f"h {CH:x} {N:x} 8\n".encode()); time.sleep(0.25); tw = time.time() - t0; wrw(s, w, v)
                row = [int(x) for x in c.wait("H", 30).split()[2:]]; dt = (time.time() - t0) / len(row)
                print(f"{label}, run {rep + 1}, {what} at {tw * 1e3:.0f} ms; {len(row)} readings, {dt * 1e3:.2f} ms apart, dBm:\n  " + " ".join(str(x) for x in row), flush=True)
            time.sleep(1); print(f"  one second later: {ed(c, CH, 8)} dBm", flush=True)
    e7.fw(s3p, "esp32s3")

if __name__ == "__main__":
    if len(sys.argv) < 4: sys.exit(__doc__)
    globals()["part_" + sys.argv[3]](sys.argv[1], sys.argv[2], sys.argv[4:])
