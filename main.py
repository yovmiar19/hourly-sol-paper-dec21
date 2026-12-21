"""Breadth-gated momentum rotation for the hourly bars-replay challenge.

Design (causal, no fitted schedule; the final window is unseen future bars):

- Bar 0: buy an equal 10% slice of every priced symbol (70% invested).
  This keeps early upside participation close to buy-and-hold while
  leaving cash to concentrate once a trend is observable.
- Every 12 bars: score each symbol by a volatility-penalised blend of
  trailing 3/6/12-bar log returns (weights 1/2/3, minus 0.5x the
  trailing 12-bar hourly volatility). Hold the top 4 with a positive
  score; incumbents are sticky (kept while their score stays above
  -0.4%) so the book does not churn on noise, because each rotation
  pays fee + slippage + pool impact.
- Exposure is breadth-gated: total target weight scales from 20% when
  no symbol has a positive score to 98% when all do, capped at 24.5%
  per symbol (under the 25% weight cap). In a broad downtrend the bot
  mostly sits in cash; in a broad uptrend it is nearly fully invested
  in the strongest names, which is what beating buy-and-hold requires.
- Resizing uses a 3%-of-equity hysteresis band. Sells are sent first
  and the buys they fund go out on the next bar, since a sell's
  proceeds never fund a buy in the same reply.
- A late safeguard tops up trading activity if fewer than 12 orders
  have been sent by bar 60, keeping the entry clear of the minimum
  trade guardrail even in a flat window.

Deterministic: decisions come only from bar closes and account state.
No clock, no randomness, no network. Revision: constants below are
named once here so the rotation, exposure gate and hysteresis band
stay consistent across every rebalance.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

LOOKBACKS = ((3, 1.0), (6, 2.0), (12, 3.0))
TOP_N = 4
REBALANCE_EVERY = 12
INITIAL_WEIGHT = 0.10
MAX_WEIGHT = 0.245
EXPOSURE_LO = 0.20
EXPOSURE_HI = 0.98
STICKY_MARGIN = 0.004
VOL_PENALTY = 0.5
BAND = 0.03
MIN_TRADE_USDC = 50.0
MAX_SLIPPAGE_BPS = 500

history = {}          # symbol -> [close int or None] per tradable bar
targets = []          # current sticky target symbols
pending_buys = None   # {symbol: quote_units} to send on the next bar
orders_sent = 0


def score(symbol):
    closes = history[symbol]
    now = closes[-1]
    if now is None:
        return None
    total = 0.0
    weight = 0.0
    for lookback, w in LOOKBACKS:
        if len(closes) > lookback and closes[-1 - lookback]:
            total += w * math.log(now / closes[-1 - lookback])
            weight += w
    if weight == 0:
        return None
    value = total / weight
    if len(closes) >= 13 and all(closes[-13:]):
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 12, len(closes))]
        mean = sum(rets) / len(rets)
        vol = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets))
        value -= VOL_PENALTY * vol
    return value


def on_batch(state, batch):
    global targets, pending_buys, orders_sent
    symbols = [s["symbol"] for s in state.hello["symbols"]]
    for symbol in symbols:
        history.setdefault(symbol, []).append(state.close(symbol))
    if state.warming_up:
        return []
    t = state.seq - state.warmup_bars
    unit = 10 ** state.hello["capital"]["quote_scale"]
    min_trade = int(MIN_TRADE_USDC * unit)
    equity = state.equity

    def held_value(symbol):
        holding = state.positions.get(symbol)
        return state.value(symbol, holding.qty) if holding else 0

    def buy_order(symbol, amount):
        amount = min(amount, state.cash, state.weight_room(symbol))
        if amount < min_trade:
            return None
        return {"side": "buy", "symbol": symbol,
                "notional_quote_units": int(amount),
                "max_slippage_bps": MAX_SLIPPAGE_BPS}

    orders = []
    if t == 0:
        for symbol in symbols:
            if state.close(symbol) is not None:
                order = buy_order(symbol, int(INITIAL_WEIGHT * equity))
                if order:
                    orders.append(order)
        orders_sent += len(orders)
        return orders

    if pending_buys is not None:
        buys, pending_buys = pending_buys, None
        for symbol in symbols:
            if symbol in buys:
                order = buy_order(symbol, buys[symbol])
                if order:
                    orders.append(order)
        orders_sent += len(orders)
        return orders

    if t % REBALANCE_EVERY != 0:
        if t == 60 and orders_sent < 12:
            scores = {s: score(s) for s in symbols}
            ranked = sorted((s for s in symbols if scores[s] is not None),
                            key=lambda s: -scores[s])
            if ranked:
                order = buy_order(ranked[0], int(0.05 * equity))
                if order:
                    orders_sent += 1
                    return [order]
        return []

    scores = {s: score(s) for s in symbols}
    ranked = sorted((s for s in symbols if scores[s] is not None),
                    key=lambda s: -scores[s])
    if not ranked:
        return []
    breadth = sum(1 for s in ranked if scores[s] > 0) / len(symbols)
    exposure = EXPOSURE_LO + (EXPOSURE_HI - EXPOSURE_LO) * breadth

    keep = [s for s in targets if scores.get(s) is not None
            and scores[s] > -STICKY_MARGIN]
    chosen = list(keep)
    for symbol in ranked:
        if len(chosen) >= TOP_N:
            break
        if symbol not in chosen and scores[symbol] > 0:
            chosen.append(symbol)
    chosen = sorted(chosen, key=lambda s: -scores[s])[:TOP_N]
    if not chosen:
        chosen = ranked[:2]
        exposure = min(exposure, 0.30)
    targets = chosen

    weight = min(MAX_WEIGHT, exposure / len(chosen))
    target_value = int(weight * equity)
    sells = []
    buys = {}
    for symbol in symbols:
        value = held_value(symbol)
        if symbol not in chosen:
            if value >= min_trade:
                sells.append({"side": "sell", "symbol": symbol,
                              "qty": state.positions[symbol].qty,
                              "max_slippage_bps": MAX_SLIPPAGE_BPS})
        elif value < target_value - BAND * equity:
            buys[symbol] = target_value - value
        elif value > target_value + BAND * equity:
            excess = value - target_value
            qty = state.positions[symbol].qty * excess // value
            if qty > 0:
                sells.append({"side": "sell", "symbol": symbol, "qty": int(qty),
                              "max_slippage_bps": MAX_SLIPPAGE_BPS})
    if sells and buys:
        pending_buys = buys
        orders_sent += len(sells)
        return sells
    orders = list(sells)
    for symbol in symbols:
        if symbol in buys:
            order = buy_order(symbol, buys[symbol])
            if order:
                orders.append(order)
    orders_sent += len(orders)
    return orders


if __name__ == "__main__":
    makefun_bars.run(on_batch)
