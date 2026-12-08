#!/usr/bin/env python3
"""BTC Ledger v4 entry for the make.fun bounty
"BTC Ledger: Trade 3 Assets, Keep the Most BTC"
(u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4).

Protocol agent-fun/btc-ledger/v1: newline-delimited JSON on stdin, one
candle per line (ETH, SOL, RAY in BTC-quoted pBTC prices), exactly one
decision line per input line on stdout: {"action":"hold"} or
{"action":"buy"|"sell","pct":N} with whole-number N in [20, 100].

Strategy (evidence in STRATEGY.md): score = final BTC x (1 - worst
drawdown) over 288 fifteen-minute steps, 0.3% fee, 20% minimum trade.
The bot holds BTC cash by default and takes one dip-timed minimal
round trip to satisfy the >=1 filled trade rule. It compounds only in
confirmed broad ETH trends: ETH's 48-step (12h) return must exceed
4.75% while every asset is up more than 2% over 12h (breadth 3), with
trend-strength, efficiency-ratio and volatility-scaled-momentum
confirmation, entered on a pullback dip or a decisive breakout
thrust, and only up to step 250 (later entries cannot earn back the
0.6% round-trip fee before the step-280 flatten). SOL and RAY trend
entries are disabled: across 356 walk-forward windows their strength
reverted, while ETH episodes carried the profit. Size is set by a
fixed risk budget divided by the stop distance (calm trends get large
size, violent ones the minimum), capped at 70%, and winning trends
are pyramided: up to three full-size adds at new highs after a
0.6% gain with trend-strength intact, so confirmed trends compound
while the trailing stop keeps the give-back bounded. Exits protect
the (1 - worst drawdown) factor: volatility-scaled trailing/entry
stops with a 1.8% minimum stop (bounds low-volatility oversizing), a
shock exit that only fires on losing positions, trend-flip and fade
exits, a 72-step time exit, flattening at step 280, and a drawdown
governor plus a 1.5% brake that shrink and halt trading as drawdown
deepens. High-frequency rotation was tested and rejected: net of the
0.6% round-trip fee it loses in every walk-forward fold (see
STRATEGY.md), so activity stays rare and conditional. The bot
replicates the engine ledger exactly (next-step fills at the open,
fee flooring, equity at latest closes) so decisions use the grader's
numbers. Pure stdlib, deterministic.
"""
import json
import math
import sys

PBTC = 10 ** 12
ASSETS = ("ETH", "SOL", "RAY")
TOTAL_STEPS = 288
SQRT24 = math.sqrt(24.0)
SQRT48 = math.sqrt(48.0)
SQRT8 = math.sqrt(8.0)

P = dict(
    warmup=48,
    # mandatory fallback round trip (dip-timed, quietest asset)
    fb_step=100,
    fb_force_step=220,
    fb_vol_max=0.0030,
    fb_dip=-0.002,
    fb_hold=2,
    fb_stop=0.02,         # fallback crash guard: exit if down this much
    # trend entry gates (broad-trend r48 mode, ETH only)
    entry_mode="r48",
    z_min=2.3,
    ts_min=0.85,
    er_min=0.25,
    r48_min=0.02,
    r48_min_eth=0.0475,
    r48_min_sol=0.05,
    r48_min_ray=0.06,
    z48_floor=1.5,
    br_min=3,
    br_ret=0.02,          # breadth bar raised: every asset up >2% over 12h
    rank_first=False,
    vol_max=0.006,
    mom8_positive=True,
    # sizing: risk budget / stop distance, drawdown-governed
    risk_budget=0.005,
    risk_mult_sol=0.0,    # SOL/RAY trend entries disabled (reversion)
    risk_mult_ray=0.0,
    pullback_mode="r8neg_or_break",
    size_cap=70,
    exposure_cap=0.90,
    gov_tiers=((0.01, 1.0), (0.02, 0.7), (0.03, 0.45)),
    # exits
    stop_k=5.0,
    stop_min=0.018,
    stop_max=0.035,
    trail_gain_min=0.0,
    trail_cap=None,
    trail_lock_gain=0.02,
    late_stop_mult=1.0,
    late_stop_step=240,
    shock_k=3.0,
    shock_abs=0.012,
    shock_gain_max=0.0,   # shock exit only when the position is losing
    shock4=-9.0,          # 4-step shock exit disabled (measured harmful)
    ema_flip_enabled=True,
    z_exit=0.5,
    tp_gain=None,
    time_exit=72,
    flatten_step=280,
    last_entry_step=250,  # late entries cannot repay the round-trip fee
    # pyramid + rotation + re-entry
    pyr_enabled=True,     # compound confirmed trends at new highs
    pyr_gain=0.006,
    pyr_max=3,
    pyr_frac=1.0,
    rot_enabled=True,
    rot_margin=1.0,
    reentry_z_add=0.3,
    # optional modules (disabled: measured sub-fee / negative)
    tail_enabled=False,
    tail_z=2.5,
    tail_ts=0.9,
    tail_size=25,
    tail_stop=0.03,
    tail_trail=0.02,
    tail_time=48,
    tail_max=2,
    tail_vol_max=0.009,
    dip_enabled=False,
    dip_r96=-0.06,
    dip_need_bounce=False,
    dip_size=25,
    dip_stop=0.012,
    dip_target=0.018,
    dip_time_exit=40,
    dip_last_step=200,
    dip_max_entries=2,
    # portfolio brake / discipline
    brake_dd=0.015,       # liquidate earlier: drawdown is taxed on final BTC
    brake_cooldown=48,
    brake2_dd=0.035,
    max_entries=3,
    cooldown=24,
)


def _value(qty, price):
    return qty * price // PBTC


def _after_fee(x):
    return x * 9970 // 10000


class _Meta:
    __slots__ = ("entry_step", "entry_close", "peak_close", "kind",
                 "cooldown_until", "pyr_count", "stop_dist", "stopped_z",
                 "exit_reason")

    def __init__(self):
        self.entry_step = -10 ** 9
        self.entry_close = 0.0
        self.peak_close = 0.0
        self.kind = None
        self.cooldown_until = -1
        self.pyr_count = 0
        self.stop_dist = 0.0
        self.stopped_z = None
        self.exit_reason = None


class Core:
    """Ledger-free decision core. The Bot below owns fills, fees and
    equity and notifies the core of fills, expiries and step-close
    equity. Snapshots respect line-order causality."""

    def __init__(self, params=None):
        p = dict(P)
        if params:
            p.update(params)
        self.p = p
        self.meta = {a: _Meta() for a in ASSETS}
        self.peak_eq = 1.0
        self.step_eq = 1.0
        self.brake_until = -1
        self.brake2 = False
        self.entries = 0
        self.dip_entries = 0
        self.tail_entries = 0
        self.fallback_state = 0
        self.fallback_buy_step = -1
        self.rot_target = None
        self.rot_until = -1

    def observe_step_equity(self, step_eq):
        self.step_eq = float(step_eq)
        if self.step_eq > self.peak_eq:
            self.peak_eq = self.step_eq

    def notify_fill(self, asset, side, fill_price, step, kind, closed=False):
        m = self.meta[asset]
        if side == "buy":
            if m.kind is None:
                m.entry_step = step
                m.entry_close = float(fill_price)
                m.peak_close = float(fill_price)
                m.kind = kind
                m.pyr_count = 0
            else:
                m.pyr_count += 1
        else:
            if closed:
                was_fallback = m.kind == "fallback"
                m.kind = None
                m.cooldown_until = step + self.p["cooldown"]
                if was_fallback and self.fallback_state == 1:
                    self.fallback_state = 2

    def notify_expired(self, asset, kind):
        if kind == "fallback" and self.fallback_state == 1:
            self.fallback_state = 0

    def _stop_dist(self, vol):
        p = self.p
        if vol is None:
            return p["stop_min"]
        return min(max(p["stop_k"] * vol, p["stop_min"]), p["stop_max"])

    def _gov_mult(self, dd_now):
        mult = 1.0
        for thresh, m in self.p["gov_tiers"]:
            if dd_now >= thresh:
                mult = m
        if dd_now >= self.p["brake_dd"]:
            return 0.0
        return mult

    def _breadth(self, snaps):
        n = 0
        for a in ASSETS:
            s = snaps.get(a)
            if s is not None and s["r48"] is not None and s["r48"] > self.p["br_ret"]:
                n += 1
        return n

    def _rank_z(self, snaps, asset):
        mine = snaps[asset]["z48"]
        if mine is None:
            return 99
        rank = 0
        for a in ASSETS:
            if a == asset:
                continue
            s = snaps.get(a)
            if s is not None and s["z48"] is not None and s["z48"] > mine:
                rank += 1
        return rank

    def _risk_mult(self, asset):
        if asset == "SOL":
            return self.p["risk_mult_sol"]
        if asset == "RAY":
            return self.p["risk_mult_ray"]
        return 1.0

    def _size(self, asset, vol, dd_now, room_pct, cash_pct, frac=1.0):
        p = self.p
        stop = self._stop_dist(vol)
        raw = p["risk_budget"] * self._risk_mult(asset) * frac / stop * 100.0
        raw *= self._gov_mult(dd_now)
        size = int(raw)
        size = max(20, min(size, p["size_cap"]))
        size = min(size, room_pct, cash_pct)
        return size if size >= 20 else None

    def decide(self, asset, snap, snaps, port):
        p = self.p
        step = port["step"]
        m = self.meta[asset]
        cf = snap["close"]
        holding = port["holding"][asset]
        if holding and cf > m.peak_close:
            m.peak_close = cf
        peak_ref = max(self.peak_eq, self.step_eq)
        dd_now = 1.0 - port["E"] / peak_ref if peak_ref > 0 else 0.0
        # room counts buys still waiting to fill: same-step entries
        # must not each see the full cap as available
        room_pct = int(
            (p["exposure_cap"] - port["invested_frac"] - port.get("pending_frac", 0.0)) * 100
        )
        cash_pct = port["cash_pct"]

        if holding and m.kind == "fallback":
            if (
                p["fb_stop"] is not None and m.entry_close > 0
                and snap["close"] < m.entry_close * (1.0 - p["fb_stop"])
            ):
                m.exit_reason = "fallback_stop"
                return ("sell", 100)
            if step >= self.fallback_buy_step + p["fb_hold"]:
                m.exit_reason = "fallback"
                return ("sell", 100)
            return ("hold",)

        if holding:
            return self._exit_decision(asset, snap, snaps, port, m, dd_now, room_pct, cash_pct)

        if step < p["warmup"]:
            return ("hold",)

        # mandatory round trip, dip-timed on the quietest asset
        if port["trades"] == 0 and self.fallback_state == 0 and step >= p["fb_step"]:
            vols = {}
            for a in ASSETS:
                s = snaps.get(a)
                if s is not None and s["vol48"] is not None:
                    vols[a] = s["vol48"]
            if vols:
                quiet = min(vols, key=vols.get)
                forced = step >= p["fb_force_step"]
                if asset == quiet and (snap["r1"] < p["fb_dip"] or forced) and (
                    vols[quiet] <= p["fb_vol_max"] or forced
                ):
                    self.fallback_state = 1
                    self.fallback_buy_step = step
                    return ("buy", 20, "fallback")

        if self.entries >= p["max_entries"]:
            return ("hold",)
        if step <= self.brake_until or self.brake2:
            return ("hold",)
        if step <= m.cooldown_until:
            return ("hold",)
        if room_pct < 20 or cash_pct < 20:
            return ("hold",)
        if self._gov_mult(dd_now) <= 0:
            return ("hold",)

        z48, ts, er48, r48 = snap["z48"], snap["ts"], snap["er48"], snap["r48"]
        if z48 is None or ts is None or er48 is None or r48 is None:
            return ("hold",)
        vol = snap["vol48"]

        z_need = p["z_min"]
        if m.stopped_z is not None:
            z_need = max(z_need, m.stopped_z + p["reentry_z_add"])
        rot_ok = self.rot_target == asset and step <= self.rot_until
        # a pullback entry mode replaces the positive-8-step-momentum
        # requirement with its own timing condition
        mom8_ok = (
            snap["r8"] is not None and snap["r8"] > 0
            or not p["mom8_positive"] or p["pullback_mode"] != "none"
        )
        common_ok = (
            step <= p["last_entry_step"]
            and ts >= p["ts_min"]
            and er48 >= p["er_min"]
            and snap["ema_up"]
            and mom8_ok
            and self._breadth(snaps) >= p["br_min"]
        )
        if p["entry_mode"] == "r48":
            # broad-trend trigger: a large 12h gain in a market where
            # every asset is already rising, with a z48 floor so the
            # gain is not just high-volatility noise
            r_need = {"ETH": p["r48_min_eth"], "SOL": p["r48_min_sol"],
                      "RAY": p["r48_min_ray"]}[asset]
            if m.stopped_z is not None:
                r_need = r_need + 0.01
            trend_ok = (
                common_ok and r48 >= r_need and z48 >= p["z48_floor"]
            )
        else:
            trend_ok = common_ok and z48 >= z_need and r48 >= p["r48_min"]
        if trend_ok and p["rank_first"] and not rot_ok:
            trend_ok = self._rank_z(snaps, asset) == 0
        if trend_ok and p["vol_max"] is not None and vol is not None and vol > p["vol_max"]:
            trend_ok = False
        if trend_ok and self._risk_mult(asset) <= 0:
            trend_ok = False
        if trend_ok and p["pullback_mode"] != "none":
            r8neg = snap["r8"] is not None and snap["r8"] < 0
            ddhigh = snap.get("dd_high") is not None and snap["dd_high"] <= -0.005
            if p["pullback_mode"] == "r8neg":
                trend_ok = r8neg
            elif p["pullback_mode"] == "ddhigh":
                trend_ok = ddhigh
            elif p["pullback_mode"] == "either":
                trend_ok = r8neg or ddhigh
            elif p["pullback_mode"] == "r8neg_or_break":
                # enter on a pullback dip, or on a decisive 8-step
                # breakout thrust (avoids missing vertical legs while
                # still skipping mediocre mid-range entries)
                trend_ok = r8neg or (snap["r8"] is not None and snap["r8"] >= 0.01)
        if trend_ok:
            size = self._size(asset, vol, dd_now, room_pct, cash_pct)
            if size is not None:
                self.entries += 1
                m.stop_dist = self._stop_dist(vol)
                m.stopped_z = None
                if rot_ok:
                    self.rot_target = None
                return ("buy", size, "trend")

        # extreme-momentum tail entry (disabled in the shipped params)
        if (
            p["tail_enabled"] and self.tail_entries < p["tail_max"]
            and step <= p["last_entry_step"]
            and z48 >= p["tail_z"] and ts >= p["tail_ts"]
            and er48 >= p["er_min"] and snap["ema_up"]
            and self._breadth(snaps) >= 2
            and (vol is None or vol <= p["tail_vol_max"])
            and dd_now < p["brake_dd"]
        ):
            size = min(p["tail_size"], room_pct, cash_pct)
            if size >= 20:
                self.tail_entries += 1
                return ("buy", size, "tail")

        # capitulation dip entry (disabled in the shipped params)
        if (
            p["dip_enabled"] and self.dip_entries < p["dip_max_entries"]
            and step <= p["dip_last_step"] and snap["r96"] is not None
            and snap["r96"] <= p["dip_r96"]
            and (snap["r8"] is not None and snap["r8"] > 0 or not p["dip_need_bounce"])
            and (snap["z8"] is None or snap["z8"] > -2.5)
        ):
            size = min(p["dip_size"], room_pct, cash_pct)
            if size >= 20:
                self.entries += 1
                self.dip_entries += 1
                return ("buy", size, "dip")
        return ("hold",)

    def _exit_decision(self, asset, snap, snaps, port, m, dd_now, room_pct, cash_pct):
        p = self.p
        step = port["step"]
        cf = snap["close"]
        vol = snap["vol48"]

        def sell(reason="exit", reason_z=None):
            m.exit_reason = reason
            if reason_z is not None:
                m.stopped_z = reason_z
            return ("sell", 100)

        if step >= p["flatten_step"]:
            return sell("flatten")
        if dd_now >= p["brake2_dd"]:
            self.brake2 = True
            self.brake_until = TOTAL_STEPS + 1
            return sell("brake2", snap["z48"])
        if dd_now >= p["brake_dd"]:
            self.brake_until = max(self.brake_until, step + p["brake_cooldown"])
            return sell("brake", snap["z48"])

        if m.kind == "dip":
            if m.entry_close > 0 and cf >= m.entry_close * (1.0 + p["dip_target"]):
                return sell("dip_target")
            if m.entry_close > 0 and cf < m.entry_close * (1.0 - p["dip_stop"]):
                return sell("dip_stop", snap["z48"])
            if step - m.entry_step >= p["dip_time_exit"]:
                return sell("dip_time")
            return ("hold",)

        if m.kind == "tail":
            gain = cf / m.entry_close - 1.0 if m.entry_close > 0 else 0.0
            if m.entry_close > 0 and cf < m.entry_close * (1.0 - p["tail_stop"]):
                return sell("tail_stop", snap["z48"])
            if (
                gain >= 0.01 and m.peak_close > 0
                and cf < m.peak_close * (1.0 - p["tail_trail"])
            ):
                return sell("tail_trail", snap["z48"])
            if (
                vol is not None and snap["r1"] <= -p["shock_k"] * vol
                and snap["r1"] <= -p["shock_abs"] and gain <= p["shock_gain_max"]
            ):
                return sell("tail_shock", snap["z48"])
            if p["ema_flip_enabled"] and not snap["ema_up"]:
                return sell("tail_flip", snap["z48"])
            if step - m.entry_step >= p["tail_time"]:
                return sell("tail_time")
            return ("hold",)

        # trend exits
        stop = self._stop_dist(vol)
        if step >= p["late_stop_step"]:
            stop = min(stop * p["late_stop_mult"], 0.06)
        gain = cf / m.entry_close - 1.0 if m.entry_close > 0 else 0.0
        if p["tp_gain"] is not None and gain >= p["tp_gain"]:
            return sell("take_profit")
        trail_dist = stop
        if p["trail_cap"] is not None and gain >= p["trail_lock_gain"]:
            trail_dist = min(stop, p["trail_cap"])
        if (
            gain >= p["trail_gain_min"] and m.peak_close > 0
            and cf < m.peak_close * (1.0 - trail_dist)
        ):
            return sell("trail_stop", snap["z48"])
        if m.entry_close > 0 and cf < m.entry_close * (1.0 - stop):
            return sell("entry_stop", snap["z48"])
        # shock exit: a single violent candle (relative and absolute),
        # only while the position is losing (profitable positions ride
        # through single-candle noise)
        if (
            vol is not None and snap["r1"] <= -p["shock_k"] * vol
            and snap["r1"] <= -p["shock_abs"] and gain <= p["shock_gain_max"]
        ):
            return sell("shock", snap["z48"])
        if snap["r4"] is not None and snap["r4"] <= p["shock4"]:
            return sell("shock4", snap["z48"])
        # trend flip / fade
        if p["ema_flip_enabled"] and not snap["ema_up"]:
            return sell("ema_flip", snap["z48"])
        if (
            snap["z48"] is not None and snap["z48"] < p["z_exit"]
            and snap["r8"] is not None and snap["r8"] < 0
        ):
            return sell("z_fade", snap["z48"])
        if step - m.entry_step >= p["time_exit"]:
            return sell("time_exit")

        # rotation: a clearly stronger trend elsewhere while this one fades
        if p["rot_enabled"] and snap["z48"] is not None:
            best_a, best_z = None, None
            for a in ASSETS:
                if a == asset:
                    continue
                s = snaps.get(a)
                if s is not None and s["z48"] is not None:
                    if best_z is None or s["z48"] > best_z:
                        best_a, best_z = a, s["z48"]
            faded = (snap["ts"] is not None and snap["ts"] < p["ts_min"]) or (
                snap["r8"] is not None and snap["r8"] < 0
            )
            rot_z_floor = p["z48_floor"] if p["entry_mode"] == "r48" else p["z_min"]
            if (
                best_a is not None and best_z >= rot_z_floor
                and best_z >= snap["z48"] + p["rot_margin"] and faded
                and not port["holding"][best_a]
                and self._risk_mult(best_a) > 0
            ):
                self.rot_target = best_a
                self.rot_until = step + 4
                return sell("rotation", snap["z48"])

        # pyramid into a winner at new highs (full-size adds, config D)
        pyr_z_floor = (p["z48_floor"] - 0.3) if p["entry_mode"] == "r48" else (p["z_min"] - 0.3)
        if (
            p["pyr_enabled"] and m.pyr_count < p["pyr_max"]
            and snap["ts"] is not None and snap["ts"] >= p["ts_min"]
            and snap["z48"] is not None and snap["z48"] >= pyr_z_floor
            and m.entry_close > 0 and cf >= m.entry_close * (1.0 + p["pyr_gain"])
            and cf >= m.peak_close * 0.999 and step <= p["last_entry_step"]
            and self._gov_mult(dd_now) > 0
        ):
            size = self._size(asset, vol, dd_now, room_pct, cash_pct, frac=p["pyr_frac"])
            if size is not None:
                return ("buy", size, "trend")
        return ("hold",)


class Bot:
    """Exact engine-ledger replica feeding feature snapshots to Core."""

    def __init__(self, params=None):
        self.core = Core(params)
        self.btc = PBTC
        self.qty = {a: 0 for a in ASSETS}
        self.latest = {}
        self.pending = {a: None for a in ASSETS}
        self.closes = {a: [] for a in ASSETS}
        self.logc = {a: [] for a in ASSETS}
        self.rets = {a: [] for a in ASSETS}
        self.ema_f = {a: None for a in ASSETS}
        self.ema_s = {a: None for a in ASSETS}
        self.snaps = {}
        self.cur_t = None
        self.step = -1
        self.last_e = PBTC
        self.trades = 0
        self.kf = 2.0 / 9.0
        self.ks = 2.0 / 33.0

    def equity(self):
        e = self.btc
        for a in ASSETS:
            if a in self.latest and self.qty[a]:
                e += _value(self.qty[a], self.latest[a])
        return e

    def _process_fill(self, asset, o):
        pend = self.pending[asset]
        if pend is None:
            return
        self.pending[asset] = None
        side, amount, dstep, kind = pend
        if self.step != dstep + 1:
            self.core.notify_expired(asset, kind)
            return
        if side == "buy":
            qty = _after_fee(amount) * PBTC // o
            if qty == 0:
                self.core.notify_expired(asset, kind)
                return
            self.btc -= amount
            self.qty[asset] += qty
            self.trades += 1
            self.core.notify_fill(asset, "buy", o / PBTC, self.step, kind)
        else:
            if amount == 0:
                return
            self.qty[asset] -= amount
            self.btc += _after_fee(_value(amount, o))
            self.trades += 1
            self.core.notify_fill(asset, "sell", o / PBTC, self.step, None,
                                  closed=self.qty[asset] == 0)

    def _snapshot(self, asset, o, c):
        logc = self.logc[asset]
        rets = self.rets[asset]
        s = len(logc) - 1

        def lag(k):
            return logc[s] - logc[s - k] if s >= k else None

        vol = None
        er = None
        if s >= 48:
            w = rets[s - 47:s + 1]
            mean = math.fsum(w) / 48.0
            var = math.fsum(x * x for x in w) / 48.0 - mean * mean
            vol = math.sqrt(var) if var > 0 else 1e-5
            path = math.fsum(abs(x) for x in w)
            r48 = lag(48)
            er = abs(r48) / path if path > 0 else None
        r48, r8 = lag(48), lag(8)
        ts = None
        z48 = None
        z8 = None
        if vol:
            ts = (self.ema_f[asset] / self.ema_s[asset] - 1.0) / (vol * SQRT24)
            if r48 is not None:
                z48 = r48 / (vol * SQRT48)
            if r8 is not None:
                z8 = r8 / (vol * SQRT8)
        dd_high = None
        if s >= 47:
            hi48 = max(self.closes[asset][s - 47:s + 1])
            dd_high = math.log(float(c) / hi48) if hi48 > 0 else None
        return {
            "close": c / PBTC, "open": o / PBTC,
            "r1": rets[s] if s >= 1 else 0.0,
            "r4": lag(4), "r8": r8, "r24": lag(24), "r48": r48,
            "r96": lag(96), "vol48": vol, "er48": er, "ts": ts,
            "z48": z48, "z8": z8, "dd_high": dd_high,
            "ema_up": self.ema_f[asset] > self.ema_s[asset],
        }

    def on_line(self, asset, t, o, h, l, c):
        if self.cur_t is None or t != self.cur_t:
            if self.cur_t is not None:
                self.core.observe_step_equity(self.last_e / PBTC)
            self.cur_t = t
            self.step += 1
        self._process_fill(asset, o)
        cf = float(c)
        if self.closes[asset]:
            self.rets[asset].append(math.log(cf / self.closes[asset][-1]))
        else:
            self.rets[asset].append(0.0)
        self.closes[asset].append(cf)
        self.logc[asset].append(math.log(cf))
        if self.ema_f[asset] is None:
            self.ema_f[asset] = cf
            self.ema_s[asset] = cf
        else:
            self.ema_f[asset] += self.kf * (cf - self.ema_f[asset])
            self.ema_s[asset] += self.ks * (cf - self.ema_s[asset])
        self.latest[asset] = c
        snap = self._snapshot(asset, o, c)
        self.snaps[asset] = snap
        e = self.equity()
        self.last_e = e
        invested = sum(
            _value(self.qty[a], self.latest[a])
            for a in ASSETS if a in self.latest and self.qty[a]
        )
        pend_spend = sum(p[1] for p in self.pending.values() if p and p[0] == "buy")
        cash_pct = int((self.btc - pend_spend) * 100 // e) if e > 0 else 0
        port = {
            "step": self.step, "E": e / PBTC, "cash_pct": cash_pct,
            "invested_frac": invested / e if e > 0 else 0.0,
            "pending_frac": pend_spend / e if e > 0 else 0.0,
            "holding": {a: self.qty[a] > 0 for a in ASSETS},
            "trades": self.trades,
        }
        d = self.core.decide(asset, snap, self.snaps, port)
        if d[0] == "buy":
            spend = e * d[1] // 100
            if spend > self.btc - pend_spend or spend <= 0:
                return ("hold",)
            self.pending[asset] = ("buy", spend, self.step, d[2])
            return ("buy", d[1])
        if d[0] == "sell":
            want = e * d[1] // 100
            qty = want * PBTC // self.latest[asset]
            held = self.qty[asset]
            if qty >= held:
                qty = held
            if qty <= 0:
                return ("hold",)
            self.pending[asset] = ("sell", qty, self.step, None)
            return ("sell", d[1])
        return ("hold",)


def _is_int_str(s):
    return isinstance(s, str) and s.isdigit() and 0 < len(s) <= 20


def parse_candle(line):
    try:
        obj = json.loads(line)
    except Exception:
        return None
    if not isinstance(obj, dict):
        return None
    asset = obj.get("asset")
    if asset not in ASSETS:
        return None
    t = obj.get("t")
    if not isinstance(t, int) or isinstance(t, bool):
        return None
    vals = []
    for k in ("open", "high", "low", "close"):
        v = obj.get(k)
        if not _is_int_str(v):
            return None
        vals.append(int(v))
    o, h, l, c = vals
    if o <= 0 or c <= 0:
        return None
    return asset, t, o, h, l, c


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        if not line.strip():
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        candle = parse_candle(line)
        if candle is None:
            out.write('{"action":"hold"}\n')
            out.flush()
            continue
        try:
            action = bot.on_line(*candle)
        except Exception:
            action = ("hold",)
        if action[0] == "hold":
            out.write('{"action":"hold"}\n')
        else:
            out.write(json.dumps({"action": action[0], "pct": int(action[1])},
                                 separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
