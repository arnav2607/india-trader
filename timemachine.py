#!/usr/bin/env python3
"""Historical replay and Monte Carlo scenario engine for NSE daily swing setups.

It evaluates a reproducible technical rule on historical daily bars, then
resamples those realized trade returns. Simulations are scenarios, not price
predictions. No broker connection or order placement exists here.
"""
import random
import statistics

STRATEGIES = {
    "breakout_20": "20-day high breakout",
    "breakout_55": "55-day high breakout",
    "breakout_10": "10-day range breakout",
    "trend_pullback": "Rising-trend pullback and reclaim",
}


def _sma(values, n, end):
    if end + 1 < n:
        return None
    return sum(values[end - n + 1:end + 1]) / n


def _atr(bars, n, end):
    start = max(0, end - n + 1)
    trs = []
    for i in range(start, end + 1):
        b = bars[i]
        tr = b["high"] - b["low"]
        if i:
            tr = max(tr, abs(b["high"] - bars[i - 1]["close"]), abs(b["low"] - bars[i - 1]["close"]))
        trs.append(tr)
    return sum(trs) / len(trs) if trs else 0


def _rsi(closes, n, end):
    changes = [closes[i] - closes[i - 1] for i in range(max(1, end - n + 1), end + 1)]
    if not changes:
        return 50
    gain = sum(max(0, x) for x in changes) / len(changes)
    loss = sum(max(0, -x) for x in changes) / len(changes)
    return 100 if loss == 0 else 100 - 100 / (1 + gain / loss)


def _market_is_bullish(market_bars, date, index):
    market = next((b for b in reversed(market_bars) if b["date"] <= date), None)
    if market is None:
        return False
    mi = next((i for i in range(len(market_bars) - 1, -1, -1) if market_bars[i] is market), None)
    if mi is None or mi < 50:
        return False
    closes = [b["close"] for b in market_bars]
    return closes[mi] > _sma(closes, 50, mi) and _sma(closes, 20, mi) > _sma(closes, 50, mi)


def _strategy_checks(bars, i, cfg, market_bars):
    """Return transparent pass/fail checks for each long-only setup."""
    if i < 55:
        return []
    closes = [b["close"] for b in bars]
    sma20, sma50 = _sma(closes, 20, i), _sma(closes, 50, i)
    atr = _atr(bars, 14, i)
    avg_volume = sum(b["volume"] for b in bars[i - 20:i]) / 20
    volume_ratio = bars[i]["volume"] / avg_volume if avg_volume else 0
    rsi = _rsi(closes, 14, i)
    close, low = closes[i], bars[i]["low"]
    market_ok = _market_is_bullish(market_bars, bars[i]["date"], i)
    trend_ok = close > sma50 and sma20 > sma50
    common = {"close": close, "atr14": atr, "rsi14": rsi, "sma20": sma20,
              "sma50": sma50, "volume_ratio20": volume_ratio,
              "date": bars[i]["date"], "market_regime_ok": market_ok}

    def check(strategy_id, conditions, extra=None):
        failed = [label for passed, label in conditions if not passed]
        result = {**common, "strategy_id": strategy_id,
                  "setup_name": STRATEGIES[strategy_id],
                  "eligible": not failed, "failed_rules": failed,
                  "matched_rules": [label for passed, label in conditions if passed]}
        if extra:
            result.update(extra)
        return result

    market_rule = (market_ok, "Nifty 50 is above its 50-day average with 20-day average above 50-day average")
    trend_rule = (trend_ok, "stock close is above SMA50 and SMA20 is above SMA50")
    tests = []
    for strategy_id, lookback, min_volume, rsi_min, rsi_max in (
        ("breakout_20", int(cfg.get("breakout_lookback", 20)), cfg.get("min_volume_ratio", 1.2),
         cfg.get("rsi_min", 50), cfg.get("rsi_max", 75)),
        ("breakout_55", 55, cfg.get("breakout_55_min_volume_ratio", 1.0), 50, 80),
        ("breakout_10", 10, cfg.get("breakout_10_min_volume_ratio", 1.3), 52, 78),
    ):
        prior_high = max(b["high"] for b in bars[i - lookback:i])
        conditions = [
            market_rule, trend_rule,
            (close > prior_high, f"close {close:.2f} is above prior {lookback}-day high {prior_high:.2f}"),
            (volume_ratio >= min_volume, f"volume ratio {volume_ratio:.2f}x meets {min_volume:.2f}x minimum"),
            (rsi_min <= rsi <= rsi_max, f"RSI14 {rsi:.1f} is within {rsi_min}-{rsi_max}"),
        ]
        tests.append(check(strategy_id, conditions, {"prior_high": prior_high,
            "lookback": lookback, "volume_min": min_volume, "rsi_min": rsi_min, "rsi_max": rsi_max}))

    prior_swing_high = max(b["high"] for b in bars[i - 3:i])
    pullback_near_sma20 = low <= sma20 + 0.4 * atr and low >= sma20 - atr
    pullback_conditions = [
        market_rule, trend_rule,
        (close > sma20, f"close {close:.2f} reclaimed above SMA20 {sma20:.2f}"),
        (close > prior_swing_high, f"close {close:.2f} reclaimed above prior 3-day high {prior_swing_high:.2f}"),
        (pullback_near_sma20, "recent low retested the SMA20 area without exceeding a 1 ATR undershoot"),
        (volume_ratio >= cfg.get("pullback_min_volume_ratio", 0.8),
         f"volume ratio {volume_ratio:.2f}x meets pullback minimum {cfg.get('pullback_min_volume_ratio', 0.8):.2f}x"),
        (45 <= rsi <= 68, f"RSI14 {rsi:.1f} is within 45-68 for a trend reset"),
    ]
    tests.append(check("trend_pullback", pullback_conditions, {"prior_high": prior_swing_high,
        "lookback": 3, "volume_min": cfg.get("pullback_min_volume_ratio", 0.8), "rsi_min": 45, "rsi_max": 68}))
    return tests


def strategy_candidates(bars, i, cfg, market_bars):
    """Return every enabled, rule-qualified setup with auditable rule evidence."""
    checks = _strategy_checks(bars, i, cfg, market_bars)
    return [c for c in checks if c["eligible"]]


def _candidate(bars, i, cfg, market_bars):
    """Compatibility helper: prefer the established breakout, then any candidate."""
    candidates = strategy_candidates(bars, i, cfg, market_bars)
    return next((c for c in candidates if c["strategy_id"] == "breakout_20"),
                candidates[0] if candidates else None)


def _trade(bars, i, tech, cfg):
    entry_i = i + 1
    if entry_i >= len(bars):
        return None
    signal_close, atr = tech["close"], tech["atr14"]
    stop = signal_close - cfg.get("atr_stop_multiple", 2.0) * atr
    entry = bars[entry_i]["open"]
    if entry <= stop or abs(entry / signal_close - 1) * 100 > cfg.get("max_entry_gap_pct", 1.5):
        return None
    risk = entry - stop
    target = entry + cfg.get("target_r_multiple", 2.0) * risk
    trail_mult = cfg.get("atr_trailing_multiple", 2.5)
    max_days = int(cfg.get("max_holding_sessions", 20))
    exit_price, exit_date, reason = None, None, None
    last_i = min(len(bars) - 1, entry_i + max_days - 1)
    for j in range(entry_i, last_i + 1):
        b = bars[j]
        if b["open"] <= stop:
            exit_price, exit_date, reason = b["open"], b["date"], "STOP_GAP"
        elif b["open"] >= target:
            exit_price, exit_date, reason = b["open"], b["date"], "TARGET_GAP"
        elif b["low"] <= stop:
            exit_price, exit_date, reason = stop, b["date"], "STOP"
        elif b["high"] >= target:
            exit_price, exit_date, reason = target, b["date"], "TARGET"
        if exit_price is not None:
            break
        if b["close"] > entry:
            stop = max(stop, b["close"] - _atr(bars, 14, j) * trail_mult)
    if exit_price is None:
        exit_price, exit_date, reason = bars[last_i]["close"], bars[last_i]["date"], "TIME_EXIT"
    fee = cfg.get("estimated_charges_pct_per_side", 0.1) / 100
    slip = cfg.get("estimated_slippage_pct_per_side", 0.1) / 100
    net = (exit_price - entry) - (entry + exit_price) * (fee + slip)
    return {"signal_date": bars[i]["date"], "entry_date": bars[entry_i]["date"], "exit_date": exit_date,
            "entry": round(entry, 2), "exit": round(exit_price, 2), "initial_stop": round(signal_close - cfg.get("atr_stop_multiple", 2.0) * atr, 2),
            "target": round(target, 2), "exit_reason": reason, "net_r": round(net / risk, 4),
            "net_return_pct": round(net / entry * 100, 4), "holding_sessions": sum(1 for b in bars[entry_i:last_i + 1] if b["date"] <= exit_date)}


def _summary(trades, cfg):
    rs = [t["net_r"] for t in trades]
    if not rs:
        return {"trade_count": 0, "win_rate_pct": None, "expectancy_r": None,
                "profit_factor": None, "max_drawdown_r_pct": None, "trades": []}
    equity, peak, max_dd = 1.0, 1.0, 0.0
    for r in rs:
        equity *= max(0, 1 + cfg.get("risk_per_trade_pct", 0.5) / 100 * r)
        peak = max(peak, equity)
        if peak:
            max_dd = max(max_dd, (peak - equity) / peak * 100)
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r < 0]
    return {"trade_count": len(rs), "win_rate_pct": round(100 * len(wins) / len(rs), 1),
            "expectancy_r": round(statistics.mean(rs), 3),
            "profit_factor": round(sum(wins) / abs(sum(losses)), 3) if losses else None,
            "max_drawdown_pct": round(max_dd, 2), "trades": trades}


def _monte_carlo(trades, cfg, replays=10000, future_trades=20, seed=19):
    returns = [t["net_r"] for t in trades]
    if not returns:
        return {"replays": 0, "future_trades": future_trades, "note": "No historical trades to resample."}
    rng = random.Random(seed)
    risk = cfg.get("risk_per_trade_pct", 0.5) / 100
    endings, drawdowns = [], []
    for _ in range(replays):
        equity = peak = 1.0
        max_dd = 0.0
        for _ in range(future_trades):
            equity *= max(0.0, 1.0 + risk * rng.choice(returns))
            peak = max(peak, equity)
            if peak:
                max_dd = max(max_dd, (peak - equity) / peak)
        endings.append(equity - 1.0)
        drawdowns.append(max_dd * 100)
    endings.sort(); drawdowns.sort()
    def quantile(xs, q): return xs[min(len(xs) - 1, int(q * len(xs)))]
    return {"replays": replays, "future_trades": future_trades, "seed": seed,
            "probability_positive_pct": round(100 * sum(v > 0 for v in endings) / replays, 1),
            "return_median_pct": round(100 * quantile(endings, 0.5), 2),
            "return_5_95_pct": [round(100 * quantile(endings, .05), 2), round(100 * quantile(endings, .95), 2)],
            "max_drawdown_95_pct": round(quantile(drawdowns, .95), 2),
            "historical_sample_trades": len(returns),
            "warning": "Bootstrap scenarios assume future trade outcomes resemble this historical sample; they are not price forecasts or guarantees."}


def run_universe(series_by_symbol, market_bars, cfg):
    """Replay each strategy independently to keep performance attributed by setup."""
    strategy_reports = {}
    for strategy_id, setup_name in STRATEGIES.items():
        all_trades, by_symbol = [], {}
        for symbol, bars in series_by_symbol.items():
            trades, i = [], 55
            while i < len(bars) - 1:
                candidate = next((c for c in strategy_candidates(bars, i, cfg, market_bars)
                                  if c["strategy_id"] == strategy_id), None)
                if candidate:
                    trade = _trade(bars, i, candidate, cfg)
                    if trade:
                        trade["symbol"] = symbol
                        trade["strategy"] = setup_name
                        trades.append(trade)
                        next_i = next((j for j in range(i + 1, len(bars)) if bars[j]["date"] == trade["exit_date"]), i + 1)
                        i = next_i + 1
                        continue
                i += 1
            by_symbol[symbol] = _summary(trades, cfg)
            all_trades.extend(trades)
        all_trades.sort(key=lambda t: (t["entry_date"], t["symbol"]))
        strategy_reports[strategy_id] = {"name": setup_name, "symbols": by_symbol,
            "aggregate": _summary(all_trades, cfg), "monte_carlo": _monte_carlo(all_trades, cfg)}

    primary = strategy_reports["breakout_20"]
    return {"strategy": "Four separate NSE swing setups; daily bars; next-open entries; ATR stops/trailing and 2R targets",
            "bar_interval": "1d", "strategies": strategy_reports,
            "symbols": primary["symbols"], "aggregate": primary["aggregate"],
            "monte_carlo": primary["monte_carlo"],
            "interpretation": "Each setup is replayed separately using only data available at the signal close; next-session open entry, estimated charges/slippage, ATR stop/trail, 2R target, and 20-session time exit. The current constituent list is applied to historical data, so membership changes and survivor bias are not represented. Bootstrap scenarios are not forecasts."}
