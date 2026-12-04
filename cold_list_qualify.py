#!/usr/bin/env python3
"""
Layeready Cold List Qualifier Script
Scores queued buyer companies 0-30 across 6 criteria via web research.
Outputs a JSON report to stdout and writes scores to a local staging file.

The scheduled-task agent runs this script and sends the output to Ken.
No browsing happens inside the agent — all work is here.

Usage: python3 cold_list_qualify.py
       python3 cold_list_qualify.py --company "Acme Corp" "Beta LLC"

Output: JSON to stdout, scores written to cold_qualify_YYYY-MM-DD.json

Scoring rubric (0–5 per criterion, max 30):
  C1. Company exists & has web presence
  C2. Appears to operate data centers or manage IT infrastructure
  C3. Company size signals real purchasing power (not tiny one-person shop)
  C4. Located in US (or US-facing global ops)
  C5. No obvious distress signals (bankruptcy, closure, lawsuit flood)
  C6. Product-fit — buying or reselling memory/GPU/compute hardware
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
# CONFIG — populate QUEUE with company names you want scored
# ---------------------------------------------------------------------------

QUEUE = [
    # Add company names here, e.g.:
    # "Acme Data Centers LLC",
    # "Beta IT Asset Recovery",
]

OUTPUT_DIR = os.path.expanduser("~/layeready/data")

# ---------------------------------------------------------------------------
# SCORING HELPERS
# ---------------------------------------------------------------------------

def ddg_search(query, max_results=5):
    url = "https://api.duckduckgo.com/?q=" + urllib.parse.quote(query) + \
          "&format=json&no_html=1&skip_disambig=1"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LayereadyQualBot/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode())
        results = []
        for t in data.get("RelatedTopics", []):
            if isinstance(t, dict) and t.get("Text"):
                results.append({"title": t.get("Text", ""), "url": t.get("FirstURL", ""), "snippet": t.get("Text", "")})
        time.sleep(0.4)
        return results[:max_results]
    except Exception:
        return []


def fetch_text(url, max_bytes=30000):
    if not url or not url.startswith("http"):
        return ""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; LayereadyBot/1.0)"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read(max_bytes).decode("utf-8", errors="ignore")
        text = re.sub(r'<[^>]+>', ' ', raw)
        return re.sub(r'\s+', ' ', text).strip()
    except Exception:
        return ""


def score_company(name):
    """
    Research a company and return scoring dict.
    """
    scores = {
        "C1_exists": 0,
        "C2_datacenter_it": 0,
        "C3_size": 0,
        "C4_us_presence": 0,
        "C5_no_distress": 3,  # start positive; deduct on bad signals
        "C6_product_fit": 0,
    }
    evidence = {}

    # --- C1: Web presence ---
    results = ddg_search(f"{name} company website")
    homepage_url = ""
    homepage_text = ""
    if results:
        scores["C1_exists"] = 2
        evidence["C1"] = results[0]["snippet"][:150]
        # Try to identify company homepage
        for r in results:
            u = r.get("url", "")
            if name.split()[0].lower() in u.lower() or name.replace(" ", "").lower() in u.lower():
                homepage_url = u
                break
        if not homepage_url and results:
            homepage_url = results[0]["url"]
        # Fetch homepage
        homepage_text = fetch_text(homepage_url)
        if homepage_text and len(homepage_text) > 200:
            scores["C1_exists"] = 4
        if homepage_url:
            scores["C1_exists"] = min(5, scores["C1_exists"] + 1)

    combined_text = (" ".join(r.get("snippet", "") for r in results) + " " + homepage_text).lower()

    # --- C2: Data center / IT infra ---
    dc_keywords = ["data center", "datacenter", "cloud", "colocation", "server", "infrastructure",
                   "it asset", "managed service", "hosting", "compute", "network", "enterprise it"]
    hits = sum(1 for kw in dc_keywords if kw in combined_text)
    scores["C2_datacenter_it"] = min(5, hits)
    evidence["C2"] = f"DC/IT keyword hits: {hits}"

    # --- C3: Size signals ---
    size_keywords = ["employees", "billion", "million", "founded", "offices", "nationwide",
                     "global", "enterprise", "fortune", "inc 500", "series", "raised"]
    size_hits = sum(1 for kw in size_keywords if kw in combined_text)
    scores["C3_size"] = min(5, size_hits)

    # Deduct for one-person / very small signals
    small_signals = ["sole proprietor", "home-based", "1 employee", "single person"]
    if any(s in combined_text for s in small_signals):
        scores["C3_size"] = max(0, scores["C3_size"] - 2)
    evidence["C3"] = f"Size keyword hits: {size_hits}"

    # --- C4: US presence ---
    us_keywords = ["united states", " usa", " u.s.", " u.s.a", "new york", "california", "texas",
                   "chicago", "dallas", "atlanta", "seattle", "virginia", "ohio", "illinois"]
    us_hits = sum(1 for kw in us_keywords if kw in combined_text)
    scores["C4_us_presence"] = min(5, us_hits + (2 if us_hits > 0 else 0))
    evidence["C4"] = f"US keyword hits: {us_hits}"

    # --- C5: Distress signals ---
    distress_results = ddg_search(f"{name} bankruptcy lawsuit closure shutdown 2024 2025 2026")
    distress_text = " ".join(r.get("snippet", "") for r in distress_results).lower()
    distress_keywords = ["bankruptcy", "chapter 11", "chapter 7", "shut down", "closed", "dissolved",
                         "lawsuit", "fraud", "scam", "ponzi", "ftc", "sec investigation"]
    distress_hits = sum(1 for kw in distress_keywords if kw in distress_text)
    scores["C5_no_distress"] = max(0, 5 - distress_hits * 2)
    evidence["C5"] = f"Distress keyword hits: {distress_hits}"

    # --- C6: Product fit ---
    product_results = ddg_search(f"{name} memory DDR4 DDR5 GPU hardware buy sell")
    product_text = (" ".join(r.get("snippet", "") for r in product_results) + " " + combined_text).lower()
    product_keywords = ["ddr4", "ddr5", "rdimm", "gpu", "nvidia", "a100", "h100", "memory module",
                        "server memory", "data center hardware", "it hardware", "refurbished hardware",
                        "compute", "accelerator", "hpc"]
    product_hits = sum(1 for kw in product_keywords if kw in product_text)
    scores["C6_product_fit"] = min(5, product_hits)
    evidence["C6"] = f"Product-fit keyword hits: {product_hits}"

    total = sum(scores.values())
    return {
        "name": name,
        "total_score": total,
        "scores": scores,
        "evidence": evidence,
        "homepage": homepage_url,
        "date": date.today().isoformat(),
    }


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    today = date.today().isoformat()
    run_time = datetime.now().strftime("%Y-%m-%d %H:%M")

    # Allow passing company names as CLI args
    companies = sys.argv[1:] if len(sys.argv) > 1 else QUEUE

    # Try to load queue from a queue file if it exists and no CLI args
    queue_file = os.path.expanduser("~/layeready/data/qualify_queue.json")
    if not companies and os.path.exists(queue_file):
        with open(queue_file) as f:
            data = json.load(f)
        companies = data.get("queue", [])

    if not companies:
        print("No companies to qualify. Add names to QUEUE in script or qualify_queue.json.", flush=True)
        print("\n---JSON---")
        print(json.dumps({"status": "empty_queue", "rows_staged": 0}))
        return 0

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_file = os.path.join(OUTPUT_DIR, f"cold_qualify_{today}.json")

    print(f"Layeready Cold List Qualifier — {run_time}", flush=True)
    print(f"Companies to qualify: {len(companies)}", flush=True)
    print("=" * 60, flush=True)

    results = []
    for name in companies:
        print(f"\nScoring: {name}...", flush=True)
        result = score_company(name)
        results.append(result)
        print(f"  Total: {result['total_score']}/30 | C1={result['scores']['C1_exists']} C2={result['scores']['C2_datacenter_it']} C3={result['scores']['C3_size']} C4={result['scores']['C4_us_presence']} C5={result['scores']['C5_no_distress']} C6={result['scores']['C6_product_fit']}", flush=True)

    results.sort(key=lambda x: x["total_score"], reverse=True)

    with open(output_file, "w") as f:
        json.dump({"run_date": today, "run_time": run_time, "results": results}, f, indent=2)

    print("\n" + "=" * 60, flush=True)
    print(f"SUMMARY — {len(results)} companies scored", flush=True)
    for r in results:
        flag = "✓ QUALIFY" if r["total_score"] >= 18 else ("MAYBE" if r["total_score"] >= 12 else "SKIP")
        print(f"  {r['total_score']:2}/30 [{flag}] {r['name']}", flush=True)
    print(f"\nStaged to: {output_file}", flush=True)
    print("STATUS: OK — review scores in next live session before adding to Buyers sheet.", flush=True)

    print("\n---JSON---")
    print(json.dumps({"status": "ok", "rows_staged": len(results), "file": output_file, "date": today}))

    return 0


if __name__ == "__main__":
    sys.exit(main())
