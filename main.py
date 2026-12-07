#!/usr/bin/env python3
"""BTC Ledger challenger entry for the make.fun bounty
"BTC Ledger: Trade 14 Assets, Keep the Most BTC"
(u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4).

Protocol agent-fun/btc-ledger/v1: newline-delimited JSON on stdin, one candle
per line (ETH, SOL, RAY in BTC-quoted pBTC prices), exactly one decision
line per input line on stdout: {"action":"hold"} or
{"action":"buy"|"sell","pct":N} with whole-number N in [20, 100].

Strategy (see STRATEGY.md for the full evidence): the score is
final BTC x (1 - worst drawdown), so drawdown is taxed multiplicatively and
the 0.3% fee plus 20% minimum trade size punish activity. The bot holds BTC
cash by default and makes exactly two kinds of trade:

1. A mandatory minimal round trip (the >=1 filled trade rule): 20% of the
   quietest asset, bought on a down candle at a quiet moment and sold two
   steps later. Dip timing on the quietest asset measurably beats untimed
   timing in paired walk-forward tests (next-candle median +0.4..+1.0 bps
   vs -0.3 bps, win rate 51-54% vs 49%).
2. A rare extreme-trend trade: ETH only, when its 12h return is >= 4%, its
   trend-strength t-stat (EMA8/EMA32 spread over volatility) is >= 0.9, all
   three assets are up > 1.5% over 12h, and short momentum is positive.
   Window-relative studies show strength signals pay only as right-tail
   trades, so size is the 20% minimum with one pyramid into winners, a
   tight volatility-scaled trailing stop, an EMA-flip exit and a 18h time
   exit. It fires in ~2.5% of walk-forward windows.

A portfolio drawdown brake (liquidate at 2% drawdown, stop entering at
3.5%) protects the (1 - worst drawdown) factor. The bot replicates the
engine ledger exactly (next-open fills, 0.3% fee, equity marked at latest
closes), retries its mandatory round trip if a fill is rejected for a
missing candle, and is pure stdlib and fully deterministic.
"""
import json
import math
import sys

PBTC = 10**12
STEP_MS = 900000
ASSETS = ["ETH", "SOL", "RAY"]
TOTAL_STEPS = 288

P = dict(
    ema_fast=8,
    ema_slow=32,
    vol_window=48,
    warmup=40,
    fb_step=100,
    fb_force_step=220,
    fb_vol_max=0.0030,
    fb_dip=-0.002,
    fb_hold=2,
    tr_ret48=0.04,
    tr_ts=0.9,
    tr_breadth_ret=0.015,
    tr_size=20,
    tr_pyr_gain=0.015,
    tr_stop_k=4.0,
    tr_stop_min=0.010,
    tr_stop_max=0.025,
    tr_time_exit=72,
    tr_last_step=245,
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
    def __init__(self):
        self.p = P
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
            # The asset had no candle at the fill step: the order was
            # rejected. Re-arm the mandatory round trip / entry slot so a
            # missing candle cannot leave the bot tradeless.
            if side == "buy" and kind == "fallback" and self.fallback_state == 1:
                self.fallback_state = 0
            elif side == "buy" and kind == "trend" and st.kind is None:
                self.entries = max(0, self.entries - 1)
            return
        if side == "buy":
            qty = _after_fee(amount) * PBTC // o
            if qty == 0:
                if kind == "fallback" and self.fallback_state == 1:
                    self.fallback_state = 0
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
            if (not st.pyramided and ts is not None and ts >= p["tr_ts"]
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

        if self.trades == 0 and self.fallback_state == 0 and self.step >= p["fb_step"]:
            vols = {a: self._vol(self.st[a]) for a in ASSETS}
            vols = {a: v for a, v in vols.items() if v is not None}
            if vols:
                quiet = min(vols, key=vols.get)
                forced = self.step >= p["fb_force_step"]
                dip_ok = st.last_ret < p["fb_dip"] or forced
                vol_ok = vols[quiet] <= p["fb_vol_max"] or forced
                if asset == quiet and dip_ok and vol_ok:
                    self.fallback_state = 1
                    self.fallback_buy_step = self.step
                    return self._buy(asset, 20, E, t, "fallback")

        if self.entries >= p["max_entries"]:
            return ("hold",)
        if self.step > p["tr_last_step"] or self.step <= self.brake_until:
            return ("hold",)
        if self.step <= st.cooldown_until:
            return ("hold",)
        if ret48 is None or mom8 is None or vol is None or ts is None:
            return ("hold",)
        if asset != "ETH":
            return ("hold",)
        invested = sum(_value(self.qty[a], self.latest[a]) for a in ASSETS if a in self.latest and self.qty[a])
        if invested / Ef >= p["exposure_cap"]:
            return ("hold",)
        pending_spend = sum(s.pending[1] for s in self.st.values() if s.pending and s.pending[0] == "buy")
        cash_pct = int((self.btc - pending_spend) * 100 // E) if E > 0 else 0
        room_pct = int((p["exposure_cap"] - invested / Ef) * 100)
        ema_up = st.ema_f is not None and st.ema_s is not None and st.ema_f > st.ema_s
        if (ema_up and mom8 > 0 and ts >= p["tr_ts"] and ret48 >= p["tr_ret48"]
                and self._breadth48() == 3):
            size = min(p["tr_size"], room_pct, cash_pct)
            if size >= 20:
                self.entries += 1
                return self._buy(asset, size, E, t, "trend")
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
            out.write(json.dumps({"action": action[0], "pct": int(action[1])}, separators=(",", ":")) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
