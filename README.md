# BTC Ledger — make.fun challenger entry

[![Bounty](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/israeladewumi/btc-ledger-makefun/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![Reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/israeladewumi/btc-ledger-makefun/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

Challenger entry for the [make.fun](https://make.fun) bounty **"BTC Ledger:
Trade 14 Assets, Keep the Most BTC"** — a 72-hour paper-trading contest
over 288 fifteen-minute steps in ETH/SOL/RAY quoted against BTC, scored by
`final BTC × (1 − worst drawdown)`.

`main.py` holds BTC by default, takes one dip-timed minimal round trip in
the quietest asset to satisfy the ≥1-trade rule, and adds a single
minimum-size ETH position only in a rare, broad, high-trend-strength
surge (12h return ≥ 4%, trend t-stat ≥ 0.9, all assets up) with a tight
trailing stop and a drawdown brake. It was built under a hard swap gate
against the standing entry and passes it: practice-window score
**1,001,759,043,939** vs 997,804,706,972, held-out walk-forward paired win
63.0% with mean +0.00025. Full evidence in [STRATEGY.md](STRATEGY.md).

## Run

```bash
python3 main.py < candles.ndjson > decisions.ndjson
```

Reads newline-delimited candle JSON on stdin (`agent-fun/btc-ledger/v1`),
writes one decision per line. Python 3 stdlib only, deterministic.

## Layout

- `main.py` — the entry (standalone)
- `STRATEGY.md` — scoring analysis, signal studies, walk-forward results
- `dev/` — research code: engine replica, signal studies, walk-forward
  harness, parameter grids, mock protocol tests (market data not
  committed)

MIT licensed.
