#!/usr/bin/env python3
"""Fast list-based rotation sim + grid search (tune folds only)."""
import math
import os
import pickle
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rotation import DEFAULT, features, window_arrays_np
from data import disjoint_windows, folds_of, practice_steps

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "feats_cache.pkl")
FEE = 0.997


def to_lists(F):
    d = {}
    for k in ("opens", "closes", "r1", "r8", "r24", "r48", "vol48", "ema_f", "ema_s", "z8", "z24", "z48", "ts"):
        d[k] = F[k].tolist()
    d["breadth"] = F["breadth"].tolist()
    d["n"] = F["n"]
    return d


def load_cached():
    if os.path.exists(CACHE):
        with open(CACHE, "rb") as f:
            return pickle.load(f)
    wins = disjoint_windows()
    folds = folds_of(wins, 6)
    feats = [[to_lists(features(*window_arrays_np(w))) for w in fo] for fo in folds]
    pfeat = to_lists(features(*window_arrays_np(practice_steps())))
    starts = [[w[0][0][1] for w in fo] for fo in folds]
    out = (feats, pfeat, starts)
    with open(CACHE, "wb") as f:
        pickle.dump(out, f)
    return out


def sim(F, p):
    n = F["n"]
    opens, closes = F["opens"], F["closes"]
    z24, z48, z8 = F["z24"], F["z48"], F["z8"]
    w24, w48, w8 = p["w24"], p["w48"], p["w8"]
    sc = [[0.0] * n for _ in range(3)]
    for a in range(3):
        za24, za48, za8, sa = z24[a], z48[a], z8[a], sc[a]
        for k in range(n):
            v = 0.0
            x = za24[k]
            if x == x:
                v += w24 * x
            x = za48[k]
            if x == x:
                v += w48 * x
            x = za8[k]
            if x == x:
                v += w8 * x
            sa[k] = v
    vol48, ema_f, ema_s, r48, r1, breadth = F["vol48"], F["ema_f"], F["ema_s"], F["r48"], F["r1"], F["breadth"]
    btc = 1.0
    qty = [0.0, 0.0, 0.0]
    latest = [closes[a][0] for a in range(3)]
    pending = [None, None, None]
    held = -1
    entry_step = -10**9
    entry_close = 0.0
    peak_close = 0.0
    cooldown_until = -1
    brake_until = -1
    hard_brake = False
    trades = 0
    fb_state = 0
    fb_buy_step = -1
    peak_eq = 1.0
    step_eq = 1.0
    worst_ratio = 1.0
    size_frac = p["size"] / 100.0

    for k in range(n):
        for a in range(3):
            pp = pending[a]
            if pp is None:
                continue
            pending[a] = None
            side, amount = pp
            op = opens[a][k]
            if op <= 0:
                continue
            if side == 0:  # buy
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
                q = amount if amount < qty[a] else qty[a]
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
            latest[a] = closes[a][k]
            E = btc + qty[0] * latest[0] + qty[1] * latest[1] + qty[2] * latest[2]
            cf = closes[a][k]
            if held == a and cf > peak_close:
                peak_close = cf
            peak_ref = peak_eq if peak_eq > step_eq else step_eq
            dd_now = 1.0 - E / peak_ref if peak_ref > 0 else 0.0
            vol = vol48[a][k]
            s = sc[a][k]
            if held == a:
                if fb_state == 1 and k >= fb_buy_step + 2 and entry_step == fb_buy_step + 1:
                    pending[a] = (1, qty[a]); continue
                if k >= p["flatten"]:
                    pending[a] = (1, qty[a]); continue
                if dd_now >= p["brake2_dd"]:
                    hard_brake = True
                    pending[a] = (1, qty[a]); continue
                if dd_now >= p["brake_dd"]:
                    if k + p["brake_cooldown"] > brake_until:
                        brake_until = k + p["brake_cooldown"]
                    pending[a] = (1, qty[a]); continue
                if vol == vol:
                    stop = p["stop_k"] * vol
                    if stop < p["stop_min"]:
                        stop = p["stop_min"]
                    elif stop > p["stop_max"]:
                        stop = p["stop_max"]
                    if peak_close > 0 and cf < peak_close * (1.0 - stop):
                        pending[a] = (1, qty[a]); continue
                    if entry_close > 0 and cf < entry_close * (1.0 - stop):
                        pending[a] = (1, qty[a]); continue
                if p["ema_exit"] and ema_f[a][k] < ema_s[a][k]:
                    pending[a] = (1, qty[a]); continue
                if k - entry_step >= p["max_hold"]:
                    pending[a] = (1, qty[a]); continue
                if p["fade_exit"] and k - entry_step >= p["min_hold"] and s < p["hold_z_min"]:
                    pending[a] = (1, qty[a]); continue
                if k - entry_step >= p["min_hold"]:
                    omax = sc[0][k] if a != 0 else sc[1][k]
                    o2 = sc[2][k] if a != 2 else sc[1][k]
                    if o2 > omax:
                        omax = o2
                    if omax > s + p["switch_margin"] and s < p["hold_z_min"] + 0.5:
                        pending[a] = (1, qty[a]); continue
                continue
            if held != -1 or k < p["warmup"]:
                continue
            if trades == 0 and fb_state == 0 and k >= p["fb_step"]:
                v0, v1, v2 = vol48[0][k], vol48[1][k], vol48[2][k]
                if v0 == v0 and v1 == v1 and v2 == v2:
                    quiet = 0 if (v0 <= v1 and v0 <= v2) else (1 if v1 <= v2 else 2)
                    forced = k >= p["fb_force"]
                    if a == quiet and (r1[a][k] < -0.002 or forced) and (vol48[quiet][k] <= 0.0030 or forced):
                        spend = E * 0.20
                        if spend <= btc:
                            pending[a] = (0, spend)
                            fb_state = 1
                            fb_buy_step = k
                        continue
            if hard_brake or k <= brake_until or k <= cooldown_until or k > p["last_entry"]:
                continue
            if vol != vol or vol > p["vol_max"]:
                continue
            if ema_f[a][k] <= ema_s[a][k]:
                continue
            r = r48[a][k]
            if r != r or r < p["r48_min"]:
                continue
            if breadth[k] < p["breadth_min"]:
                continue
            if s < p["z_min"]:
                continue
            if sc[0][k] > s or sc[1][k] > s or sc[2][k] > s:
                continue
            spend = E * size_frac
            pend = 0.0
            for pp in pending:
                if pp is not None and pp[0] == 0:
                    pend += pp[1]
            if spend > btc - pend or spend <= 0:
                continue
            pending[a] = (0, spend)
        step_eq = btc + qty[0] * latest[0] + qty[1] * latest[1] + qty[2] * latest[2]
        if step_eq > peak_eq:
            peak_eq = step_eq
        ratio = step_eq / peak_eq if peak_eq > 0 else 1.0
        if ratio < worst_ratio:
            worst_ratio = ratio
    inv = qty[0] * latest[0] + qty[1] * latest[1] + qty[2] * latest[2]
    final = btc + inv * FEE if inv > 0 else btc
    ratio = final / peak_eq if peak_eq > 0 else 1.0
    if ratio < worst_ratio:
        worst_ratio = ratio
    return final * worst_ratio, final, 1.0 - worst_ratio, trades


def ev(feats, p):
    scs, fis, dds, trs = [], [], [], []
    for F in feats:
        s, f, d, t = sim(F, p)
        scs.append(s); fis.append(f); dds.append(d); trs.append(t)
    return scs, fis, dds, trs


if __name__ == "__main__":
    t0 = time.time()
    feats, pfeat, starts = load_cached()
    print(f"load {time.time()-t0:.1f}s folds={[len(f) for f in feats]}")
    t0 = time.time()
    tune = [F for fo in feats[:4] for F in fo]
    scs, fis, dds, trs = ev(tune, DEFAULT)
    print(f"tune default {time.time()-t0:.1f}s mean={statistics.mean(scs):.6f} med={statistics.median(scs):.6f} "
          f"medDD={statistics.median(dds)*100:.3f}% medTr={statistics.median(trs)}")
    s, f, d, t = sim(pfeat, DEFAULT)
    print(f"practice default score={s:.6f} final={f:.6f} dd={d*100:.3f}% trades={t}")
