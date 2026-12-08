#!/usr/bin/env python3
"""v4 rotation research: causal cross-sectional z-momentum rotation with
minimax drawdown control, searched on tune folds, gated on held-out folds.

Float simulator is line-order faithful (ETH, SOL, RAY per step; decisions
see the current line's close plus stale closes for assets not yet seen this
step; fills at next step opens with 0.3% fee; 20% minimum trade). Finalists
are re-graded with the exact integer engine.
"""
import math
import os
import statistics
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from data import ASSETS, disjoint_windows, folds_of, practice_steps

FEE = 0.997
AI = {a: i for i, a in enumerate(ASSETS)}


def window_arrays_np(steps):
    n = len(steps)
    opens = np.zeros((3, n))
    closes = np.zeros((3, n))
    for k, step in enumerate(steps):
        for (a, t, o, h, l, c) in step:
            opens[AI[a], k] = o / 1e12
            closes[AI[a], k] = c / 1e12
    return opens, closes


def features(opens, closes):
    n = closes.shape[1]
    logc = np.log(closes)
    rets = np.zeros_like(logc)
    rets[:, 1:] = logc[:, 1:] - logc[:, :-1]

    def lag_ret(k):
        out = np.full_like(logc, np.nan)
        out[:, k:] = logc[:, k:] - logc[:, :-k]
        return out

    r1 = rets.copy()
    r8, r24, r48 = lag_ret(8), lag_ret(24), lag_ret(48)
    cs = np.concatenate([np.zeros((3, 1)), np.cumsum(rets, axis=1)], axis=1)
    cs2 = np.concatenate([np.zeros((3, 1)), np.cumsum(rets * rets, axis=1)], axis=1)
    vol48 = np.full_like(logc, np.nan)
    if n >= 49:
        s_idx = np.arange(48, n)
        sum48 = cs[:, s_idx + 1] - cs[:, s_idx - 47]
        sum48_2 = cs2[:, s_idx + 1] - cs2[:, s_idx - 47]
        mean = sum48 / 48.0
        var = sum48_2 / 48.0 - mean * mean
        vol48[:, 48:] = np.sqrt(np.maximum(var, 1e-12))
    ema_f = np.zeros_like(closes)
    ema_s = np.zeros_like(closes)
    kf, ks = 2.0 / 9.0, 2.0 / 33.0
    ef = closes[:, 0].copy()
    es = closes[:, 0].copy()
    ema_f[:, 0] = ef
    ema_s[:, 0] = es
    for i in range(1, n):
        ef = ef + kf * (closes[:, i] - ef)
        es = es + ks * (closes[:, i] - es)
        ema_f[:, i] = ef
        ema_s[:, i] = es
    with np.errstate(invalid="ignore", divide="ignore"):
        z24 = r24 / (vol48 * math.sqrt(24.0))
        z48 = r48 / (vol48 * math.sqrt(48.0))
        z8 = r8 / (vol48 * math.sqrt(8.0))
        ts = (ema_f / ema_s - 1.0) / (vol48 * math.sqrt(24.0))
    breadth = np.nansum((r48 > 0).astype(float), axis=0)
    return dict(opens=opens, closes=closes, r1=r1, r8=r8, r24=r24, r48=r48,
                vol48=vol48, ema_f=ema_f, ema_s=ema_s, z8=z8, z24=z24,
                z48=z48, ts=ts, breadth=breadth, n=n)


DEFAULT = dict(
    w24=0.5, w48=0.5, w8=0.0,
    z_min=1.0, r48_min=0.0, breadth_min=2, vol_max=0.006,
    size=50, stop_k=3.0, stop_min=0.008, stop_max=0.020,
    switch_margin=0.8, hold_z_min=0.2, min_hold=6, max_hold=96,
    cooldown=8, brake_dd=0.012, brake2_dd=0.025, brake_cooldown=48,
    warmup=48, last_entry=258, flatten=280,
    fb_step=200, fb_force=240,
    use_ts_min=None, ema_exit=True, fade_exit=True,
)


def sim_window(F, p):
    """Line-order float sim. Returns (score, final, dd, trades)."""
    n = F["n"]
    opens, closes = F["opens"], F["closes"]
    score_arr = p["w24"] * np.nan_to_num(F["z24"]) + p["w48"] * np.nan_to_num(F["z48"]) + p["w8"] * np.nan_to_num(F["z8"])
    btc = 1.0
    qty = np.zeros(3)
    latest = closes[:, 0].copy()
    pending = [None, None, None]  # (side, amount) amount=spend or qty
    held = -1
    entry_step = -10**9
    entry_close = 0.0
    peak_close = 0.0
    cooldown_until = -1
    brake_until = -1
    hard_brake = False
    trades = 0
    fb_state = 0  # 0 armed, 1 bought, 2 done
    fb_buy_step = -1
    curve = [1.0]
    peak_eq = 1.0
    step_eq = 1.0

    def equity():
        return btc + float(np.sum(qty * latest))

    for k in range(n):
        # fills at this step's opens (decided last step)
        for a in range(3):
            if pending[a] is None:
                continue
            side, amount = pending[a]
            pending[a] = None
            op = opens[a, k]
            if op <= 0:
                continue
            if side == "buy":
                q = amount * FEE / op
                if q <= 0:
                    if fb_state == 1 and held == -1:
                        fb_state = 0
                    continue
                btc -= amount
                qty[a] += q
                trades += 1
                if held == -1:
                    held = a
                    entry_step = k
                    entry_close = op
                    peak_close = op
            else:
                q = min(amount, qty[a])
                if q <= 0:
                    continue
                qty[a] -= q
                btc += q * op * FEE
                trades += 1
                if qty[a] <= 1e-15:
                    qty[a] = 0.0
                    if held == a:
                        held = -1
                        cooldown_until = k + p["cooldown"]
                        if fb_state == 1:
                            fb_state = 2
        for a in range(3):
            latest[a] = closes[a, k]
            E = equity()
            cf = closes[a, k]
            if held == a and cf > peak_close:
                peak_close = cf
            peak_ref = max(peak_eq, step_eq)
            dd_now = 1.0 - E / peak_ref if peak_ref > 0 else 0.0
            vol = F["vol48"][a, k]
            vol_ok = not (vol != vol)  # nan check
            sc = score_arr[a, k]
            # ---- exits ----
            if held == a:
                if fb_state == 1 and trades >= 1 and k >= fb_buy_step + 2 and entry_step == fb_buy_step + 1:
                    pending[a] = ("sell", qty[a])
                    continue
                if k >= p["flatten"]:
                    pending[a] = ("sell", qty[a])
                    continue
                if dd_now >= p["brake2_dd"]:
                    hard_brake = True
                    pending[a] = ("sell", qty[a])
                    continue
                if dd_now >= p["brake_dd"]:
                    brake_until = max(brake_until, k + p["brake_cooldown"])
                    pending[a] = ("sell", qty[a])
                    continue
                if vol_ok:
                    stop = min(max(p["stop_k"] * vol, p["stop_min"]), p["stop_max"])
                    if peak_close > 0 and cf < peak_close * (1.0 - stop):
                        pending[a] = ("sell", qty[a])
                        continue
                    if entry_close > 0 and cf < entry_close * (1.0 - stop):
                        pending[a] = ("sell", qty[a])
                        continue
                if p["ema_exit"] and F["ema_f"][a, k] < F["ema_s"][a, k]:
                    pending[a] = ("sell", qty[a])
                    continue
                if k - entry_step >= p["max_hold"]:
                    pending[a] = ("sell", qty[a])
                    continue
                if p["fade_exit"] and k - entry_step >= p["min_hold"] and sc < p["hold_z_min"]:
                    pending[a] = ("sell", qty[a])
                    continue
                # switch: another asset leads by margin while held fades
                if k - entry_step >= p["min_hold"]:
                    others = [score_arr[b, k] for b in range(3) if b != a]
                    if max(others) > sc + p["switch_margin"] and sc < p["hold_z_min"] + 0.5:
                        pending[a] = ("sell", qty[a])
                        continue
                continue
            # ---- entries (flat) ----
            if held != -1 or k < p["warmup"]:
                continue
            # fallback mandatory trade
            if trades == 0 and fb_state == 0 and k >= p["fb_step"]:
                vols = F["vol48"][:, k]
                if not np.all(np.isnan(vols)):
                    quiet = int(np.nanargmin(vols))
                    forced = k >= p["fb_force"]
                    dip_ok = F["r1"][a, k] < -0.002 or forced
                    if a == quiet and dip_ok and (vols[quiet] <= 0.0030 or forced):
                        spend = E * 0.20
                        if spend <= btc:
                            pending[a] = ("buy", spend)
                            fb_state = 1
                            fb_buy_step = k
                        continue
            if hard_brake or k <= brake_until or k <= cooldown_until or k > p["last_entry"]:
                continue
            if not vol_ok or vol > p["vol_max"]:
                continue
            if F["ema_f"][a, k] <= F["ema_s"][a, k]:
                continue
            if F["r48"][a, k] != F["r48"][a, k] or F["r48"][a, k] < p["r48_min"]:
                continue
            if F["breadth"][k] < p["breadth_min"]:
                continue
            if p["use_ts_min"] is not None and F["ts"][a, k] < p["use_ts_min"]:
                continue
            # leader check: a must be argmax score (ties: lower index wins,
            # line order means earlier assets decide first with staler data)
            if sc < p["z_min"]:
                continue
            if any(score_arr[b, k] > sc for b in range(3) if b != a):
                continue
            spend = E * p["size"] / 100.0
            pend_spend = sum(pp[1] for pp in pending if pp and pp[0] == "buy")
            if spend > btc - pend_spend or spend <= 0:
                continue
            pending[a] = ("buy", spend)
        step_eq = equity()
        curve.append(step_eq)
        if step_eq > peak_eq:
            peak_eq = step_eq
    # final liquidation at latest closes with fee
    final = btc + float(np.sum(qty * latest)) * FEE if np.any(qty > 0) else btc
    # exact final: per-position fee flooring ignored in float sim
    curve.append(final)
    peak = curve[0]
    worst_ratio = 1.0
    for e in curve:
        if e > peak:
            peak = e
        r = e / peak if peak > 0 else 1.0
        if r < worst_ratio:
            worst_ratio = r
    dd = 1.0 - worst_ratio
    return final * worst_ratio, final, dd, trades


def load_all():
    wins = disjoint_windows()
    folds = folds_of(wins, 6)
    feats = [[features(*window_arrays_np(w)) for w in f] for f in folds]
    psteps = practice_steps()
    pfeat = features(*window_arrays_np(psteps))
    return wins, folds, feats, psteps, pfeat


def eval_params(feats_list, p):
    scores, finals, dds, trs = [], [], [], []
    for F in feats_list:
        s, f, d, t = sim_window(F, p)
        scores.append(s); finals.append(f); dds.append(d); trs.append(t)
    return scores, finals, dds, trs


if __name__ == "__main__":
    wins, folds, feats, psteps, pfeat = load_all()
    print("folds:", [len(f) for f in folds])
    s, f, d, t = sim_window(pfeat, DEFAULT)
    print(f"practice default: score={s:.6f} final={f:.6f} dd={d*100:.3f}% trades={t}")
    tune = [F for fo in feats[:4] for F in fo]
    held = [F for fo in feats[4:] for F in fo]
    for name, lst in (("tune", tune), ("held", held)):
        sc, fi, dd, tr = eval_params(lst, DEFAULT)
        print(f"{name}: mean={statistics.mean(sc):.6f} med={statistics.median(sc):.6f} "
              f"medDD={statistics.median(dd)*100:.3f}% worstDD={max(dd)*100:.2f}% "
              f"medTr={statistics.median(tr)} P>1.02={sum(1 for x in sc if x>1.02)/len(sc):.3f} "
              f"P>1.05={sum(1 for x in sc if x>1.05)/len(sc):.3f}")
