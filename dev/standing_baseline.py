#!/usr/bin/env python3
"""Exact standing (v2) scores per fold + practice + practice segments."""
import csv
import os
import statistics
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from data import disjoint_windows, folds_of, practice_steps
from engine import run_window
from reference_bots import BotV2, make_decide

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results")


def iso(t):
    return datetime.fromtimestamp(t / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    wins = disjoint_windows()
    folds = folds_of(wins, 6)
    rows = []
    for fi, fo in enumerate(folds):
        for w in fo:
            r = run_window(w, make_decide(BotV2()))
            rows.append(dict(fold=fi, start=iso(w[0][0][1]), score=r["score"],
                             final=r["F"], dd=r["dd"], trades=r["trades"]))
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "standing-per-window.csv"), "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["fold", "start", "score", "final", "dd", "trades"])
        wr.writeheader()
        wr.writerows(rows)
    for fi in range(6):
        fr = [r for r in rows if r["fold"] == fi]
        print(f"fold {fi} n={len(fr)} mean={statistics.mean(r['score'] for r in fr):.6f} "
              f"med={statistics.median(r['score'] for r in fr):.6f} "
              f"meanF={statistics.mean(r['final'] for r in fr):.6f} "
              f"medDD={statistics.median(r['dd'] for r in fr)*100:.3f}% "
              f"worstDD={max(r['dd'] for r in fr)*100:.2f}% "
              f"medTr={statistics.median(r['trades'] for r in fr)}")
    tune = [r for r in rows if r["fold"] < 4]
    held = [r for r in rows if r["fold"] >= 4]
    for name, rr in (("tune0-3", tune), ("held4-5", held), ("all", rows)):
        print(f"{name} n={len(rr)} mean={statistics.mean(r['score'] for r in rr):.6f} "
              f"med={statistics.median(r['score'] for r in rr):.6f}")
    psteps = practice_steps()
    pr = run_window(psteps, make_decide(BotV2()))
    print(f"practice score={pr['score']:.6f} final={pr['F']:.6f} dd={pr['dd']*100:.4f}% trades={pr['trades']}")
    # practice 4 sequential segments: standalone restarts (diagnostic only;
    # step-gated bots behave differently at 72 steps, reported as such)
    for i in range(4):
        seg = psteps[i * 72:(i + 1) * 72]
        r = run_window(seg, make_decide(BotV2()))
        print(f"practice seg{i+1} steps {i*72}-{(i+1)*72-1}: score={r['score']:.6f} "
              f"final={r['F']:.6f} dd={r['dd']*100:.3f}% trades={r['trades']}")


if __name__ == "__main__":
    main()
