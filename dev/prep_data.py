#!/usr/bin/env python3
"""Build BTC-quoted 15m steps from Binance USDT klines, exactly as make.fun's
btcQuotedCandle: o=floor(oa*1e12/obtc), c=floor(ca*1e12/cbtc),
h=max(o,c,floor(ha*1e12/lbtc)), l=min(o,c,floor(la*1e12/hbtc))."""
import json, os, pickle

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
ASSETS = ["ETH", "SOL", "RAY"]
PBTC = 10**12


def load_usd(sym):
    with open(os.path.join(DATA, f"{sym}USDT.json")) as f:
        rows = json.load(f)
    out = {}
    for r in rows:
        t_open = r[0]
        # scale prices x1e8 to int
        o = int(round(float(r[1]) * 1e8)); h = int(round(float(r[2]) * 1e8))
        l = int(round(float(r[3]) * 1e8)); c = int(round(float(r[4]) * 1e8))
        out[t_open + 900000] = (o, h, l, c)
    return out


def build_steps():
    btc = load_usd("BTC")
    series = {a: load_usd(a) for a in ASSETS}
    times = sorted(set(btc.keys()) & set(series["ETH"].keys()) & set(series["SOL"].keys()) & set(series["RAY"].keys()))
    # require contiguous 15m grid; split into segments
    steps_all = []
    seg = []
    prev = None
    for t in times:
        if prev is not None and t != prev + 900000:
            if len(seg) >= 288:
                steps_all.append(seg)
            seg = []
        bo, bh, bl, bc = btc[t]
        step = []
        for a in ASSETS:
            ao, ah, al, ac = series[a][t]
            o = ao * PBTC // bo
            c = ac * PBTC // bc
            h = max(o, c, ah * PBTC // bl)
            l = min(o, c, al * PBTC // bh)
            step.append((a, t, o, h, l, c))
        seg.append(step)
        prev = t
    if len(seg) >= 288:
        steps_all.append(seg)
    return steps_all


if __name__ == "__main__":
    segs = build_steps()
    print("segments:", [(len(s), s[0][0][1], s[-1][0][1]) for s in segs])
    total = sum(len(s) for s in segs)
    print("total steps:", total, "disjoint 288 windows:", total // 288)
    with open(os.path.join(DATA, "steps.pkl"), "wb") as f:
        pickle.dump(segs, f)
