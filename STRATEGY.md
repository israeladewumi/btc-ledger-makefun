# BTC Ledger — challenger strategy notes

Entry for the make.fun bounty **"BTC Ledger: Trade 14 Assets, Keep the Most
BTC"** (`u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4`).
Entrypoint: `main.py` (Python 3, stdlib only, deterministic). This is a
challenger to the standing capital-preservation entry; it was built under a
hard swap gate: replace the standing entry only if the challenger beats it
on the practice (dev) window **and** on held-out walk-forward windows
(majority of windows and mean score).

## The game, as graded

- Start: 1 BTC (10^12 pBTC). Trade ETH, SOL, RAY against BTC over 288
  fifteen-minute steps (72h). One decision per candle line; orders fill at
  the asset's next open with a 0.3% fee; minimum trade 20% of holdings.
- Score = final BTC × (1 − worst peak-to-trough drawdown) of the step-close
  equity curve, exact integers floored once. Drawdown is taxed
  multiplicatively: a 5% drawdown needs +5.26% extra final gain to break
  even against never having drawn down.
- At least one filled trade is required to rank for prizes. The final
  window (11–14 Dec 2026) is recorded after entries close; the practice
  window (1–4 Dec 2026) is a smooth broad alt uptrend (ETH/BTC +9.5%,
  SOL/BTC +7.1%, RAY/BTC +9.9%) where buy-and-hold scores 1.054 and the
  leaderboard top (1.4295, 49 trades, identical across the top 10) is a
  dev-window rotation optimum that cannot be assumed to transfer.

## Evidence

Validation: 102,591 Binance 15-minute candles per asset (Jan 2024 –
Dec 2026) converted to BTC-quoted candles with the harness's exact
construction, cut into 356 disjoint 288-step windows in 6 chronological
folds (tuning folds 0–3, held-out folds 4–5), plus 1,066 overlapping
stride-96 windows as a robustness check. The local engine replica
reproduces the standing entry's leaderboard dev score exactly
(997,804,706,972), so paired comparisons are exact.

1. **Cash is the base.** Unconditional forward medians for all three ratios
   are negative at 12–24h horizons; generic momentum, leadership rotation
   and broad-strength gates have no forward edge (leader forward medians
   −0.1…−0.3%; "all assets up >2% over 12h" reverts, −2.1% over 24h in
   2026). Activity must be rare and conditional.
2. **Fallback timing has a small real edge.** For the mandatory minimal
   round trip, buying the quietest asset after a down candle lifts the
   next-candle median return from −0.3 bps to +0.4 bps (2024–25) / +1.0 bps
   (2026) and the win rate from 49% to 51–54%. In paired walk-forward, the
   dip-timed fallback alone beats the standing fallback in 51.7% of windows
   with mean +0.02%.
3. **Strength pays only as a right-tail trade.** Window-relative studies
   (entry at step s, hold to end) show negative medians almost everywhere
   but positive means for strict gates (e.g. ETH 12h return ≥3.5% with
   trend-strength ≥0.8 and breadth ≥2: mean +2.29%, median +0.33%, tune
   folds). Median hold-to-end drawdown after such entries is ~4.3%, which
   the score taxes heavily — so entries need tight trailing stops that cut
   the frequent small losses and keep the rare continuations. RAY strength
   reverts in both splits; SOL needs a higher bar than ETH; capitulation
   dips bounce too weakly to cover fees once stops are applied (dip module
   tested and rejected).
4. **Extreme 24h trends persist** (ETH ≥8%: +3.0% over next 24h, 85% win,
   2024–25; SOL ≥8%: +1.1%, 66%), but inside a 288-step window a 24h-return
   trigger fires too late to capture much (on the practice window ETH's
   24h return first reaches 5% at step 246 of 288). A 12h-return trigger
   with a trend-strength t-stat fires ~10–20 steps earlier.

## The strategy

- **Default: hold BTC.**
- **Mandatory round trip.** From step 100, if nothing has traded, buy 20%
  of the lowest-volatility asset on a down candle (last return < −0.2%)
  while its 48-step volatility is ≤ 0.30%; forced by step 220. Sell two
  steps later. If the fill is rejected (missing candle), the round trip
  re-arms and retries — a missing candle cannot leave the bot tradeless.
- **Extreme-trend trade (ETH only).** Buy 20% when ETH's 12h log return
  ≥ 4%, trend-strength (EMA8/EMA32 spread ÷ (σ·√24)) ≥ 0.9, EMA8 > EMA32,
  2h momentum positive, and all three assets are up > 1.5% over 12h.
  Pyramid +20% once at new highs after a ≥1.5% gain with trend-strength
  still ≥ 0.9. Entries only up to step 245, at most 4.
- **Exits.** Trailing stop `max(4σ, 1.0%)` capped at 2.5% on peak and entry
  price, EMA trend-flip exit, 18h time exit, hard flatten at step 280.
- **Drawdown brake.** At 2% portfolio drawdown: liquidate, cool down 12h.
  At 3.5%: liquidate and stop entering.
- **Exact ledger replication** (next-open fills, fee flooring, equity at
  latest closes) so sizing and brake decisions use the grader's numbers.

## Walk-forward results (score = final BTC × (1 − worst drawdown))

Paired against the standing entry, disjoint windows:

| Set | n | Standing mean | Challenger mean | Mean diff | Paired win |
|---|---|---|---|---|---|
| Tuning folds 0–3 | 237 | 0.9973 | 0.9977 | +0.00038 | 52.3% |
| Held-out folds 4–5 | 119 | 0.9974 | 0.9977 | +0.00025 | 63.0% |
| All disjoint | 356 | 0.9973 | 0.9977 | +0.00034 | 55.9% |
| Overlapping (stride 96) | 1,066 | 0.9974 | 0.9975 | +0.00017 | 53.5% |

Held-out paired bootstrap (2,000 resamples): mean diff +0.00025, 95% CI
[+0.00001, +0.00052], P(diff > 0) = 97.9%. Per-fold win rates: 44%, 59%,
57%, 49%, 63%, 63% — the edge is small and carried mainly by fallback
timing; the trend module fires in only 9 of 356 windows (2.5%) and adds
right-tail capture (fold 2 mean diff +0.00108) at ≈zero average cost.
Challenger median drawdown 0.12%, worst window 0.9941 vs standing 0.9842.

Practice (dev) window: **score 1,001,759,043,939** (final 1.005540,
drawdown 0.376%, 4 trades) vs standing 997,804,706,972 — the trend module
buys ETH at step 244 and rides the late surge to the step-280 flatten.
Swap gate: dev ✓, held-out majority (63.0%) ✓, held-out mean (+0.00025) ✓.

Parameter sensitivity: the gate holds across the neighbourhood (trend
threshold 3.5–4.5%, t-stat 0.85–0.95, size 20–40, stop 0.8–1.2% / k 3.5–4.5,
time exit 48–96, fallback dip −0.1…−0.2%, hold 1–2): held-out mean diff
stays +0.0002…+0.0003 and win rate 59–63%. The parameters sit on a plateau,
not a spike — the strategy is mostly "do nothing, carefully, plus one rare
tail trade".

## Risks and honest limits

- The walk-forward edge is ~2–4 bps of score. It is statistically
  supported but small; in any single final window, timing luck (±5 bps)
  can dominate it. The challenger dominates the standing entry in
  expectation, not in every window (it loses ~44% of windows by hairs).
- Neither this bot nor the standing entry is built to win a strongly
  trending final window against rotation bots: if the final 72h trends
  like the practice window, aggressive rotators will score far above both.
  The trend module captures part of such a surge (+0.40% on practice vs
  standing) without paying for it in flat windows; capturing more would
  require looser gates that fail the walk-forward mean test.
- Validation prices are Binance ratios; final prices come from Solana DEX
  pools. Practice-window pool closes tracked Binance ratio closes with
  0.13–0.16% deviation (sd), and the bot's practice-window behaviour
  (fallback timing, trend capture) transferred as designed.
- The trend trigger rests on few historical episodes (9 firing windows in
  356). It is sized at the 20% minimum so being wrong costs ≈0.3–0.5%.

## Verification

- Mock-tested as a subprocess on the practice window: byte-identical
  outputs across two runs, 864/864 protocol-valid decisions, malformed
  lines answered with `hold` in lockstep, missing-fill-candle scenario
  retries the round trip and preserves ≥1 filled trade, truncated stream
  exits cleanly, ~0.1s runtime.
- Research code (engine replica, signal studies, walk-forward harness,
  grids) is under `dev/`; market data is not committed (regenerate from
  the standing entry's `dev/fetch_one.py` + `dev/prep_data.py`).
