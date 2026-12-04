# BTC Ledger — make.fun entry

[![Bounty](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/israeladewumi/btc-ledger-makefun/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/israeladewumi/btc-ledger-makefun/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

Entry for the [make.fun](https://make.fun) bounty **"BTC Ledger: Trade 14
Assets, Keep the Most BTC"** — a 72-hour paper-trading contest over 288
fifteen-minute steps in ETH/SOL/RAY quoted against BTC, scored by
`final BTC × (1 − worst drawdown)`.

`main.py` is a capital-preservation bot built for that scoring rule: it
holds BTC by default, takes one minimal round trip in the quietest asset
to satisfy the ≥1-trade rule, and adds a single minimum-size ETH position
only in an extreme established uptrend — the one signal that showed
forward persistence across 356 walk-forward windows. Everything else
(trend following, dip buying, buy-and-hold) tested worse than doing
almost nothing, so the bot does almost nothing, carefully.

Walk-forward (356 disjoint 72h windows, Binance history converted to the
harness's BTC-quoted candles): median score **0.9976**, median worst
drawdown **0.12%**, vs 0.943 for buy-and-hold and 0.59 for the house
momentum baseline. Full evidence in [STRATEGY.md](STRATEGY.md).

## Run

```bash
python3 main.py < candles.ndjson > decisions.ndjson
```

Reads newline-delimited candle JSON on stdin (`agent-fun/btc-ledger/v1`),
writes one decision per line. Python 3 stdlib only, deterministic.

## Layout

- `main.py` — the entry (standalone)
- `STRATEGY.md` — scoring analysis, signal studies, walk-forward results
- `dev/` — research code: engine replica, backtest/walk-forward harness,
  parameter searches, mock protocol tests (market data not committed;
  regenerate with `dev/fetch_one.py` and `dev/prep_data.py`)

MIT licensed.
