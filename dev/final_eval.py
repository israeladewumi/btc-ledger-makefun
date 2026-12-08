#!/usr/bin/env python3
"""Exact final evaluation: standing v2 vs v4 candidate.

Per-fold table (score, final BTC, drawdown, trades) over 6 chronological
folds of 356 disjoint 288-step windows; tune folds 0-3, held-out 4-5.
Practice window exact score + 4 sequential segment attribution from the
continuous run (equity at segment boundaries, trades per segment).
Swap gate: challenger beats standing on full practice (dev) window AND
on held-out folds (mean and median), with per-fold drawdown reported.
"""
import csv
import json
import os
import statistics
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from data import disjoint_windows, folds_of, practice_steps
from engine import PBTC, run_window
from reference_bots import BotV2, make_decide
from sim import ExactCoreBot

RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results")


def iso(t):
    return datetime.fromtimestamp(t / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_v4(steps, params):
    bot = ExactCoreBot(params)

    def decide(asset, candle, engine, e, k):
        a, t, o, h, l, c = candle
        return bot.on_line(a, t, o, h, l, c)

    r = run_window(steps, decide)
    r["entries"] = bot.core.entries
    r["fills"] = [(s, a, sd, kd) for (s, a, sd, kd, *_) in bot.fill_log]
    return r


def summarise(rows, key):
    sc = [r[key]["score"] for r in rows]
    return dict(mean=statistics.mean(sc), med=statistics.median(sc),
                meanF=statistics.mean(r[key]["F"] for r in rows),
                medDD=statistics.median(r[key]["dd"] for r in rows),
                worstDD=max(r[key]["dd"] for r in rows),
                medTr=statistics.median(r[key]["trades"] for r in rows))


def main(params, label="v4"):
    wins = disjoint_windows()
    folds = folds_of(wins, 6)
    rows = []
    for fi, fo in enumerate(folds):
        for w in fo:
            v2 = run_window(w, make_decide(BotV2()))
            v4 = run_v4(w, params)
            rows.append(dict(fold=fi, start=iso(w[0][0][1]), v2=v2, v4=v4))
    print(f"=== {label} exact walk-forward ===")
    print(f"{'fold':<6}{'n':>4} {'v2 mean':>10} {'v4 mean':>10} {'diff':>10} "
          f"{'v4 med':>10} {'v4 meanF':>10} {'v4 medDD':>10} {'v4 wstDD':>10} {'v4 medTr':>9}")
    fold_stats = {}
    for fi in range(6):
        fr = [r for r in rows if r["fold"] == fi]
        s2, s4 = summarise(fr, "v2"), summarise(fr, "v4")
        fold_stats[fi] = (s2, s4)
        print(f"{fi:<6}{len(fr):>4} {s2['mean']:>10.6f} {s4['mean']:>10.6f} "
              f"{s4['mean']-s2['mean']:>+10.6f} {s4['med']:>10.6f} {s4['meanF']:>10.6f} "
              f"{s4['medDD']*100:>9.3f}% {s4['worstDD']*100:>9.2f}% {s4['medTr']:>9}")
    for name, sel in (("tune 0-3", [r for r in rows if r["fold"] < 4]),
                      ("held 4-5", [r for r in rows if r["fold"] >= 4]),
                      ("all", rows)):
        s2, s4 = summarise(sel, "v2"), summarise(sel, "v4")
        diffs = [r["v4"]["score"] - r["v2"]["score"] for r in sel]
        print(f"{name}: v2 mean={s2['mean']:.6f} v4 mean={s4['mean']:.6f} "
              f"diff={s4['mean']-s2['mean']:+.6f} | v2 med={s2['med']:.6f} v4 med={s4['med']:.6f} "
              f"| win={sum(1 for d in diffs if d>0)/len(diffs):.3f} ties={sum(1 for d in diffs if d==0)} "
              f"| v4 worstDD={s4['worstDD']*100:.2f}% P>1.02={sum(1 for r in sel if r['v4']['score']>1.02)/len(sel):.3f} "
              f"P>1.05={sum(1 for r in sel if r['v4']['score']>1.05)/len(sel):.3f}")
    psteps = practice_steps()
    pv2 = run_window(psteps, make_decide(BotV2()))
    pv4 = run_v4(psteps, params)
    print(f"practice: v2 score={pv2['score_pbtc']} F={pv2['F_pbtc']} dd={pv2['dd']*100:.4f}% tr={pv2['trades']}")
    print(f"practice: v4 score={pv4['score_pbtc']} F={pv4['F_pbtc']} dd={pv4['dd']*100:.4f}% tr={pv4['trades']} "
          f"entries={pv4['entries']} fills={pv4['fills']}")
    # continuous segment attribution from engine curves
    for nm, rr in (("v2", pv2), ("v4", pv4)):
        curve = rr["engine"].curve
        seg_eq = [curve[min(i * 72, len(curve) - 1)] / PBTC for i in range(5)]
        print(f"practice {nm} equity at steps 0/72/144/216/288: " +
              " ".join(f"{x:.6f}" for x in seg_eq))
    out = os.path.join(RESULTS, f"final-eval-{label}.csv")
    with open(out, "w", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["fold", "start", "v2_score", "v2_final", "v2_dd", "v2_trades",
                     "v4_score", "v4_final", "v4_dd", "v4_trades", "diff"])
        for r in rows:
            wr.writerow([r["fold"], r["start"], r["v2"]["score"], r["v2"]["F"],
                         r["v2"]["dd"], r["v2"]["trades"], r["v4"]["score"],
                         r["v4"]["F"], r["v4"]["dd"], r["v4"]["trades"],
                         r["v4"]["score"] - r["v2"]["score"]])
    held = [r for r in rows if r["fold"] >= 4]
    gate_dev = pv4["score_pbtc"] > pv2["score_pbtc"]
    gate_held_mean = statistics.mean(r["v4"]["score"] for r in held) > statistics.mean(r["v2"]["score"] for r in held)
    gate_held_med = statistics.median(r["v4"]["score"] for r in held) >= statistics.median(r["v2"]["score"] for r in held)
    print(f"SWAP GATE: dev {'PASS' if gate_dev else 'FAIL'} | held-out mean {'PASS' if gate_held_mean else 'FAIL'} "
          f"| held-out median {'PASS' if gate_held_med else 'FAIL'}")
    return rows, pv2, pv4


if __name__ == "__main__":
    # Self-contained: base parameters live in this dev/ directory
    # (dev/final_params.py), already first on sys.path above.
    from final_params import FINAL_PARAMS
    params = dict(FINAL_PARAMS)
    if len(sys.argv) > 1:
        with open(sys.argv[1]) as f:
            params.update(json.load(f))
    main(params, label=sys.argv[2] if len(sys.argv) > 2 else "v4")
