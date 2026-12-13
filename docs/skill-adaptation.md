# Day Trader skill adaptation

This application follows the modular workflow in Jake Schincariol's [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill): screen first, check news, plan entry and exits, size risk, run a historical replay, and keep a paper ledger. The upstream project is designed for US intraday trading and Alpaca/IBKR; the India Trader implementation uses NSE cash equities, daily swing setups, INR sizing, Nifty 50 context, and a paper-only ledger.

| Upstream module | India swing adaptation |
| --- | --- |
| Scanner | NSE watchlist; 20-session breakout, moving-average trend, volume and RSI filters |
| News | Company and India-market RSS headlines; full exchange filings and article verification remain future work |
| Entry / exit | Signal after a completed daily bar; paper fill at next session open; initial stop, target, ATR trail, time exit |
| Time Machine | Five-year daily rule replay plus deterministic bootstrap of historical trade R-multiples |
| Budget / risk | INR capital, risk-per-trade sizing, position cap, cash and gap checks |
| Broker | Local paper ledger only; Zerodha integration is deferred until paper performance has been reviewed and explicitly approved |
| Alerts / analyst | Once-daily monitoring and headline context; real-time alerts and filings-based earnings analysis remain future work |
| Pelosi tracker | Not applicable to the Indian swing-trading scope |

The upstream Time Machine uses 5-minute US bars to replay the remainder of a day. This project uses daily Indian equity bars and a longer holding window instead. Its bootstrap outcomes summarize historical trades and cannot tell us what a future stock price will do.
