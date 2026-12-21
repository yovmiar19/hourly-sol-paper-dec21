# Breadth-Gated Momentum Rotation

[![make.fun bounty](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![rank](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/yovmiar19/hourly-sol-paper-dec21/rank.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)
[![reward](https://make.fun/badge/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca/yovmiar19/hourly-sol-paper-dec21/reward.svg)](https://make.fun/bounty/u-luna-dev-hourly-sol-usdc-paper-94dfa8ca)

Deterministic paper-trading bot for the make.fun hourly SOL/USDC
challenge (10,000 USDC paper capital, 1h bars, ranked by net PnL on a
fresh 72-hour final window; a prize needs beating buy-and-hold).

## Strategy

The final window is unseen future bars, so the bot is a causal rule,
not a schedule fitted to the dev window:

- **Start near buy-and-hold:** an equal 10% slice of every symbol on
  bar 0 (70% invested), so early upside is not missed while waiting
  for a signal.
- **Rotate every 12 bars** into the top 4 symbols by a
  volatility-penalised blend of trailing 3/6/12-bar log returns.
  Incumbents are sticky (kept while their score stays above -0.4%)
  and resizing has a 3%-of-equity band, because each rotation pays
  fee, slippage and pool impact.
- **Breadth-gated exposure:** total target weight scales from 20%
  when no symbol scores positive to 98% when all do (24.5% cap per
  symbol). Broad downtrend means mostly cash; broad uptrend means
  nearly fully invested in the strongest names.
- Sells go out first and the buys they fund follow on the next bar,
  since sell proceeds never fund a same-reply buy. A late safeguard
  keeps trading activity clear of the minimum-trade guardrail.

Validated on the dev window plus shifted 72-hour sub-windows,
doubled fee/slippage stress, and block-bootstrap forward paths
(raw, drift-removed and sign-flipped) against buy-and-hold.

No clock, no randomness, no network: decisions come only from bar
closes and account state, so two runs over the same data agree
exactly.

## Layout

- `main.py` — the strategy (entrypoint).
- `vendor/makefun_bars.py` — the make.fun bars-replay protocol shim
  from the competition kit SDK.

MIT licensed; see `LICENSE`.
