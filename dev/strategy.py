#!/usr/bin/env python3
"""BTC Ledger strategy v3: cash-plus base with strict trend + dip overlays.

Walk-forward evidence (Binance 15m ratios, 356 disjoint 72h windows):
unconditional trend/momentum signals have ~zero forward edge after fees, and
a naive trend follower scores median 0.985 vs 0.9976 for a single minimal
round trip ("cash+"). The exploitable structure is conditional: strong,
broad, already-established trends and post-capitulation bounces. So the bot
sits in BTC cash by default and only trades when those rare conditions hold,
with trailing stops and a portfolio drawdown brake protecting the score's
(1 - worst drawdown) factor. A guaranteed minimal round trip satisfies the
>=1 filled trade rule if no overlay ever triggers.

The Bot replicates the engine ledger exactly (fills at next open, 0.3% fee,
E = BTC + positions at latest closes). Pure and deterministic.
"""
import math

PBTC = 10**12
STEP_MS = 900000
ASSETS = ["ETH", "SOL", "RAY"]
TOTAL_STEPS = 288

DEFAULT_PARAMS = dict(
    ema_fast=8,
    ema_slow=32,
    vol_window=48,
    warmup=40,
    # trend tiers (ret96 = 24h log return; only extreme established trends persist)
    tierA_ret=0.05,       # ETH extreme trend (only measured persistence)
    tierA_size=20,
    tierB_ret=9.9,        # disabled: no measured edge
    tierB_size=35,
    tierC_ret=9.9,        # broad moderate tier disabled (no measured edge)
    tierC_ts=0.7,
    tierC_size=35,
    late_step=220,
    late_ret_add=0.015,
    breadth_min=2,
    breadth_ts=0.4,
    exposure_cap=0.6,
    stop_k=6.0,
    stop_min=0.018,
    stop_max=0.04,
    trend_time_exit=144,
    pyramid=False,
    # dip overlay (24h capitulation bounce)
    dip_enabled=False,    # disabled: capitulation bounces do not cover fees
    dip_ret96=-0.06,
    dip_size=25,
    dip_target=0.02,
    dip_stop=0.016,
    dip_time_exit=56,
    dip_last_step=150,
    # portfolio brake
    brake_dd=0.02,
    brake_cooldown=48,
    brake2_dd=0.04,
    # discipline
    max_entries=2,
    cooldown=16,
    last_entry_step=252,
    flatten_step=280,
    fallback_step=100,
    fallback_force_step=200,
    fallback_vol_max=0.0028,
    fallback_dip_only=False,
    fallback_hold=1,
)


def _value(qty, price):
    return qty * price // PBTC


def _after_fee(x):
    return x * 9970 // 10000


class AssetState:
    __slots__ = ("closes", "ema_f", "ema_s", "rets", "sum_r", "sum_r2", "ret_head",
                 "pending", "entry_step", "peak_close", "entry_close", "kind",
                 "cooldown_until", "pyramided", "last_open")

    def __init__(self):
        self.closes = []
        self.ema_f = None
        self.ema_s = None
        self.rets = []
        self.sum_r = 0.0
        self.sum_r2 = 0.0
        self.ret_head = 0
        self.pending = None
        self.entry_step = -10**9
        self.peak_close = 0.0
        self.entry_close = 0.0
        self.kind = None
        self.cooldown_until = -1
        self.pyramided = False
        self.last_open = 0.0


class Bot:
    def __init__(self, params=None):
        self.p = dict(DEFAULT_PARAMS)
        if params:
            self.p.update(params)
        self.btc = PBTC
        self.qty = {a: 0 for a in ASSETS}
        self.latest = {}
        self.st = {a: AssetState() for a in ASSETS}
        self.t0 = None
        self.step = 0
        self.cur_t = None
        self.last_E = PBTC
        self.peak_eq = float(PBTC)
        self.step_eq = float(PBTC)
        self.brake_until = -1
        self.brake2 = False
        self.trades = 0
        self.entries = 0
        self.fallback_state = 0  # 0 idle, 1 bought (waiting to sell), 2 done
        self.fallback_buy_step = -1
        self.kf = 2.0 / (self.p["ema_fast"] + 1)
        self.ks = 2.0 / (self.p["ema_slow"] + 1)

    def equity(self):
        e = self.btc
        for a in ASSETS:
            if a in self.latest and self.qty[a]:
                e += _value(self.qty[a], self.latest[a])
        return e

    def _process_fill(self, asset, t, o):
        st = self.st[asset]
        if st.pending is None:
            return
        side, amount, pt, kind = st.pending
        st.pending = None
        if t != pt + STEP_MS:
            return
        if side == "buy":
            qty = _after_fee(amount) * PBTC // o
            if qty == 0:
                return
            self.btc -= amount
            self.qty[asset] += qty
            self.trades += 1
            if st.kind is None:
                st.entry_step = self.step
                st.entry_close = float(o)
                st.peak_close = float(o)
                st.kind = kind
                st.pyramided = False
            else:
                st.pyramided = True
        else:
            if amount == 0:
                return
            self.qty[asset] -= amount
            self.btc += _after_fee(_value(amount, o))
            self.trades += 1
            if self.qty[asset] == 0:
                was_fallback = st.kind == "fallback"
                st.kind = None
                st.cooldown_until = self.step + self.p["cooldown"]
                if was_fallback and self.fallback_state == 1:
                    self.fallback_state = 2

    def _vol(self, st):
        n = len(st.rets) - st.ret_head
        if n < 8:
            return None
        m = st.sum_r / n
        var = st.sum_r2 / n - m * m
        return max(math.sqrt(var) if var > 0 else 0.0, 1e-5)

    def _ts(self, st, vol):
        if st.ema_f is None or st.ema_s is None or vol is None:
            return None
        return (st.ema_f / st.ema_s - 1.0) / (vol * math.sqrt(24.0))

    def _ret(self, st, k):
        if len(st.closes) <= k:
            return None
        return math.log(st.closes[-1] / st.closes[-1 - k])

    def _breadth(self):
        n = 0
        for a in ASSETS:
            s = self.st[a]
            tsv = self._ts(s, self._vol(s))
            if tsv is not None and tsv > self.p["breadth_ts"]:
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
        self._process_fill(asset, t, o)
        cf = float(c)
        st.last_open = float(o)
        if st.closes:
            r = math.log(cf / st.closes[-1])
            st.rets.append(r)
            st.sum_r += r
            st.sum_r2 += r * r
            if len(st.rets) - st.ret_head > p["vol_window"]:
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
        holding = self.qty[asset] > 0
        if holding and cf > st.peak_close:
            st.peak_close = cf

        peak_ref = max(self.peak_eq, self.step_eq)
        dd_now = 1.0 - Ef / peak_ref if peak_ref > 0 else 0.0
        vol = self._vol(st)
        ts = self._ts(st, vol)
        mom8 = self._ret(st, 8)
        ret96 = self._ret(st, 96)

        # fallback sell (minimal round trip in progress)
        if holding and st.kind == "fallback":
            if self.step >= self.fallback_buy_step + p["fallback_hold"]:
                return self._sell(asset, 100, E)
            return ("hold",)

        # ---- exits ----
        if holding:
            if self.step >= p["flatten_step"]:
                return self._sell(asset, 100, E)
            if dd_now >= p["brake2_dd"]:
                self.brake2 = True
                self.brake_until = TOTAL_STEPS + 1
                return self._sell(asset, 100, E)
            if dd_now >= p["brake_dd"]:
                self.brake_until = max(self.brake_until, self.step + p["brake_cooldown"])
                return self._sell(asset, 100, E)
            if vol is not None:
                stop = min(max(p["stop_k"] * vol, p["stop_min"]), p["stop_max"])
                if st.kind == "dip":
                    stop = p["dip_stop"]
                if st.peak_close > 0 and cf < st.peak_close * (1.0 - stop):
                    return self._sell(asset, 100, E)
                if st.entry_close > 0 and cf < st.entry_close * (1.0 - stop):
                    return self._sell(asset, 100, E)
            held_steps = self.step - st.entry_step
            if st.kind == "dip":
                if st.entry_close > 0 and cf >= st.entry_close * (1.0 + p["dip_target"]):
                    return self._sell(asset, 100, E)
                if ts is not None and ts > 0.8 and cf > st.ema_s:
                    st.kind = "trend"  # bounce became a trend: ride it
                elif held_steps >= p["dip_time_exit"]:
                    return self._sell(asset, 100, E)
            else:
                if st.ema_f is not None and st.ema_s is not None and st.ema_f < st.ema_s:
                    return self._sell(asset, 100, E)
                if held_steps >= p["trend_time_exit"]:
                    return self._sell(asset, 100, E)
                # pyramid once into a winning trend at new highs
                if (p["pyramid"] and not st.pyramided and ts is not None
                        and ts >= p["tierC_ts"] and cf >= st.peak_close * 0.999
                        and st.entry_close > 0 and cf > st.entry_close * 1.015
                        and self.step <= p["last_entry_step"]):
                    invested = sum(_value(self.qty[a], self.latest[a]) for a in ASSETS if a in self.latest and self.qty[a])
                    room_pct = int((p["exposure_cap"] - invested / Ef) * 100)
                    add = min(20, room_pct)
                    pending_spend = sum(s.pending[1] for s in self.st.values() if s.pending and s.pending[0] == "buy")
                    cash_pct = int((self.btc - pending_spend) * 100 // E) if E > 0 else 0
                    add = min(add, cash_pct)
                    if add >= 20:
                        return self._buy(asset, add, E, t, "trend")
            return ("hold",)

        # ---- entries ----
        if self.step < p["warmup"]:
            return ("hold",)
        # fallback minimal round trip if nothing has traded: pick the
        # lowest-volatility asset at a quiet moment to minimise price risk
        if self.trades == 0 and self.fallback_state == 0 and self.step >= p["fallback_step"]:
            vols = {a: self._vol(self.st[a]) for a in ASSETS}
            vols = {a: v for a, v in vols.items() if v is not None}
            if vols:
                quiet = min(vols, key=vols.get)
                last_ret = st.rets[-1] if st.rets else 0.0
                dip_ok = last_ret < 0 or not p.get("fallback_dip_only", False)
                if asset == quiet and dip_ok and (vols[quiet] <= p["fallback_vol_max"] or self.step >= p["fallback_force_step"]):
                    self.fallback_state = 1
                    self.fallback_buy_step = self.step
                    return self._buy(asset, 20, E, t, "fallback")
            # otherwise fall through: an overlay trade also satisfies the rule
        if self.entries >= p["max_entries"]:
            return ("hold",)
        if self.step > p["last_entry_step"] or self.step <= self.brake_until:
            return ("hold",)
        if self.step <= st.cooldown_until:
            return ("hold",)
        if ts is None or ret96 is None or mom8 is None or vol is None:
            return ("hold",)
        invested = sum(_value(self.qty[a], self.latest[a]) for a in ASSETS if a in self.latest and self.qty[a])
        if invested / Ef >= p["exposure_cap"]:
            return ("hold",)
        pending_spend = sum(s.pending[1] for s in self.st.values() if s.pending and s.pending[0] == "buy")
        cash_pct = int((self.btc - pending_spend) * 100 // E) if E > 0 else 0
        room_pct = int((p["exposure_cap"] - invested / Ef) * 100)

        # trend tiers: only extreme established trends persist after fees
        late_add = p["late_ret_add"] if self.step > p["late_step"] else 0.0
        breadth = self._breadth()
        ema_up = st.ema_f is not None and st.ema_s is not None and st.ema_f > st.ema_s
        size = None
        if ema_up and mom8 > 0 and breadth >= p["breadth_min"]:
            if asset == "ETH" and ret96 >= p["tierA_ret"] + late_add:
                size = p["tierA_size"]
            elif ret96 >= p["tierB_ret"] + late_add:
                size = p["tierB_size"]
            elif ret96 >= p["tierC_ret"] + late_add and ts >= p["tierC_ts"] and breadth >= 3:
                size = p["tierC_size"]
        if size is not None:
            size = min(size, room_pct, cash_pct)
            if size >= 20:
                self.entries += 1
                return self._buy(asset, size, E, t, "trend")
            return ("hold",)

        # dip overlay: 24h capitulation bounce
        if (p["dip_enabled"] and not self.brake2 and self.step <= p["dip_last_step"]
                and ret96 <= p["dip_ret96"] and cf > st.last_open and ts > -2.2):
            size = min(p["dip_size"], room_pct, cash_pct)
            if size >= 20:
                self.entries += 1
                return self._buy(asset, size, E, t, "dip")
        return ("hold",)

    def _buy(self, asset, pct, E, t, kind):
        spend = E * pct // 100
        pending_spend = sum(s.pending[1] for s in self.st.values() if s.pending and s.pending[0] == "buy")
        if spend > self.btc - pending_spend or spend <= 0:
            return ("hold",)
        self.st[asset].pending = ("buy", spend, t, kind)
        return ("buy", pct)

    def _sell(self, asset, pct, E):
        want = E * pct // 100
        latest = self.latest[asset]
        qty = want * PBTC // latest
        held = self.qty[asset]
        if qty >= held:
            qty = held
        if qty <= 0:
            return ("hold",)
        self.st[asset].pending = ("sell", qty, self.cur_t, None)
        return ("sell", pct)


def make_decide(params=None):
    bot = Bot(params)

    def decide(asset, candle, engine, E, k):
        a, t, o, h, l, c = candle
        return bot.on_line(a, t, o, h, l, c)

    decide.bot = bot
    return decide
