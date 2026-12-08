# BTC Ledger v4 — strategy and evidence

## Scoring rule

Score = final BTC × (1 − worst drawdown) over 288 fifteen-minute steps,
0.3% fee per fill, 20% minimum trade, at least one filled trade required.
Drawdown is taxed on the whole final balance, so the bot's first job is
not losing: it holds BTC cash by default and trades rarely.

## How the bot decides

- **Mandatory round trip.** One dip-timed 20% round trip in the quietest
  asset from step 100 (forced by step 220), held 2 steps with a 2% crash
  guard, satisfies the ≥1 filled-trade rule at minimum cost.
- **Trend entries (ETH only).** ETH's 48-step (12h) return must exceed
  4.75% while every asset is up more than 2% over 12h (breadth 3), with
  trend-strength (≥0.85), efficiency-ratio (≥0.25) and volatility-scaled
  momentum confirmation, entered on a pullback dip or a decisive 8-step
  breakout thrust, and only up to step 250 (later entries cannot earn
  back the 0.6% round-trip fee before the step-280 flatten). SOL and RAY
  trend entries are disabled: across 356 walk-forward windows their
  strength reverted while ETH episodes carried the profit.
- **Sizing.** Fixed risk budget (0.005) divided by stop distance, capped
  at 70%, shrunk by a drawdown governor. Winning trends are pyramided:
  up to three full-size adds at new highs after a 0.6% gain with
  trend-strength intact.
- **Exits.** Volatility-scaled trailing/entry stops (1.8% minimum stop),
  a shock exit that only fires on losing positions, trend-flip and fade
  exits, a 72-step time exit, flattening at step 280, and a 1.5%
  drawdown brake that liquidates and halts trading.
- **Ledger replica.** The bot replicates the engine exactly (next-step
  fills at the open, fee flooring, equity at latest closes), so its
  decisions use the grader's numbers. Pure stdlib, deterministic: no
  clock reads, no randomness.
- **Rejected: rotation.** High-frequency rotation was tested and loses
  net of the 0.6% round-trip fee in every walk-forward fold, so activity
  stays rare and conditional.

## Configuration choice: B vs D (shipped: D)

Both candidates share the v3 base parameters plus pyramiding, breadth
bar 0.02, brake 0.015 and last entry step 250; they differ only in risk
budget (B 0.004, D 0.005). Exact walk-forward over 356 disjoint windows
(tune folds 0–3, held-out folds 4–5) plus the practice window, standing
v2 as baseline (`results/final-eval-B.log`, `results/final-eval-D.log`):

| leg | v2 | B | D |
|---|---|---|---|
| practice score (pBTC) | 1,001,759,043,939 | 1,003,667,197,187 (+0.191%) | 1,004,089,527,338 (+0.233%) |
| tune 0–3 mean diff | — | +0.000096 | +0.000068 |
| held-out 4–5 mean diff | — | +0.000001 | +0.000006 |
| held-out 4–5 median | 0.997756 | 0.997756 (tie) | 0.997756 (tie) |
| held-out worst drawdown | — | 1.31% | 1.24% |
| practice drawdown | 0.376% | 1.461% | 1.337% |

D ships: it wins both swap-gate legs that measure generalisation
(held-out mean and practice) with lower drawdown everywhere; B's edge is
confined to the tune folds the parameters were selected on.

## Honest margins (weakest leg)

The held-out evidence is thin. Of 119 held-out windows, 117 tie exactly
with v2 (the bot does the same minimal round trip and nothing else);
the mean edge comes from a single differing window, and the held-out
median ties rather than beats v2. The practice-window gain is one ETH
trend episode late in the window (entries at steps 243–249, flattened
at 281) bought at the cost of higher practice drawdown (1.34% vs v2's
0.38%). The swap gate as coded (practice >, held-out mean >, held-out
median ≥) passes for D, but the held-out margin (+6×10⁻⁶ mean) is
knife-edge and should not be read as a wide superiority margin. The
final window is a fresh 72h recording; if it contains no broad ETH
trend, v4 behaves like v2 and scores near the fallback-only level.

## Verification

- `dev/final_eval.py dev/params_D.json D` — exact walk-forward + practice
  swap gate (base parameters in `dev/final_params.py`).
- `dev/mock_test.py` — subprocess protocol test: exactly one decision
  line per input, byte-identical double run, parity with the research
  bot, malformed-line / missing-candle / gapped / truncated streams.
- Kit determinism rule (two runs must agree on every line) is met by
  construction: `main.py` imports only `json`, `math`, `sys`.
