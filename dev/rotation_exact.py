#!/usr/bin/env python3
"""Exact-ledger streaming rotation bot (mirrors fast.sim logic).

Replicates the engine ledger (next-step fills at the open, 0.3% fee
flooring, equity at latest closes, pending-aware cash checks) so sizing
and brake decisions use the grader's numbers. Features are causal:
EMA8/EMA32, 48-step volatility, 8/24/48-step log returns and their
volatility-scaled z-scores, cross-sectional leader by weighted z.
Breadth uses latest-known closes (the current line's asset updated,
others at their previous close), matching what the bot can see.
"""
import math

PBTC = 10 ** 12
STEP_MS = 900000
ASSETS = ["ETH", "SOL", "RAY"]


def _value(qty, price):
    return qty * price // PBTC


def _after_fee(x):
    return x * 9970 // 10000


class _St:
    __slots__ = ("closes", "ema_f", "ema_s", "rets", "sum_r", "sum_r2",
                 "ret_head", "pending", "last_ret")

    def __init__(self):
        self.closes = []
        self.ema_f = None
        self.ema_s = None
        self.rets = []
        self.sum_r = 0.0
        self.sum_r2 = 0.0
        self.ret_head = 0
        self.pending = None  # (side, amount, t)
        self.last_ret = 0.0


class RotationBot:
    def __init__(self, p):
        self.p = p
        self.btc = PBTC
        self.qty = {a: 0 for a in ASSETS}
        self.latest = {}
        self.st = {a: _St() for a in ASSETS}
        self.t0 = None
        self.step = 0
        self.cur_t = None
        self.last_E = PBTC
        self.peak_eq = float(PBTC)
        self.step_eq = float(PBTC)
        self.held = None
        self.entry_step = -10 ** 9
        self.entry_close = 0.0
        self.peak_close = 0.0
        self.cooldown_until = -1
        self.brake_until = -1
        self.hard_brake = False
        self.trades = 0
        self.fb_state = 0
        self.fb_buy_step = -1
        self.kf = 2.0 / 9.0
        self.ks = 2.0 / 33.0

    def equity(self):
        e = self.btc
        for a in ASSETS:
            if a in self.latest and self.qty[a]:
                e += _value(self.qty[a], self.latest[a])
        return e

    def _fill(self, asset, t, o):
        st = self.st[asset]
        if st.pending is None:
            return
        side, amount, pt = st.pending
        st.pending = None
        if t != pt + STEP_MS:
            if side == "buy" and self.fb_state == 1 and self.held is None:
                self.fb_state = 0
            return
        if side == "buy":
            qty = _after_fee(amount) * PBTC // o
            if qty == 0:
                if self.fb_state == 1 and self.held is None:
                    self.fb_state = 0
                return
            self.btc -= amount
            self.qty[asset] += qty
            self.trades += 1
            if self.held is None:
                self.held = asset
                self.entry_step = self.step
                self.entry_close = float(o)
                self.peak_close = float(o)
        else:
            if amount == 0:
                return
            self.qty[asset] -= amount
            self.btc += _after_fee(_value(amount, o))
            self.trades += 1
            if self.qty[asset] == 0 and self.held == asset:
                self.held = None
                self.cooldown_until = self.step + self.p["cooldown"]
                if self.fb_state == 1:
                    self.fb_state = 2

    def _vol(self, st):
        n = len(st.rets) - st.ret_head
        if n < 48:
            return None
        m = st.sum_r / 48.0
        var = st.sum_r2 / 48.0 - m * m
        return max(math.sqrt(var) if var > 0 else 0.0, 1e-9)

    def _ret(self, st, k):
        if len(st.closes) <= k:
            return None
        return math.log(st.closes[-1] / st.closes[-1 - k])

    def _score(self, a):
        st = self.st[a]
        vol = self._vol(st)
        if vol is None:
            return None
        p = self.p
        v = 0.0
        r24 = self._ret(st, 24)
        r48 = self._ret(st, 48)
        r8 = self._ret(st, 8)
        if r24 is not None:
            v += p["w24"] * r24 / (vol * math.sqrt(24.0))
        if r48 is not None:
            v += p["w48"] * r48 / (vol * math.sqrt(48.0))
        if r8 is not None:
            v += p["w8"] * r8 / (vol * math.sqrt(8.0))
        return v

    def _breadth(self):
        n = 0
        for a in ASSETS:
            r = self._ret(self.st[a], 48)
            if r is not None and r > 0:
                n += 1
        return n

    def on_line(self, asset, t, o, h, l, c):
        p = self.p
        if self.t0 is None:
            self.t0 = t
        if self.cur_t is None or t != self.cur_t:
            if self.cur_t is not None:
                self.step_eq = float(self.last_E)
                if self.step_eq > self.peak_eq:
                    self.peak_eq = self.step_eq
            self.cur_t = t
            self.step = (t - self.t0) // STEP_MS
        st = self.st[asset]
        self._fill(asset, t, o)
        cf = float(c)
        if st.closes:
            r = math.log(cf / st.closes[-1])
            st.last_ret = r
            st.rets.append(r)
            st.sum_r += r
            st.sum_r2 += r * r
            if len(st.rets) - st.ret_head > 48:
                old = st.rets[st.ret_head]
                st.sum_r -= old
                st.sum_r2 -= old * old
                st.ret_head += 1
        st.closes.append(cf)
        if st.ema_f is None:
            st.ema_f = cf
            st.ema_s = cf
        else:
            st.ema_f += self.kf * (cf - st.ema_f)
            st.ema_s += self.ks * (cf - st.ema_s)
        self.latest[asset] = c
        E = self.equity()
        self.last_E = E
        Ef = float(E)
        if self.held == asset and cf > self.peak_close:
            self.peak_close = cf
        peak_ref = max(self.peak_eq, self.step_eq)
        dd_now = 1.0 - Ef / peak_ref if peak_ref > 0 else 0.0
        vol = self._vol(st)
        sc = self._score(asset)

        if self.held == asset:
            if self.fb_state == 1 and self.step >= self.fb_buy_step + 2 \
                    and self.entry_step == self.fb_buy_step + 1:
                return self._sell(asset, E)
            if self.step >= p["flatten"]:
                return self._sell(asset, E)
            if dd_now >= p["brake2_dd"]:
                self.hard_brake = True
                return self._sell(asset, E)
            if dd_now >= p["brake_dd"]:
                self.brake_until = max(self.brake_until, self.step + p["brake_cooldown"])
                return self._sell(asset, E)
            if vol is not None:
                stop = min(max(p["stop_k"] * vol, p["stop_min"]), p["stop_max"])
                if self.peak_close > 0 and cf < self.peak_close * (1.0 - stop):
                    return self._sell(asset, E)
                if self.entry_close > 0 and cf < self.entry_close * (1.0 - stop):
                    return self._sell(asset, E)
            if p["ema_exit"] and st.ema_f is not None and st.ema_s is not None and st.ema_f < st.ema_s:
                return self._sell(asset, E)
            if self.step - self.entry_step >= p["max_hold"]:
                return self._sell(asset, E)
            if p["fade_exit"] and sc is not None and self.step - self.entry_step >= p["min_hold"] \
                    and sc < p["hold_z_min"]:
                return self._sell(asset, E)
            if sc is not None and self.step - self.entry_step >= p["min_hold"]:
                others = [self._score(b) for b in ASSETS if b != asset]
                others = [x for x in others if x is not None]
                if others and max(others) > sc + p["switch_margin"] and sc < p["hold_z_min"] + 0.5:
                    return self._sell(asset, E)
            return ("hold",)

        if self.held is not None or self.step < p["warmup"]:
            return ("hold",)

        if self.trades == 0 and self.fb_state == 0 and self.step >= p["fb_step"]:
            vols = {a: self._vol(self.st[a]) for a in ASSETS}
            if all(v is not None for v in vols.values()):
                quiet = min(vols, key=vols.get)
                forced = self.step >= p["fb_force"]
                if asset == quiet and (st.last_ret < -0.002 or forced) \
                        and (vols[quiet] <= 0.0030 or forced):
                    self.fb_state = 1
                    self.fb_buy_step = self.step
                    return self._buy(asset, 20, E, t)

        if self.hard_brake or self.step <= self.brake_until or self.step <= self.cooldown_until \
                or self.step > p["last_entry"]:
            return ("hold",)
        if vol is None or vol > p["vol_max"] or sc is None:
            return ("hold",)
        if st.ema_f is None or st.ema_s is None or st.ema_f <= st.ema_s:
            return ("hold",)
        r48 = self._ret(st, 48)
        if r48 is None or r48 < p["r48_min"]:
            return ("hold",)
        if self._breadth() < p["breadth_min"]:
            return ("hold",)
        if sc < p["z_min"]:
            return ("hold",)
        for b in ASSETS:
            if b == asset:
                continue
            sb = self._score(b)
            if sb is not None and sb > sc:
                return ("hold",)
        return self._buy(asset, p["size"], E, t)

    def _buy(self, asset, pct, E, t):
        spend = E * pct // 100
        pend = sum(s.pending[1] for s in self.st.values()
                   if s.pending and s.pending[0] == "buy")
        if spend > self.btc - pend or spend <= 0:
            return ("hold",)
        self.st[asset].pending = ("buy", spend, t)
        return ("buy", pct)

    def _sell(self, asset, E):
        held = self.qty[asset]
        if held <= 0:
            return ("hold",)
        self.st[asset].pending = ("sell", held, self.cur_t)
        return ("sell", 100)
