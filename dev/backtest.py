#!/usr/bin/env python3
"""Walk-forward backtest over disjoint + overlapping 288-step windows."""
import pickle, os, sys, math, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import Engine, PBTC
from strategy import make_decide, Bot

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
W = 288


def load_windows(mode="disjoint", stride=96):
    with open(os.path.join(DATA, "steps.pkl"), "rb") as f:
        segs = pickle.load(f)
    wins = []
    for seg in segs:
        if mode == "disjoint":
            for i in range(0, len(seg) - W + 1, W):
                wins.append(seg[i:i + W])
        else:
            for i in range(0, len(seg) - W + 1, stride):
                wins.append(seg[i:i + W])
    return wins


def run_window(steps, decide_factory):
    eng = Engine(steps)
    decide = decide_factory()
    score, F, (num, den) = eng.run(decide)
    dd = 1 - num / den
    return dict(score=score / PBTC, F=F / PBTC, dd=dd, trades=eng.trades,
                t0=steps[0][0][1])


def summarize(results, label):
    scores = sorted(r["score"] for r in results)
    n = len(scores)
    def q(p):
        return scores[min(n - 1, max(0, int(p * n)))]
    med = statistics.median(scores)
    mean = statistics.mean(scores)
    beat_cash = sum(1 for s in scores if s > 0.998) / n
    above1 = sum(1 for s in scores if s > 1.0) / n
    med_dd = statistics.median([r["dd"] for r in results])
    med_tr = statistics.median([r["trades"] for r in results])
    med_f = statistics.median([r["F"] for r in results])
    worst = scores[:5]
    print(f"{label}: n={n} median={med:.4f} mean={mean:.4f} p10={q(0.10):.4f} p25={q(0.25):.4f} "
          f"p75={q(0.75):.4f} beatCash={beat_cash:.2%} >1={above1:.2%} medF={med_f:.4f} medDD={med_dd:.2%} medTrades={med_tr}")
    print(f"   worst5={[round(x,4) for x in worst]} best5={[round(x,4) for x in scores[-5:]]}")
    return dict(median=med, mean=mean, p10=q(0.10), p25=q(0.25), beat=beat_cash, above1=above1)


# ---- baselines ----
def cash_plus_factory():
    state = {"done": 0}
    def decide(asset, candle, engine, E, k):
        # buy 20% ETH at step 5, sell at step 7 (fills 6 and 8)
        if asset == "ETH" and k == 5:
            return ("buy", 20)
        if asset == "ETH" and k == 7:
            return ("sell", 100)
        return ("hold",)
    return decide


def momentum_factory():
    held = {}
    pend = {}
    def decide(asset, candle, engine, E, k):
        a, t, o, h, l, c = candle
        if asset in pend:
            held[asset] = pend.pop(asset) == "buy"
        if c > o and not held.get(asset):
            pend[asset] = "buy"
            return ("buy", 20)
        if c < o and held.get(asset):
            pend[asset] = "sell"
            return ("sell", 100)
        return ("hold",)
    return decide


def buyhold_factory():
    def decide(asset, candle, engine, E, k):
        if k == 0:
            return ("buy", 33)
        return ("hold",)
    return decide


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "disjoint"
    wins = load_windows(mode)
    print(f"windows ({mode}): {len(wins)}")
    for name, fac in [("cash+", cash_plus_factory), ("momentum-house", momentum_factory),
                      ("buyhold-33x3", buyhold_factory)]:
        res = [run_window(w, fac) for w in wins]
        summarize(res, name)
    res = [run_window(w, lambda: make_decide()) for w in wins]
    summarize(res, "strategy-default")
