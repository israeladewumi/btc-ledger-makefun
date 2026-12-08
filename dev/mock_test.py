#!/usr/bin/env python3
"""Protocol, determinism and robustness mock test for v3 main.py.

- Runs main.py as a subprocess on practice-window lines twice and
  requires byte-identical output (the grader runs every entry twice
  and rejects differing runs).
- Scores the subprocess decisions with the exact engine and requires
  parity with the research bot (ExactCoreBot) on the same window.
- Malformed line: answered with hold, stream stays in lockstep.
- Missing-candle scenario: drop the candle that would fill the first
  buy; the bot must still finish with >= 1 filled trade.
- Missing-asset steps and a truncated stream exit cleanly.
- Every output line is protocol-valid; runtime is reported.
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from data import ASSETS, practice_steps
from engine import Engine
from final_params import FINAL_PARAMS
from sim import exact_run

V4_PARAMS = dict(FINAL_PARAMS)
# Shipped configuration D (dev/params_D.json), merged onto the base.
V4_PARAMS.update(risk_budget=0.005, pyr_enabled=True, pyr_max=3, pyr_frac=1.0,
                 pyr_gain=0.006, br_ret=0.02, brake_dd=0.015,
                 last_entry_step=250)

MAIN = os.environ.get(
    "V4_MAIN", os.path.expanduser("~/workspace/makefun/btc-ledger-v4/main.py"))


def lines_of(steps):
    lines = []
    for step in steps:
        for (a, t, o, h, l, c) in step:
            lines.append(json.dumps(
                {"asset": a, "t": t, "open": str(o), "high": str(h),
                 "low": str(l), "close": str(c), "volume": "0"},
                separators=(",", ":")))
    return lines


def run_bot(lines, timeout=120):
    inp = "\n".join(lines) + "\n"
    t0 = time.time()
    proc = subprocess.run([sys.executable, MAIN], input=inp,
                          capture_output=True, text=True, timeout=timeout)
    dt = time.time() - t0
    assert proc.returncode == 0, f"exit {proc.returncode}: {proc.stderr[:500]}"
    assert len(proc.stderr) == 0, f"stderr not empty: {proc.stderr[:200]}"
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

    def decide(asset, candle, engine, e, k):
        d = decisions[idx["i"]]
        idx["i"] += 1
        x = json.loads(d)
        return ("hold",) if x["action"] == "hold" else (x["action"], x["pct"])

    eng = Engine(steps)
    score, final, (num, den) = eng.run(decide)
    return score, final, 1 - num / den, eng.trades


def main():
    steps = practice_steps()
    lines = lines_of(steps)
    print(f"practice steps: {len(steps)} lines: {len(lines)}")
    out1, dt = run_bot(lines)
    out2, _ = run_bot(lines)
    assert out1 == out2, "NON-DETERMINISTIC"
    print(f"determinism: byte-identical across two runs (runtime {dt:.2f}s)")
    s, f, dd, tr = score_with_decisions(steps, out1)
    print(f"practice: score={s} F={f} maxDD={dd:.4%} trades={tr}")
    assert tr >= 1, "no filled trade on practice window"
    ref = exact_run(steps, V4_PARAMS)
    assert s == ref["score_pbtc"], f"parity break: subprocess {s} vs research {ref['score_pbtc']}"
    print(f"parity: subprocess score == research bot score ({s})")

    bad = list(lines)
    bad[10] = "not json at all"
    outb, _ = run_bot(bad)
    assert json.loads(outb[10])["action"] == "hold"
    print("edge (malformed line): answered hold, stayed in lockstep")

    buy_idx = next(i for i, o in enumerate(out1) if '"buy"' in o)
    buy_asset = json.loads(lines[buy_idx])["asset"]
    drop = next(i for i in range(buy_idx + 1, len(lines))
                if json.loads(lines[i])["asset"] == buy_asset)
    steps_m = []
    pos = 0
    for step in steps:
        ns = []
        for c in step:
            if pos != drop:
                ns.append(c)
            pos += 1
        steps_m.append(ns)
    lines_m = lines_of(steps_m)
    outm, _ = run_bot(lines_m)
    sm, fm, ddm, trm = score_with_decisions(steps_m, outm)
    print(f"missing-candle: dropped line {drop} ({buy_asset} fill candle); "
          f"score={sm} trades={trm}")
    assert trm >= 1, "bot ended tradeless after missing fill candle"
    print("missing-candle: fallback retried, >=1 filled trade preserved")

    steps_g = [s for i, s in enumerate(steps) if i % 37 != 20]
    lines_g = lines_of(steps_g)
    outg, _ = run_bot(lines_g)
    sg, fg, ddg, trg = score_with_decisions(steps_g, outg)
    print(f"gapped stream: {len(steps_g)} steps score={sg} trades={trg}")
    assert trg >= 1
    print("gapped stream: clean run, >=1 filled trade preserved")

    run_bot(lines[:50])
    print("truncated stream: clean exit, lockstep preserved")
    print("ALL MOCK TESTS PASSED")


if __name__ == "__main__":
    main()
