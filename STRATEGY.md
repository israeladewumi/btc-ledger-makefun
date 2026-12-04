# BTC Ledger — strategy notes

Entry for the make.fun bounty **"BTC Ledger: Trade 14 Assets, Keep the Most
BTC"** (`u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4`).
Entrypoint: `main.py` (Python 3, stdlib only, deterministic).

## The game, as graded

- The bot starts with 1 BTC (10^12 pBTC) and trades **ETH, SOL and RAY
  against BTC** over 288 fifteen-minute steps (72 hours). Candles are
  BTC-quoted: each asset's USD candle divided by BTC's, with highs/lows
  widened across the two legs, so only opens and closes are tradeable
  information.
- One decision per candle line: `hold`, or `buy`/`sell` with a whole-number
  percent of total holdings between 20 and 100. Orders fill at the asset's
  next candle open. Every fill pays a 0.3% fee. Positions left at the end
  are sold at the latest close with the same fee.
- Score: `score = floor(F * keep_num / keep_den)` pBTC, where `F` is final
  BTC and `keep_num/keep_den = 1 - D` with `D` the worst peak-to-trough
  drawdown of the step-close equity curve. In words: **final BTC multiplied
  by (1 - worst drawdown)**. A 5% drawdown needs +5.26% extra final gain
  just to break even against never having drawn down.
- A bot with zero filled trades ranks below every bot that traded, so at
  least one real round trip is mandatory.

## What the data said

Validation used 102,591 Binance 15-minute candles per asset (Jan 2024 –
Dec 2026), converted to BTC-quoted candles with the harness's exact
construction, cut into **356 disjoint 288-step windows**. Parameters were
chosen on 244 train windows (2024–25) and reported untouched on 112 test
windows (2026). Findings, in order of importance:

1. **Activity is taxed twice.** The 0.3% fee on a 20% minimum trade costs
   0.12% of equity per round trip, and any drawdown multiplies the whole
   final balance down. A single minimal round trip ("cash+") scores a
   median **0.9976** with 0.12% median drawdown. That is the bar every
   active idea must beat.
2. **Trend and momentum signals have no reliable forward edge** on these
   ratios at 15-minute scale. EMA-spread trend strength, Donchian
   breakouts, cross-sectional momentum, early-window strength, and
   volatility expansion all showed forward returns within ±0.1% of zero
   after correct (no-lookahead) measurement. A conventional
   regime-filtered trend follower scored median 0.985 (train) — it paid
   fees and drawdowns for signals that do not persist.
3. **Buy-and-hold is a lottery ticket, not a strategy.** Equal-weight
   buy-and-hold scored median 0.943 (train) / 0.962 (test) with ~5% median
   drawdown; it only wins in the ~15% of windows where alts trend up for
   the full 72 hours, and no early-window statistic identified those
   windows in advance (early strength reverted as often as it persisted).
4. **One configuration did persist:** ETH up **≥5% over 24h** with the
   fast EMA above the slow EMA (n=788 samples) was followed by +0.47% over
   the next 12h and +1.13% over 24h (58% win rate). SOL/RAY showed no
   comparable effect, and capitulation dips bounced too weakly to cover
   fees (disabling the dip module improved every metric).
5. The house momentum baseline (buy 20% on any up candle, sell on any down
   candle) churns ~440 trades and scores **0.59** — overtrading is the
   fastest way to the bottom of this leaderboard.
6. The final window is priced from Solana DEX pools, not Binance. On the
   practice window the pool closes tracked Binance ratio closes with
   0.13–0.16% deviation (sd), so Binance validation transfers, but signal
   margins were kept wide for the extra noise.

## The strategy

Capital preservation with one measured exception:

- **Default: hold BTC.** Cash is the position the scoring formula rewards.
- **Mandatory minimal round trip.** If nothing has traded by step 100, buy
  20% of the lowest-volatility asset at the first quiet moment (48-step
  volatility ≤ 0.28%, forced by step 200) and sell one step later. This
  satisfies the ≥1-trade rule at near-minimum price risk (one candle of
  exposure on the calmest asset).
- **ETH extreme-trend bet (only active rule).** Buy 20% ETH when ETH's 24h
  log return ≥ 5% (≥ 6.5% after step 220), EMA8 > EMA32, 2h momentum
  positive, and at least 2 of 3 assets show positive trend strength. At
  most 2 entries per window.
- **Exits.** Volatility-scaled trailing stop (`max(6σ, 1.8%)`, capped 4%)
  on both peak and entry price, EMA trend-flip exit, 36h time exit, and a
  hard flatten at step 280.
- **Drawdown brake.** At 2% portfolio drawdown: liquidate and cool down
  12h. At 4%: liquidate and stop entering. The brake exists because the
  score taxes the *worst* drawdown — protecting the peak matters more
  than any single trade.
- **Exact ledger replication.** The bot internally reproduces the
  engine's integer arithmetic (next-open fills, fee flooring, equity =
  BTC + positions at latest closes) so its sizing and brake decisions are
  made against the same numbers the grader uses.

## Walk-forward results (score = final BTC × (1 − worst drawdown))

| Strategy | Train median | Train mean | Test median | Test mean | Test p10 | Median maxDD |
|---|---|---|---|---|---|---|
| **This bot** | **0.9976** | **0.9973** | **0.9975** | **0.9974** | **0.9970** | **0.12%** |
| Cash+ (one fixed round trip) | 0.9976 | 0.9974 | 0.9976 | 0.9976 | 0.9968 | 0.12% |
| Buy-and-hold ⅓/⅓/⅓ | 0.9431 | 0.9372 | 0.9617 | 0.9601 | 0.9069 | 3.1% |
| Trend follower (v2) | 0.9847 | 0.9811 | 0.9868 | 0.9854 | 0.9716 | 1.0% |
| House momentum baseline | 0.5861 | 0.5857 | 0.5863 | 0.5913 | 0.5588 | 23.4% |

This bot, all 356 windows: median final BTC multiple **0.9988**, median
worst drawdown **0.12%**, worst window score 0.9842, best 1.0138, median
2 trades. Train and test distributions are nearly identical — the
parameters sit on a plateau, not a spike: the strategy is mostly "do
nothing, carefully", which cannot overfit.

Practice window (1–4 Dec 2026, real pool data, a strong alt uptrend where
buy-and-hold scored 1.054): **score 0.997805, final 0.998902, maxDD
0.11%, 2 trades** — it deliberately sat out a trend it could not have
identified in advance, and still beat the fixed cash+ round trip
(0.996737) on that window.

Field simulation against {buy-and-hold, house momentum, cash+}: this bot
places 1st in ~40% of windows and beats buy-and-hold in ~82%.

## Risks and honest limits

- **Strong alt-season window:** if the final 72h looks like the practice
  window (+7–10% ratios), buy-and-hold bots will score ~1.05 and this bot
  ~0.998. We accept that: no causal signal in 356 windows identified such
  windows early enough to beat fees, and chasing them cost ~1% of score
  in the other 85% of windows.
- **DEX pool noise:** final prices come from Solana pools sampled every
  2–10s. Practice-window deviation from Binance was small, but a thin-pool
  dislocation could still stop out the ETH bet or move the fallback round
  trip. Sizes are minimum (20%) for this reason.
- **Single-window variance:** the fallback round trip's one-candle price
  risk is ±~0.05% of equity (1σ); worst observed window score was 0.9842.
- The ETH ≥5% persistence is one measured effect in one sample regime;
  it is sized at the 20% minimum so being wrong costs ~0.3–0.5% at most.

## Verification

- Mock-tested against a local replica of the grading engine built from the
  kit's published market rules: exact protocol compliance on every line
  (864/864), byte-identical outputs across repeated runs, malformed/edge
  inputs answered with `hold` without losing lockstep, missing-asset steps
  and truncated streams handled, decision parity between `main.py` and the
  research bot on 7 windows, ~0.1s runtime for a full window.
- Research code (engine replica, signal studies, walk-forward harness,
  parameter searches) is under `dev/`; market data is not committed
  (regenerate with `dev/fetch_one.py` + `dev/prep_data.py`).
