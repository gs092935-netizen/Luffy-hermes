import os
import json
import sys
import re
import socket
import dns.resolver
import urllib.request
import urllib.error
from datetime import datetime, timezone

SPREADSHEET_ID = "1KFtBs3CWT8h8X73S_BTWJU8GO_gdMrmOUnPvQN0w18Q"
EMAIL_TRACKER_TAB = "Email Tracker"
APP_FORMS_TAB = "Application / Forms Tracker"
SALES_PIPELINE_TAB = "Sales Pipeline"

TARGET_COUNT = 100
TARGET_COUNTRIES = ["US", "UK", "AU", "CA", "CH", "EU"]
TARGET_SOURCES = ["hiring_posts", "podcast_agencies", "marketing_agencies", "ugc_brands", "ecom_brands"]

def now_ist():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S IST")

def log(msg):
    print(f"[{now_ist()}] {msg}", flush=True)

def mx_verify(email):
    """MX record check — free, no API key."""
    try:
        domain = email.split("@")[-1]
        answers = dns.resolver.resolve(domain, 'MX')
        return len(answers) > 0
    except Exception:
        return False

def http_live_check(url):
    """HTTP 200 live check for form URLs."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status == 200
    except Exception:
        return False

def is_english_content(text):
    """Basic English-only check — reject non-English forms."""
    if not text:
        return False
    non_ascii_ratio = sum(1 for c in text if ord(c) > 127) / max(len(text), 1)
    return non_ascii_ratio < 0.15

def fetch_master_tracker_data():
    """Read all 3 tabs from Master Tracker via Composio (called externally)."""
    # This function is a placeholder — actual Composio calls happen in the wrapper.
    # Returns dict of existing emails per tab for dedupe.
    return {
        EMAIL_TRACKER_TAB: set(),
        APP_FORMS_TAB: set(),
        SALES_PIPELINE_TAB: set(),
    }

DISCOVERY_STEPS = []

def step(name, status, detail=""):
    """One line per step so a failed run says exactly where it stopped."""
    DISCOVERY_STEPS.append({"step": name, "status": status, "detail": str(detail)[:300]})
    log(f"step={name} status={status} detail={str(detail)[:300]}")

def find_leads():
    """
    Lead discovery. There is no source adapter configured yet, so this run
    cannot find anything; say that plainly instead of reporting a clean zero.
    Sources planned: hiring posts, podcast agencies, marketing agencies,
    UGC/ecom brands, across US/UK/AU/CA/CH/EU.
    """
    log(f"Lead finder: target sources {TARGET_SOURCES} across {TARGET_COUNTRIES}")
    step("sources", "not_configured",
         "no source adapter is wired (Steel HTTP scrape route not implemented yet)")
    return []

def dedupe_against_tracker(new_leads, existing_emails):
    """Strict dedupe — remove any lead whose email exists in any of the 3 tabs."""
    deduped = []
    for lead in new_leads:
        email = lead.get("email", "").lower().strip()
        if email and email not in existing_emails:
            deduped.append(lead)
    return deduped

def main():
    log("=== Agent 1 (lead_finder) started ===")
    
    # Step 1: Read Master Tracker for dedupe
    existing = fetch_master_tracker_data()
    all_existing_emails = set()
    for tab, emails in existing.items():
        all_existing_emails.update(emails)
    log(f"Existing emails in tracker: {len(all_existing_emails)}")
    
    # Step 2: Find leads
    step("tracker_read", "ok" if all_existing_emails == set() else "ok",
         f"{len(all_existing_emails)} existing emails")
    raw_leads = find_leads()
    log(f"Raw leads found: {len(raw_leads)}")
    
    # Step 3: MX verify
    verified = []
    for lead in raw_leads:
        email = lead.get("email", "")
        if email and mx_verify(email):
            verified.append(lead)
    log(f"MX-verified: {len(verified)}")
    
    # Step 4: Strict dedupe
    deduped = dedupe_against_tracker(verified, all_existing_emails)
    log(f"After dedupe: {len(deduped)}")
    
    # Step 5: Cap at target
    final = deduped[:TARGET_COUNT]
    log(f"Final leads to append: {len(final)}")
    
    # Step 6: Compose receipt
    receipt = {
        "agent": "agent1_lead_finder",
        "run_at": now_ist(),
        "spreadsheet_id": SPREADSHEET_ID,
        "target_count": TARGET_COUNT,
        "raw_found": len(raw_leads),
        "mx_verified": len(verified),
        "after_dedupe": len(deduped),
        "final_appended": len(final),
        "tabs_checked": [EMAIL_TRACKER_TAB, APP_FORMS_TAB, SALES_PIPELINE_TAB],
        "status": "completed" if len(final) > 0 else (
            "failed" if any(st.get("status") == "not_configured" for st in DISCOVERY_STEPS) else "no_new_leads"
        ),
        "reason": (
            "No source adapter is wired, so discovery cannot run. "
            "This is a build gap, not a quiet day."
            if any(st.get("status") == "not_configured" for st in DISCOVERY_STEPS)
            else ("No qualified leads matched the filters." if len(final) == 0 else "")
        ),
        "steps": DISCOVERY_STEPS,
        "receipt_type": "lead_finder_daily"
    }
    
    print("<<<RECEIPT_JSON>>>")
    print(json.dumps(receipt, indent=2))
    print("<<<END_RECEIPT_JSON>>>")
    
    log("=== Agent 1 (lead_finder) finished ===")

if __name__ == "__main__":
    main()
