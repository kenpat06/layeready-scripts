#!/usr/bin/env python3
"""
Layeready EOD Swing Scan Script
Scans a watchlist of data-center / AI hardware equities for swing trade setups.
Uses public price data (no login required) rather than TradingView automation.

The scheduled-task agent runs this script and sends the output to Ken.
No browsing happens inside the agent — all work is here.

Usage: python3 eod_swing_scan.py
Output: JSON to stdout, scan results written to swing_scan_YYYY-MM-DD.json

Indicators checked:
  - 5-day RSI < 35 (oversold, potential bounce entry)
  - Price crossed above 20-day MA in last 2 sessions (momentum trigger)
  - Price within 3% of 52-week low (deep value zone)
  - Price crossed above 50-day MA in last 2 sessions (trend resumption)
"""

import json
import sys
import os
import re
import time
import urllib.request
import urllib.parse
from datetime import date, datetime, timedelta

# ---------------------------------------------------------------------------
# CONFIG — your watchlist
# ---------------------------------------------------------------------------

WATCHLIST = [
    # Data center infrastructure & AI hardware
    "NVDA",   # NVIDIA
    "AMD",    # AMD
    "INTC",   # Intel
    "AVGO",   # Broadcom
    "MRVL",   # Marvell Technology
    "SMCI",   # Super Micro Computer
    "DELL",   # Dell Technologies
    "HPE",    # Hewlett Packard Enterprise
    "STX",    # Seagate (storage)
    "WDC",    # Western Digital
    "MU",     # Micron Technology
    "ON",     # ON Semiconductor
    "ANET",   # Arista Networks
    "CIEN",   # Ciena (optical)
    "COHR",   # Coherent Corp (photonics)
    "IIVI",   # II-VI / Coherent
    "LITE",   # Lumentum
    "NPKI",   # nLIGHT (photonics)
]

OUTPUT_DIR = os.path.expanduser("~/layeready/data")

# ---------------------------------------------------------------------------
# DATA FETCH — Yahoo Finance (no key, public endpoint)
# ---------------------------------------------------------------------------

def fetch_yahoo_history(ticker, days=60):
    """
    Fetch up to `days` days of daily close prices from Yahoo Finance.
    Returns list of floats (most recent last) or [] on error.
    """
    end = int(datetime.now().timestamp())
    start = int((datetime.now() - timedelta(days=days + 10)).timestamp())
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
        f"?interval=1d&period1={start}&period2={end}"
    )
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept": "application/json",
            }
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
        closes = data["chart"]["result"][0]["indicators"]["quote"][0]["close"]
        # Remove None values
        closes = [c for c in closes if c is not None]
        return closes[-days:]
    except Exception as e:
        return []


def fetch_yahoo_quote(ticker):
    """Fetch current quote summary (price, 52wk high/low)."""
    url = (
        f"https://query1.finance.yahoo.com/v7/finance/quote"
        f"?symbols={ticker}&fields=regularMarketPrice,fiftyTwoWeekLow,fiftyTwoWeekHigh,shortName"
    )
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
        result = data["quoteResponse"]["result"][0]
        return {
            "price": result.get("regularMarketPrice"),
            "low52": result.get("fiftyTwoWeekLow"),
            "high52": result.get("fiftyTwoWeekHigh"),
            "name": result.get("shortName", ticker),
        }
    except Exception:
        return {}

# ---------------------------------------------------------------------------
# INDICATORS
# ---------------------------------------------------------------------------

def calc_rsi(closes, period=5):
    if len(closes) < period + 1:
        return None
    gains, losses = [], []
    for i in range(-period, 0):
        delta = closes[i] - closes[i - 1]
        if delta > 0:
            gains.append(delta)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(delta))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 1)


def calc_sma(closes, period):
    if len(closes) < period:
        return None
    return sum(closes[-period:]) / period


def pct_from_low52(price, low52):
    if not low52 or low52 == 0:
        return None
    return round((price - low52) / low52 * 100, 1)


def crossed_above_ma(closes, ma_period, lookback=2):
    """
    True if price was below MA `lookback+1` sessions ago and is above MA now.
    """
    if len(closes) < ma_period + lookback + 1:
        return False
    ma_now = calc_sma(closes, ma_period)
    ma_prev = sum(closes[-(ma_period + lookback):-lookback]) / ma_period
    if ma_now is None:
        return False
    price_now = closes[-1]
    price_prev = closes[-(lookback + 1)]
    return price_prev < ma_prev and price_now > ma_now

# ---------------------------------------------------------------------------
# SCAN
# ---------------------------------------------------------------------------

def scan_ticker(ticker):
    closes = fetch_yahoo_history(ticker, days=60)
    quote = fetch_yahoo_quote(ticker)
    time.sleep(0.3)  # polite rate limit

    if not closes or len(closes) < 22:
        return {"ticker": ticker, "error": "insufficient data", "flags": [], "total_flags": 0}

    price = closes[-1]
    rsi5 = calc_rsi(closes, 5)
    sma20 = calc_sma(closes, 20)
    sma50 = calc_sma(closes, 50)
    low52 = quote.get("low52")
    pct_above_low = pct_from_low52(price, low52) if low52 else None

    flags = []

    if rsi5 is not None and rsi5 < 35:
        flags.append(f"RSI(5)={rsi5} oversold")

    if crossed_above_ma(closes, 20, lookback=2):
        flags.append("Crossed above 20-day MA")

    if pct_above_low is not None and pct_above_low <= 3.0:
        flags.append(f"Within {pct_above_low}% of 52-week low")

    if crossed_above_ma(closes, 50, lookback=2):
        flags.append("Crossed above 50-day MA")

    return {
        "ticker": ticker,
        "name": quote.get("name", ticker),
        "price": round(price, 2),
        "rsi5": rsi5,
        "sma20": round(sma20, 2) if sma20 else None,
        "sma50": round(sma50, 2) if sma50 else None,
        "low52": low52,
        "pct_above_52w_low": pct_above_low,
        "flags": flags,
        "total_flags": len(flags),
        "date": date.today().isoformat(),
    }

# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    today = date.today().isoformat()
    run_time = datetime.now().strftime("%Y-%m-%d %H:%M")

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_file = os.path.join(OUTPUT_DIR, f"swing_scan_{today}.json")

    print(f"Layeready EOD Swing Scan — {run_time}", flush=True)
    print(f"Watchlist: {len(WATCHLIST)} tickers", flush=True)
    print("=" * 60, flush=True)

    results = []
    for ticker in WATCHLIST:
        print(f"  Scanning {ticker}...", flush=True)
        result = scan_ticker(ticker)
        results.append(result)
        if result.get("flags"):
            print(f"    *** {result['total_flags']} flag(s): {', '.join(result['flags'])}", flush=True)

    # Sort: most flags first, then alphabetical
    results.sort(key=lambda x: (-x.get("total_flags", 0), x["ticker"]))

    with open(output_file, "w") as f:
        json.dump({"run_date": today, "run_time": run_time, "results": results}, f, indent=2)

    flagged = [r for r in results if r.get("total_flags", 0) > 0]

    print("\n" + "=" * 60, flush=True)
    print(f"SUMMARY — {len(flagged)} of {len(results)} tickers flagged", flush=True)

    if flagged:
        print("\nFLAGGED (review for potential entry):", flush=True)
        for r in flagged:
            print(f"  {r['ticker']:6} ${r.get('price', '?'):8.2f}  flags: {', '.join(r['flags'])}", flush=True)
    else:
        print("No setups flagged today.", flush=True)

    print(f"\nStaged to: {output_file}", flush=True)
    print("STATUS: OK — these are setup alerts only, not trade recommendations.", flush=True)

    print("\n---JSON---")
    print(json.dumps({
        "status": "ok",
        "flagged": len(flagged),
        "total_scanned": len(results),
        "file": output_file,
        "date": today,
        "top_flags": [{"ticker": r["ticker"], "flags": r["flags"]} for r in flagged[:5]],
    }))

    return 0


if __name__ == "__main__":
    sys.exit(main())
