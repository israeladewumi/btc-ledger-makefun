#!/usr/bin/env python3
"""Signal studies on Binance-ratio steps (steps.pkl from standing entry dev).

All forward returns are causal: signal uses closes/opens up to step t;
forward return is open(t+1)->open(t+1+H) (fill-to-fill), matching engine fills.
Train = windows starting before 2026-01-01; test = 2026.
"""
import math, os, pickle, statistics, sys
from collections import defaultdict

DATA = os.path.expanduser("~/workspace/makefun/btc-ledger-entry/dev/data")
ASSETS = ["ETH", "SOL", "RAY"]
SPLIT_T = 1767225600000  # 2026-01-01


def load_series():
    with open(os.path.join(DATA, "steps.pkl"), "rb") as f:
        segs = pickle.load(f)
    # flatten segments into per-segment arrays: times, opens[a], closes[a]
    out = []
    for seg in segs:
        times = [s[0][1] for s in seg]
        opens = {a: [] for a in ASSETS}
        closes = {a: [] for a in ASSETS}
        for s in seg:
            d = {c[0]: c for c in s}
            for a in ASSETS:
                opens[a].append(d[a][2])
                closes[a].append(d[a][5])
        out.append((times, opens, closes))
    return out


def fwd(opens_a, t, H):
    """open(t+1) -> open(t+1+H) log return; None if out of range."""
    if t + 1 + H >= len(opens_a):
        return None
    return math.log(opens_a[t + 1 + H] / opens_a[t + 1])


def retk(closes_a, t, k):
    if t - k < 0:
        return None
    return math.log(closes_a[t] / closes_a[t - k])


def vol48(closes_a, t):
    if t < 48:
        return None
    rs = [math.log(closes_a[i] / closes_a[i - 1]) for i in range(t - 47, t + 1)]
    return statistics.pstdev(rs)


def show(rows, title):
    print(f"\n== {title} ==")
    for label, vals in rows:
        if len(vals) < 30:
            print(f"  {label:38s} n={len(vals):6d}  (too few)")
            continue
        m = statistics.mean(vals)
        med = statistics.median(vals)
        win = sum(1 for v in vals if v > 0) / len(vals)
        print(f"  {label:38s} n={len(vals):6d} mean={m:+.4%} med={med:+.4%} win={win:.1%}")


def study_next_candle(segs):
    # 1-step open-to-open forward return vs last close return buckets (fallback timing)
    buckets = [(-9, -0.004), (-0.004, -0.002), (-0.002, -0.001), (-0.001, 0.0),
               (0.0, 0.001), (0.001, 0.002), (0.002, 0.004), (0.004, 9)]
    for split_name, split_fn in [("train", lambda t: t < SPLIT_T), ("test", lambda t: t >= SPLIT_T)]:
        pooled = defaultdict(list)
        per_asset = defaultdict(list)
        for times, opens, closes in segs:
            for t in range(50, len(times) - 3):
                if not split_fn(times[t]):
                    continue
                for a in ASSETS:
                    lr = math.log(closes[a][t] / closes[a][t - 1])
                    f = fwd(opens[a], t, 1)
                    if f is None:
                        continue
                    for lo, hi in buckets:
                        if lo <= lr < hi:
                            pooled[(lo, hi)].append(f)
                    per_asset[(a, "dip" if lr < -0.002 else "up" if lr > 0.002 else "flat")].append(f)
        show([(f"lastRet [{lo:+.3f},{hi:+.3f})", pooled[(lo, hi)]) for lo, hi in buckets],
             f"next-candle oo return by last close return ({split_name}, pooled)")
        show([(f"{a} {k}", per_asset[(a, k)]) for a in ASSETS for k in ("dip", "flat", "up")],
             f"next-candle oo by asset x last-move ({split_name})")


def study_ret96(segs):
    edges = [(-9, -0.08), (-0.08, -0.05), (-0.05, -0.03), (-0.03, -0.015), (-0.015, 0.0),
             (0.0, 0.015), (0.015, 0.03), (0.03, 0.05), (0.05, 0.08), (0.08, 9)]
    for H in (48, 96):
        for split_name, split_fn in [("train", lambda t: t < SPLIT_T), ("test", lambda t: t >= SPLIT_T)]:
            per = defaultdict(list)
            for times, opens, closes in segs:
                for t in range(100, len(times) - H - 2, 4):  # stride 4 to limit overlap
                    if not split_fn(times[t]):
                        continue
                    for a in ASSETS:
                        r = retk(closes[a], t, 96)
                        f = fwd(opens[a], t, H)
                        if r is None or f is None:
                            continue
                        for lo, hi in edges:
                            if lo <= r < hi:
                                per[(a, lo, hi)].append(f)
            rows = []
            for a in ASSETS:
                for lo, hi in edges:
                    rows.append((f"{a} ret96 [{lo:+.3f},{hi:+.3f})", per[(a, lo, hi)]))
            show(rows, f"forward {H}-step oo return by ret96 bucket ({split_name})")


def study_leadership(segs):
    for K in (48, 96):
        for H in (48, 96):
            for split_name, split_fn in [("train", lambda t: t < SPLIT_T), ("test", lambda t: t >= SPLIT_T)]:
                lead, lag, mid, lead_broad, lead_nobroad = [], [], [], [], []
                for times, opens, closes in segs:
                    for t in range(100, len(times) - H - 2, 4):
                        if not split_fn(times[t]):
                            continue
                        rs = {a: retk(closes[a], t, K) for a in ASSETS}
                        if any(v is None for v in rs.values()):
                            continue
                        order = sorted(ASSETS, key=lambda a: rs[a], reverse=True)
                        fl = fwd(opens[order[0]], t, H)
                        fm = fwd(opens[order[1]], t, H)
                        fg = fwd(opens[order[2]], t, H)
                        if fl is None or fm is None or fg is None:
                            continue
                        lead.append(fl); mid.append(fm); lag.append(fg)
                        if all(v > 0.02 for v in rs.values()):
                            lead_broad.append(fl)
                        else:
                            lead_nobroad.append(fl)
                show([(f"leader ret{K} fwd{H}", lead), (f"mid ret{K} fwd{H}", mid),
                      (f"laggard ret{K} fwd{H}", lag),
                      (f"leader | all ret{K}>2%", lead_broad),
                      (f"leader | not broad", lead_nobroad)],
                     f"leadership K={K} H={H} ({split_name})")


def study_breadth(segs):
    for H in (48, 96):
        for split_name, split_fn in [("train", lambda t: t < SPLIT_T), ("test", lambda t: t >= SPLIT_T)]:
            groups = defaultdict(list)
            for times, opens, closes in segs:
                for t in range(100, len(times) - H - 2, 4):
                    if not split_fn(times[t]):
                        continue
                    rs = {a: retk(closes[a], t, 96) for a in ASSETS}
                    if any(v is None for v in rs.values()):
                        continue
                    nup = sum(1 for v in rs.values() if v > 0)
                    nstrong = sum(1 for v in rs.values() if v > 0.03)
                    ew = statistics.mean([fwd(opens[a], t, H) for a in ASSETS])
                    lead = max(ASSETS, key=lambda a: rs[a])
                    fl = fwd(opens[lead], t, H)
                    groups[f"EW nup={nup}"].append(ew)
                    groups[f"LEAD nup={nup}"].append(fl)
                    groups[f"EW nstrong={nstrong}"].append(ew)
                    groups[f"LEAD nstrong={nstrong}"].append(fl)
                    if min(rs.values()) > 0.05:
                        groups["LEAD min>5%"].append(fl)
                        groups["EW min>5%"].append(ew)
            show([(k, groups[k]) for k in sorted(groups)], f"breadth fwd{H} ({split_name})")


if __name__ == "__main__":
    segs = load_series()
    print("segments:", [(len(t), t[0], t[-1]) for t, _, _ in segs])
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("all", "next"):
        study_next_candle(segs)
    if which in ("all", "ret96"):
        study_ret96(segs)
    if which in ("all", "lead"):
        study_leadership(segs)
    if which in ("all", "breadth"):
        study_breadth(segs)
