#!/usr/bin/env python3
"""Protocol + determinism + parity mock test for challenger main.py.

- Runs main.py as subprocess on practice-window lines twice (byte-identical).
- Scores decisions with the engine replica (must equal research Bot score).
- Malformed line stays in lockstep.
- Missing-candle scenario: drop the candle after the fallback buy decision;
  the bot must retry and still finish with >= 1 filled trade.
- Truncated stream exits cleanly.
"""
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import Engine, PBTC
from devwindow import practice_steps
import challenger

MAIN = os.path.expanduser("~/workspace/makefun/btc-ledger-challenger/main.py")
W = dict(fb_dip=-0.002, fb_hold=2, fb_mode="quiet-dip", fb_step=100, dip_enabled=False,
         tr_ret48_eth=0.04, tr_ret48_sol=9.9, tr_ts=0.9, tr_size=20, tr_stop_min=0.010,
         tr_stop_k=4.0, tr_time_exit=72, tr_breadth_min=3, tr_pyramid=True, tr_last_step=245)


def lines_of(steps):
    lines = []
    for step in steps:
        for (a, t, o, h, l, c) in step:
            lines.append(json.dumps({"asset": a, "t": t, "open": str(o), "high": str(h),
                                     "low": str(l), "close": str(c), "volume": "0"},
                                    separators=(",", ":")))
    return lines


def run_bot(lines, timeout=120):
    inp = "\n".join(lines) + "\n"
    t0 = time.time()
    proc = subprocess.run([sys.executable, MAIN], input=inp, capture_output=True, text=True, timeout=timeout)
    dt = time.time() - t0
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
    return outs, dt


def score_with_decisions(steps, decisions):
    idx = {"i": 0}
    def decide(asset, candle, engine, E, k):
        d = decisions[idx["i"]]
        idx["i"] += 1
        x = json.loads(d)
        return ("hold",) if x["action"] == "hold" else (x["action"], x["pct"])
    eng = Engine(steps)
    score, F, (num, den) = eng.run(decide)
    return score, F, 1 - num / den, eng.trades, eng


if __name__ == "__main__":
    steps = practice_steps()
    lines = lines_of(steps)
    print("practice steps:", len(steps), "lines:", len(lines))
    out1, dt = run_bot(lines)
    out2, _ = run_bot(lines)
    assert out1 == out2, "NON-DETERMINISTIC"
    print(f"determinism: byte-identical across two runs (runtime {dt:.2f}s)")
    s, F, dd, tr, eng = score_with_decisions(steps, out1)
    print(f"practice: score={s} F={F} maxDD={dd:.4%} trades={tr}")
    assert s == 1001759043939, f"parity break: {s}"
    print("parity: subprocess score == research Bot score (1001759043939)")
    # malformed line
    bad = list(lines)
    bad[10] = "not json at all"
    outb, _ = run_bot(bad)
    assert json.loads(outb[10])["action"] == "hold"
    print("edge (malformed line): answered hold, stayed in lockstep")
    # missing candle after fallback buy: find fallback buy line index
    buy_idx = next(i for i, o in enumerate(out1) if '"buy"' in o)
    buy_asset = json.loads(lines[buy_idx])["asset"]
    # remove the next line of the same asset (the fill candle)
    drop = next(i for i in range(buy_idx + 1, len(lines)) if json.loads(lines[i])["asset"] == buy_asset)
    steps_m = []
    for si, step in enumerate(steps):
        ns = [c for c in step if not (si * 3 + ["ETH", "SOL", "RAY"].index(c[0]) == drop)]
        steps_m.append(ns)
    lines_m = lines_of(steps_m)
    outm, _ = run_bot(lines_m)
    sm, Fm, ddm, trm, _ = score_with_decisions(steps_m, outm)
    print(f"missing-candle: dropped line {drop} ({buy_asset} fill candle); score={sm} trades={trm}")
    assert trm >= 1, "bot ended tradeless after missing fill candle"
    print("missing-candle: fallback retried, >=1 filled trade preserved")
    # truncated stream
    outt, _ = run_bot(lines[:50])
    print("truncated stream: clean exit, lockstep preserved")
    print("ALL MOCK TESTS PASSED")
