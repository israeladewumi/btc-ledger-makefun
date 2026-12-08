# BTC Ledger — make.fun entry

[![Bounty](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/israeladewumi/btc-ledger-makefun/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/israeladewumi/btc-ledger-makefun/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

Entry for the [make.fun](https://make.fun) bounty **"BTC Ledger: Trade 14
Assets, Keep the Most BTC"** — a 72-hour paper-trading contest over 288
fifteen-minute steps in ETH/SOL/RAY quoted against BTC, scored by
`final BTC × (1 − worst drawdown)`.

`main.py` (v4) is a capital-preservation bot built for that scoring rule:
it holds BTC by default, takes one dip-timed minimal round trip to satisfy
the ≥1 filled-trade rule, and compounds only in confirmed broad ETH trends
(48-step return above 4.75% with every asset up more than 2% over 12h),
sized by a fixed risk budget over stop distance and pyramided with up to
three full-size adds at new highs. Exits protect the drawdown factor:
volatility-scaled stops, a losing-position-only shock exit, trend-flip and
fade exits, a 72-step time exit, flattening at step 280, and a 1.5%
drawdown brake. Full evidence, including the B-vs-D configuration choice
and its thin held-out margins, is in [STRATEGY.md](STRATEGY.md).

## Run

```bash
python3 main.py < candles.ndjson > decisions.ndjson
```

Reads newline-delimited candle JSON on stdin (`agent-fun/btc-ledger/v1`),
writes exactly one decision per line on stdout. Python 3 stdlib only,
deterministic: no clock reads, no randomness, no network.

## Layout

- `main.py` — the entry (standalone, shipped configuration D as typed literals)
- `STRATEGY.md` — scoring analysis, walk-forward results, configuration choice
- `dev/` — research code: engine replica, walk-forward harness
  (`dev/final_eval.py`), protocol mock test (`dev/mock_test.py`),
  base parameters (`dev/final_params.py`) and candidate overlays
  (`dev/params_B.json`, `dev/params_D.json`)
- `results/` — exact walk-forward evaluation logs

MIT licensed.
