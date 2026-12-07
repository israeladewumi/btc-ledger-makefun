#!/usr/bin/env python3
"""Grid search on tune folds (0-3) with held-out + dev reporting.
Standing results cached once. Objective: paired meanDiff on tune, with
win-rate and held-out checks printed for every candidate."""
import itertools, json, os, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from walkforward import load_windows, run_window, standing_decide, folds_of
import challenger
from devwindow import practice_steps

WINS = load_windows()
FOLDS = folds_of(WINS)
TUNE = [w for f in FOLDS[:4] for w in f]
HELD = [w for f in FOLDS[4:] for w in f]
DEV = practice_steps()
STAND_TUNE = [run_window(w, standing_decide()) for w in TUNE]
STAND_HELD = [run_window(w, standing_decide()) for w in HELD]
STAND_DEV = run_window(DEV, standing_decide())
print(f"standing dev score={STAND_DEV['score_pbtc']}")


def eval_params(params, wins, stand):
    diffs = []
    cs = []
    for w, s in zip(wins, stand):
        c = run_window(w, challenger.make_decide(params))
        cs.append(c["score"])
        diffs.append(c["score"] - s["score"])
    win = sum(1 for d in diffs if d > 0) / len(diffs)
    return dict(win=win, mean_diff=statistics.mean(diffs), med_diff=statistics.median(diffs),
                c_mean=statistics.mean(cs), c_med=statistics.median(cs), worst=min(cs))


def report(params, label):
    t = eval_params(params, TUNE, STAND_TUNE)
    h = eval_params(params, HELD, STAND_HELD)
    d = run_window(DEV, challenger.make_decide(params))
    dev_ok = d["score_pbtc"] > STAND_DEV["score_pbtc"]
    print(f"{label:70s} TUNE win={t['win']:.1%} md={t['mean_diff']:+.4f} | HELD win={h['win']:.1%} md={h['mean_diff']:+.4f} "
          f"cMean={h['c_mean']:.4f} worst={h['worst']:.4f} | DEV {d['score_pbtc']} {'OK' if dev_ok else 'FAIL'} tr={d['trades']}")
    return t, h, d


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "fb"
    if mode == "fb":
        base = dict(tr_enabled=False, dip_enabled=False)
        for dip, hold, fmode, step in itertools.product(
                [0.0, -0.001, -0.002], [1, 2], ["quiet-dip", "dipper-quiet"], [40, 60, 100]):
            p = dict(base, fb_dip=dip, fb_hold=hold, fb_mode=fmode, fb_step=step)
            report(p, f"fb dip={dip} hold={hold} mode={fmode} step={step}")
    elif mode == "trend":
        fb = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
        base = dict(dip_enabled=False)
        base.update(fb)
        for r48, ts, size, smin in itertools.product(
                [0.025, 0.03, 0.04], [0.7, 0.9, 1.1], [30, 50], [0.010, 0.015]):
            p = dict(base, tr_ret48_eth=r48, tr_ret48_sol=r48 + 0.015, tr_ts=ts,
                     tr_size=size, tr_stop_min=smin)
            report(p, f"tr r48={r48} ts={ts} size={size} smin={smin}")
    elif mode == "one":
        p = json.loads(sys.argv[2])
        report(p, "one")
