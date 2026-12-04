#!/usr/bin/env python3
"""
Layeready Sourcing Research Script
Searches for new supplier candidates for data-centre hardware (DRAM, GPU).
Outputs a JSON report to stdout and writes rows to a local staging file.

The scheduled-task agent runs this script and sends the output to Ken.
No browsing happens inside the agent — all work is here.

Usage: python3 sourcing_research.py
Output: JSON to stdout, candidates written to sourcing_candidates_YYYY-MM-DD.json
"""

import json
import sys
import os
import re
import time
import urllib.request
import urllib.parse
from datetime import date, datetime

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------

SEARCH_QUERIES = [
    "data center memory decommission reseller USA wholesale DDR4 DDR5",
    "server memory liquidation broker USA DDR4 RDIMM bulk",
    "NVIDIA GPU wholesale liquidation data center USA",
    "IT asset disposition ITAD company DDR5 RDIMM GPU reseller",
    "decommissioned server hardware buyer seller USA memory GPU broker",
    "secondary market data center hardware USA supplier DDR4 GPU",
]

# Signals that suggest a legit B2B hardware supplier
POSITIVE_SIGNALS = [
    "wholesale", "bulk", "b2b", "reseller", "liquidation", "decommission",
    "itad", "data center", "enterprise", "refurbished", "certified",
    "memory", "ddr4", "ddr5", "gpu", "rdimm", "server",
]

# Signals that suggest a consumer/retail listing (skip)
NEGATIVE_SIGNALS = [
    "amazon.com", "ebay.com/itm", "newegg.com/p/", "walmart.com",
    "bestbuy.com", "microcenter.com",
]

OUTPUT_DIR = os.path.expanduser("~/layeready/data")

# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------

def ddg_search(query, max_results=8):
    """DuckDuckGo Instant Answer API search. Returns list of result dicts."""
    url = "https://api.duckduckgo.com/?q=" + urllib.parse.quote(query) + \
          "&format=json&no_html=1&skip_disambig=1"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LayereadySourcingBot/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
        results = []
        for t in data.get("RelatedTopics", []):
            if isinstance(t, dict) and t.get("FirstURL"):
                results.append({
                    "title": t.get("Text", "")[:200],
                    "url": t.get("FirstURL", ""),
                    "snippet": t.get("Text", ""),
                })
        time.sleep(0.4)
        return results[:max_results]
    except Exception as e:
        return []


def score_result(result):
    """Score a search result 0-10 for supplier relevance."""
    text = (result.get("title", "") + " " + result.get("snippet", "") + " " + result.get("url", "")).lower()
    score = 0
    for sig in POSITIVE_SIGNALS:
        if sig in text:
            score += 1
    for sig in NEGATIVE_SIGNALS:
        if sig in text:
            score -= 3
    # Must be a company website, not a forum or news article
    url = result.get("url", "")
    if re.search(r'\.(com|net|co|io|biz)\b', url):
        score += 1
    if any(x in url for x in ["reddit", "quora", "linkedin.com/post", "news", "blog", "forum"]):
        score -= 2
    return max(0, score)


def extract_domain(url):
    """Return bare domain from URL."""
    m = re.search(r'https?://([^/]+)', url)
    return m.group(1) if m else url


def fetch_about_snippet(url):
    """
    Fetch the homepage and extract a short text snippet describing the company.
    Returns string or ''.
    """
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; LayereadyBot/1.0)"}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read(30000).decode("utf-8", errors="ignore")
        # Strip tags
        text = re.sub(r'<[^>]+>', ' ', raw)
        text = re.sub(r'\s+', ' ', text).strip()
        # Find first meaningful sentence
        sentences = re.split(r'[.!?]', text)
        for s in sentences:
            s = s.strip()
            if len(s) > 40 and any(w in s.lower() for w in ["memory", "server", "hardware", "gpu", "data", "it asset", "refurb"]):
                return s[:200]
        return text[:200]
    except Exception:
        return ""

# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    today = date.today().isoformat()
    run_time = datetime.now().strftime("%Y-%m-%d %H:%M")

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_file = os.path.join(OUTPUT_DIR, f"sourcing_candidates_{today}.json")

    all_results = []
    seen_domains = set()

    print(f"Layeready Sourcing Research — {run_time}", flush=True)
    print("=" * 60, flush=True)

    for query in SEARCH_QUERIES:
        print(f"\nQuery: {query[:60]}...", flush=True)
        results = ddg_search(query)
        for r in results:
            domain = extract_domain(r.get("url", ""))
            if domain in seen_domains:
                continue
            score = score_result(r)
            if score >= 2:
                seen_domains.add(domain)
                all_results.append({
                    "domain": domain,
                    "url": r["url"],
                    "title": r["title"][:150],
                    "snippet": r["snippet"][:200],
                    "relevance_score": score,
                    "query_found_on": query,
                    "date": today,
                    "about": "",  # filled in next pass
                })
                print(f"  +{score} {domain}", flush=True)

    # Sort by score descending, take top 15
    all_results.sort(key=lambda x: x["relevance_score"], reverse=True)
    top_results = all_results[:15]

    # Fetch about snippet for top 10
    print(f"\nFetching about snippets for top {min(10, len(top_results))} candidates...", flush=True)
    for r in top_results[:10]:
        snippet = fetch_about_snippet(r["url"])
        r["about"] = snippet
        print(f"  {r['domain']}: {snippet[:80]}", flush=True)
        time.sleep(0.3)

    # Write staging file
    with open(output_file, "w") as f:
        json.dump({
            "run_date": today,
            "run_time": run_time,
            "candidates": top_results,
        }, f, indent=2)

    print("\n" + "=" * 60, flush=True)
    print(f"SUMMARY — {len(top_results)} supplier candidates found", flush=True)
    for r in top_results[:10]:
        print(f"  [{r['relevance_score']}] {r['domain']} — {r['about'][:80]}", flush=True)
    print(f"\nStaged to: {output_file}", flush=True)
    print("STATUS: OK — review candidates in next live session before adding to Suppliers sheet.", flush=True)

    print("\n---JSON---")
    print(json.dumps({"status": "ok", "candidates_staged": len(top_results), "file": output_file, "date": today}))

    return 0


if __name__ == "__main__":
    sys.exit(main())
