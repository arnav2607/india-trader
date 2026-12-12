# India Trader (NSE/BSE) - paper trading journal

Single-file, standard-library Python (3.8+) pipeline inspired by Jakeschincariol/trader-skill, rebuilt for Indian equities.

    budget (size) -> risk (check) -> ticket (show) -> YOUR approval (approve) -> execute

## Setup
    cp trader/config.example.json trader/config.json
    cp trader/targets.example.json trader/targets.json
    cp trader/holidays.example.json trader/holidays.json
    # edit trader/config.json (budget, caps) and trader/targets.json (your stocks + weights)
    # add NSE holiday dates to trader/holidays.json (nseindia.com)

## Daily flow (paper mode by default)
    python3 india_trader.py clock                 # IST market hours + holidays
    python3 india_trader.py quote RELIANCE TCS    # prices (Yahoo, unofficial - verify with your broker)
    python3 india_trader.py size --fetch          # whole-share LIMIT orders in Rs, buffer + per-stock cap
    python3 india_trader.py check                 # PASS / BLOCK with reasons
    python3 india_trader.py show                  # tickets
    python3 india_trader.py approve --id 1 --phrase "YES RELIANCE 16"
    python3 india_trader.py execute               # PAPER fills -> trader/paper_ledger.json

## AI strategy paper journal
This journal is for tracking ideas produced elsewhere by you or an AI. It does not generate or validate trading signals. Record each simulated position with its strategy label and short thesis:

    python3 india_trader.py paper-open RELIANCE --qty 2 --entry 2900 --strategy "momentum-v1" --thesis "Example idea; replace with your own rationale"

Close the whole simulated position when your exit condition is met, then see results grouped by strategy:

    python3 india_trader.py paper-close --id 1 --price 2960
    python3 india_trader.py paper-report

For open position estimates, save current prices and run the report:

    python3 india_trader.py paper-mark --fetch
    python3 india_trader.py paper-report

Trades and marks are stored locally in `trader/strategy_trades.json` and `trader/strategy_marks.json`. The report shows closed trade count, win rate, realized P&L and marked unrealized P&L per strategy. Charges are estimated using `est_charges_pct` (default 0.2% per side); marks and fills are simulated and won't match broker execution. Open trade exits are whole-position only.

## Daily portfolio P&L journal (paper)
Each trading day: place/approve/execute your paper orders in market hours, then after 15:30 IST run:

    python3 india_trader.py snapshot --fetch      # saves today's closing prices for what you hold
    python3 india_trader.py pnl                   # daily + cumulative P&L table -> trader/pnl_journal.json

Day P&L = change in value of holdings - net cash bought that day - estimated charges (`est_charges_pct`, rough).
After 10 trading days the table is your 2-week result. Paper fills assume your limit price filled fully.

## Going live (Zerodha Kite Connect example)
1. Run paper for a few weeks first.
2. `pip install kiteconnect`; set env vars KITE_API_KEY and KITE_ACCESS_TOKEN (token is regenerated daily by Kite login). Never paste keys in chat or commit them.
3. Set `"paper": false` in config.json, then: `python3 india_trader.py execute --live`
4. Other brokers (Dhan, Upstox, Angel One, etc.): replace the `place_order` call in `cmd_execute`.
5. Check your broker's and SEBI's current rules on API/algo trading and static-IP/registration requirements.

## Guardrails (enforced in code)
- Paper default; live needs config flag AND --live AND market open.
- Approval needs an exact typed phrase per order and is bound to a hash of the order; any edit voids it.
- Risk check must PASS first: delivery (CNC) only, LIMIT only, plain equity symbols only (no F&O), per-order Rs cap, per-stock % cap, cash buffer, daily order limit, blocked/allowed lists.
- No margin, intraday, shorting or options.

## Limits
- Not financial advice; you can lose money. Prices are unofficial and may lag.
- Limit orders may not fill; there is no order-status polling or stop-loss logic yet.
- Holidays are manual; circuit limits, taxes (STCG/LTCG), and charges aren't modelled.
