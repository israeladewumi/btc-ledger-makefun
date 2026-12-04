#!/usr/bin/env python3
"""Sweep rare-big-bet variants under field-rank objective (train), report test."""
import os, statistics, sys, itertools, json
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
    # prize-weighted: 1st pays $30, top3 pays; mean breaks ties; p10 floor guard
    return 0.55 * r["first"] + 0.25 * r["top3"] + 0.2 * r["mean"], r


def ev(params, ws, field):
    ours = [r[0] for r in run_all(ws, params)]
    return objective(ours, field)


def show(tag, params):
    o, r = ev(params, train, ftr)
    o2, r2 = ev(params, test, fte)
    print(f"{tag}: TRAIN obj={o:.4f} 1st={r['first']:.1%} top3={r['top3']:.1%} mean={r['mean']:.4f} med={r['med']:.4f} p10={r['p10']:.4f} p90={r['p90']:.4f}")
    print(f"{' ' * len(tag)}  TEST  obj={o2:.4f} 1st={r2['first']:.1%} top3={r2['top3']:.1%} mean={r2['mean']:.4f} med={r2['med']:.4f} p10={r2['p10']:.4f} p90={r2['p90']:.4f}")
    return o


if __name__ == "__main__":
    base = dict(DEFAULT_PARAMS)
    show("rare-big-bet default", base)
    variants = []
    for ts1 in [1.3, 1.6, 1.9]:
        for ret1 in [0.02, 0.028, 0.04]:
            v = dict(base, ts_entry=ts1, ret48_entry=ret1)
            variants.append((f"ts1={ts1} ret1={ret1}", v))
    results = []
    for name, v in variants:
        o, r = ev(v, train, ftr)
        results.append((o, name, v))
        print(f"{name}: obj={o:.4f} 1st={r['first']:.1%} mean={r['mean']:.4f} p10={r['p10']:.4f} p90={r['p90']:.4f}")
    results.sort(key=lambda x: -x[0])
    print("best tier1:", results[0][1])
    cur = results[0][2]
    # sweep size/stop/dip around best tier1
    for name, over in [
        ("size90", dict(trend_size_base=85, trend_size_max=100)),
        ("size55", dict(trend_size_base=55, trend_size_max=70)),
        ("stop-wide", dict(stop_k=9.0, stop_min=0.03, stop_max=0.06)),
        ("stop-tight", dict(stop_k=5.0, stop_min=0.016, stop_max=0.035)),
        ("no-tier2", dict(ts_entry2=99.0)),
        ("tier2-loose", dict(ts_entry2=0.9, ret_entry2=0.012, trend_size2=45)),
        ("no-dip", dict(dip_enabled=False)),
        ("dip-4pct", dict(dip_ret48=-0.04)),
        ("dip-6pct", dict(dip_ret48=-0.06, dip_size=50)),
        ("maxent5", dict(max_entries=5)),
        ("brake2pct", dict(brake_dd=0.02)),
        ("pyramid", dict(pyramid=True)),
    ]:
        v = dict(cur, **over)
        o, r = ev(v, train, ftr)
        print(f"{name}: obj={o:.4f} 1st={r['first']:.1%} mean={r['mean']:.4f} p10={r['p10']:.4f} p90={r['p90']:.4f}")
        results.append((o, name, v))
    results.sort(key=lambda x: -x[0])
    print("BEST:", results[0][1])
    show("BEST", results[0][2])
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "best_params2.json"), "w") as f:
        json.dump(results[0][2], f, indent=1)
