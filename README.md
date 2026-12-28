# NSE F&O Live Scanner Dashboard

Live browser dashboard hosted on GitHub Pages:

**https://arvinarora-ops.github.io/nse-fo-live-scanner/**

## Features
- **3-Minute Auto-Sync + Force Update**: Pulls fresh NSE F&O feeds from `arvinarora-ops/nse-alphadesk` and `arvinarora-ops/nse-nifty500-mtf-orb` (same-origin on GitHub Pages) plus live intraday NSE quote overlays.
- **9 Interactive Pages**:
  - `Top10`: 8 sortable top-mover cards (OI Gainers/Losers, Price Gainers/Losers, Active Buyers/Sellers, Day Vol%, Near Pivot) with TradingView chart links.
  - `OI_Scan`: Threshold-filtered Positive & Negative OI/Flow scans.
  - `HeatMap`: Interactive treemap by Price %Chg, OI %Chg, or Day Vol%.
  - `Sec_HeatMap`: All 181 scripts across 14 consolidated NSE sectors showing LTP, Day Change %, and Volume Change % with sorting, search, and Day/Vol heat coloring.
  - `FO_FUT`: Master F&O screener with **Top Actionable Buy Setups**, **Best Buy Levels**, **Stop Loss (SL)**, **Target 1 / T2**, **Risk:Reward (R:R)**, and CSV export.
  - `MA_Scan`: Moving Average (20 EMA, 50 EMA, 200 SMA), VWAP, and RSI (14) scanner.
  - `BNOI` & `NOI`: Bank Nifty & Nifty Option Chain OI analysis, 3 live Trade Opportunities, "Likely Impact of Change in OI (ΔOI)" regime analysis, and Total OI vs ΔOI strike charts.
  - `Intro`: Market breadth summary, quadrant jump filters, and sync activity log.
