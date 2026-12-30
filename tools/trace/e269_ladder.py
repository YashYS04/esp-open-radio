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
  ladder TXFILE RXFILE       no hardware: each bit put on the earliest stage it breaks.
FILE is a raw file of an earlier sweep; E269_KEEP (a regular expression) picks its lines. Every value written is ours. What a
register held while vendor code ran is kept in memory to put it back and to compare, and is never printed or stored."""
import sys, os, re, time, statistics, itertools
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

if __name__ == "__main__":
    if len(sys.argv) < 4: sys.exit(__doc__)
    globals()["part_" + sys.argv[3]](sys.argv[1], sys.argv[2], sys.argv[4:])
