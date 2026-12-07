#!/usr/bin/env python3
"""Analyse the dev (practice) window: per-asset paths, buy-hold scores,
standing-entry reproduction, and what the 1.43 leaderboard plateau implies."""
import gzip, json, math, os, statistics, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import Engine, PBTC

KIT = os.path.expanduser("~/workspace/makefun/kit-btc-ledger/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-kit")
ASSETS = ["ETH", "SOL", "RAY"]


def load_usd(name):
    out = {}
    with gzip.open(os.path.join(KIT, "dataset", "candles", f"{name}.ndjson.gz"), "rt") as f:
        for line in f:
            x = json.loads(line)
            out[x["t"]] = (int(x["o"]), int(x["h"]), int(x["l"]), int(x["c"]))
    return out


def practice_steps():
    btc = load_usd("BTC")
    series = {a: load_usd(a) for a in ASSETS}
    steps = []
    for t in sorted(btc.keys()):
        bo, bh, bl, bc = btc[t]
        step = []
        for a in ASSETS:
            if t not in series[a]:
                continue
            ao, ah, al, ac = series[a][t]
            o = ao * PBTC // bo
            c = ac * PBTC // bc
            h = max(o, c, ah * PBTC // bl)
            l = min(o, c, al * PBTC // bh)
            step.append((a, t, o, h, l, c))
        steps.append(step)
    return steps


def run(steps, decide):
    eng = Engine(steps)
    score, F, (num, den) = eng.run(decide)
    return score, F, 1 - num / den, eng.trades


def buyhold(asset, pct=100):
    def decide(a, candle, engine, E, k):
        if a == asset and k == 0:
            return ("buy", pct)
        return ("hold",)
    return decide


def buyhold_all(pct=33):
    def decide(a, candle, engine, E, k):
        if k == 0:
            return ("buy", pct)
        return ("hold",)
    return decide


def cash_plus():
    def decide(a, candle, engine, E, k):
        if a == "ETH" and k == 5:
            return ("buy", 20)
        if a == "ETH" and k == 7:
            return ("sell", 100)
        return ("hold",)
    return decide


if __name__ == "__main__":
    steps = practice_steps()
    print("steps:", len(steps))
    closes = {a: [] for a in ASSETS}
    opens = {a: [] for a in ASSETS}
    for step in steps:
        for (a, t, o, h, l, c) in step:
            closes[a].append(c)
            opens[a].append(o)
    for a in ASSETS:
        c0, cN = closes[a][0], closes[a][-1]
        print(f"{a}: first close={c0} last close={cN} ratio={cN/c0:.4f} "
              f"max/min close={max(closes[a])/min(closes[a]):.4f} "
              f"min-to-max later={max(closes[a][closes[a].index(min(closes[a])):])/min(closes[a]):.4f}")
        rets = [math.log(closes[a][i]/closes[a][i-1]) for i in range(1, len(closes[a]))]
        print(f"   15m ret sd={statistics.pstdev(rets):.4%} max1={max(rets):.2%} min1={min(rets):.2%} "
              f"sum|ret|={sum(abs(r) for r in rets):.3f}")
        # best single round trip (buy at open i+1 after decision i, sell open j+1) ignoring fees, 100%
        best = (0, None)
        for i in range(len(opens[a]) - 1):
            for j in range(i + 1, len(opens[a]) - 1):
                r = opens[a][j + 1] / opens[a][i + 1]
                if r > best[0]:
                    best = (r, (i, j))
        print(f"   best single 100% round trip (gross): {best[0]:.4f} buy-decide-step={best[1][0]} sell-decide-step={best[1][1]}")
    for name, dec in [("cash+ ETH k5", cash_plus()),
                      ("buyhold ETH 100", buyhold("ETH")),
                      ("buyhold SOL 100", buyhold("SOL")),
                      ("buyhold RAY 100", buyhold("RAY")),
                      ("buyhold 33x3", buyhold_all())]:
        s, F, dd, tr = run(steps, dec)
        print(f"{name}: score={s} ({s/PBTC:.6f}) F={F/PBTC:.6f} dd={dd:.4%} trades={tr}")
    # standing entry via subprocess (exact shipped artifact)
    lines = []
    for step in steps:
        for (a, t, o, h, l, c) in step:
            lines.append(json.dumps({"asset": a, "t": t, "open": str(o), "high": str(h),
                                     "low": str(l), "close": str(c), "volume": "0"},
                                    separators=(",", ":")))
    main = os.path.expanduser("~/workspace/makefun/btc-ledger-entry/main.py")
    proc = subprocess.run([sys.executable, main], input="\n".join(lines) + "\n",
                          capture_output=True, text=True, timeout=120)
    outs = proc.stdout.splitlines()
    print("standing outputs:", len(outs), "rc:", proc.returncode)
    idx = {"i": 0}
    def dec2(a, candle, engine, E, k):
        x = json.loads(outs[idx["i"]]); idx["i"] += 1
        return ("hold",) if x["action"] == "hold" else (x["action"], x["pct"])
    s, F, dd, tr = run(steps, dec2)
    print(f"standing main.py: score={s} ({s/PBTC:.6f}) F={F/PBTC:.6f} dd={dd:.4%} trades={tr}")
    print("leaderboard standing: score=997804706972 F=998901750410 dd_ppm=1098 trades=2")
    print("leaderboard top1: score=1429528558583 F=1437163458941 dd_ppm=5312 trades=49")
