#!/usr/bin/env python3
"""Field-rank simulation: how often does a candidate place 1st / top-3
against a plausible field {buyhold, house-momentum, naive-trend, cash+}?"""
import os, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tune import load_windows, run_all, SPLIT_T
from backtest import cash_plus_factory, momentum_factory, buyhold_factory
from engine import Engine, PBTC
from strategy import make_decide
import json

wins = load_windows()
train = [w for w in wins if w[0][0][1] < SPLIT_T]
test = [w for w in wins if w[0][0][1] >= SPLIT_T]


def scores_of(ws, fac):
    out = []
    for steps in ws:
        eng = Engine(steps)
        s, F, (n, d) = eng.run(fac())
        out.append(s / PBTC)
    return out


def field_scores(ws):
    return {
        "buyhold": scores_of(ws, buyhold_factory),
        "momentum": scores_of(ws, momentum_factory),
        "cash+": scores_of(ws, cash_plus_factory),
    }


def rank_stats(ours, field):
    n = len(ours)
    first = top3 = beat_bh = beat_cash = 0
    for i in range(n):
        rivals = [field[k][i] for k in field]
        rank = 1 + sum(1 for r in rivals if r > ours[i])
        if rank == 1:
            first += 1
        if rank <= 3:
            top3 += 1
        if ours[i] > field["buyhold"][i]:
            beat_bh += 1
        if ours[i] > field["cash+"][i]:
            beat_cash += 1
    s = sorted(ours)
    return dict(first=first / n, top3=top3 / n, beat_bh=beat_bh / n, beat_cash=beat_cash / n,
                mean=statistics.mean(s), med=statistics.median(s), p10=s[int(0.1 * n)], p90=s[int(0.9 * n)])


def show(name, ours, field):
    r = rank_stats(ours, field)
    print(f"{name}: 1st={r['first']:.1%} top3={r['top3']:.1%} beatBH={r['beat_bh']:.1%} beatCash={r['beat_cash']:.1%} "
          f"mean={r['mean']:.4f} med={r['med']:.4f} p10={r['p10']:.4f} p90={r['p90']:.4f}")
    return r


if __name__ == "__main__":
    print("computing field (train)...")
    ftr = field_scores(train)
    print("computing field (test)...")
    fte = field_scores(test)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "best_params.json")) as f:
        best = json.load(f)
    cands = {
        "cash+": None,
        "search-best(near-cash)": best,
        "v3-default": {},
        "trend-loose": dict(ts_entry=1.1, ret_window=96, ret48_entry=0.025, trend_size_base=55,
                            trend_size_max=90, exposure_cap=0.95, dip_enabled=False, stop_k=8.0, stop_min=0.02),
        "trend-mid": dict(ts_entry=1.35, ret_window=96, ret48_entry=0.02, trend_size_base=50,
                          trend_size_max=85, exposure_cap=0.9, dip_enabled=False, stop_k=7.0, stop_min=0.018),
        "trend-mid+dipstrict": dict(ts_entry=1.35, ret_window=96, ret48_entry=0.02, trend_size_base=50,
                                     trend_size_max=85, exposure_cap=0.9, dip_enabled=True, dip_ret48=-0.05,
                                     dip_size=25, stop_k=7.0, stop_min=0.018),
    }
    for name, params in cands.items():
        if params is None:
            ours_tr, ours_te = ftr["cash+"], fte["cash+"]
        else:
            ours_tr = [r[0] for r in run_all(train, params)]
            ours_te = [r[0] for r in run_all(test, params)]
        print(f"== {name}")
        show("  train", ours_tr, ftr)
        show("  test ", ours_te, fte)
