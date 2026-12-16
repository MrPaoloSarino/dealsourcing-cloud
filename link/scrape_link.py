"""LINK Business (linkbusiness.com) scraper — plain HTTP, no browser.

The search results are server-rendered: /businesses-for-sale?page=N shows 24 listing
cards per page (~19 pages, ~450 listings; the page title says "View 451 Profitable
Businesses ..."). Each card (<div class="p-3 vertical-listing">) has:
  <h3><a href=".../businesses-for-sale/<ID>/<slug>">title</a></h3>
  Price, Profit* (seller's discretionary earnings), Sales,
  Location (a region link, "Brooklyn business for sale"), State (full name, sometimes missing),
  Industry, Broker.
A status box above the card (<div class="Current">) says whether the listing is current.

Listings are identified by the ID in their link (e.g. NYC00138). Profit is SDE, so it goes
into cash_flow. Region names without a State line ("Eastern Pennsylvania") get their state
from the region text when it names one.

robots.txt allows everything (User-agent: * / Disallow: empty). Tested from GitHub Actions
on 2026-12-15: HTTP 200, no bot block.

If the site blocks us, the crawl stops and keeps what it already has; nothing is deleted.
A run that is blocked with nothing collected writes run.json with blocked=true and no CSV,
and only fails (GitHub emails the account) once the published data is BLOCK_ALERT_DAYS old.

Writes the standard CSV + run.json for bfs/publish.py:
    out_link/listings.csv, out_link/run.json
Usage:
    python link/scrape_link.py              # full crawl (all ~19 pages, then re-reads the reshuffled first pages, ~2-4 min)
    python link/scrape_link.py --pages 2    # quick test
    python link/scrape_link.py --html-file page.html   # parse a saved page only (offline test)
"""

from __future__ import annotations

import argparse
import csv
import html as htmllib
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timezone
from urllib.parse import unquote

from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as http
    IMPERSONATE = {"impersonate": "chrome"}
except ImportError:  # local fallback
    import requests as http
    IMPERSONATE = {}

SITE = "https://linkbusiness.com"
RESULTS = f"{SITE}/businesses-for-sale"
BASE = f"{SITE}/businesses-for-sale/"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
BLOCK_MARKERS = ("just a moment", "cf-chl", "challenge-platform", "checking your browser",
                 "attention required", "access denied")
FIELDS = ["source", "kind", "url", "title", "asking_price", "cash_flow", "ebitda", "revenue",
          "location", "category", "page", "card_text", "status", "broker"]
OUT_DIR = "out_link"
DATA_FILE = os.path.join("docs", "data", "link.json")
BLOCK_ALERT_DAYS = 14
MAX_PAGES = 60           # safety stop (site has ~19)
MAX_PASSES = 10          # pass 1 = all pages; passes 2+ re-read only the reshuffled pages
ID_RE = re.compile(r"/businesses-for-sale/([A-Za-z]{1,6}\d{3,7})(?:/|$)", re.I)

STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL",
    "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA",
    "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "puerto rico": "PR",
}


# LINK region names that don't name their state (seen on the site, 2026-12-15).
REGION_HINTS = {
    "long island": "NY", "brooklyn": "NY", "queens": "NY", "bronx": "NY", "manhattan": "NY",
    "staten island": "NY", "westchester": "NY", "hudson valley": "NY",
    "dallas": "TX", "fort worth": "TX", "houston": "TX", "austin": "TX", "san antonio": "TX",
    "sacramento": "CA", "bay area": "CA", "silicon valley": "CA", "los angeles": "CA", "san diego": "CA",
    "orange county": "CA", "san fernando valley": "CA", "san bernardino": "CA", "riverside county": "CA",
    "long beach": "CA", "south bay": "CA", "inland empire": "CA", "ventura county": "CA",
    "st. louis": "MO", "st louis": "MO", "chester county": "PA",
}
# The letters in a listing ID name the LINK office that holds it (NYC00138 = New York City office).
# Used only when the card gives no state and no usable region: an office lists businesses near it.
OFFICE_STATE = {"NYC": "NY", "FW": "TX", "HT": "TX", "LA": "CA", "SV": "CA", "SD": "CA",
                "PAE": "PA", "SL": "MO"}
# Region names that cover several states: never guess a state for these.
MULTI_STATE = re.compile(r"\b(states|relocatable|south central us|tri-state|nationwide|remote|usa)\b", re.I)


class Blocked(Exception):
    pass


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] {msg}", flush=True)


def money(text: str) -> str:
    """'$3,000,000' -> '3000000'; anything without digits ('Contact Broker') -> ''."""
    m = re.search(r"\$?\s*([\d,]+(?:\.\d+)?)", text or "")
    if not m:
        return ""
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return ""
    return str(int(round(n))) if n > 0 else ""


def state_in(text: str) -> str:
    """Find a US state named in free text ("Eastern Pennsylvania" -> PA). Longest name wins
    so "West Virginia" beats "Virginia"; "New York City" still counts as NY."""
    low = (text or "").lower()
    for name in sorted(STATES, key=len, reverse=True):
        if re.search(r"\b" + re.escape(name) + r"\b", low):
            return STATES[name]
    for name, code in REGION_HINTS.items():
        if re.search(r"\b" + re.escape(name) + r"\b", low):
            return code
    return ""


def labelled(card, label: str):
    """The <p> whose 'price-text' span starts with label (e.g. 'Price', 'Profit', 'State')."""
    for sp in card.select("span.price-text"):
        if sp.get_text(" ", strip=True).lower().startswith(label.lower()):
            return sp.find_parent("p") or sp.parent
    return None


def value_after_label(card, label: str) -> str:
    p = labelled(card, label)
    if p is None:
        return ""
    a = p.find("a")
    if a is not None:
        return a.get_text(" ", strip=True)
    txt = p.get_text(" ", strip=True)
    return re.sub(r"^\s*" + re.escape(label) + r"\*?\s*:\s*", "", txt, flags=re.I).strip()


def card_status(card) -> str:
    """The card's photo (<figure> just before it) carries the status:
    a stamp image over the photo for sold / under contract listings
    (Images/sold-stamp.png, Images/under-contract-stamp.png), else <div class="Current">.
    Sold listings often keep their normal title, so the stamp is the only sign."""
    fig = card.find_previous_sibling("figure")
    if fig is None:
        return ""
    marks = " ".join([img.get("src", "") for img in fig.find_all("img")] +
                     [" ".join(d.get("class", [])) for d in fig.find_all("div", class_=True)]).lower()
    if "sold" in marks:
        return "sold"
    if "contract" in marks or "offer" in marks or "pending" in marks or "escrow" in marks:
        return "under_contract"
    return ""


def parse_cards(html: str, page: int) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select("div.vertical-listing"):
        a = card.select_one("h3 a[href]")
        if a is None:
            continue
        href = htmllib.unescape(a["href"]).strip()
        if href.startswith("/"):
            href = SITE + href
        m = ID_RE.search(href)
        title = a.get_text(" ", strip=True)
        if not m or not title or "introduce a buyer" in title.lower():
            continue
        if len(re.sub(r"[^A-Za-z]", "", title)) < 3:      # placeholder cards titled "xx"
            continue
        lid = m.group(1).upper()

        region = re.sub(r"\s*business(es)? for sale\s*$", "", value_after_label(card, "Location"), flags=re.I).strip()
        state_name = value_after_label(card, "State")
        code = STATES.get(state_name.lower(), "") or state_in(region)
        if not code and not MULTI_STATE.search(region):
            code = OFFICE_STATE.get(re.match(r"[A-Za-z]+", lid).group(0), "")
        # "Brooklyn, NY": publish.py reads the state from the last comma part.
        location = f"{region}, {code}" if region and code else (region or code or state_name)

        industry = re.sub(r"\s*business(es)? for sale\s*$", "", value_after_label(card, "Industry"), flags=re.I).strip()
        broker = value_after_label(card, "Broker")
        # Sold cards are kept with status "sold" so listings already on the deal screen flip to sold
        # (the screen hides them by default) instead of showing as for sale until the 21-day drop.
        status = card_status(card)
        out.append({
            "id": lid,
            "source": "LINK",
            "kind": "listing",
            "url": href,
            "title": title,
            "asking_price": money(value_after_label(card, "Price")),
            "cash_flow": money(value_after_label(card, "Profit")),
            "ebitda": "",
            "revenue": money(value_after_label(card, "Sales")),
            "location": location,
            "category": industry,
            "page": page,
            "card_text": f"Broker: {broker}" if broker else "",
            "broker": broker,
            "status": status,
        })
    return out


def sold_ids(html: str) -> set:
    """Sold listings stay at the end of the results (pages 18-19 in Dec 2026) with a sold-stamp
    image and no title. LINK's "View 451 ..." total counts them; we don't."""
    out = set()
    for fig in re.findall(r'<figure class="container_thumb">(.*?)</figure>', html or "", re.S):
        if "sold-stamp" in fig:
            m = ID_RE.search(fig)
            if m:
                out.add(m.group(1).upper())
    return out


def last_page(html: str) -> int:
    nums = [int(n) for n in re.findall(r"businesses-for-sale\?page=(\d+)", html or "")]
    return max(nums) if nums else 1


def site_total(html: str):
    m = re.search(r"View\s+([\d,]+)\s+Profitable\s+Businesses", html or "", re.I)
    return int(m.group(1).replace(",", "")) if m else None


def fetch(session, url: str) -> str:
    try:
        r = session.get(url, headers=HEADERS, timeout=30, **IMPERSONATE)
    except Exception as e:  # network hiccup: one retry
        log(f"  fetch error {type(e).__name__}; retrying once")
        time.sleep(8)
        r = session.get(url, headers=HEADERS, timeout=30, **IMPERSONATE)
    head = (r.text or "")[:6000].lower()
    if r.status_code in (403, 429, 503) or any(mk in head for mk in BLOCK_MARKERS):
        raise Blocked(f"HTTP {r.status_code} on {url}")
    if r.status_code != 200:
        log(f"  HTTP {r.status_code} on {url}")
        return ""
    return r.text


def write_out(listings: dict, run: dict) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "listings.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for row in listings.values():
            w.writerow(row)
    with open(os.path.join(OUT_DIR, "run.json"), "w", encoding="utf-8") as f:
        json.dump(run, f, indent=1)


def days_since_last_update():
    try:
        meta = json.load(open(DATA_FILE, encoding="utf-8")).get("meta", {})
        t = datetime.fromisoformat(meta["updated_utc"])
        return (datetime.now(timezone.utc) - t).total_seconds() / 86400
    except Exception:
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=0, help="result pages to crawl (0 = all)")
    ap.add_argument("--html-file", default="", help="parse one saved results page and print it (offline test)")
    a = ap.parse_args()

    if a.html_file:
        html = open(a.html_file, encoding="utf-8").read()
        cards = parse_cards(html, 1)
        print(f"site_total={site_total(html)} cards={len(cards)}")
        for c in cards:
            print(json.dumps({k: c[k] for k in ("id", "title", "asking_price", "cash_flow", "revenue",
                                                 "location", "category", "status")})[:300])
        return 0

    session = http.Session()
    listings: dict[str, dict] = {}     # listing id -> row (site order)
    run = {"started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "pages": [], "site_total": None, "blocked": False, "full": False}
    # Pass 1 walks every page. If a page repeats listings already seen (the order changed while we
    # were crawling), later passes re-read only those pages until they stop adding anything.
    # (Dec 2026: no repeats seen; the gap to LINK's total was sold listings, counted below.)
    sold: set = set()
    try:
        html = fetch(session, RESULTS)
        run["site_total"] = site_total(html)
        pages = min(a.pages or last_page(html), MAX_PAGES)
        log(f"Site says {run['site_total']} businesses for sale on {last_page(html)} pages")
        passes = 1 if a.pages else MAX_PASSES
        todo = list(range(1, pages + 1))     # pass 1: every page
        idle = 0
        for p in range(1, passes + 1):
            before = len(listings)
            shuffled = []
            for page in todo:
                if not (p == 1 and page == 1):
                    time.sleep(random.uniform(2.5, 4.0))
                    html = fetch(session, RESULTS if page == 1 else f"{RESULTS}?page={page}")
                cards = parse_cards(html, page)
                sold |= sold_ids(html)
                new = [c for c in cards if c["id"] not in listings]
                for c in new:
                    listings[c["id"]] = c
                if p == 1 and len(new) < len(cards):
                    shuffled.append(page)       # repeats seen here = the order changed under us
                run["pages"].append({"pass": p, "page": page, "cards": len(cards), "new": len(new)})
                log(f"pass {p} page {page}: {len(cards)} cards, {len(new)} new (total {len(listings)})")
                # Stop at a page with no listing boxes at all (past the end). A page of untitled
                # sold cards still has boxes, so it doesn't end the crawl early.
                if p == 1 and page > 1 and "vertical-listing" not in (html or ""):
                    break
            if p == 1:
                # Later passes re-read only the reshuffled pages (and the one after each, in case the block grew).
                todo = sorted({q for pg in shuffled for q in (pg, pg + 1) if q <= pages})
            gained = len(listings) - before
            for_sale = (run["site_total"] or 0) - len(sold)
            active = sum(1 for r in listings.values() if r["status"] != "sold")
            log(f"pass {p}: +{gained} listings, {active} of {for_sale} for sale "
                f"({len(sold)} sold on the site, {len(listings) - active} of them with a title)")
            idle = idle + 1 if (p > 1 and gained == 0) else 0
            if (for_sale > 0 and active >= for_sale) or idle >= 2 or not todo:
                break
        run["passes"] = p
        run["sold_on_site"] = len(sold)
        if run["site_total"]:
            run["site_total_with_sold"] = run["site_total"]
            run["site_total"] = run["site_total"] - len(sold)   # what the deal screen shows as LINK's total
    except Blocked as e:
        run["blocked"] = True
        run["blocked_reason"] = str(e)
        log(f"BLOCKED: {e}")

    run["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    run["listings"] = len(listings)
    total = run["site_total"] or 0
    active = sum(1 for r in listings.values() if r["status"] != "sold")
    run["for_sale"] = active
    run["under_contract"] = sum(1 for r in listings.values() if r["status"] == "under_contract")
    run["full"] = bool(listings) and not run["blocked"] and not a.pages and active >= 0.9 * total

    if not listings:
        os.makedirs(OUT_DIR, exist_ok=True)
        json.dump(run, open(os.path.join(OUT_DIR, "run.json"), "w"), indent=1)
        stale = days_since_last_update()
        if run["blocked"] and stale is not None and stale >= BLOCK_ALERT_DAYS:
            print(f"::error::LINK Business has blocked every run for {stale:.0f} days. "
                  "Time to decide whether to remove it from the deal screen.")
            return 1
        if run["blocked"]:
            print("::warning::LINK Business blocked this run; the deal screen keeps the last listings.")
            return 0
        print("::error::LINK Business returned no listings (page layout may have changed).")
        return 1

    write_out(listings, run)
    with_state = sum(1 for r in listings.values() if re.search(r",\s*[A-Z]{2}$", r["location"]))
    log(f"done: {active} for sale ({run['under_contract']} under contract) + {len(listings) - active} sold "
        f"(site total for sale {run['site_total']}), full={run['full']}, "
        f"with state {with_state}, with price {sum(1 for r in listings.values() if r['asking_price'])}, "
        f"with profit {sum(1 for r in listings.values() if r['cash_flow'])}")
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a", encoding="utf-8") as f:
            f.write(f"## LINK Business sweep\n\n- For sale: **{active}** of {run['site_total']} on the site "
                    f"({run['under_contract']} under contract); sold: {len(listings) - active}\n"
                    f"- Blocked: **{run['blocked']}**\n- With state: {with_state}\n")
    if run["blocked"]:
        print("::warning::LINK Business blocked part of this run; saved what was collected.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
