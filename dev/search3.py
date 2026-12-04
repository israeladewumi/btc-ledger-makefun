#!/usr/bin/env python3
"""Sweep extreme-trend tier variants under field-rank objective."""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tune import load_windows, run_all, SPLIT_T
from field import field_scores, rank_stats
from strategy import DEFAULT_PARAMS

wins = load_windows()
train = [w for w in wins if w[0][0][1] < SPLIT_T]
test = [w for w in wins if w[0][0][1] >= SPLIT_T]
ftr = field_scores(train)
fte = field_scores(test)


def objective(ours, field):
    r = rank_stats(ours, field)
    return 0.55 * r["first"] + 0.25 * r["top3"] + 0.2 * r["mean"], r


def ev(params, ws, field):
    return objective([r[0] for r in run_all(ws, params)], field)


def line(tag, params):
    o, r = ev(params, train, ftr)
    o2, r2 = ev(params, test, fte)
    print(f"{tag}: TR obj={o:.4f} 1st={r['first']:.1%} mean={r['mean']:.4f} med={r['med']:.4f} p10={r['p10']:.4f} p90={r['p90']:.4f} | "
          f"TE obj={o2:.4f} 1st={r2['first']:.1%} mean={r2['mean']:.4f} med={r2['med']:.4f} p10={r2['p10']:.4f} p90={r2['p90']:.4f}")
    return o


if __name__ == "__main__":
    base = dict(DEFAULT_PARAMS)
    line("tiered default", base)
    cands = []
    for a_ret in [0.035, 0.042, 0.05]:
        for a_size in [60, 75, 90]:
            cands.append((f"A ret={a_ret} size={a_size}", dict(base, tierA_ret=a_ret, tierA_size=a_size)))
    for name, over in [
        ("B loose", dict(tierB_ret=0.045)),
        ("B strict", dict(tierB_ret=0.07)),
        ("C loose", dict(tierC_ret=0.02, tierC_ts=0.55)),
        ("C off", dict(tierC_ret=9.9)),
        ("stop 3.2%", dict(stop_min=0.032, stop_k=9.0)),
        ("stop 1.6%", dict(stop_min=0.016, stop_k=5.0)),
        ("no-dip", dict(dip_enabled=False)),
        ("dip -4%", dict(dip_ret96=-0.04)),
        ("dip -6.5%", dict(dip_ret96=-0.065, dip_size=35)),
        ("breadth1", dict(breadth_min=1)),
        ("maxent2", dict(max_entries=2)),
        ("maxent4", dict(max_entries=4)),
        ("pyramid", dict(pyramid=True)),
        ("brake2%", dict(brake_dd=0.02)),
        ("time96", dict(trend_time_exit=96)),
    ]:
        cands.append((name, dict(base, **over)))
    results = []
    for name, v in cands:
        o = line(name, v)
        results.append((o, name, v))
    results.sort(key=lambda x: -x[0])
    print("BEST:", results[0][1])
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "best_params3.json"), "w") as f:
        json.dump(results[0][2], f, indent=1)
