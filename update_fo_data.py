#!/usr/bin/env python3
"""
Auto-Updater for NSE F&O Live Scanner Dashboard (GitHub Actions + Local).
Zero external dependencies (Python 3.12 standard library only).

1. Pulls the latest NSE universe & sector structure from:
   - arvinarora-ops/nse-alphadesk (market_data.json)
   - arvinarora-ops/nse-nifty500-mtf-orb (mtf_orb_data.json)
2. Overlays real-time live NSE quotes for all ~181 F&O stocks, NIFTY, BANKNIFTY,
   and 11 NSE Sector Indices from TradingView India Scanner.
3. Writes compact fo_live_data.json and refreshes EMBEDDED_GITHUB_SNAPSHOT in index.html.
"""

from __future__ import annotations

import datetime
import json
import math
import pathlib
import re
import sys
import time
import urllib.request

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"

ALPHA_URLS = [
    "https://arvinarora-ops.github.io/nse-alphadesk/market_data.json",
    "https://raw.githubusercontent.com/arvinarora-ops/nse-alphadesk/main/market_data.json",
]
MTF_URLS = [
    "https://arvinarora-ops.github.io/nse-nifty500-mtf-orb/mtf_orb_data.json",
    "https://raw.githubusercontent.com/arvinarora-ops/nse-nifty500-mtf-orb/main/mtf_orb_data.json",
]
TV_SCAN_URL = "https://scanner.tradingview.com/india/scan"
TV_SCAN_COLS = [
    "close",
    "change",
    "open",
    "high",
    "low",
    "volume",
    "average_volume_30d_calc",
    "relative_volume_10d_calc",
    "RSI",
    "EMA20",
    "EMA50",
    "EMA200",
    "VWMA",
]
TV_SECTOR_TICKERS = {
    "NSE:CNXPHARMA": "Pharma",
    "NSE:CNXIT": "IT",
    "NSE:CNXCONSUM": "Consumption",
    "NSE:CNXFMCG": "FMCG",
    "NSE:CNXREALTY": "Realty",
    "NSE:CNXAUTO": "Auto",
    "NSE:BANKNIFTY": "Banking",
    "NSE:CNXENERGY": "Energy",
    "NSE:CNXINFRA": "Infra",
    "NSE:CNXMETAL": "Metal",
    "NSE:CNXPSUBANK": "PSU Bank",
}


def fetch_json_mirrors(urls: list[str], timeout: int = 15) -> dict | None:
    bust = int(time.time() * 1000)
    for base in urls:
        url = f"{base}?t={bust}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            print(f"[warn] mirror failed {base}: {exc}", file=sys.stderr)
    return None


def tv_symbol_clean(sym: str) -> str:
    return re.sub(r"[&-]", "_", str(sym or "").strip().upper())


def compute_flow_oi_proxy(rvol: float, chg: float, buyer_pct: float) -> float:
    bias = (buyer_pct - 50.0) / 50.0
    sign = 1.0 if (chg * bias >= -0.05) else -1.0
    return round(max(-18.0, min(22.0, (rvol - 0.85) * 4.2 * sign + bias * 2.6)), 2)


def session_fraction_ist(now_ist: datetime.datetime) -> float:
    mins = now_ist.hour * 60 + now_ist.minute
    if mins < 555 or mins >= 930:
        return 1.0
    return max(0.06, min(1.0, (mins - 555) / 375.0))


def build_base_universe(alpha: dict | None, mtf: dict | None) -> tuple[dict, dict, dict, dict]:
    nifty50 = {"price": 25000.0, "chg1d": 0.0}
    bank_nifty = {"price": 62000.0, "chg1d": 0.0}
    sectors: dict[str, list] = {}
    stocks: dict[str, dict] = {}

    if alpha:
        n50 = alpha.get("nifty50") or {}
        if n50.get("price"):
            nifty50 = {"price": round(float(n50["price"]), 2), "chg1d": round(float(n50.get("chg1d", 0.0)), 2)}
        for x in alpha.get("sectors") or []:
            name = x.get("name")
            if not name:
                continue
            price = round(float(x.get("price", 0.0)), 2)
            chg1d = round(float(x.get("chg1d", 0.0)), 2)
            rsi = round(float(x.get("rsi", 50.0) or 50.0), 1)
            quad = str(x.get("quadrant") or "")
            sectors[name] = [name, price, chg1d, rsi, quad]
            if name == "Banking" and price > 0:
                bank_nifty = {"price": price, "chg1d": chg1d}

        for s in alpha.get("stocks") or []:
            sym = str(s.get("symbol") or "").strip().upper()
            ltp = float(s.get("price") or s.get("ltp") or 0.0)
            if not sym or ltp <= 0:
                continue
            chg = float(s.get("chg1d") or s.get("chgPct") or 0.0)
            hist = s.get("history") or []
            bar = hist[-2] if len(hist) >= 2 else (hist[-1] if hist else None)
            if s.get("pivot") is not None:
                pivot = float(s["pivot"])
            elif isinstance(bar, list) and len(bar) >= 5:
                pivot = (float(bar[2]) + float(bar[3]) + float(bar[4])) / 3.0
            else:
                pivot = ltp / (1.0 + chg / 100.0) if chg != -100 else ltp

            b_pct = float(s.get("buyerPct") if s.get("buyerPct") is not None else 50.0)
            s_pct = max(1.0, float(s.get("sellerPct") if s.get("sellerPct") is not None else (100.0 - b_pct)))
            buy_ratio = round(min(9.99, max(0.10, b_pct / s_pct)), 2)
            sell_ratio = round(min(9.99, max(0.10, s_pct / max(1.0, b_pct))), 2)
            rvol = float(s.get("rvol") if s.get("rvol") is not None else 1.0)
            vol_pct = round(rvol * 100.0, 1)
            oi_chg = compute_flow_oi_proxy(rvol, chg, b_pct)
            ema20 = float(s.get("ema20") or ltp)
            ema50 = float(s.get("ema50") or ema20 * 0.985)
            sma200 = float(s.get("sma200") or ema20 * 0.955)
            vwap = float(s.get("vwap") or (ltp + pivot) / 2.0)
            rsi = float(s.get("rsi") or 50.0)

            stocks[sym] = {
                "symbol": sym,
                "sector": str(s.get("sector") or "Others"),
                "ltp": round(ltp, 2),
                "chg": round(chg, 2),
                "oiChg": round(oi_chg, 2),
                "volPct": vol_pct,
                "pivot": round(pivot, 2),
                "buyRatio": buy_ratio,
                "sellRatio": sell_ratio,
                "ema20": round(ema20, 2),
                "ema50": round(ema50, 2),
                "sma200": round(sma200, 2),
                "vwap": round(vwap, 2),
                "rsi": round(rsi, 1),
            }

    if mtf:
        for s in mtf.get("stocks") or []:
            sym = str(s.get("symbol") or "").strip().upper()
            ltp = float(s.get("price") or s.get("ltp") or 0.0)
            if not sym or ltp <= 0:
                continue
            of = s.get("orderFlow") or {}
            b_pct = float(of.get("buyerPct") if of.get("buyerPct") is not None else 50.0)
            s_pct = max(1.0, float(of.get("sellerPct") if of.get("sellerPct") is not None else (100.0 - b_pct)))
            buy_ratio = round(min(9.99, max(0.10, b_pct / s_pct)), 2)
            sell_ratio = round(min(9.99, max(0.10, s_pct / max(1.0, b_pct))), 2)
            rvol = float(s.get("rvol") if s.get("rvol") is not None else 1.0)
            vol_pct = round(rvol * 100.0, 1)
            chg = float(s.get("chgPct") if s.get("chgPct") is not None else 0.0)
            oi_chg = compute_flow_oi_proxy(rvol, chg, b_pct)

            if sym in stocks:
                ex = stocks[sym]
                ex["buyRatio"] = buy_ratio
                ex["sellRatio"] = sell_ratio
                ex["volPct"] = vol_pct
                ex["oiChg"] = oi_chg
                continue

            prev = float(s.get("prevClose") or (ltp / (1.0 + chg / 100.0) if chg != -100 else ltp))
            hi = float(s.get("dayHigh") or ltp)
            lo = float(s.get("dayLow") or ltp)
            pivot = round((hi + lo + prev) / 3.0, 2)
            ema20 = float(s.get("ema20") or ltp)
            stocks[sym] = {
                "symbol": sym,
                "sector": str(s.get("sector") or "Others"),
                "ltp": round(ltp, 2),
                "chg": round(chg, 2),
                "oiChg": round(oi_chg, 2),
                "volPct": vol_pct,
                "pivot": pivot,
                "buyRatio": buy_ratio,
                "sellRatio": sell_ratio,
                "ema20": round(ema20, 2),
                "ema50": round(ema20 * 0.985, 2),
                "sma200": round(ema20 * 0.955, 2),
                "vwap": round((ltp + pivot) / 2.0, 2),
                "rsi": round(float(s.get("rsi14") or 50.0), 1),
            }

    return nifty50, bank_nifty, sectors, stocks


def overlay_tradingview_live(
    nifty50: dict,
    bank_nifty: dict,
    sensex: dict,
    sectors: dict[str, list],
    stocks: dict[str, dict],
    now_ist: datetime.datetime,
) -> int:
    ticker_to_sym: dict[str, str] = {}
    tickers = ["NSE:NIFTY", "NSE:BANKNIFTY", "BSE:SENSEX", *TV_SECTOR_TICKERS.keys()]
    for sym in stocks:
        tv = f"NSE:{tv_symbol_clean(sym)}"
        ticker_to_sym[tv] = sym
        tickers.append(tv)

    payload = json.dumps({
        "symbols": {"tickers": list(dict.fromkeys(tickers)), "query": {"types": []}},
        "columns": TV_SCAN_COLS,
    }).encode("utf-8")

    req = urllib.request.Request(
        TV_SCAN_URL,
        data=payload,
        method="POST",
        headers={
            "User-Agent": UA,
            "Content-Type": "text/plain;charset=UTF-8",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    rows = data.get("data") or []
    frac = session_fraction_ist(now_ist)
    updated = 0

    for row in rows:
        t = row.get("s")
        d = row.get("d")
        if not t or not isinstance(d, list) or d[0] is None:
            continue
        close_val = float(d[0])
        if not math.isfinite(close_val) or close_val <= 0:
            continue

        if t == "NSE:NIFTY":
            nifty50["price"] = round(close_val, 2)
            if d[1] is not None:
                nifty50["chg1d"] = round(float(d[1]), 2)
            continue

        if t == "BSE:SENSEX":
            sensex["price"] = round(close_val, 2)
            if d[1] is not None:
                sensex["chg1d"] = round(float(d[1]), 2)
            continue

        if t == "NSE:BANKNIFTY":
            bank_nifty["price"] = round(close_val, 2)
            if d[1] is not None:
                bank_nifty["chg1d"] = round(float(d[1]), 2)

        if t in TV_SECTOR_TICKERS:
            sec_name = TV_SECTOR_TICKERS[t]
            sec_chg = round(float(d[1] if d[1] is not None else 0.0), 2)
            sec_rsi = round(float(d[8] if d[8] is not None else 50.0), 1)
            quad = sectors[sec_name][4] if sec_name in sectors else ""
            sectors[sec_name] = [sec_name, round(close_val, 2), sec_chg, sec_rsi, quad]
            continue

        sym = ticker_to_sym.get(t)
        if not sym or sym not in stocks:
            continue
        s = stocks[sym]
        s["ltp"] = round(close_val, 2)
        if d[1] is not None:
            s["chg"] = round(float(d[1]), 2)

        op = float(d[2] if d[2] is not None else s["ltp"])
        hi = max(s["ltp"], float(d[3] if d[3] is not None else s["ltp"]))
        lo = min(s["ltp"], float(d[4] if d[4] is not None else s["ltp"]))
        prev = s["ltp"] / (1.0 + s["chg"] / 100.0) if s["chg"] != -100 else s["ltp"]
        s["pivot"] = round((hi + lo + prev) / 3.0, 2)

        vol = float(d[5] if d[5] is not None else 0.0)
        avg_vol = float(d[6] if d[6] is not None else 1.0)
        raw_rvol = float(d[7]) if d[7] is not None else (vol / max(1.0, avg_vol))
        paced_rvol = max(0.05, raw_rvol / frac)
        s["volPct"] = round(min(999.0, paced_rvol * 100.0), 1)

        clv = ((s["ltp"] - lo) / (hi - lo)) if (hi - lo) > 0.001 else (0.6 if s["chg"] >= 0 else 0.4)
        b_pct = max(12.0, min(88.0, (clv + (0.08 if s["ltp"] >= op else -0.08)) * 100.0))
        s_pct = 100.0 - b_pct
        s["buyRatio"] = round(min(9.99, max(0.10, b_pct / s_pct)), 2)
        s["sellRatio"] = round(min(9.99, max(0.10, s_pct / b_pct)), 2)
        s["oiChg"] = compute_flow_oi_proxy(paced_rvol, s["chg"], b_pct)

        if d[8] is not None:
            s["rsi"] = round(float(d[8]), 1)
        if d[9] is not None:
            s["ema20"] = round(float(d[9]), 2)
        if d[10] is not None:
            s["ema50"] = round(float(d[10]), 2)
        if d[11] is not None:
            s["sma200"] = round(float(d[11]), 2)
        if d[12] is not None:
            s["vwap"] = round(float(d[12]), 2)
        updated += 1

    return updated


def main() -> int:
    root = pathlib.Path(__file__).resolve().parent
    out_json = root / "fo_live_data.json"
    index_html = root / "index.html"

    alpha = fetch_json_mirrors(ALPHA_URLS)
    mtf = fetch_json_mirrors(MTF_URLS)
    if not alpha and not mtf:
        print("[error] Both upstream GitHub feeds failed; keeping existing files.", file=sys.stderr)
        return 1

    nifty50, bank_nifty, sectors, stocks = build_base_universe(alpha, mtf)
    sensex = {"price": round(nifty50["price"] * 3.253, 2), "chg1d": nifty50["chg1d"]}
    now_ist = datetime.datetime.now(IST)

    tv_updated = 0
    try:
        tv_updated = overlay_tradingview_live(nifty50, bank_nifty, sensex, sectors, stocks, now_ist)
    except Exception as exc:
        print(f"[warn] TradingView live overlay failed (using upstream GitHub data): {exc}", file=sys.stderr)

    fetched_at = now_ist.strftime("%d %b %Y, %I:%M:%S %p IST")
    fetched_epoch = int(now_ist.timestamp())

    rows = [
        [
            s["symbol"],
            s["sector"],
            s["ltp"],
            s["chg"],
            s["oiChg"],
            s["volPct"],
            s["pivot"],
            s["buyRatio"],
            s["sellRatio"],
            s["ema20"],
            s["ema50"],
            s["sma200"],
            s["vwap"],
            s["rsi"],
        ]
        for s in stocks.values()
    ]

    snapshot = {
        "fetchedAt": fetched_at,
        "fetchedEpoch": fetched_epoch,
        "source": "GitHub Actions + Live NSE" if tv_updated > 0 else "GitHub Upstream Feeds",
        "nifty50": nifty50,
        "bankNifty": bank_nifty,
        "sensex": sensex,
        "sectors": list(sectors.values()),
        "rows": rows,
    }

    compact_json = json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False)
    out_json.write_text(compact_json + "\n", encoding="utf-8")

    if index_html.exists():
        html = index_html.read_text(encoding="utf-8")
        pattern = re.compile(
            r"/\* EMBEDDED_SNAPSHOT_START \*/.*?/\* EMBEDDED_SNAPSHOT_END \*/",
            re.DOTALL,
        )
        replacement = (
            "/* EMBEDDED_SNAPSHOT_START */\n"
            f"    const EMBEDDED_GITHUB_SNAPSHOT = {compact_json};\n"
            "    /* EMBEDDED_SNAPSHOT_END */"
        )
        new_html, count = pattern.subn(lambda _: replacement, html, count=1)
        if count == 1:
            index_html.write_text(new_html, encoding="utf-8")
            print(f"[ok] Updated {out_json.name} & {index_html.name}: {len(rows)} stocks (TV live: {tv_updated}) @ {fetched_at}")
        else:
            print(f"[warn] Snapshot markers not found in {index_html.name}; wrote {out_json.name} only.")
    else:
        print(f"[ok] Wrote {out_json.name}: {len(rows)} stocks (TV live: {tv_updated}) @ {fetched_at}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
