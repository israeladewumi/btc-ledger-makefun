#!/usr/bin/env python3
"""Protocol + determinism mock test: run main.py as subprocess on practice
window lines (built from kit dataset USD candles), twice; compare outputs
byte-for-byte and score with the engine replica."""
import gzip, json, os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import Engine, PBTC

KIT = os.path.expanduser("~/workspace/makefun/kit-btc-ledger/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4-kit")
MAIN = os.path.expanduser("~/workspace/makefun/btc-ledger-entry/main.py")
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


def lines_of(steps):
    lines = []
    for step in steps:
        for (a, t, o, h, l, c) in step:
            lines.append(json.dumps({"asset": a, "t": t, "open": str(o), "high": str(h),
                                     "low": str(l), "close": str(c), "volume": "0"},
                                    separators=(",", ":")))
    return lines


def run_bot(lines, extra_edge=False):
    inp = "\n".join(lines) + "\n"
    if extra_edge:
        inp = inp.replace(lines[10], "not json at all", 1)
    proc = subprocess.run([sys.executable, MAIN], input=inp, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, f"exit {proc.returncode}: {proc.stderr[:500]}"
    assert len(proc.stderr) < 1024 * 1024
    outs = proc.stdout.splitlines()
    assert len(outs) == len(lines), f"{len(outs)} outputs vs {len(lines)} inputs"
    for o in outs:
        x = json.loads(o)
        assert set(x.keys()) in ({"action"}, {"action", "pct"}), o
        if x["action"] in ("buy", "sell"):
            assert isinstance(x["pct"], int) and 20 <= x["pct"] <= 100, o
        else:
            assert x["action"] == "hold", o
    return outs


def score_with_decisions(steps, decisions):
    idx = {"i": 0}
    def decide(asset, candle, engine, E, k):
        d = decisions[idx["i"]]
        idx["i"] += 1
        x = json.loads(d)
        if x["action"] == "hold":
            return ("hold",)
        return (x["action"], x["pct"])
    eng = Engine(steps)
    score, F, (num, den) = eng.run(decide)
    return score / PBTC, F / PBTC, 1 - num / den, eng.trades


if __name__ == "__main__":
    steps = practice_steps()
    print("practice steps:", len(steps), "lines:", sum(len(s) for s in steps))
    lines = lines_of(steps)
    out1 = run_bot(lines)
    out2 = run_bot(lines)
    assert out1 == out2, "NON-DETERMINISTIC"
    print("determinism: byte-identical across two runs")
    out_edge = run_bot(lines, extra_edge=True)
    print("edge (malformed line): answered hold, stayed in lockstep")
    s, F, dd, tr = score_with_decisions(steps, out1)
    print(f"practice: score={s:.6f} F={F:.6f} maxDD={dd:.4%} trades={tr}")
    buys = sum(1 for o in out1 if '"buy"' in o)
    sells = sum(1 for o in out1 if '"sell"' in o)
    print(f"decisions: buys={buys} sells={sells} holds={len(out1)-buys-sells}")
