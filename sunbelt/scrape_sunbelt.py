"""Sunbelt Business Brokers (sunbeltnetwork.com) scraper — plain HTTP, no browser.

The search results are server-rendered: /business-search/business-results/page/N/
shows 10 listing cards per page (~136 pages, ~1,350 listings, sorted by price).
Each card (<article class="latestBusinesses__item">) has the listing link, title,
location ("City, State"), a short description, Gross Revenue, Cash Flow and
Asking Price ("$7.600m", "$750k", "N/A", "On request").

Industry is not on the cards, so a second pass walks the 19 industry result pages
(/business-search/business-results/i-<industry>-for-sale-<n>/page/N/) and tags
each listing it sees there.

Listings are identified by the number at the end of their link (e.g. ...-59139/).
The same listing can be linked under an office path or /business-search/business-details/;
the first link seen is kept.

Sunbelt sits behind Cloudflare and has blocked automated visits on and off in 2026.
If the site blocks us, the crawl stops and keeps what it already has; nothing is
deleted. A run that is blocked writes run.json with blocked=true and no CSV.
If the published data has not been refreshed for BLOCK_ALERT_DAYS, a blocked run
fails on purpose so GitHub emails the account (time to decide whether to remove it).

robots.txt only disallows /wp-admin/, URLs with "?" and PDF output; these paths have none.

Writes the standard CSV + run.json for bfs/publish.py:
    out_sunbelt/listings.csv, out_sunbelt/run.json
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as http
    IMPERSONATE = {"impersonate": "chrome"}
except ImportError:  # pragma: no cover
    import requests as http
    IMPERSONATE = {}

BASE = "https://www.sunbeltnetwork.com/"
RESULTS = BASE + "business-search/business-results/"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
BLOCK_MARKERS = ("just a moment", "cf-chl", "challenge-platform", "checking your browser",
                 "attention required", "access denied")
FIELDS = ["source", "kind", "url", "title", "asking_price", "cash_flow", "ebitda", "revenue",
          "location", "category", "page", "card_text", "status"]
OUT_DIR = "out_sunbelt"
DATA_FILE = os.path.join("docs", "data", "sunbelt.json")
BLOCK_ALERT_DAYS = 14
MAX_PAGES = 200          # safety stop (site has ~136)
ID_RE = re.compile(r"-(\d{4,6})/?$")

INDUSTRIES = {   # slug in /business-results/i-<slug>-for-sale-<n>/  ->  label
    "agriculture-for-sale-1": "Agriculture",
    "automotive-boat-for-sale-2": "Automotive & Boat",
    "beauty-personal-care-for-sale-3": "Beauty & Personal Care",
    "building-construction-for-sale-4": "Building & Construction",
    "communication-media-for-sale-5": "Communication & Media",
    "education-children-for-sale-6": "Education & Children",
    "entertainment-recreation-for-sale-7": "Entertainment & Recreation",
    "financial-services-for-sale-8": "Financial Services",
    "health-care-fitness-for-sale-9": "Health Care & Fitness",
    "manufacturing-for-sale-10": "Manufacturing",
    "non-classifiable-establishments-for-sale-11": "Non-Classifiable",
    "online-technology-for-sale-12": "Online & Technology",
    "pet-services-for-sale-13": "Pet Services",
    "restaurants-food-for-sale-14": "Restaurants & Food",
    "retail-for-sale-15": "Retail",
    "service-businesses-for-sale-16": "Service Businesses",
    "transportation-storage-for-sale-17": "Transportation & Storage",
    "travel-for-sale-18": "Travel",
    "wholesale-distributors-for-sale-19": "Wholesale & Distributors",
}


class Blocked(Exception):
    pass


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] {msg}", flush=True)


def money(text: str):
    """'$7.600m' -> 7600000, '$750k' -> 750000, '$18,000' -> 18000, 'N/A' / 'On request' -> ''."""
    s = (text or "").strip().lower().replace(",", "").replace("$", "").replace(" ", "")
    m = re.match(r"^(\d+(?:\.\d+)?)(m|mm|k)?$", s)
    if not m:
        return ""
    n = float(m.group(1)) * {"m": 1e6, "mm": 1e6, "k": 1e3}.get(m.group(2) or "", 1)
    return str(int(round(n))) if n > 0 else ""


def canon(url: str) -> str:
    url = url.strip().split("?")[0].split("#")[0]
    url = re.sub(r"^https?://(www\.)?sunbeltnetwork\.com/", BASE, url)
    return url if url.endswith("/") else url + "/"


def fetch(session, url: str) -> str:
    try:
        r = session.get(url, headers=HEADERS, timeout=30, **IMPERSONATE)
    except Exception as e:  # network hiccup: one retry
        log(f"  fetch error {type(e).__name__}; retrying once")
        time.sleep(8)
        r = session.get(url, headers=HEADERS, timeout=30, **IMPERSONATE)
    head = (r.text or "")[:6000].lower()
    if r.status_code in (403, 429, 503) or any(m in head for m in BLOCK_MARKERS):
        raise Blocked(f"HTTP {r.status_code} on {url}")
    if r.status_code != 200:
        log(f"  HTTP {r.status_code} on {url}")
        return ""
    return r.text


def parse_cards(html: str, page: int) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for art in soup.select("article.latestBusinesses__item"):
        a = art.select_one('a[href*="/listing-details/"], a[href*="/business-details/"]')
        if not a or not a.get("href"):
            continue
        url = canon(a["href"])
        m = ID_RE.search(url)
        if not m:
            continue
        t = art.select_one(".latestBusinesses__item--title")
        loc = art.select_one(".latestBusinesses__location")
        desc = art.select_one(".latestBusinesses__item--middle p")
        vals = {}
        for box in art.select(".latestBusinesses__values--box"):
            lab, val = box.find("span"), box.find("strong")
            if lab and val:
                vals[lab.get_text(strip=True).lower()] = val.get_text(strip=True)
        price = art.select_one(".latestBusinesses__item--rightPrice")
        out.append({
            "id": m.group(1),
            "source": "Sunbelt",
            "kind": "listing",
            "url": url,
            "title": " ".join((t.get_text(" ", strip=True) if t else a.get_text(" ", strip=True)).split()),
            "asking_price": money(price.get_text(strip=True)) if price else "",
            "cash_flow": money(vals.get("cash flow", "")),
            "ebitda": "",
            "revenue": money(vals.get("gross revenue", "")),
            "location": " ".join((loc.get_text(" ", strip=True) if loc else "").split()),
            "category": "",
            "page": page,
            "card_text": " ".join((desc.get_text(" ", strip=True) if desc else "").split()),
            "status": "",
        })
    return out


def site_total(html: str):
    m = re.search(r"found\s*(?:<[^>]+>\s*)*([\d,]+)\s*(?:<[^>]+>\s*)*businesses", html, re.I)
    return int(m.group(1).replace(",", "")) if m else None


def write_out(listings: dict, run: dict) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "listings.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        for row in listings.values():
            w.writerow(row)
    with open(os.path.join(OUT_DIR, "run.json"), "w", encoding="utf-8") as f:
        json.dump(run, f, indent=1)


def days_since_last_update() -> float | None:
    try:
        meta = json.load(open(DATA_FILE, encoding="utf-8")).get("meta", {})
        t = datetime.fromisoformat(meta["updated_utc"])
        return (datetime.now(timezone.utc) - t).total_seconds() / 86400
    except Exception:
        return None


def pause() -> None:
    time.sleep(random.uniform(2.5, 4.0))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=0, help="result pages to crawl (0 = all)")
    ap.add_argument("--no-industries", action="store_true", help="skip the industry pass")
    ap.add_argument("--checkpoint-every", type=int, default=0)
    ap.add_argument("--checkpoint-cmd", default="")
    a = ap.parse_args()

    session = http.Session()
    listings: dict[str, dict] = {}     # listing id -> row (site order)
    run = {"started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "pages": [], "site_total": None, "blocked": False, "full": False}
    limit = a.pages or MAX_PAGES

    # Pass 1: every results page.
    try:
        for page in range(1, limit + 1):
            url = RESULTS if page == 1 else f"{RESULTS}page/{page}/"
            html = fetch(session, url)
            if page == 1:
                run["site_total"] = site_total(html)
                log(f"Site says {run['site_total']} businesses for sale")
            cards = parse_cards(html, page)
            new = [c for c in cards if c["id"] not in listings]
            run["pages"].append({"page": page, "cards": len(cards), "new": len(new)})
            log(f"page {page}: {len(cards)} cards, {len(new)} new (total {len(listings) + len(new)})")
            if not cards or not new:
                break
            for c in new:
                listings[c["id"]] = c
            if a.checkpoint_every and a.checkpoint_cmd and page % a.checkpoint_every == 0:
                write_out(listings, run)
                subprocess.run(a.checkpoint_cmd, shell=True, check=False)
            pause()
        else:
            log(f"stopped at the page limit ({limit})")
    except Blocked as e:
        run["blocked"] = True
        run["blocked_reason"] = str(e)
        log(f"BLOCKED: {e}")

    # Pass 2: industry pages, to fill category. Skipped if blocked or on a short test run.
    if listings and not run["blocked"] and not a.no_industries and not a.pages:
        tagged = 0
        try:
            for slug, label in INDUSTRIES.items():
                seen_here: set[str] = set()
                for page in range(1, MAX_PAGES + 1):
                    url = f"{RESULTS}i-{slug}/" + ("" if page == 1 else f"page/{page}/")
                    cards = parse_cards(fetch(session, url), page)
                    fresh = [c for c in cards if c["id"] not in seen_here]
                    if not fresh:
                        break
                    for c in fresh:
                        seen_here.add(c["id"])
                        row = listings.get(c["id"])
                        if row is not None and not row["category"]:
                            row["category"] = label
                            tagged += 1
                    pause()
                log(f"industry {label}: {len(seen_here)} listings")
        except Blocked as e:
            log(f"BLOCKED during industry pass ({e}); keeping listings without industry")
        run["industry_tagged"] = tagged
        log(f"industry tagged on {tagged} of {len(listings)} listings")

    run["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    run["listings"] = len(listings)
    total = run["site_total"] or 0
    run["full"] = bool(listings) and not run["blocked"] and not a.pages and len(listings) >= 0.9 * total

    if not listings:
        os.makedirs(OUT_DIR, exist_ok=True)
        json.dump(run, open(os.path.join(OUT_DIR, "run.json"), "w"), indent=1)
        stale = days_since_last_update()
        if run["blocked"] and stale is not None and stale >= BLOCK_ALERT_DAYS:
            print(f"::error::Sunbelt has blocked every run for {stale:.0f} days. "
                  "Time to decide whether to remove it from the deal screen.")
            return 1
        print("::warning::Sunbelt blocked this run; the deal screen keeps the last listings.")
        return 0

    write_out(listings, run)
    log(f"done: {len(listings)} listings (site total {run['site_total']}), full={run['full']}")
    if run["blocked"]:
        print("::warning::Sunbelt blocked part of this run; saved what was collected.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
