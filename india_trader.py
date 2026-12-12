#!/usr/bin/env python3
"""
india_trader.py - budget -> risk -> ticket -> approve -> execute, for NSE/BSE equities.

Standard library only (Python 3.8+). Live orders need `pip install kiteconnect`.

SAFETY MODEL
  * Paper trading is the default. Live needs config "paper": false AND --live.
  * Every order needs YOUR typed approval:  approve --id 3 --phrase "YES RELIANCE 10"
  * Approval is bound to the exact order (hash). Edit the order -> approval is void.
  * Risk check must PASS before an order can be approved.
  * Delivery (CNC) equity only. No F&O, no margin, no intraday, no shorting.

Not financial advice. Markets can lose you money. Check SEBI/broker rules on API trading.
"""
import argparse, hashlib, json, math, os, re, sys, urllib.request
from datetime import datetime, time, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
DIR = os.environ.get("TRADER_DIR", "trader")
F = lambda n: os.path.join(DIR, n)
SYMBOL_RE = re.compile(r"^[A-Z0-9&\-]{1,20}$")
DERIV_HINT = re.compile(r"\d{2}[A-Z]{3}|\d(CE|PE)$|\d+FUT$|-FUT")  # e.g. NIFTY26DECFUT, NIFTY2612225000CE


def load(path, default=None):
    if not os.path.exists(path):
        if default is not None:
            return default
        sys.exit(f"Missing {path}. Copy the matching *.example.json into {DIR}/ first.")
    with open(path) as f:
        return json.load(f)


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)


def now():
    return datetime.now(IST)


def order_hash(o):
    core = {k: o[k] for k in ("symbol", "exchange", "side", "qty", "order_type", "limit_price", "product")}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:16]


# ---------- market clock ----------
def market_status(cfg):
    t = now()
    holidays = set(load(F("holidays.json"), {"dates": []})["dates"])
    if t.weekday() >= 5:
        return False, "weekend"
    if t.strftime("%Y-%m-%d") in holidays:
        return False, "exchange holiday (from trader/holidays.json)"
    if time(9, 15) <= t.time() <= time(15, 30):
        return True, "regular session open (09:15-15:30 IST)"
    return False, "outside 09:15-15:30 IST"


def cmd_clock(a):
    cfg = load(F("config.json"), {})
    ok, why = market_status(cfg)
    print(f"{now():%Y-%m-%d %H:%M IST}  market {'OPEN' if ok else 'CLOSED'}: {why}")
    if not os.path.exists(F("holidays.json")):
        print("note: no trader/holidays.json - add NSE holiday dates (YYYY-MM-DD) from nseindia.com")


# ---------- prices ----------
def fetch_price(symbol, exchange="NSE"):
    suffix = ".NS" if exchange == "NSE" else ".BO"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}{suffix}?interval=1d&range=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.load(r)
    return float(d["chart"]["result"][0]["meta"]["regularMarketPrice"])


def get_prices(symbols, exchange, use_fetch):
    prices = load(F("prices.json"), {})
    if use_fetch:
        for s in symbols:
            try:
                prices[s] = fetch_price(s, exchange)
            except Exception as e:
                print(f"  could not fetch {s}: {e} (using prices.json if present)")
        save(F("prices.json"), prices)
    missing = [s for s in symbols if s not in prices]
    if missing:
        sys.exit(f"No price for {missing}. Run with --fetch, or fill trader/prices.json "
                 f'like {{"RELIANCE": 2900.5}}. Check prices on your broker before trading.')
    return prices


def cmd_quote(a):
    cfg = load(F("config.json"))
    syms = [s.upper() for s in a.symbols]
    p = get_prices(syms, cfg["exchange"], True)
    for s in syms:
        print(f"{s:12s} Rs {p[s]:,.2f}")


# ---------- budget ----------
def cmd_size(a):
    cfg = load(F("config.json"))
    targets = load(F("targets.json"))
    weights = {k.upper(): float(v) for k, v in targets.items() if not k.startswith("_")}
    total_w = sum(weights.values())
    if total_w <= 0:
        sys.exit("targets.json weights must be positive")
    weights = {k: v / total_w for k, v in weights.items()}
    prices = get_prices(list(weights), cfg["exchange"], a.fetch)
    budget = float(a.budget or cfg["budget_inr"])
    investable = budget * (1 - cfg["cash_buffer_pct"] / 100)
    cap = budget * cfg["max_position_pct"] / 100
    orders, spent = [], 0.0
    for sym, w in sorted(weights.items(), key=lambda x: -x[1]):
        value = min(w * investable, cap)
        qty = math.floor(value / prices[sym])
        if qty < 1:
            print(f"  skip {sym}: Rs {value:,.0f} buys less than 1 share at Rs {prices[sym]:,.2f}")
            continue
        slip = cfg.get("limit_buffer_pct", 0.2) / 100
        limit = round(prices[sym] * (1 + slip), 2)  # buy limit slightly above LTP so it fills
        limit = math.floor(limit * 20) / 20           # tick size Rs 0.05
        o = dict(id=len(orders) + 1, symbol=sym, exchange=cfg["exchange"], side="BUY", qty=qty,
                 order_type="LIMIT", limit_price=round(limit, 2), product="CNC",
                 ref_price=prices[sym], est_value=round(qty * limit, 2),
                 status="proposed", risk=None, approval=None, created=now().isoformat())
        o["hash"] = order_hash(o)
        orders.append(o)
        spent += o["est_value"]
    save(F("orders.json"), orders)
    print(f"Budget Rs {budget:,.0f} | buffer {cfg['cash_buffer_pct']}% | cap/stock {cfg['max_position_pct']}%")
    for o in orders:
        print(f"  #{o['id']} BUY {o['qty']:>5} {o['symbol']:<12} LIMIT Rs {o['limit_price']:>10,.2f}  ~Rs {o['est_value']:>10,.0f}")
    print(f"Planned Rs {spent:,.0f}; left in cash Rs {budget - spent:,.0f}. Wrote {F('orders.json')}")


# ---------- risk ----------
def cmd_check(a):
    cfg = load(F("config.json"))
    orders = load(F("orders.json"))
    budget = float(cfg["budget_inr"])
    blocked = {s.upper() for s in cfg.get("blocked_symbols", [])}
    allowed = {s.upper() for s in cfg.get("allowed_symbols", [])}
    held = load(F("holdings.json"), {})
    batch_value = 0.0
    n_pass = 0
    for o in orders:
        if o["status"] in ("executed", "paper_filled"):
            continue
        why = []
        s = o["symbol"]
        if not SYMBOL_RE.match(s) or DERIV_HINT.search(s):
            why.append("not a plain equity symbol (no F&O)")
        if s in blocked:
            why.append("symbol is blocked")
        if allowed and s not in allowed:
            why.append("not on your allowed_symbols list")
        if o["side"] != "BUY" and not cfg.get("allow_sells", True):
            why.append("sells disabled")
        if o["product"] != "CNC":
            why.append("only delivery (CNC) orders allowed")
        if o["order_type"] != "LIMIT":
            why.append("only LIMIT orders allowed")
        if o["est_value"] > cfg["max_order_inr"]:
            why.append(f"order Rs {o['est_value']:,.0f} > max_order_inr {cfg['max_order_inr']:,}")
        post = held.get(s, 0) * o["ref_price"] + (o["est_value"] if o["side"] == "BUY" else 0)
        if post > budget * cfg["max_position_pct"] / 100 + 1:
            why.append(f"position after fill Rs {post:,.0f} > {cfg['max_position_pct']}% cap")
        if o["side"] == "BUY":
            batch_value += o["est_value"]
            if batch_value > budget * (1 - cfg["cash_buffer_pct"] / 100) + 1:
                why.append("would eat into the cash buffer")
        if o["hash"] != order_hash(o):
            why.append("order was edited after sizing - re-run size")
        o["risk"] = "BLOCK: " + "; ".join(why) if why else "PASS"
        if not why:
            n_pass += 1
        else:
            o["approval"] = None
        print(f"  #{o['id']} {s:<12} {o['risk']}")
    save(F("orders.json"), orders)
    print(f"{n_pass} pass, {len(orders) - n_pass} blocked/skipped")


# ---------- tickets / approval ----------
def cmd_show(a):
    orders = load(F("orders.json"))
    ok, why = market_status(load(F("config.json"), {}))
    print(f"Market: {'OPEN' if ok else 'CLOSED'} ({why})")
    for o in orders:
        state = o["status"]
        if state == "proposed":
            state = ("READY - awaiting your yes" if o["risk"] == "PASS" and not o["approval"]
                     else "APPROVED - ready to execute" if o["approval"] else "NOT READY (" + str(o["risk"]) + ")")
        print(f"#{o['id']} {o['side']} {o['qty']} {o['symbol']} {o['exchange']} {o['order_type']} "
              f"@ Rs {o['limit_price']:,.2f} {o['product']}  ~Rs {o['est_value']:,.0f}  [{state}]")
        if o["risk"] == "PASS" and not o["approval"] and o["status"] == "proposed":
            print(f"    to approve type:  approve --id {o['id']} --phrase \"YES {o['symbol']} {o['qty']}\"")


def cmd_approve(a):
    orders = load(F("orders.json"))
    o = next((x for x in orders if x["id"] == a.id), None)
    if not o:
        sys.exit("no such order id")
    if o["risk"] != "PASS":
        sys.exit(f"Refusing: risk check is '{o['risk']}'. Run `check` and fix it first.")
    need = f"YES {o['symbol']} {o['qty']}"
    if (a.phrase or "").strip().upper() != need:
        sys.exit(f'Approval phrase must be exactly: {need}')
    if o["hash"] != order_hash(o):
        sys.exit("Order changed since it was sized. Re-run size and check.")
    o["approval"] = {"phrase": need, "hash": o["hash"], "at": now().isoformat()}
    save(F("orders.json"), orders)
    print(f"Approved #{o['id']}: {o['side']} {o['qty']} {o['symbol']}. Nothing has been sent yet.")


# ---------- execution ----------
def cmd_execute(a):
    cfg = load(F("config.json"))
    orders = load(F("orders.json"))
    live = bool(a.live)
    if live and cfg.get("paper", True):
        sys.exit('Live blocked: config.json has "paper": true. Flip it to false deliberately.')
    ok, why = market_status(cfg)
    if live and not ok:
        sys.exit(f"Market closed ({why}); not sending live orders.")
    todo = [o for o in orders if o["status"] == "proposed" and o["approval"]
            and (a.id is None or o["id"] == a.id)]
    if not todo:
        sys.exit("No approved orders to execute.")
    kite = None
    if live:
        try:
            from kiteconnect import KiteConnect
        except ImportError:
            sys.exit("pip install kiteconnect  (Zerodha). For other brokers adapt send_live().")
        kite = KiteConnect(api_key=os.environ["KITE_API_KEY"])
        kite.set_access_token(os.environ["KITE_ACCESS_TOKEN"])
    ledger = load(F("paper_ledger.json"), [])
    day_count = sum(1 for o in orders if o["status"] in ("executed", "paper_filled")
                    and o.get("done_at", "")[:10] == now().strftime("%Y-%m-%d"))
    for o in todo:
        if day_count >= cfg.get("max_orders_per_day", 10):
            print("Daily order limit reached; stopping."); break
        if o["approval"]["hash"] != order_hash(o) or o["hash"] != order_hash(o):
            print(f"#{o['id']} changed after approval - skipped"); continue
        if live:
            oid = kite.place_order(variety="regular", exchange=o["exchange"], tradingsymbol=o["symbol"],
                                   transaction_type=o["side"], quantity=o["qty"], product="CNC",
                                   order_type="LIMIT", price=o["limit_price"], validity="DAY")
            o["status"], o["broker_order_id"] = "executed", str(oid)
            print(f"#{o['id']} SENT live, broker order id {oid}")
        else:
            o["status"] = "paper_filled"
            ledger.append({k: o[k] for k in ("symbol", "side", "qty", "limit_price")} | {"at": now().isoformat()})
            print(f"#{o['id']} PAPER fill: {o['side']} {o['qty']} {o['symbol']} @ Rs {o['limit_price']:,.2f}")
        o["done_at"] = now().isoformat()
        day_count += 1
    save(F("orders.json"), orders)
    save(F("paper_ledger.json"), ledger)


# ---------- daily P&L journal ----------
def _fills():
    """Paper fills + live executions as signed fills with a date."""
    out = []
    for r in load(F("paper_ledger.json"), []):
        out.append(dict(date=r["at"][:10], symbol=r["symbol"], side=r["side"], qty=r["qty"], price=r["limit_price"]))
    for o in load(F("orders.json"), []):
        if o["status"] == "executed":  # live: uses limit price as fill proxy; replace with broker tradebook if you have it
            out.append(dict(date=o["done_at"][:10], symbol=o["symbol"], side=o["side"], qty=o["qty"], price=o["limit_price"]))
    return out


def cmd_snapshot(a):
    """Run after 15:30 IST each trading day: stores closing prices for everything you hold."""
    cfg = load(F("config.json"))
    syms = sorted({f["symbol"] for f in _fills()})
    if not syms:
        sys.exit("No fills yet - nothing to snapshot.")
    date = a.date or now().strftime("%Y-%m-%d")
    ok, why = market_status(cfg)
    if not a.date and ok:
        print("warning: market is still open - this is an intraday price, not the close. Re-run after 15:30 IST.")
    prices = get_prices(syms, cfg["exchange"], a.fetch)
    snaps = load(F("daily_prices.json"), {})
    snaps[date] = {s_: prices[s_] for s_ in syms}
    save(F("daily_prices.json"), snaps)
    print(f"Saved {date} prices for {', '.join(syms)}")


def cmd_pnl(a):
    cfg = load(F("config.json"), {})
    chg = cfg.get("est_charges_pct", 0.2) / 100  # rough all-in estimate per transaction; NOT exact
    fills = _fills()
    snaps = load(F("daily_prices.json"))
    dates = sorted(snaps)
    if not dates:
        sys.exit("No snapshots yet. Run `snapshot` after market close.")
    rows, prev_val, cum = [], 0.0, 0.0
    for d in dates:
        pos = {}
        for f in fills:
            if f["date"] <= d:
                pos[f["symbol"]] = pos.get(f["symbol"], 0) + (f["qty"] if f["side"] == "BUY" else -f["qty"])
        missing = [s_ for s_, q in pos.items() if q and s_ not in snaps[d]]
        if missing:
            sys.exit(f"{d}: no closing price for {missing}. Run snapshot for that date.")
        value = sum(q * snaps[d][s_] for s_, q in pos.items() if q)
        todays = [f for f in fills if f["date"] == d]
        net_buy = sum((f["qty"] * f["price"]) * (1 if f["side"] == "BUY" else -1) for f in todays)
        fees = sum(f["qty"] * f["price"] * chg for f in todays)
        day = value - prev_val - net_buy - fees
        cum += day
        rows.append(dict(date=d, value=round(value, 2), net_buy=round(net_buy, 2), est_fees=round(fees, 2),
                         day_pnl=round(day, 2), cum_pnl=round(cum, 2)))
        prev_val = value
    save(F("pnl_journal.json"), rows)
    print(f"{'date':<11}{'held value':>13}{'bought(net)':>13}{'est fees':>10}{'day P&L':>11}{'cum P&L':>12}")
    for r in rows:
        print(f"{r['date']:<11}{r['value']:>13,.0f}{r['net_buy']:>13,.0f}{r['est_fees']:>10,.0f}{r['day_pnl']:>+11,.0f}{r['cum_pnl']:>+12,.0f}")
    wins = sum(1 for r in rows if r["day_pnl"] > 0)
    print(f"\n{len(rows)} trading days logged, {wins} green / {len(rows) - wins} red. Cumulative: Rs {cum:+,.0f}")
    if len(rows) < 10:
        print(f"({10 - len(rows)} more trading days to complete a 2-week window)")
    print("Paper fills assume your limit price filled in full - real fills, slippage and exact charges will differ.")


# ---------- strategy paper-trade journal ----------
def cmd_paper_open(a):
    trades = load(F("strategy_trades.json"), [])
    symbol = a.symbol.upper()
    if not SYMBOL_RE.match(symbol) or DERIV_HINT.search(symbol):
        sys.exit("Use a plain NSE/BSE equity symbol (no F&O).")
    if a.qty <= 0 or a.entry <= 0:
        sys.exit("Quantity and entry price must be positive.")
    trade = {"id": max((t["id"] for t in trades), default=0) + 1, "symbol": symbol,
             "qty": a.qty, "entry": round(a.entry, 2), "strategy": a.strategy,
             "thesis": a.thesis or "", "opened": now().isoformat(), "status": "open"}
    trades.append(trade)
    save(F("strategy_trades.json"), trades)
    print(f"Recorded paper trade #{trade['id']}: BUY {a.qty} {symbol} @ Rs {a.entry:,.2f} | {a.strategy}")


def cmd_paper_close(a):
    trades = load(F("strategy_trades.json"), [])
    trade = next((t for t in trades if t["id"] == a.id), None)
    if not trade:
        sys.exit("No such paper trade id.")
    if trade["status"] != "open":
        sys.exit("That trade is already closed.")
    if a.price <= 0:
        sys.exit("Exit price must be positive.")
    trade.update(status="closed", exit=round(a.price, 2), closed=now().isoformat())
    save(F("strategy_trades.json"), trades)
    gross = (trade["exit"] - trade["entry"]) * trade["qty"]
    fee_pct = load(F("config.json"), {}).get("est_charges_pct", 0.2) / 100
    net = gross - (trade["entry"] + trade["exit"]) * trade["qty"] * fee_pct
    print(f"Closed #{a.id} {trade['symbol']} | estimated net P&L Rs {net:+,.2f}")


def cmd_paper_mark(a):
    trades = load(F("strategy_trades.json"), [])
    opens = [t for t in trades if t["status"] == "open"]
    if not opens:
        sys.exit("No open paper trades.")
    symbols = sorted({t["symbol"] for t in opens})
    prices = get_prices(symbols, load(F("config.json"), {}).get("exchange", "NSE"), a.fetch)
    marks = load(F("strategy_marks.json"), {})
    marks[now().strftime("%Y-%m-%d")] = {s: prices[s] for s in symbols}
    save(F("strategy_marks.json"), marks)
    print(f"Saved paper marks for {now():%Y-%m-%d}: " + ", ".join(f"{s} Rs {prices[s]:,.2f}" for s in symbols))


def cmd_paper_report(a):
    trades = load(F("strategy_trades.json"), [])
    if not trades:
        sys.exit("No strategy trades yet. Record one with `paper-open`.")
    marks = load(F("strategy_marks.json"), {})
    latest = marks[max(marks)] if marks else {}
    fee_pct = load(F("config.json"), {}).get("est_charges_pct", 0.2) / 100
    stats = {}
    for t in trades:
        s = stats.setdefault(t["strategy"], {"closed": 0, "wins": 0, "realized": 0.0, "open": 0, "unrealized": 0.0})
        if t["status"] == "closed":
            pnl = (t["exit"] - t["entry"]) * t["qty"] - (t["entry"] + t["exit"]) * t["qty"] * fee_pct
            s["closed"] += 1; s["wins"] += int(pnl > 0); s["realized"] += pnl
        else:
            s["open"] += 1
            if t["symbol"] in latest:
                s["unrealized"] += (latest[t["symbol"]] - t["entry"]) * t["qty"] - (t["entry"] + latest[t["symbol"]]) * t["qty"] * fee_pct
    print(f"{'strategy':<22}{'closed':>8}{'win %':>9}{'realized':>14}{'open':>7}{'unrealized*':>15}")
    for name, s in sorted(stats.items()):
        win_rate = (100 * s["wins"] / s["closed"]) if s["closed"] else 0
        upnl = f"{s['unrealized']:+,.0f}" if s["open"] and latest else "n/a"
        print(f"{name[:21]:<22}{s['closed']:>8}{win_rate:>8.1f}%{s['realized']:>+14,.0f}{s['open']:>7}{upnl:>15}")
    print("* Unrealized estimate uses the latest saved mark. Charges are rough; open positions without a mark are excluded.")
    print("\nTrades:")
    for t in trades:
        state = (f"open @ Rs {t['entry']:,.2f}" if t["status"] == "open" else f"closed @ Rs {t['exit']:,.2f}")
        print(f"#{t['id']} {t['symbol']} x{t['qty']} | {t['strategy']} | {state}" + (f" | {t['thesis']}" if t["thesis"] else ""))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)
    sn = sp.add_parser("snapshot"); sn.add_argument("--fetch", action="store_true"); sn.add_argument("--date"); sn.set_defaults(fn=cmd_snapshot)
    sp.add_parser("pnl").set_defaults(fn=cmd_pnl)
    sp.add_parser("clock").set_defaults(fn=cmd_clock)
    q = sp.add_parser("quote"); q.add_argument("symbols", nargs="+"); q.set_defaults(fn=cmd_quote)
    s = sp.add_parser("size"); s.add_argument("--budget"); s.add_argument("--fetch", action="store_true"); s.set_defaults(fn=cmd_size)
    sp.add_parser("check").set_defaults(fn=cmd_check)
    sp.add_parser("show").set_defaults(fn=cmd_show)
    ap = sp.add_parser("approve"); ap.add_argument("--id", type=int, required=True); ap.add_argument("--phrase"); ap.set_defaults(fn=cmd_approve)
    e = sp.add_parser("execute"); e.add_argument("--id", type=int); e.add_argument("--live", action="store_true"); e.set_defaults(fn=cmd_execute)
    po = sp.add_parser("paper-open", help="record a simulated strategy trade"); po.add_argument("symbol"); po.add_argument("--qty", type=int, required=True); po.add_argument("--entry", type=float, required=True); po.add_argument("--strategy", required=True); po.add_argument("--thesis"); po.set_defaults(fn=cmd_paper_open)
    pc = sp.add_parser("paper-close", help="close a simulated strategy trade"); pc.add_argument("--id", type=int, required=True); pc.add_argument("--price", type=float, required=True); pc.set_defaults(fn=cmd_paper_close)
    pm = sp.add_parser("paper-mark", help="save current marks for open trades"); pm.add_argument("--fetch", action="store_true"); pm.set_defaults(fn=cmd_paper_mark)
    sp.add_parser("paper-report", help="show paper performance by strategy").set_defaults(fn=cmd_paper_report)
    a = p.parse_args(); a.fn(a)


if __name__ == "__main__":
    main()
