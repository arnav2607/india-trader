# India Trader (NSE/BSE) - paper trading journal

Indian swing-trading research and paper simulator, adapted from the workflow ideas in Jake Schincariol's [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill). That pack is US-focused and intraday; this project replaces its market, clock, data, and setup assumptions with a daily NSE swing workflow.

    budget (size) -> risk (check) -> ticket (show) -> YOUR approval (approve) -> execute

## Setup
    cp trader/config.example.json trader/config.json
    cp trader/targets.example.json trader/targets.json
    cp trader/holidays.example.json trader/holidays.json
    # edit trader/config.json (budget, caps) and trader/targets.json (your stocks + weights)
    # add NSE holiday dates to trader/holidays.json (nseindia.com)

## Simulated order flow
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

## Guardrails (enforced in code)
- Paper trading only; the program has no broker order connection.
- Approval needs an exact typed phrase per order and is bound to a hash of the order; any edit voids it.
- Risk check must PASS first: delivery (CNC) only, LIMIT only, plain equity symbols only (no F&O), per-order Rs cap, per-stock % cap, cash buffer, daily order limit, blocked/allowed lists.
- No margin, intraday, shorting or options.

## Limits
- Not financial advice; you can lose money. Prices are unofficial and may lag.
- The order-flow paper simulator assumes every approved limit order fills fully. The strategy journal records the entry and exit prices you provide; it does not generate AI signals or verify strategy quality.
- Holidays are manual; circuit limits, taxes (STCG/LTCG), and charges aren't modelled.

## Automated AI swing scanner (paper only)
The scanner refreshes the current 50 symbols from NSE Indices' official Nifty 50 constituent CSV (with a checked-in 50-symbol fallback) and scans daily bars. Four auditable long-only setups are checked: 20-day high breakout, 55-day high breakout, high-volume 10-day range breakout, and a pullback/reclaim around the 20-day average in an aligned trend. All require a supportive Nifty regime and trend alignment; setup-specific RSI and volume rules are shown in each signal's expandable rule checks. Only a symbol's highest-priority matching setup is sent to Gemini with daily OHLCV, indicators, company headlines, and India-market headlines. The dashboard gives a short decision summary and evidence bullets, not hidden model reasoning. Deterministic checks then reject weak confidence, invalid stop/target order, insufficient reward/risk, excessive entry drift, or oversized risk. Qualified signals are queued after the close and paper-filled at the next session's open when data is next refreshed. Open positions are checked against daily OHLC for stop/target exits; trailing stops ratchet after each candle closes. If stop and target both trade inside one candle, the simulator assumes the stop happened first. It can publish many screened no-trade records; it cannot guarantee a valid signal or paper fill every day.

The current news input is headlines only. The scanner does not yet read NSE/BSE filing documents or full article text, so headlines are leads rather than verified facts.

To run locally:

    cp trader/ai_config.example.json trader/ai_config.json
    export GEMINI_API_KEY="your-key-in-your-shell"
    python3 ai_scanner.py

The key is never stored in the repository. To leave room under Gemini free-tier quotas, the scanner caps AI reviews at 15 candidates per run and spaces requests by 12 seconds; any additional chart matches are logged as deferred and are not trades. Check the Gemini API console for your account's current limits and charges. Yahoo Finance chart data and Google News RSS are unofficial feeds and can be delayed, missing, adjusted, or unavailable. Scanner output is a research hypothesis, not a recommendation or promise of returns.

The Time Machine replays each of the four chart-rule setups separately across up to five years of daily bars, enters at the next session's open, applies ATR stops/trailing, 2R targets, estimated costs and a 20-session time exit, then bootstraps each historical trade sample into scenarios. It shows sample size and a return range; these are historical scenarios, not predictions. The replay does not reproduce the AI's past news filter, uses today's Nifty 50 members for historical bars, and does not model cross-stock correlation or overlapping portfolio constraints. Historical results are therefore preliminary comparisons, not evidence that a setup will remain profitable.

The Pages dashboard reads `site/data/dashboard.json`. Trade sizing starts from the example capital and uses a 0.5% equity risk budget per trade and a 10% maximum position size by default. Settings are in `trader/ai_config.example.json`.

### Enable the scheduled scanner and Pages site
1. In repository **Settings → Secrets and variables → Actions**, add a repository secret named `GEMINI_API_KEY`. Never put the key in a commit or issue. Use a key from Google AI Studio and review Google's Gemini API data-use terms for your account's tier.
2. In repository **Settings → Pages**, choose **GitHub Actions** as the build and deployment source.
3. In **Actions**, enable workflows if GitHub prompts you. The market scan runs on weekdays after the NSE close; you can also start it with **Actions → Indian market scan and paper simulation → Run workflow**.
4. The site URL will be `https://arnav2607.github.io/india-trader/` after the Pages deployment succeeds.

The dashboard and `site/data/dashboard.json` include generated signals and the paper-trade record. GitHub Pages is publicly reachable, so the signals, stop/target levels, and performance history shown there are visible to anyone with the URL. The browser dashboard is read-only; the scanner updates its data through GitHub Actions. GitHub Pages on a private repository requires a plan that supports private-repository Pages; on GitHub Free the repository must be public. See [GitHub Pages publishing-source requirements](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site).
