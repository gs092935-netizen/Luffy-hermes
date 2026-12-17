"""Agent 1 — daily lead finder.

Deterministic discovery, no LLM in the loop: search the open web for pages that
belong to the ICP (hiring posts, podcast / marketing agencies, UGC + ecom
brands), read those pages, pull a real contact email off them, MX-verify the
domain, dedupe, and report honest per-source numbers.

Every step is logged as `step=<name> status=<status> detail=<...>` so a run that
finds nothing says exactly which source failed and why.
"""

import os
import re
import base64
import json
import time
import html
import socket
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone

try:  # MX check is best-effort: the sandbox has dnspython, a bare box may not.
    import dns.resolver  # type: ignore
except Exception:  # pragma: no cover
    dns = None

SPREADSHEET_ID = "1KFtBs3CWT8h8X73S_BTWJU8GO_gdMrmOUnPvQN0w18Q"
EMAIL_TRACKER_TAB = "Email Tracker"
APP_FORMS_TAB = "Application / Forms Tracker"
SALES_PIPELINE_TAB = "Sales Pipeline"

TARGET_COUNT = int(os.getenv("AUTO_TARGET") or 100)
TARGET_COUNTRIES = ["US", "UK", "AU", "CA", "CH", "EU"]

RUN_BUDGET_SECONDS = 210          # stay well inside the sandbox timeout
MAX_RESULTS_PER_QUERY = 8
MAX_DOMAINS = 40                  # pages we are willing to read in one run
MAX_DOMAINS_PER_SOURCE = 10       # so one bad source cannot starve the rest
HTTP_TIMEOUT = 15

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
STEEL_API_BASE = "https://api.steel.dev"

# Search plans: source -> queries. Each query is a real web search string.
QUERY_PLANS = [
    ("hiring_posts", [
        '"we are hiring" "video editor" remote "send your resume"',
        '"hiring" "content creator" remote "apply" -jobs -indeed',
    ]),
    ("podcast_agencies", [
        '"podcast production agency" "contact us"',
        '"podcast editing agency" "get in touch"',
    ]),
    ("marketing_agencies", [
        '"performance marketing agency" "contact" "info@"',
        '"growth marketing agency" "hello@"',
    ]),
    ("ugc_brands", [
        '"UGC agency" "contact us" creators',
        '"UGC creator program" "email us" brand',
    ]),
    ("ecom_brands", [
        '"wholesale inquiries" "contact us" shopify brand',
        '"press inquiries" "contact us" DTC brand',
    ]),
]

# Aggregators, social networks and job boards: they never carry the ICP's own
# mailbox, so reading them wastes the run's page budget.
SKIP_DOMAINS = {
    "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com", "youtube.com",
    "tiktok.com", "reddit.com", "pinterest.com", "quora.com", "medium.com", "substack.com",
    "wikipedia.org", "indeed.com", "glassdoor.com", "ziprecruiter.com", "monster.com",
    "upwork.com", "fiverr.com", "freelancer.com", "peopleperhour.com", "clutch.co",
    "g2.com", "capterra.com", "crunchbase.com", "producthunt.com", "trustpilot.com",
    "yelp.com", "amazon.com", "ebay.com", "etsy.com", "shopify.com", "wix.com",
    "squarespace.com", "godaddy.com", "wordpress.com", "blogspot.com", "google.com",
    "bing.com", "duckduckgo.com", "apple.com", "spotify.com", "podcasts.apple.com",
    "buzzsprout.com", "anchor.fm", "podbean.com", "soundcloud.com", "vimeo.com",
    "forbes.com", "techcrunch.com", "businessinsider.com", "nytimes.com", "bbc.com",
    "theguardian.com", "hubspot.com", "mailchimp.com", "canva.com", "adobe.com",
    "github.com", "notion.so", "sentry.io", "wixpress.com", "godaddysites.com",
}

JUNK_LOCALPARTS = {
    "noreply", "no-reply", "donotreply", "do-not-reply", "example", "test", "your",
    "youremail", "email", "name", "someone", "user", "admin@example", "privacy",
    "legal", "abuse", "dmca", "postmaster", "webmaster", "unsubscribe", "bounce",
}
GOOD_LOCALPARTS = {
    "info", "hello", "hi", "contact", "contactus", "team", "sales", "enquiries",
    "inquiries", "office", "press", "partnerships", "partners", "jobs", "careers",
    "apply", "hiring", "work", "studio", "support", "marketing", "business",
}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}")
MD_LINK_RE = re.compile(r"\[([^\]]{2,120})\]\((https?://[^)\s]+)\)")
DDG_LINK_RE = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)


def now_ist():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S IST")


def log(msg):
    print(f"[{now_ist()}] {msg}", flush=True)


DISCOVERY_STEPS = []


def step(name, status, detail=""):
    """One line per step so a failed run says exactly where it stopped."""
    DISCOVERY_STEPS.append({"step": name, "status": status, "detail": str(detail)[:400]})
    log(f"step={name} status={status} detail={str(detail)[:400]}")


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
def http_text(url, timeout=HTTP_TIMEOUT, data=None, headers=None):
    """Plain GET/POST that returns text, or ('', reason) style empty on failure."""
    req = urllib.request.Request(
        url,
        data=data,
        headers=headers or {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"},
        method="POST" if data else "GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(400_000)
        charset = "utf-8"
        ctype = resp.headers.get("Content-Type", "")
        match = re.search(r"charset=([\w\-]+)", ctype)
        if match:
            charset = match.group(1)
        return raw.decode(charset, errors="replace")


def steel_scrape(url, timeout=40):
    """Steel's HTTP quick action: one request, no browser session."""
    key = (os.getenv("STEEL_API_KEY", "") or "").strip()
    if not key or not url:
        return ""
    payload = json.dumps({"url": url, "format": ["markdown"]}).encode("utf-8")
    try:
        body = http_text(
            STEEL_API_BASE + "/v1/scrape",
            timeout=timeout,
            data=payload,
            headers={"steel-api-key": key, "Content-Type": "application/json", "User-Agent": UA},
        )
        obj = json.loads(body)
        return _longest_string(obj)
    except Exception as exc:
        log(f"steel scrape failed for {url[:70]}: {exc}")
        return ""


def _longest_string(obj, min_len=100):
    if isinstance(obj, str):
        return obj if len(obj) >= min_len else ""
    best = ""
    items = obj.values() if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
    for value in items:
        cand = _longest_string(value, min_len)
        if len(cand) > len(best):
            best = cand
    return best


# --------------------------------------------------------------------------
# Search: Steel HTTP scrape first, then DuckDuckGo HTML, then r.jina.ai
# --------------------------------------------------------------------------
def _ddg_url(query):
    return "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query, "kl": "wt-wt"})


def _bing_url(query):
    return "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "setlang": "en", "count": "20"})


def _unwrap_bing(href):
    """Bing hides the real target behind /ck/a?...&u=a1<base64url>."""
    if "bing.com/ck/a" not in href:
        return href
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
    token = (qs.get("u") or [""])[0]
    if not token.startswith("a1"):
        return ""
    raw = token[2:]
    raw += "=" * (-len(raw) % 4)
    try:
        return base64.urlsafe_b64decode(raw).decode("utf-8", "replace")
    except Exception:
        return ""


def _links_from_bing_html(page):
    out = []
    for block in re.findall(r'<li class="b_algo".*?</li>', page or "", re.S):
        match = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not match:
            continue
        url = _unwrap_bing(html.unescape(match.group(1)))
        if not url.startswith("http"):
            cite = re.search(r'<cite[^>]*>(.*?)</cite>', block, re.S)
            url = html.unescape(re.sub(r"<[^>]+>", "", cite.group(1))).split(" › ")[0].strip() if cite else ""
        if not url.startswith("http"):
            continue
        title = html.unescape(re.sub(r"<[^>]+>", "", match.group(2))).strip()
        out.append((title, url))
    return out


def _links_from_ddg_html(page):
    out = []
    for href, raw_title in DDG_LINK_RE.findall(page or ""):
        url = html.unescape(href)
        if "uddg=" in url:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if qs.get("uddg"):
                url = qs["uddg"][0]
        if url.startswith("//"):
            url = "https:" + url
        if url.startswith("http"):
            out.append((html.unescape(re.sub(r"<[^>]+>", "", raw_title)).strip(), url))
    return out


def _links_from_markdown(text):
    out = []
    for title, url in MD_LINK_RE.findall(text or ""):
        url = html.unescape(url)
        if "uddg=" in url:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
            if qs.get("uddg"):
                url = qs["uddg"][0]
        host = urllib.parse.urlparse(url).netloc.lower()
        if not host or "duckduckgo.com" in host or "bing.com" in host:
            continue
        out.append((title.strip(), url))
    return out


def search(query):
    """Return (route, [(title, url)]).

    Routes are tried in order and the first one with results wins:
    Bing HTML -> Steel HTTP scrape of Bing -> DuckDuckGo HTML -> r.jina.ai proxy.
    DuckDuckGo answers this egress with HTTP 202 and no results, which is why it
    is not first; every route's outcome lands in the step log.
    """
    attempts = []

    try:
        links = _links_from_bing_html(http_text(_bing_url(query), timeout=20))
        attempts.append(("bing_html", links))
        if links:
            return "bing_html", links
    except Exception as exc:
        attempts.append((f"bing_html_{type(exc).__name__}", []))

    scraped = steel_scrape(_bing_url(query))
    if scraped:
        links = _links_from_markdown(scraped)
        attempts.append(("steel_bing", links))
        if links:
            return "steel_bing", links

    try:
        page = http_text(_ddg_url(query), timeout=20)
        links = _links_from_ddg_html(page)
        attempts.append(("ddg_html", links))
        if links:
            return "ddg_html", links
    except urllib.error.HTTPError as exc:
        attempts.append((f"ddg_html_http_{exc.code}", []))
    except Exception as exc:
        attempts.append((f"ddg_html_{type(exc).__name__}", []))

    try:
        page = http_text("https://r.jina.ai/" + _ddg_url(query), timeout=25)
        links = _links_from_markdown(page)
        attempts.append(("jina_ddg", links))
        if links:
            return "jina_ddg", links
    except Exception as exc:
        attempts.append((f"jina_{type(exc).__name__}", []))

    log("search routes tried: " + ", ".join(f"{name}={len(links)}" for name, links in attempts))
    return (attempts[-1][0] if attempts else "none"), []


# --------------------------------------------------------------------------
# Page reading + email extraction
# --------------------------------------------------------------------------
def site_domain(url):
    host = urllib.parse.urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _skippable(domain):
    if not domain or "." not in domain:
        return True
    return any(domain == d or domain.endswith("." + d) for d in SKIP_DOMAINS)


ICP_WORDS = (
    "agency", "studio", "podcast", "creator", "ugc", "brand", "marketing", "video",
    "editing", "production", "content", "hiring", "career", "contact", "wholesale",
    "partnership", "press", "collaborat", "influencer", "ecommerce", "e-commerce",
)


def relevant_page(text):
    """Cheap ICP gate: an unrelated page wastes a fetch and pollutes the sheet."""
    low = (text or "").lower()
    hits = sum(1 for w in ICP_WORDS if w in low)
    return hits >= 3


def read_page(url):
    """Direct fetch, then Steel HTTP scrape. Returns (text, route)."""
    try:
        text = http_text(url, timeout=HTTP_TIMEOUT)
        if text.strip():
            return text, "direct"
    except Exception as exc:
        direct_error = type(exc).__name__
    else:
        direct_error = "empty"
    scraped = steel_scrape(url)
    if scraped.strip():
        return scraped, "steel_http"
    return "", f"failed({direct_error})"


def clean_emails(text, domain):
    found = []
    for raw in EMAIL_RE.findall(text or ""):
        email = raw.strip().strip(".,;:()<>").lower()
        if email.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".css", ".js")):
            continue
        local, _, host = email.partition("@")
        if not local or not host:
            continue
        if host != domain and not host.endswith("." + domain):
            continue  # third-party address on the page, not the ICP's own
        if any(local.startswith(j) for j in JUNK_LOCALPARTS):
            continue
        if len(email) > 90:
            continue
        if email not in found:
            found.append(email)
    # Role mailboxes first: they are the ones a cold email actually reaches.
    found.sort(key=lambda e: (0 if e.split("@")[0] in GOOD_LOCALPARTS else 1, len(e)))
    return found


MX_CACHE = {}


def mx_verify(email):
    """MX record check — free, no API key."""
    domain = email.split("@")[-1]
    if domain in MX_CACHE:
        return MX_CACHE[domain]
    ok = False
    if dns is not None:
        try:
            resolver = dns.resolver.Resolver()
            resolver.lifetime = 5.0
            resolver.timeout = 5.0
            ok = len(resolver.resolve(domain, "MX")) > 0
        except Exception:
            ok = False
    else:
        try:
            socket.getaddrinfo(domain, None)
            ok = True  # no dnspython: A-record reachability is the best we can do
        except Exception:
            ok = False
    MX_CACHE[domain] = ok
    return ok


def company_from(title, domain):
    name = re.sub(r"\s*[|\-–—:].*$", "", (title or "").strip())
    name = re.sub(r"\s+", " ", name).strip()
    if not name or len(name) < 3:
        name = domain.split(".")[0].replace("-", " ").title()
    return name[:80]


def find_leads():
    """Search -> read -> extract -> return lead dicts (MX check happens later)."""
    started = time.time()
    leads = []
    seen_emails = set()
    seen_domains = set()
    per_source = {}

    for source, queries in QUERY_PLANS:
        if time.time() - started > RUN_BUDGET_SECONDS:
            step(f"source:{source}", "skipped", "run budget exhausted")
            continue
        stats = {"queries": 0, "urls": 0, "domains_read": 0, "emails": 0, "failures": []}
        for query in queries:
            stats["queries"] += 1
            try:
                route, links = search(query)
            except Exception as exc:
                stats["failures"].append(f"search:{type(exc).__name__}")
                continue
            stats["urls"] += len(links)
            step(f"search:{source}", "ok" if links else "empty", f"route={route} query={query[:48]} results={len(links)}")
            for title, url in links[:MAX_RESULTS_PER_QUERY]:
                if len(seen_domains) >= MAX_DOMAINS or time.time() - started > RUN_BUDGET_SECONDS:
                    break
                if stats["domains_read"] // 5 >= MAX_DOMAINS_PER_SOURCE:
                    break
                domain = site_domain(url)
                if _skippable(domain) or domain in seen_domains:
                    continue
                seen_domains.add(domain)
                pages = [url] + [f"https://{domain}{p}" for p in
                                 ("/contact", "/contact-us", "/about", "/get-in-touch")]
                emails = []
                route_used = ""
                for page_url in pages:
                    text, route_used = read_page(page_url)
                    stats["domains_read"] += 1
                    if not text:
                        continue
                    if not relevant_page(text):
                        stats["failures"].append(f"offtopic:{domain}")
                        break
                    emails = clean_emails(text, domain)
                    if emails:
                        break
                    time.sleep(0.3)
                if not emails:
                    stats["failures"].append(f"no_email:{domain}")
                    continue
                for email in emails[:2]:
                    if email in seen_emails:
                        continue
                    seen_emails.add(email)
                    stats["emails"] += 1
                    leads.append({
                        "email": email,
                        "company": company_from(title, domain),
                        "domain": domain,
                        "url": url[:300],
                        "source": source,
                        "route": route_used,
                        "found_at": now_ist(),
                    })
        per_source[source] = stats
        step(
            f"source:{source}",
            "ok" if stats["emails"] else "empty",
            f"queries={stats['queries']} urls={stats['urls']} pages={stats['domains_read']} "
            f"emails={stats['emails']} failures={len(stats['failures'])}"
            + (f" first_failures={';'.join(stats['failures'][:3])}" if stats["failures"] else ""),
        )
        log(f"{source}: {stats['emails']} emails from {stats['domains_read']} pages")

    log(f"Discovery: {len(leads)} raw emails from {len(seen_domains)} domains in {int(time.time() - started)}s")
    return leads


# --------------------------------------------------------------------------
# Tracker (dedupe + append)
# --------------------------------------------------------------------------
COMPOSIO_GOOGLESHEETS_ACCOUNT = os.getenv("COMPOSIO_GOOGLESHEETS_ACCOUNT", "ca_iTBo06gx2q1m").strip()


def _pin_sheets_payload(path, payload):
    """Pin the connected account that owns the sheet and supply the arg Google requires.

    Composio answers the append without it, but the write never lands: the action
    needs valueInputOption, so the envelope says success and the sheet stays empty.
    """
    if not isinstance(payload, dict) or "/tools/execute/GOOGLESHEETS" not in path:
        return payload
    if COMPOSIO_GOOGLESHEETS_ACCOUNT:
        payload.setdefault("connected_account_id", COMPOSIO_GOOGLESHEETS_ACCOUNT)
    if path.rstrip("/").endswith("VALUES_APPEND"):
        args = payload.setdefault("arguments", {})
        args.setdefault("valueInputOption", "USER_ENTERED")
        args.setdefault("insertDataOption", "INSERT_ROWS")
    return payload


def composio_post(path, payload):
    payload = _pin_sheets_payload(path, payload)
    key = (os.getenv("COMPOSIO_API_KEY", "") or "").strip()
    if not key:
        return None, "COMPOSIO_API_KEY missing"
    try:
        body = http_text(
            "https://backend.composio.dev/api/v3" + path,
            timeout=45,
            data=json.dumps(payload).encode("utf-8"),
            headers={"x-api-key": key, "Content-Type": "application/json", "User-Agent": UA},
        )
        return json.loads(body), ""
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode("utf-8", "replace")), f"HTTP {exc.code}"
        except Exception:
            return None, f"HTTP {exc.code}"
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def composio_get(path):
    key = (os.getenv("COMPOSIO_API_KEY", "") or "").strip()
    if not key:
        return None, "COMPOSIO_API_KEY missing"
    try:
        body = http_text(
            "https://backend.composio.dev/api/v3" + path,
            timeout=40,
            headers={"x-api-key": key, "User-Agent": UA},
        )
        return json.loads(body), ""
    except urllib.error.HTTPError as exc:
        return None, f"HTTP {exc.code}"
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def discover_read_slug():
    """Ask Composio which Sheets read action this account has, instead of guessing."""
    data, err = composio_get("/tools?toolkit_slug=googlesheets&limit=200")
    if err or not isinstance(data, dict):
        step("slug_discovery", "failed", err or "no data")
        return ""
    items = data.get("items") or []
    for item in items:
        slug = str(item.get("slug") or "")
        if "VALUES" in slug and ("GET" in slug or "BATCH_GET" in slug) and "FILTER" not in slug:
            step("slug_discovery", "ok", f"{len(items)} tools, using {slug}")
            return slug
    step("slug_discovery", "empty", f"{len(items)} tools, none matched a values read")
    return ""


def READ_ATTEMPTS(tab):
    """The Sheets read action is the one slug this account answers; try in order."""
    discovered = discover_read_slug()
    attempts = []
    if discovered:
        attempts.append((discovered, {"spreadsheet_id": SPREADSHEET_ID, "ranges": [f"{tab}!A1:F2000"]}))
    return attempts + [
        ("GOOGLESHEETS_BATCH_GET", {"spreadsheet_id": SPREADSHEET_ID, "ranges": [f"{tab}!A1:F2000"]}),
        ("GOOGLESHEETS_GET_BATCH_VALUES", {"spreadsheet_id": SPREADSHEET_ID, "ranges": [f"{tab}!A1:F2000"]}),
        ("GOOGLESHEETS_VALUES_GET", {"spreadsheet_id": SPREADSHEET_ID, "range": f"{tab}!A1:F2000"}),
    ]


def _values_from(data):
    """Composio wraps the Sheets payload differently per action; find the rows."""
    blob = data.get("data") if isinstance(data, dict) else {}
    if isinstance(blob, dict):
        if isinstance(blob.get("valueRanges"), list) and blob["valueRanges"]:
            return blob["valueRanges"][0].get("values") or []
        if isinstance(blob.get("values"), list):
            return blob["values"]
        resp = blob.get("response_data") or {}
        if isinstance(resp, dict) and isinstance(resp.get("values"), list):
            return resp["values"]
    if isinstance(blob, list):
        return blob
    return []


def fetch_master_tracker_data():
    """Read the three tracker tabs so a lead is never added twice."""
    existing = {EMAIL_TRACKER_TAB: set(), APP_FORMS_TAB: set(), SALES_PIPELINE_TAB: set()}
    if not (os.getenv("COMPOSIO_API_KEY", "") or "").strip():
        step("tracker_read", "skipped", "COMPOSIO_API_KEY missing — dedupe against this run only")
        return existing
    for tab in existing:
        data, err, used = {}, "", ""
        for slug, args in READ_ATTEMPTS(tab):
            data, err = composio_post("/tools/execute/" + slug, {"user_id": "default", "arguments": args})
            if not err and isinstance(data, dict):
                used = slug
                break
        if not used:
            step(f"tracker_read:{tab}", "failed", f"{err} :: {str(data)[:220]}")
            continue
        values = _values_from(data)
        step(f"tracker_read:{tab}", "ok", f"slug={used} rows={len(values)}")
        for row in values:
            for cell in row or []:
                if isinstance(cell, str) and "@" in cell:
                    existing[tab].add(cell.strip().lower())
        step(f"tracker_read:{tab}", "ok", f"{len(values)} rows, {len(existing[tab])} emails")
    return existing


SHEET_PROBE_EMAIL = "test+leadfinder@example.com"


def sheet_roundtrip_probe():
    """One known row in, read it back out: proves the write target is the real sheet."""
    data, err = composio_post(
        "/tools/execute/GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND",
        {
            "user_id": "default",
            "arguments": {
                "spreadsheet_id": SPREADSHEET_ID,
                "range": f"{EMAIL_TRACKER_TAB}!A1",
                "values": [["PROBE", "leadfinder probe", SHEET_PROBE_EMAIL, "probe", "", now_ist()]],
            },
        },
    )
    if err:
        step("sheet_probe", "failed", f"append failed: {err} :: {str(data)[:160]}")
        return False
    verify, verr = composio_post(
        "/tools/execute/GOOGLESHEETS_BATCH_GET",
        {
            "user_id": "default",
            "arguments": {"spreadsheet_id": SPREADSHEET_ID, "ranges": [f"{EMAIL_TRACKER_TAB}!A1:F3000"]},
        },
    )
    if verr:
        step("sheet_probe", "failed", f"read-back failed: {verr}")
        return False
    found = any(SHEET_PROBE_EMAIL in str(cell or "").lower() for row in _values_from(verify) for cell in row or [])
    step("sheet_probe", "ok" if found else "failed",
         f"marker {SHEET_PROBE_EMAIL} {'visible' if found else 'NOT visible'} after append")
    return found


def append_to_sheet(leads):
    """Append qualified leads to the Email Tracker tab. Never fails the run."""
    if not leads:
        return 0
    if not (os.getenv("COMPOSIO_API_KEY", "") or "").strip():
        step("sheet_append", "skipped", "COMPOSIO_API_KEY missing — leads are in the receipt only")
        return 0
    sheet_roundtrip_probe()
    rows = [[
        lead["company"], lead["domain"], lead["email"], lead["source"],
        lead["url"], lead["found_at"],
    ] for lead in leads]
    data, err = composio_post(
        "/tools/execute/GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND",
        {
            "user_id": "default",
            "arguments": {
                "spreadsheet_id": SPREADSHEET_ID,
                "range": f"{EMAIL_TRACKER_TAB}!A1",
                "values": rows,
            },
        },
    )
    if err:
        step("sheet_append", "failed", f"{err} :: {str(data)[:200]}")
        return 0
    step("sheet_append", "sent", f"append call returned for {len(rows)} rows — verifying")

    # A success envelope is not proof the row landed: read the sheet back and
    # count only the emails that are actually there now.
    verify, verr = composio_post(
        "/tools/execute/GOOGLESHEETS_BATCH_GET",
        {
            "user_id": "default",
            "arguments": {"spreadsheet_id": SPREADSHEET_ID, "ranges": [f"{EMAIL_TRACKER_TAB}!A1:F3000"]},
        },
    )
    if verr:
        step("sheet_verify", "failed", f"read-back failed: {verr}")
        return 0
    grid = _values_from(verify)
    present = set()
    for row in grid:
        for cell in row or []:
            text = str(cell or "").strip().lower()
            if "@" in text:
                present.add(text)
    landed = [lead for lead in leads if lead["email"].lower() in present]
    missing = [lead["email"] for lead in leads if lead["email"].lower() not in present]
    if missing:
        step("sheet_verify", "failed",
             f"{len(landed)}/{len(leads)} rows visible in {EMAIL_TRACKER_TAB}; missing={','.join(missing[:5])}")
    else:
        step("sheet_verify", "ok", f"all {len(landed)} rows read back from {EMAIL_TRACKER_TAB}")
    return len(landed)


def dedupe_against_tracker(new_leads, existing_emails):
    """Strict dedupe — drop any lead whose email already exists in any tab."""
    out = []
    for lead in new_leads:
        email = lead.get("email", "").lower().strip()
        if email and email not in existing_emails:
            out.append(lead)
    return out


def main():
    log("=== Agent 1 (lead_finder) started ===")
    step("sources", "configured", ", ".join(s for s, _ in QUERY_PLANS))

    existing = fetch_master_tracker_data()
    all_existing = set()
    for emails in existing.values():
        all_existing.update(emails)
    log(f"Existing emails in tracker: {len(all_existing)}")

    raw_leads = find_leads()
    log(f"Raw leads found: {len(raw_leads)}")
    step("discovery", "ok" if raw_leads else "empty", f"{len(raw_leads)} raw emails")

    verified = [lead for lead in raw_leads if mx_verify(lead["email"])]
    step("mx_verify", "ok" if verified else "empty", f"{len(verified)}/{len(raw_leads)} domains accept mail")
    log(f"MX-verified: {len(verified)}")

    deduped = dedupe_against_tracker(verified, all_existing)
    step("dedupe", "ok", f"{len(deduped)} new after dropping {len(verified) - len(deduped)} duplicates")

    final = deduped[:TARGET_COUNT]
    appended = append_to_sheet(final)
    log(f"Final leads: {len(final)} (appended {appended})")

    sources = {}
    for lead in final:
        sources[lead["source"]] = sources.get(lead["source"], 0) + 1

    reason = ""
    if not raw_leads:
        failed = [s for s in DISCOVERY_STEPS if s["status"] == "failed"]
        reason = "No source returned readable pages" + (f": {failed[0]['detail']}" if failed else "")
    elif not verified:
        reason = "Emails were found but none of their domains accept mail (MX)"
    elif not final:
        reason = "Every lead was already in the tracker"

    receipt = {
        "agent": "agent1_lead_finder",
        "run_at": now_ist(),
        "spreadsheet_id": SPREADSHEET_ID,
        "target_count": TARGET_COUNT,
        "raw_found": len(raw_leads),
        "mx_verified": len(verified),
        "after_dedupe": len(deduped),
        "final_appended": len(final),
        "sheet_rows_appended": appended,
        "by_source": sources,
        "tabs_checked": [EMAIL_TRACKER_TAB, APP_FORMS_TAB, SALES_PIPELINE_TAB],
        "status": "completed" if final else ("failed" if not raw_leads else "no_new_leads"),
        "reason": reason,
        "steps": DISCOVERY_STEPS,
        "leads": final[:40],
        "receipt_type": "lead_finder_daily",
    }
    print("<<<RECEIPT_JSON>>>")
    print(json.dumps(receipt, indent=2))
    print("<<<END_RECEIPT_JSON>>>")
    log("=== Agent 1 (lead_finder) finished ===")


if __name__ == "__main__":
    main()
