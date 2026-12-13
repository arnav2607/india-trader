#!/usr/bin/env python3
"""Historical replay and Monte Carlo scenario engine for NSE daily swing setups.

It evaluates a reproducible technical rule on historical daily bars, then
resamples those realized trade returns. Simulations are scenarios, not price
predictions. No broker connection or order placement exists here.
"""
import random
import statistics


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


def _candidate(bars, i, cfg, market_bars):
    lookback = int(cfg.get("breakout_lookback", 20))
    if i < max(lookback, 50):
        return None
    closes = [b["close"] for b in bars]
    prior_high = max(b["high"] for b in bars[i - lookback:i])
    sma20, sma50 = _sma(closes, 20, i), _sma(closes, 50, i)
    avg_volume = sum(b["volume"] for b in bars[i - 20:i]) / 20
    volume_ratio = bars[i]["volume"] / avg_volume if avg_volume else 0
    rsi = _rsi(closes, 14, i)
    if not (closes[i] > prior_high and closes[i] > sma50 and sma20 > sma50
            and volume_ratio >= cfg.get("min_volume_ratio", 1.2)
            and cfg.get("rsi_min", 50) <= rsi <= cfg.get("rsi_max", 75)
            and _market_is_bullish(market_bars, bars[i]["date"], i)):
        return None
    return {"close": closes[i], "atr14": _atr(bars, 14, i), "rsi14": rsi,
            "sma20": sma20, "sma50": sma50, "prior_high": prior_high,
            "volume_ratio20": volume_ratio, "date": bars[i]["date"]}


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
    """Replay the exact rule on each symbol's past daily bars; aggregate per-trade R paths."""
    all_trades, by_symbol = [], {}
    for symbol, bars in series_by_symbol.items():
        trades, i = [], 50
        while i < len(bars) - 1:
            tech = _candidate(bars, i, cfg, market_bars)
            if tech:
                trade = _trade(bars, i, tech, cfg)
                if trade:
                    trade["symbol"] = symbol
                    trades.append(trade)
                    next_i = next((j for j in range(i + 1, len(bars)) if bars[j]["date"] == trade["exit_date"]), i + 1)
                    i = next_i + 1
                    continue
            i += 1
        by_symbol[symbol] = _summary(trades, cfg)
        all_trades.extend(trades)
    all_trades.sort(key=lambda t: (t["entry_date"], t["symbol"]))
    return {"strategy": "NSE 20-session high breakout, trend, volume, RSI; next-open entry; 2 ATR stop; 2R target; ATR trail",
            "bar_interval": "1d", "symbols": by_symbol, "aggregate": _summary(all_trades, cfg),
            "monte_carlo": _monte_carlo(all_trades, cfg),
            "interpretation": "Historical walk-forward replay plus bootstrap of realized trade R-multiples. This is not a forecast."}
