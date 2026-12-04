#!/usr/bin/env python3
"""Staged coordinate search on train windows; test windows only for reporting."""
import math, os, statistics, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tune import load_windows, run_all, SPLIT_T
from strategy import DEFAULT_PARAMS

wins = load_windows()
train = [w for w in wins if w[0][0][1] < SPLIT_T]
test = [w for w in wins if w[0][0][1] >= SPLIT_T]


def obj2(res):
    s = sorted(r[0] for r in res)
    n = len(s)
    mean = statistics.mean(s)
    med = statistics.median(s)
    p25 = s[int(0.25 * n)]
    p75 = s[int(0.75 * n)]
    beat = sum(1 for x in s if x > 0.997) / n
    return 0.45 * mean + 0.25 * med + 0.2 * p25 + 0.1 * p75, (mean, med, p25, p75, beat)


def ev(params, ws=train):
    return obj2(run_all(ws, params))


DIMS = [
    ("ts_entry", [0.9, 1.1, 1.25, 1.45, 1.7, 2.0]),
    ("ret48_entry", [0.008, 0.014, 0.018, 0.025, 0.035, 0.05]),
    ("ret_window", [32, 48, 72, 96]),
    ("breadth_min", [1, 2, 3]),
    ("trend_size_base", [25, 40, 55]),
    ("trend_size_max", [50, 70, 90]),
    ("exposure_cap", [0.6, 0.85, 1.0]),
    ("stop_k", [4.0, 6.0, 8.0, 11.0]),
    ("stop_min", [0.01, 0.016, 0.024]),
    ("trend_time_exit", [64, 96, 120, 200]),
    ("dip_enabled", [True, False]),
    ("dip_ret48", [-0.025, -0.035, -0.05, -0.07]),
    ("dip_size", [20, 30, 45]),
    ("dip_target", [0.014, 0.022, 0.035]),
    ("dip_stop", [0.014, 0.02, 0.03]),
    ("brake_dd", [0.018, 0.025, 0.035, 0.05]),
    ("max_entries", [3, 5, 8]),
    ("warmup", [24, 40, 56]),
    ("ema_fast", [6, 8, 12]),
    ("ema_slow", [24, 32, 48]),
    ("pyramid", [True, False]),
    ("late_mult", [1.0, 1.4, 1.9]),
]

if __name__ == "__main__":
    cur = dict(DEFAULT_PARAMS)
    best, det = ev(cur)
    print(f"start obj2={best:.5f} mean={det[0]:.4f} med={det[1]:.4f} p25={det[2]:.4f} p75={det[3]:.4f} beat={det[4]:.1%}")
    for rnd in range(2):
        for name, vals in DIMS:
            for v in vals:
                if cur[name] == v:
                    continue
                cand = dict(cur)
                cand[name] = v
                o, d = ev(cand)
                if o > best + 1e-6:
                    print(f"r{rnd} {name}={v}: obj2={o:.5f} mean={d[0]:.4f} med={d[1]:.4f} p25={d[2]:.4f} p75={d[3]:.4f} beat={d[4]:.1%}")
                    cur, best, det = cand, o, d
        print(f"--- round {rnd} done obj2={best:.5f}")
    print("FINAL PARAMS:", cur)
    o, d = ev(cur, test)
    print(f"TEST obj2={o:.5f} mean={d[0]:.4f} med={d[1]:.4f} p25={d[2]:.4f} p75={d[3]:.4f} beat={d[4]:.1%}")
    import json
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "best_params.json"), "w") as f:
        json.dump(cur, f, indent=1)
