#!/usr/bin/env python3
"""Challenger strategy for BTC Ledger (research version, parameterised). V2.

Evidence base (../results/signals-*.txt, window-signals.txt):
- Unconditional forward medians for ETH/SOL/RAY vs BTC are negative: cash base.
- Fallback dip-timing (quietest asset after a down candle) beats the standing
  fallback in paired walk-forward (win 51.7%, mean +0.02%): keep and tune it.
- Window-relative strength signals pay only as right-tail trades: frequent
  small losses, occasional large continuations, median hold-to-end drawdown
  ~4%. So the trend module uses early entries (48-step return + trend-strength
  t-stat + breadth), moderate size, one pyramid into winners, and tight
  volatility-scaled trailing stops to cut the left tail the score taxes.
- RAY strength reverts; SOL needs a higher bar than ETH. Capitulation dips
  (SOL 24h <= -5..-8%) bounce weakly: small size, tight stop/target.
Ledger replication matches the engine exactly (next-open fills, 0.3% fee).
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
    # fallback round trip
    fb_step=60,
    fb_force_step=220,
    fb_vol_max=0.0030,
    fb_dip=-0.001,
    fb_hold=1,
    fb_mode="quiet-dip",   # quiet-dip: quietest asset must be dipping; dipper-quiet: quietest among dippers
    # trend module (ret48 + trend-strength + breadth)
    tr_enabled=True,
    tr_ret48_eth=0.03,
    tr_ret48_sol=0.045,
    tr_ts=0.8,
    tr_breadth_ret=0.015,
    tr_breadth_min=2,
    tr_size=30,
    tr_pyramid=True,
    tr_pyr_gain=0.015,
    tr_stop_k=4.0,
    tr_stop_min=0.010,
    tr_stop_max=0.025,
    tr_time_exit=72,
    tr_last_step=245,
    # capitulation dip
    dip_enabled=True,
    dip_sol_ret=-0.06,
    dip_eth_ret=-0.08,
    dip_size=20,
    dip_target=0.015,
    dip_stop=0.010,
    dip_time_exit=32,
    dip_last_step=200,
    # risk / discipline
    exposure_cap=0.75,
    brake_dd=0.02,
    brake_cooldown=48,
    brake2_dd=0.035,
    max_entries=4,
    cooldown=24,
    flatten_step=280,
)


def _value(qty, price):
    return qty * price // PBTC


def _after_fee(x):
    return x * 9970 // 10000


class AssetState:
    __slots__ = ("closes", "ema_f", "ema_s", "rets", "sum_r", "sum_r2", "ret_head",
                 "pending", "entry_step", "peak_close", "entry_close", "kind",
                 "cooldown_until", "last_open", "last_ret", "pyramided")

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
        self.last_open = 0.0
        self.last_ret = 0.0
        self.pyramided = False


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
        self.fallback_state = 0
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

    def _breadth48(self):
        n = 0
        for a in ASSETS:
            r = self._ret(self.st[a], 48)
            if r is not None and r > self.p["tr_breadth_ret"]:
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
            st.last_ret = r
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
        ret48 = self._ret(st, 48)
        ret96 = self._ret(st, 96)

        if holding and st.kind == "fallback":
            if self.step >= self.fallback_buy_step + p["fb_hold"]:
                return self._sell(asset, 100, E)
            return ("hold",)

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
            if st.kind == "dip":
                if st.entry_close > 0 and cf >= st.entry_close * (1.0 + p["dip_target"]):
                    return self._sell(asset, 100, E)
                if st.entry_close > 0 and cf < st.entry_close * (1.0 - p["dip_stop"]):
                    return self._sell(asset, 100, E)
                if self.step - st.entry_step >= p["dip_time_exit"]:
                    return self._sell(asset, 100, E)
                return ("hold",)
            # trend exits: tight trailing stop (score taxes drawdown)
            if vol is not None:
                stop = min(max(p["tr_stop_k"] * vol, p["tr_stop_min"]), p["tr_stop_max"])
                if st.peak_close > 0 and cf < st.peak_close * (1.0 - stop):
                    return self._sell(asset, 100, E)
                if st.entry_close > 0 and cf < st.entry_close * (1.0 - stop):
                    return self._sell(asset, 100, E)
            if st.ema_f is not None and st.ema_s is not None and st.ema_f < st.ema_s:
                return self._sell(asset, 100, E)
            if self.step - st.entry_step >= p["tr_time_exit"]:
                return self._sell(asset, 100, E)
            # pyramid once into a winner at new highs
            if (p["tr_pyramid"] and not st.pyramided and ts is not None and ts >= p["tr_ts"]
                    and st.entry_close > 0 and cf >= st.entry_close * (1.0 + p["tr_pyr_gain"])
                    and cf >= st.peak_close * 0.999 and self.step <= p["tr_last_step"]):
                invested = sum(_value(self.qty[a], self.latest[a]) for a in ASSETS if a in self.latest and self.qty[a])
                room_pct = int((p["exposure_cap"] - invested / Ef) * 100)
                pending_spend = sum(s.pending[1] for s in self.st.values() if s.pending and s.pending[0] == "buy")
                cash_pct = int((self.btc - pending_spend) * 100 // E) if E > 0 else 0
                add = min(p["tr_size"], room_pct, cash_pct)
                if add >= 20:
                    return self._buy(asset, add, E, t, "trend")
            return ("hold",)

        if self.step < p["warmup"]:
            return ("hold",)

        # fallback minimal round trip
        if self.trades == 0 and self.fallback_state == 0 and self.step >= p["fb_step"]:
            vols = {a: self._vol(self.st[a]) for a in ASSETS}
            vols = {a: v for a, v in vols.items() if v is not None}
            if vols:
                forced = self.step >= p["fb_force_step"]
                if p["fb_mode"] == "dipper-quiet":
                    dippers = {a: v for a, v in vols.items() if self.st[a].last_ret < p["fb_dip"]}
                    pool = dippers if dippers else (vols if forced else {})
                else:
                    pool = vols
                if pool:
                    quiet = min(pool, key=pool.get)
                    dip_ok = st.last_ret < p["fb_dip"] or forced or p["fb_mode"] == "dipper-quiet"
                    vol_ok = vols[quiet] <= p["fb_vol_max"] or forced
                    if asset == quiet and dip_ok and vol_ok:
                        self.fallback_state = 1
                        self.fallback_buy_step = self.step
                        return self._buy(asset, 20, E, t, "fallback")

        if self.entries >= p["max_entries"]:
            return ("hold",)
        if self.step <= self.brake_until:
            return ("hold",)
        if self.step <= st.cooldown_until:
            return ("hold",)
        if ret48 is None or ret96 is None or mom8 is None or vol is None or ts is None:
            return ("hold",)
        invested = sum(_value(self.qty[a], self.latest[a]) for a in ASSETS if a in self.latest and self.qty[a])
        if invested / Ef >= p["exposure_cap"]:
            return ("hold",)
        pending_spend = sum(s.pending[1] for s in self.st.values() if s.pending and s.pending[0] == "buy")
        cash_pct = int((self.btc - pending_spend) * 100 // E) if E > 0 else 0
        room_pct = int((p["exposure_cap"] - invested / Ef) * 100)
        ema_up = st.ema_f is not None and st.ema_s is not None and st.ema_f > st.ema_s

        # trend entry: early, gated, right-tail trade
        if p["tr_enabled"] and self.step <= p["tr_last_step"] and ema_up and mom8 > 0 and ts >= p["tr_ts"]:
            thresh = None
            if asset == "ETH":
                thresh = p["tr_ret48_eth"]
            elif asset == "SOL":
                thresh = p["tr_ret48_sol"]
            if thresh is not None and ret48 >= thresh and self._breadth48() >= p["tr_breadth_min"]:
                size = min(p["tr_size"], room_pct, cash_pct)
                if size >= 20:
                    self.entries += 1
                    return self._buy(asset, size, E, t, "trend")

        # capitulation dip: first up candle with short momentum after washout
        if p["dip_enabled"] and not self.brake2 and self.step <= p["dip_last_step"] and mom8 > 0:
            thresh = None
            if asset == "SOL":
                thresh = p["dip_sol_ret"]
            elif asset == "ETH":
                thresh = p["dip_eth_ret"]
            if thresh is not None and ret96 <= thresh and cf > st.last_open:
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
