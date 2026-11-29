"""BusinessBroker.net scraper — plain HTTP, no browser.

How the site works (checked 2026-11-30 in a real browser; no Cloudflare, Apache server):
  * robots.txt disallows any URL with a query string (`/*?`), so the state pages'
    `?page=N` pagination is off limits. Allowed instead: the daily archive pages
        /most-recent/YYYYMMDD-businesses-for-sale.aspx
    (~25 listings per weekday; a day with no listings shows the latest list instead,
    which is harmless because we dedupe by listing number).
  * Each card: <div class="result-item listing" id="listing_<ID>"> with an
    <a href="/business-for-sale/<slug>/<ID>.aspx">, <h3> title, "Asking Price: $X",
    two <div class="location"> lines ("City, ST" and "County"), and <p class="summary">.
    Cards whose link goes to /franchises/ are franchise ads and are skipped.
  * Listing page: Quick Facts table with ids lblPrice2 (asking), lblyrevenue2 (revenue),
    lblynprofit (net profit), lblycflow (cash flow); breadcrumb item 3 = industry;
    <title> "<name> - Business for Sale in <City>, <ST>".
    A removed listing returns HTTP 200 with the home page (canonical = site root,
    no Quick Facts) — those are dropped.

Modes:
  * Incremental (default, cache exists): scan the last --days archive days (default 4),
    open listing pages for new numbers, re-check a rotating batch of --refresh cached
    listings (drops removed ones), and carry the rest forward.
  * --discover N: scan N archive days (weekly run: 400) and open only unknown numbers.
  * --full, or no cache yet: scan --full-days (default 400) archive days and open every listing.

Writes out_bbn/listings.csv + run.json for bfs/publish.py.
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
from datetime import date, datetime, timedelta, timezone

from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as http
    IMPERSONATE = {"impersonate": "chrome"}
except ImportError:  # pragma: no cover
    import requests as http
    IMPERSONATE = {}

SITE = "https://www.businessbroker.net"
PREFIX = SITE + "/business-for-sale/"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
BLOCK_MARKERS = ("just a moment", "cf-chl", "attention required", "access denied", "captcha")
FIELDS = ["source", "kind", "url", "title", "asking_price", "cash_flow", "ebitda", "revenue",
          "location", "category", "page", "card_text", "status"]
MIN_FIRST_CRAWL = 20  # never publish a near-empty first crawl
ID_RE = re.compile(r"/(\d{4,8})\.aspx$")
MONEY = re.compile(r"\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)")


def money(text) -> int | None:
    m = MONEY.search(text or "")
    if not m:
        return None
    v = int(round(float(m.group(1).replace(",", ""))))
    return v if 1_000 <= v <= 1_000_000_000 else None


def clean(s: str) -> str:
    return " ".join((s or "").split())


def is_blocked(status: int, html: str) -> bool:
    return status in (403, 429, 503) or any(m in (html or "")[:6000].lower() for m in BLOCK_MARKERS)


def fetch(session, url: str, tries: int = 3) -> tuple[int, str]:
    last = (0, "")
    for i in range(tries):
        try:
            r = session.get(url, headers=HEADERS, timeout=35, **IMPERSONATE)
            last = (r.status_code, r.text)
            if r.status_code in (200, 404) and not is_blocked(r.status_code, r.text):
                return last
        except Exception as e:
            last = (0, f"ERROR: {e}")
        time.sleep(4 * (i + 1))
    return last


def lid(url: str) -> str:
    m = ID_RE.search(url)
    return m.group(1) if m else ""


# ---------------------------------------------------------------- parsing

def parse_archive(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for div in soup.select("div.result-item"):
        a = div.find("a", href=re.compile(r"/business-for-sale/.+/\d+\.aspx"))
        if not a:
            continue  # franchise ads link to /franchises/
        href = a["href"]
        url = href if href.startswith("http") else SITE + href
        url = url.replace("http://", "https://")
        h3 = div.find("h3")
        locs = [clean(x.get_text(" ")) for x in div.select(".location")]
        span = div.find("span", string=re.compile(r"Asking Price", re.I))
        summ = div.select_one("p.summary")
        fin = {}
        for f in div.select(".listing-financials .financials"):
            lab = f.find("span")
            if lab:
                fin[clean(lab.get_text()).lower()] = money(f.get_text())
        out.append({
            "cash_flow": fin.get("cash flow"),
            "revenue": fin.get("revenue"),
            "id": lid(url),
            "url": url,
            "title": clean(h3.get_text(" ")) if h3 else "",
            "price": money(span.get_text()) if span else None,
            "location": locs[0] if locs else "",
            "county": locs[1] if len(locs) > 1 else "",
            "summary": clean(summ.get_text(" ")) if summ else "",
        })
    return [c for c in out if c["id"]]


def tidy_location(loc: str, county: str) -> str:
    """'Not Disclosed, MA' + 'Middlesex County' -> 'Middlesex County, MA'."""
    loc = clean(loc)
    parts = [p.strip() for p in loc.split(",")]
    if parts and parts[0].lower() in ("not disclosed", "confidential", "relocatable", ""):
        rest = ", ".join(p for p in parts[1:] if p)
        if county and county.lower() not in ("not disclosed", "confidential"):
            return f"{county}, {rest}" if rest else county
        return rest
    return loc


def card_row(card: dict) -> dict:
    return {
        "source": "BusinessBroker.net", "kind": "listing", "url": card["url"], "title": card["title"],
        "asking_price": card.get("price"), "cash_flow": card.get("cash_flow"), "ebitda": None,
        "revenue": card.get("revenue"), "location": tidy_location(card.get("location", ""), card.get("county", "")),
        "category": "", "page": 0, "card_text": (card.get("summary") or "")[:400], "status": "for_sale",
    }


def parse_detail(html: str, url: str, card: dict | None) -> dict | None:
    """Return a row, or None when the page is the home page (listing removed)."""
    soup = BeautifulSoup(html, "lxml")
    canon = soup.find("link", rel="canonical")
    if canon and canon.get("href", "").rstrip("/") in (SITE, SITE.replace("https", "http")):
        return None
    price_el = soup.find(id="lblPrice2")
    if not price_el and not soup.find(class_="quickFacts"):
        return None

    def val(i):
        el = soup.find(id=i)
        return money(el.get_text()) if el else None

    title_tag = clean(soup.title.get_text()) if soup.title else ""
    m = re.match(r"(.*?)\s+-\s+Business for Sale in\s+(.*)$", title_tag)
    title = clean(m.group(1)) if m else ""
    loc_from_title = clean(m.group(2)) if m else ""
    if card and card.get("title"):
        title = card["title"]
    if not title:
        h1 = soup.find("h1")
        title = clean(h1.get_text(" ")) if h1 else ""
    if not title:
        return None

    crumbs = [clean(x.get_text(" ")) for x in soup.select("#breadcrumbs li [property=name]")]
    category = crumbs[2] if len(crumbs) >= 4 and crumbs[1].lower() == "industries" else ""

    if card:
        location = tidy_location(card.get("location", ""), card.get("county", ""))
        teaser = card.get("summary", "")
    else:
        location = tidy_location(loc_from_title, "")
        teaser = ""
    if not teaser:
        txt = clean(soup.get_text(" "))
        k = txt.find("Business Overview:")
        if k >= 0:
            teaser = txt[k + 18:k + 418].strip()

    cf = val("lblycflow") or (card or {}).get("cash_flow")
    return {
        "source": "BusinessBroker.net",
        "kind": "listing",
        "url": url,
        "title": title,
        "asking_price": val("lblPrice2") or (card or {}).get("price"),
        "cash_flow": cf,
        "ebitda": None,
        "revenue": val("lblyrevenue2") or (card or {}).get("revenue"),
        "location": location,
        "category": category,
        "page": 0,
        "card_text": teaser[:400],
        "status": "for_sale",
    }


# ---------------------------------------------------------------- cache / output

def load_cache(path: str) -> dict[str, dict]:
    if not path or not os.path.exists(path):
        return {}
    try:
        blob = json.load(open(path, encoding="utf-8"))
        fields, base = blob.get("fields", []), (blob.get("meta") or {}).get("base") or PREFIX
        out = {}
        for r in blob.get("rows", []):
            rec = dict(zip(fields, r))
            url = base + (rec.get("path") or "")
            i = lid(url)
            if not i:
                continue
            out[i] = {
                "source": "BusinessBroker.net", "kind": "listing", "url": url,
                "title": rec.get("title") or "", "asking_price": rec.get("price"),
                "cash_flow": rec.get("cash_flow"), "ebitda": rec.get("ebitda"),
                "revenue": rec.get("revenue"), "location": rec.get("location") or "",
                "category": rec.get("category") or "", "page": 0,
                "card_text": rec.get("teaser") or "", "status": rec.get("status") or "for_sale",
            }
        return out
    except Exception:
        return {}


def write_outputs(out_dir: str, rows: dict[str, dict], summary: dict) -> None:
    ordered = [rows[k] for k in sorted(rows, key=int, reverse=True)]  # newest listing number first
    for i, r in enumerate(ordered, 1):
        r["page"] = i
    summary.update({
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "listings": len(ordered),
        "with_price": sum(1 for r in ordered if r["asking_price"]),
        "with_cash_flow": sum(1 for r in ordered if r["cash_flow"]),
        "with_category": sum(1 for r in ordered if r["category"]),
    })
    with open(os.path.join(out_dir, "listings.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(ordered)
    with open(os.path.join(out_dir, "run.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)


def step_summary(s: dict) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write("## BusinessBroker.net sweep\n\n")
        f.write(f"- Blocked: **{s.get('blocked')}** {s.get('block_reason') or ''}\n")
        f.write(f"- Archive days scanned: **{s.get('days_scanned')}**, listing numbers found: {s.get('ids_found')} "
                f"(new: {s.get('new')}), listing pages opened: **{s.get('details_fetched')}**, "
                f"removed listings dropped: {s.get('removed')}\n")
        f.write(f"- Published: **{s.get('listings', 0)}** (price: {s.get('with_price', 0)}, "
                f"cash flow: {s.get('with_cash_flow', 0)}, industry: {s.get('with_category', 0)})\n")


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=4, help="archive days scanned on an incremental run")
    ap.add_argument("--discover", type=int, default=0, help="archive days scanned for unknown listings only")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--full-days", type=int, default=400)
    ap.add_argument("--refresh", type=int, default=200, help="cached listings re-checked per incremental run")
    ap.add_argument("--limit", type=int, default=0, help="max listing pages to open (quick test); 0 = no cap")
    ap.add_argument("--cache", default=os.path.join("docs", "data", "bbn.json"))
    ap.add_argument("--delay", type=float, default=1.3)
    ap.add_argument("--out", default="out_bbn")
    ap.add_argument("--checkpoint-every", type=int, default=0)
    ap.add_argument("--checkpoint-cmd", default="")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    cached = {} if args.full else load_cache(args.cache)
    is_full = args.full or not cached
    days = args.full_days if is_full else max(args.days, args.discover)
    s = {"started_utc": datetime.now(timezone.utc).isoformat(), "blocked": False, "block_reason": "",
         "full": is_full, "cached_loaded": len(cached), "site_total": None, "errors": []}
    session = http.Session()

    # 1. Archive pages: collect cards by listing number.
    cards: dict[str, dict] = {}
    today = date.today()
    bad_days = 0
    for d in range(days):
        day = (today - timedelta(days=d)).strftime("%Y%m%d")
        st, html = fetch(session, f"{SITE}/most-recent/{day}-businesses-for-sale.aspx")
        if is_blocked(st, html) or st != 200:
            bad_days += 1
            if len(s["errors"]) < 10:
                s["errors"].append({"day": day, "status": st, "head": (html or "")[:160]})
            print(f"!! archive {day}: HTTP {st}", flush=True)
            if bad_days >= 5 and not cards:
                s["blocked"], s["block_reason"] = True, f"archive pages HTTP {st}"
                break
            continue
        got = parse_archive(html)
        for c in got:
            cards.setdefault(c["id"], c)
        if d % 25 == 0:
            print(f"archive {day}: {len(got)} cards, {len(cards)} listing numbers so far", flush=True)
        time.sleep(0.8 + random.uniform(0, 0.5))
    s["days_scanned"] = days
    s["ids_found"] = len(cards)
    if not cards:
        s["blocked"] = True
        s["block_reason"] = s["block_reason"] or "no listings on any archive page"
        json.dump(s, open(os.path.join(args.out, "run.json"), "w"), indent=2)
        step_summary(s)
        print("!! No listings found; published data left unchanged.", flush=True)
        return 1

    # 2. Decide which listing pages to open.
    new_ids = [i for i in cards if i not in cached]
    s["new"] = len(new_ids)
    if is_full:
        to_fetch = sorted(cards, key=int, reverse=True)
    else:
        known = sorted(cached, key=int, reverse=True)
        n = min(args.refresh, len(known))
        start = (int(time.time() // 21600) * n) % len(known) if n else 0
        refresh = (known[start:] + known[:start])[:n] if n else []
        to_fetch = sorted(set(new_ids) | set(refresh), key=int, reverse=True)
    if args.limit:
        to_fetch = to_fetch[: args.limit]
    print(f"cards={len(cards)} cached={len(cached)} new={len(new_ids)} opening={len(to_fetch)} full={is_full}",
          flush=True)

    rows: dict[str, dict] = {} if is_full else dict(cached)
    removed = fetched = consecutive_bad = 0
    removed_ids: set[str] = set()
    for k in to_fetch:
        card = cards.get(k)
        url = card["url"] if card else (cached.get(k) or {}).get("url", "")
        if not url:
            continue
        if fetched:
            time.sleep(args.delay + random.uniform(0, 0.6))
        st, html = fetch(session, url)
        fetched += 1
        if is_blocked(st, html) or st not in (200, 404):
            consecutive_bad += 1
            if len(s["errors"]) < 20:
                s["errors"].append({"url": url, "status": st, "head": (html or "")[:160]})
            print(f"[{fetched}/{len(to_fetch)}] HTTP {st} {url}", flush=True)
            if card and k not in rows:
                rows[k] = card_row(card)  # keep the card's figures; industry fills in on a later refresh
            if consecutive_bad >= 8:
                s["blocked"], s["block_reason"] = True, f"listing pages HTTP {st} 8 times in a row"
                print("!! Stopping: " + s["block_reason"], flush=True)
                break
            continue
        consecutive_bad = 0
        row = parse_detail(html, url, card) if st == 200 else None
        if row is None:
            removed += 1
            removed_ids.add(k)
            rows.pop(k, None)
            print(f"[{fetched}/{len(to_fetch)}] removed {url[len(PREFIX):][:70]}", flush=True)
        else:
            rows[k] = row
            print(f"[{fetched}/{len(to_fetch)}] price={str(row['asking_price']):>9} cf={str(row['cash_flow']):>8} "
                  f"| {row['location'][:26]:26} | {row['title'][:45]}", flush=True)
        if args.checkpoint_every and fetched % args.checkpoint_every == 0 and rows:
            write_outputs(args.out, rows, s)
            if args.checkpoint_cmd:
                print(f"-- checkpoint at {fetched} pages ({len(rows)} rows)", flush=True)
                subprocess.run(args.checkpoint_cmd, shell=True)

    # Listings seen on archive pages whose own page wasn't opened (limit or early stop): use the card.
    for k, c in cards.items():
        if k not in rows and k not in removed_ids:
            rows[k] = card_row(c)
    s.update({"details_fetched": fetched, "removed": removed})
    if is_full and not cached and len(rows) < MIN_FIRST_CRAWL:
        json.dump(s, open(os.path.join(args.out, "run.json"), "w"), indent=2)
        step_summary(s)
        print("!! First crawl got almost nothing; not publishing.", flush=True)
        return 1
    write_outputs(args.out, rows, s)
    step_summary(s)
    print(json.dumps({k: v for k, v in s.items() if k != "errors"}, indent=2))
    return 1 if s["blocked"] else 0


if __name__ == "__main__":
    sys.exit(main())
