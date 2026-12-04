#!/usr/bin/env python3
"""
Layeready Pricing Research Script
Searches for current market prices on DDR4/DDR5 RDIMM and data-centre GPU.
Outputs a JSON report to stdout and writes rows to a local staging file.

The scheduled-task agent runs this script and sends the output to Ken.
No browsing happens inside the agent — all work is here.

Usage: python3 pricing_research.py
Output: JSON to stdout, rows appended to pricing_rows_YYYY-MM-DD.json
"""

import json
import sys
import os
import re
from datetime import date, datetime

# ---------------------------------------------------------------------------
# CONFIG — edit these if sources or targets change
# ---------------------------------------------------------------------------

TARGETS = [
    # (search_query, part_number_hint, unit_label)
    ("DDR4 3200 64GB RDIMM server memory price", "DDR4-3200 64GB 2Rx4 RDIMM", "per module"),
    ("DDR4 2933 32GB RDIMM server memory price", "DDR4-2933 32GB 2Rx4 RDIMM", "per module"),
    ("DDR5 4800 64GB RDIMM server memory price", "DDR5-4800 64GB RDIMM", "per module"),
    ("DDR5 5600 32GB RDIMM server memory price", "DDR5-5600 32GB RDIMM", "per module"),
    ("NVIDIA A100 80GB GPU price used", "A100 80GB SXM4", "per unit"),
    ("NVIDIA A100 40GB GPU price used", "A100 40GB PCIe", "per unit"),
    ("NVIDIA H100 80GB GPU price used", "H100 80GB SXM5", "per unit"),
    ("NVIDIA L40S GPU price used", "L40S 48GB", "per unit"),
]

PREFERRED_SOURCES = [
    "servermemory.com",
    "ocitech.com",
    "serverpartdeals.com",
    "ebay.com",
    "newegg.com",
    "bhphotovideo.com",
    "provantage.com",
    "cdw.com",
]

OUTPUT_DIR = os.path.expanduser("~/layeready/data")

# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------

def extract_price(text):
    """Pull first USD price from a string. Returns float or None."""
    # Match $1,234.56 or $1234 or $1,234
    m = re.search(r'\$\s*([\d,]+(?:\.\d{1,2})?)', text)
    if m:
        return float(m.group(1).replace(',', ''))
    return None


def search_prices(query):
    """
    Use DuckDuckGo Instant Answer API (no key needed) to find price info.
    Returns list of {title, url, snippet} dicts.
    """
    import urllib.request
    import urllib.parse
    import time

    url = "https://api.duckduckgo.com/?q=" + urllib.parse.quote(query) + "&format=json&no_html=1&skip_disambig=1"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LayereadyPricingBot/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
        results = []
        # RelatedTopics
        for t in data.get("RelatedTopics", []):
            if isinstance(t, dict) and t.get("Text"):
                results.append({
                    "title": t.get("Text", "")[:120],
                    "url": t.get("FirstURL", ""),
                    "snippet": t.get("Text", "")
                })
        time.sleep(0.5)
        return results[:5]
    except Exception as e:
        return [{"title": f"Search error: {e}", "url": "", "snippet": ""}]


def fetch_page_prices(url, part_hint):
    """
    Fetch a page and extract prices near the part_hint text.
    Returns list of (price_float, context_str, url).
    """
    import urllib.request
    import urllib.parse

    if not url or not url.startswith("http"):
        return []

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; LayereadyBot/1.0)"}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read(50000).decode("utf-8", errors="ignore")
    except Exception:
        return []

    # Strip tags crudely
    text = re.sub(r'<[^>]+>', ' ', raw)
    text = re.sub(r'\s+', ' ', text)

    prices_found = []
    # Find all prices in the page
    for m in re.finditer(r'\$\s*([\d,]+(?:\.\d{1,2})?)', text):
        price = float(m.group(1).replace(',', ''))
        if price < 10 or price > 500000:
            continue
        # Grab context around the price
        start = max(0, m.start() - 100)
        end = min(len(text), m.end() + 100)
        context = text[start:end].strip()
        # Weight by proximity to part hint words
        hint_words = part_hint.lower().split()
        context_lower = context.lower()
        hits = sum(1 for w in hint_words if w in context_lower)
        if hits >= 2:
            prices_found.append((price, context[:200], url))

    # Return up to 3 best matches
    return prices_found[:3]


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    today = date.today().isoformat()
    run_time = datetime.now().strftime("%Y-%m-%d %H:%M")

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_file = os.path.join(OUTPUT_DIR, f"pricing_rows_{today}.json")

    rows = []
    summary_lines = []

    print(f"Layeready Pricing Research — {run_time}", flush=True)
    print("=" * 60, flush=True)

    for query, part_hint, unit_label in TARGETS:
        print(f"\nSearching: {part_hint}...", flush=True)
        results = search_prices(query)

        prices_this_target = []

        for r in results:
            # Try to extract a price from the snippet
            price = extract_price(r["snippet"])
            if price:
                prices_this_target.append({
                    "part": part_hint,
                    "price": price,
                    "unit": unit_label,
                    "condition": "unknown",
                    "source_url": r["url"],
                    "source_name": r["url"].split("/")[2] if r["url"] else "search",
                    "context": r["snippet"][:200],
                    "date": today,
                })

            # Also try fetching the page for more prices
            if r["url"] and len(prices_this_target) < 3:
                page_prices = fetch_page_prices(r["url"], part_hint)
                for p_val, p_ctx, p_url in page_prices:
                    prices_this_target.append({
                        "part": part_hint,
                        "price": p_val,
                        "unit": unit_label,
                        "condition": "unknown",
                        "source_url": p_url,
                        "source_name": p_url.split("/")[2] if p_url else "page",
                        "context": p_ctx,
                        "date": today,
                    })
                    if len(prices_this_target) >= 3:
                        break

        if prices_this_target:
            # Dedupe by source
            seen = set()
            deduped = []
            for row in prices_this_target:
                key = row["source_name"]
                if key not in seen:
                    seen.add(key)
                    deduped.append(row)

            rows.extend(deduped[:3])
            prices_str = ", ".join(f"${r['price']:.0f} ({r['source_name']})" for r in deduped[:3])
            summary_lines.append(f"  {part_hint}: {prices_str}")
            print(f"  Found: {prices_str}", flush=True)
        else:
            summary_lines.append(f"  {part_hint}: no prices found")
            print(f"  No prices found", flush=True)

    # Write staging file
    with open(output_file, "w") as f:
        json.dump({
            "run_date": today,
            "run_time": run_time,
            "rows": rows,
        }, f, indent=2)

    print("\n" + "=" * 60, flush=True)
    print(f"SUMMARY — {len(rows)} priced lines from {len({r['source_name'] for r in rows})} sources", flush=True)
    for line in summary_lines:
        print(line, flush=True)
    print(f"\nStaged to: {output_file}", flush=True)
    print("STATUS: OK — review and paste rows to Pricing tab in next live session.", flush=True)

    # Also print machine-readable JSON block for the agent to capture
    print("\n---JSON---")
    print(json.dumps({"status": "ok", "rows_staged": len(rows), "file": output_file, "date": today}))

    return 0


if __name__ == "__main__":
    sys.exit(main())
