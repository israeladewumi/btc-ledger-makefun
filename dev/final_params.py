#!/usr/bin/env python3
"""Base parameters for the v4 BTC Ledger evaluation harness.

Copied as typed literals from the v3 final parameters
(btc-ledger-v3/dev/final_params.py, stage H winner) so the v4
harness is self-contained. Candidate overlays in params_*.json
are applied on top of this base by final_eval.py / mock_test.py.
The shipped v4 configuration is config D:
params_D.json = {"risk_budget": 0.005, "pyr_enabled": true,
"pyr_max": 3, "pyr_frac": 1.0, "pyr_gain": 0.006,
"br_ret": 0.02, "brake_dd": 0.015, "last_entry_step": 250}.
main.py carries the merged result as typed literals in its P dict.
"""

FINAL_PARAMS = dict(
    entry_mode="r48", r48_min_eth=0.0475, r48_min_sol=0.05, r48_min_ray=0.06,
    z48_floor=1.5, ts_min=0.85, er_min=0.25, br_min=3, br_ret=0.015,
    risk_budget=0.011, risk_mult_sol=0.0, risk_mult_ray=0.0,
    stop_k=5.0, stop_min=0.018, stop_max=0.035,
    shock4=-9.0, shock_abs=0.012, shock_gain_max=0.0, ema_flip_enabled=True,
    pyr_enabled=False,
    time_exit=72, last_entry_step=262, max_entries=3, cooldown=24,
    brake_dd=0.02, brake2_dd=0.035, vol_max=0.006,
    trail_cap=None, size_cap=70, fb_stop=0.02,
    pullback_mode="r8neg_or_break",
)
