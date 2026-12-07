#!/usr/bin/env python3
"""Window-relative signal study: entry at step s inside a 288-step window,
forward = open(s+1) -> open(287) (hold to end) and -> open(s+49).
Buckets by ret48/ts/breakout/breadth. Tune folds 0-3 vs held-out 4-5."""
import math, os, pickle, statistics, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DATA = os.path.expanduser("~/workspace/makefun/btc-ledger-entry/dev/data")
ASSETS = ["ETH", "SOL", "RAY"]
W = 288


def load_windows():
    with open(os.path.join(DATA, "steps.pkl"), "rb") as f:
        segs = pickle.load(f)
    wins = []
    for seg in segs:
        for i in range(0, len(seg) - W + 1, W):
            wins.append(seg[i:i + W])
    wins.sort(key=lambda w: w[0][0][1])
    return wins


def ema(xs, k):
    out = []
    e = None
    a = 2.0 / (k + 1)
    for x in xs:
        e = x if e is None else e + a * (x - e)
        out.append(e)
    return out


def show(rows, title):
    print(f"\n== {title} ==")
    for label, vals in rows:
        if len(vals) < 40:
            print(f"  {label:44s} n={len(vals):5d} (few)")
            continue
        m = statistics.mean(vals); med = statistics.median(vals)
        win = sum(1 for v in vals if v > 0) / len(vals)
        print(f"  {label:44s} n={len(vals):5d} mean={m:+.3%} med={med:+.3%} win={win:.1%}")


def collect(wins):
    recs = []  # (fold_group, asset, s, ret48, ret96, ts, breakout96, breadth48, fwd_end, fwd48, dd_end)
    n = len(wins)
    for wi, w in enumerate(wins):
        group = "tune" if wi < 4 * n // 6 else "heldout"
        opens = {a: [] for a in ASSETS}
        closes = {a: [] for a in ASSETS}
        for step in w:
            d = {c[0]: c for c in step}
            for a in ASSETS:
                opens[a].append(d[a][2]); closes[a].append(float(d[a][5]))
        ef = {a: ema(closes[a], 8) for a in ASSETS}
        es = {a: ema(closes[a], 32) for a in ASSETS}
        for s in range(60, 252, 4):
            r48 = {a: math.log(closes[a][s] / closes[a][s - 48]) for a in ASSETS}
            breadth = sum(1 for a in ASSETS if r48[a] > 0.015)
            for a in ASSETS:
                rs = [math.log(closes[a][i] / closes[a][i - 1]) for i in range(s - 47, s + 1)]
                vol = statistics.pstdev(rs)
                ts = (ef[a][s] / es[a][s] - 1.0) / (vol * math.sqrt(24.0)) if vol > 0 else 0.0
                r96 = math.log(closes[a][s] / closes[a][s - 96]) if s >= 96 else None
                brk = closes[a][s] > max(closes[a][s - 96:s]) if s >= 96 else False
                fwd_end = math.log(opens[a][287] / opens[a][s + 1])
                fwd48 = math.log(opens[a][min(s + 49, 287)] / opens[a][s + 1])
                # drawdown of holding from entry to end (close-marked, approx)
                peak = closes[a][s]; dd = 0.0
                for i in range(s + 1, 288):
                    peak = max(peak, closes[a][i])
                    dd = max(dd, 1 - closes[a][i] / peak)
                recs.append((group, a, s, r48[a], r96, ts, brk, breadth, fwd_end, fwd48, dd))
    return recs


if __name__ == "__main__":
    wins = load_windows()
    recs = collect(wins)
    print("records:", len(recs))
    for group in ("tune", "heldout"):
        R = [r for r in recs if r[0] == group]
        # ret48 buckets -> fwd_end
        edges = [(-9, 0.0), (0.0, 0.015), (0.015, 0.03), (0.03, 0.05), (0.05, 9)]
        show([(f"ret48 [{lo:+.3f},{hi:+.3f}) fwdEnd",
               [r[8] for r in R if lo <= r[3] < hi]) for lo, hi in edges], f"{group} ret48 -> to-end")
        show([(f"ret48 [{lo:+.3f},{hi:+.3f}) fwd48",
               [r[9] for r in R if lo <= r[3] < hi]) for lo, hi in edges], f"{group} ret48 -> fwd48")
        # gated combos -> fwd_end
        combos = [
            ("r48>=3% & br>=2", lambda r: r[3] >= 0.03 and r[7] >= 2),
            ("r48>=3% & br=3", lambda r: r[3] >= 0.03 and r[7] == 3),
            ("r48>=3.5% & ts>=0.8 & br>=2", lambda r: r[3] >= 0.035 and r[5] >= 0.8 and r[7] >= 2),
            ("r48>=2.5% & ts>=1.0 & br>=2", lambda r: r[3] >= 0.025 and r[5] >= 1.0 and r[7] >= 2),
            ("breakout96 & r48>=2%", lambda r: r[6] and r[3] >= 0.02),
            ("breakout96 & r48>=2% & br>=2", lambda r: r[6] and r[3] >= 0.02 and r[7] >= 2),
            ("ts>=1.2 & r48>=2%", lambda r: r[5] >= 1.2 and r[3] >= 0.02),
            ("r96>=5% (standing ETH-like, all assets)", lambda r: r[4] is not None and r[4] >= 0.05),
            ("late s>=180 & r48>=3% & br>=2", lambda r: r[2] >= 180 and r[3] >= 0.03 and r[7] >= 2),
            ("late s>=180 & r48>=2% & br=3", lambda r: r[2] >= 180 and r[3] >= 0.02 and r[7] == 3),
        ]
        show([(f"{name} fwdEnd", [r[8] for r in R if f(r)]) for name, f in combos], f"{group} gated combos -> to-end")
        show([(f"{name} fwd48", [r[9] for r in R if f(r)]) for name, f in combos], f"{group} gated combos -> fwd48")
        # per-asset for best combo
        f = lambda r: r[3] >= 0.035 and r[5] >= 0.8 and r[7] >= 2
        show([(f"{a} r48>=3.5% ts>=0.8 br>=2 fwdEnd", [r[8] for r in R if f(r) and r[1] == a]) for a in ASSETS],
             f"{group} per-asset gated")
        # drawdown while holding to end for gated combo
        vals = [r[10] for r in R if f(r)]
        if vals:
            print(f"  gated hold-to-end asset DD: med={statistics.median(vals):.2%} p75={sorted(vals)[int(0.75*len(vals))]:.2%} max={max(vals):.2%} n={len(vals)}")
