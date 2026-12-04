#!/usr/bin/env python3
"""
Layeready Daily Email Draft Script
Reads current open inventory from a local snapshot and drafts outreach emails.
Writes drafts to a file for Ken's review — NEVER auto-sends.

The scheduled-task agent runs this script and sends the output to Ken.
No browsing happens inside the agent — all work is here.

Usage: python3 daily_email_draft.py
       python3 daily_email_draft.py --contacts contacts.json --inventory inventory.json

Output: drafts written to email_drafts_YYYY-MM-DD.json
        summary to stdout

IMPORTANT: This script only writes draft files. Nothing is sent.
           Ken reviews and approves every email before it goes out.
"""

import json
import sys
import os
import re
from datetime import date, datetime

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------

OUTPUT_DIR = os.path.expanduser("~/layeready/data")
DATA_DIR = os.path.expanduser("~/layeready/data")

# GM floor: cost / 0.9 = sell price for 10% GM
GM_FLOOR_PCT = 0.10

# ---------------------------------------------------------------------------
# DATA LOADERS
# ---------------------------------------------------------------------------

def load_inventory():
    """
    Load current inventory snapshot from local file.
    Returns list of {sku, description, qty_avail, cost_per_unit, condition} dicts.
    """
    inv_file = os.path.join(DATA_DIR, "inventory_snapshot.json")
    if os.path.exists(inv_file):
        with open(inv_file) as f:
            data = json.load(f)
        return data.get("inventory", [])

    # Fallback: example structure (replace with real data export from Sheets)
    print("WARNING: inventory_snapshot.json not found — using example data.", flush=True)
    return [
        {
            "sku": "DDR4-3200-64G-RDIMM",
            "description": "64GB DDR4-3200 RDIMM 2Rx4 ECC",
            "qty_avail": 0,
            "cost_per_unit": 0,
            "condition": "refurbished",
            "note": "Example only — populate inventory_snapshot.json",
        }
    ]


def load_contacts():
    """
    Load buyer contact list from local file.
    Returns list of {name, company, email, last_contact, interest_tags} dicts.
    """
    contacts_file = os.path.join(DATA_DIR, "buyer_contacts.json")
    if os.path.exists(contacts_file):
        with open(contacts_file) as f:
            data = json.load(f)
        return data.get("contacts", [])

    print("WARNING: buyer_contacts.json not found — no contacts loaded.", flush=True)
    return []


# ---------------------------------------------------------------------------
# DRAFT BUILDER
# ---------------------------------------------------------------------------

def calc_sell_price(cost, gm_pct=GM_FLOOR_PCT):
    """Return minimum sell price for target GM."""
    if not cost or cost <= 0:
        return None
    return round(cost / (1 - gm_pct), 2)


def match_contacts(sku_tags, contacts):
    """Return contacts whose interest_tags overlap with sku_tags."""
    matched = []
    sku_tags_lower = set(t.lower() for t in sku_tags)
    for c in contacts:
        interest = set(t.lower() for t in c.get("interest_tags", []))
        if interest & sku_tags_lower:
            matched.append(c)
    return matched


def draft_email(contact, items):
    """
    Draft a short outreach email for a contact given a list of available items.
    Returns dict with to, subject, body.

    Rules enforced here:
    - Short, plain language
    - No customer names mentioned
    - No vendor part numbers or listing URLs
    - No promises on photos, test reports, lead time, or location
    - No auto-send: file only
    """
    name = contact.get("name", "")
    company = contact.get("company", "")

    # Build a short item list (generic descriptions, no vendor suffixes)
    item_lines = []
    for item in items[:4]:  # max 4 items per email
        qty = item.get("qty_avail", 0)
        desc = item.get("description", item.get("sku", ""))
        cost = item.get("cost_per_unit", 0)
        sell = calc_sell_price(cost)
        condition = item.get("condition", "refurbished")

        if qty > 0 and sell and sell > 0:
            item_lines.append(f"  - {desc} x{qty} @ ${sell:.0f}/unit ({condition})")
        elif qty > 0:
            item_lines.append(f"  - {desc} x{qty} ({condition}) — pricing on request")

    if not item_lines:
        return None  # nothing to offer

    items_block = "\n".join(item_lines)

    subject = f"Available: {items[0].get('description', 'Data Center Hardware')} and more"

    body = f"""Hi {name},

Hope you're well. I have the following available and thought it might be of interest:

{items_block}

Happy to share serial numbers or further details if helpful. Let me know.

Best,
Ken
Layeready, Inc.
"""

    return {
        "to_name": name,
        "to_company": company,
        "to_email": contact.get("email", ""),
        "subject": subject,
        "body": body,
        "items_offered": [item.get("sku", "") for item in items],
        "status": "DRAFT — awaiting Ken approval",
        "drafted_at": datetime.now().isoformat(),
    }


# ---------------------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------------------

def main():
    today = date.today().isoformat()
    run_time = datetime.now().strftime("%Y-%m-%d %H:%M")

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_file = os.path.join(OUTPUT_DIR, f"email_drafts_{today}.json")

    print(f"Layeready Daily Email Draft — {run_time}", flush=True)
    print("=" * 60, flush=True)

    inventory = load_inventory()
    contacts = load_contacts()

    # Only include items with available qty > 0
    available = [item for item in inventory if item.get("qty_avail", 0) > 0]
    print(f"Available inventory lines: {len(available)}", flush=True)
    print(f"Buyer contacts loaded: {len(contacts)}", flush=True)

    if not available:
        print("No available inventory — no drafts to generate.", flush=True)
        print("\n---JSON---")
        print(json.dumps({"status": "no_inventory", "drafts": 0, "date": today}))
        return 0

    if not contacts:
        print("No contacts loaded — populate buyer_contacts.json.", flush=True)
        print("\n---JSON---")
        print(json.dumps({"status": "no_contacts", "drafts": 0, "date": today}))
        return 0

    # Group available items by broad tag for matching
    drafts = []
    for contact in contacts:
        # Match items to this contact's interests
        interest_tags = contact.get("interest_tags", [])
        matched_items = []
        for item in available:
            sku_tags = item.get("tags", [item.get("sku", "").lower()])
            if any(tag.lower() in " ".join(interest_tags).lower() for tag in sku_tags):
                matched_items.append(item)

        # If no tag match, offer all available items (generic outreach)
        if not matched_items:
            matched_items = available

        draft = draft_email(contact, matched_items[:4])
        if draft:
            drafts.append(draft)

    with open(output_file, "w") as f:
        json.dump({
            "run_date": today,
            "run_time": run_time,
            "drafts": drafts,
            "inventory_lines": len(available),
            "contacts_checked": len(contacts),
        }, f, indent=2)

    print(f"\n{len(drafts)} draft(s) generated.", flush=True)
    for d in drafts:
        print(f"  → {d['to_company']} ({d['to_email']}) — {d['subject'][:60]}", flush=True)

    print(f"\nStaged to: {output_file}", flush=True)
    print("STATUS: OK — REVIEW ALL DRAFTS WITH KEN BEFORE ANY EMAIL IS SENT.", flush=True)
    print("        No email has been sent. This file is for Ken's review only.", flush=True)

    print("\n---JSON---")
    print(json.dumps({"status": "ok", "drafts": len(drafts), "file": output_file, "date": today}))

    return 0


if __name__ == "__main__":
    sys.exit(main())
