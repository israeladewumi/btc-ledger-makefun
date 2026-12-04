#!/usr/bin/env python3
"""Parameter search with robust objective + split-sample validation.

Train: windows starting before 2026-01-01. Test: 2026 windows (never tuned on).
Objective (robust): 0.4*median + 0.3*p25 + 0.3*mean of log(score), reported
with beat-cash rate. Cash+ reference score ~0.997.
"""
import itertools, math, os, pickle, statistics, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import Engine, PBTC
from strategy import make_decide

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
W = 288
SPLIT_T = 1767225600000  # 2026-01-01T00:00:00Z


def load_windows():
    with open(os.path.join(DATA, "steps.pkl"), "rb") as f:
        segs = pickle.load(f)
    wins = []
    for seg in segs:
        for i in range(0, len(seg) - W + 1, W):
            wins.append(seg[i:i + W])
    return wins


def run_all(wins, params):
    out = []
    for steps in wins:
        eng = Engine(steps)
        score, F, (num, den) = eng.run(make_decide(params))
        out.append((score / PBTC, F / PBTC, 1 - num / den, eng.trades, steps[0][0][1]))
    return out


def metrics(res):
    s = sorted(r[0] for r in res)
    n = len(s)
    med = statistics.median(s)
    p25 = s[int(0.25 * n)]
    p10 = s[int(0.10 * n)]
    meanlog = statistics.mean(math.log(max(x, 1e-9)) for x in s)
    obj = 0.4 * med + 0.3 * p25 + 0.3 * math.exp(meanlog)
    beat = sum(1 for x in s if x > 0.997) / n
    meddd = statistics.median([r[2] for r in res])
    medtr = statistics.median([r[3] for r in res])
    return dict(obj=obj, med=med, p25=p25, p10=p10, mean=statistics.mean(s),
                beat=beat, meddd=meddd, medtr=medtr)


def fmt(m):
    return (f"obj={m['obj']:.4f} med={m['med']:.4f} p25={m['p25']:.4f} p10={m['p10']:.4f} "
            f"mean={m['mean']:.4f} beatCash={m['beat']:.1%} medDD={m['meddd']:.2%} medTr={m['medtr']}")


if __name__ == "__main__":
    wins = load_windows()
    train = [w for w in wins if w[0][0][1] < SPLIT_T]
    test = [w for w in wins if w[0][0][1] >= SPLIT_T]
    print(f"train windows={len(train)} test windows={len(test)}")
    t0 = time.time()
    base = run_all(train, None)
    print("default train:", fmt(metrics(base)), f"({time.time()-t0:.1f}s)")
    print("default test: ", fmt(metrics(run_all(test, None))))
