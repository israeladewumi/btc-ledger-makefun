#!/usr/bin/env python3
"""Exact replica of make.fun btc-ledger engine (sim/btc-ledger/ledger.ts semantics).

Integer arithmetic throughout. Steps: list of steps; each step is a list of
candles (asset, t, o, h, l, c) in universe order. decide(asset, candle, state)
returns ('hold',) or ('buy'|'sell', pct).
"""
PBTC = 10**12
START = PBTC
FEE_NUM = 9970  # (10000-30)/10000
STEP_MS = 900000
UNIVERSE = ["ETH", "SOL", "RAY"]


def value(qty, price):
    return qty * price // PBTC


def after_fee(x):
    return x * FEE_NUM // 10000


class Engine:
    def __init__(self, steps, universe=UNIVERSE):
        self.universe = list(universe)
        self.steps = steps
        self.btc = START
        self.qty = {a: 0 for a in universe}
        self.latest = {}
        self.pending = []  # dicts: asset, side, amount(spend or qty), step
        self.trades = 0
        self.curve = [START]
        self.log = []

    def equity(self):
        e = self.btc
        for a in self.universe:
            if a in self.latest and self.qty[a]:
                e += value(self.qty[a], self.latest[a])
        return e

    def _fill_pending(self, step_idx, opens):
        """Fill pending orders from previous step at this step's opens, in decision order."""
        still = []
        for p in self.pending:
            a = p["asset"]
            if a not in opens:
                self.log.append((step_idx, a, "rejected", "no_candle"))
                continue
            op = opens[a]
            if p["side"] == "buy":
                spend = p["amount"]
                qty = after_fee(spend) * PBTC // op
                if qty == 0:
                    self.log.append((step_idx, a, "rejected", "zero_qty"))
                    continue
                self.btc -= spend
                self.qty[a] += qty
                self.trades += 1
                self.log.append((step_idx, a, "fill", "buy", op, qty))
            else:
                qty = p["amount"]
                if qty == 0:
                    self.log.append((step_idx, a, "rejected", "zero_qty"))
                    continue
                gross = value(qty, op)
                proceeds = after_fee(gross)
                self.qty[a] -= qty
                self.btc += proceeds
                self.trades += 1
                self.log.append((step_idx, a, "fill", "sell", op, qty))
        self.pending = still

    def run(self, decide):
        n = len(self.steps)
        for k, step in enumerate(self.steps):
            opens = {c[0]: c[2] for c in step}
            if k > 0:
                self._fill_pending(k, opens)
            # pending from last step never fills; handled by loop end
            for c in step:
                asset, t, o, h, l, cl = c
                self.latest[asset] = cl
                E = self.equity()
                d = decide(asset, c, self, E, k)
                self._apply_decision(asset, d, E, k, last=(k == n - 1))
            self.curve.append(self.equity())
        # orders decided on last step: rejected after_end (already not filled)
        # close all positions at latest close with fee
        F = self.btc
        for a in self.universe:
            if self.qty[a] and a in self.latest:
                F += after_fee(value(self.qty[a], self.latest[a]))
        self.curve.append(F)
        return self._score(F), F, self._drawdown()

    def _apply_decision(self, asset, d, E, k, last):
        if not d or d[0] == "hold":
            return
        side, pct = d
        if last:
            self.log.append((k, asset, "rejected", "after_end"))
            return
        if side == "buy":
            spend = E * pct // 100
            pending_spend = sum(p["amount"] for p in self.pending if p["side"] == "buy")
            if spend > self.btc - pending_spend:
                self.log.append((k, asset, "rejected", "insufficient_btc"))
                return
            self.pending.append({"asset": asset, "side": "buy", "amount": spend, "step": k})
        else:
            want = E * pct // 100
            latest = self.latest[asset]
            qty = want * PBTC // latest
            held = self.qty[asset] - sum(p["amount"] for p in self.pending if p["side"] == "sell" and p["asset"] == asset)
            if qty >= held:
                qty = held
            if held <= 0:
                self.log.append((k, asset, "rejected", "no_position"))
                return
            if qty == 0:
                self.log.append((k, asset, "rejected", "zero_qty"))
                return
            self.pending.append({"asset": asset, "side": "sell", "amount": qty, "step": k})

    def _drawdown(self):
        peak = self.curve[0]
        worst_num, worst_den = 1, 1
        for e in self.curve:
            if e > peak:
                peak = e
            # keep ratio e/peak minimized
            if e * worst_den < worst_num * peak:
                worst_num, worst_den = e, peak
        return worst_num, worst_den

    def _score(self, F):
        num, den = self._drawdown()
        return F * num // den


def score_of(curve, F):
    peak = curve[0]
    num, den = 1, 1
    for e in curve:
        if e > peak:
            peak = e
        if e * den < num * peak:
            num, den = e, peak
    return F * num // den, 1 - num / den
