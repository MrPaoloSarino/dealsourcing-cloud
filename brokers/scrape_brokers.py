"""Single-brokerage sites (added 2026-12-27): V-AID Group, IBEX, Synergy and Viking Mergers. Plain HTTP, no browser.

    python brokers/scrape_brokers.py vaid|ibex|synergy|viking [--max-details 120]

Tested from GitHub Actions on 2026-12-27: HTTP 200 on all four, no bot block. robots.txt:
  V-AID, Viking: everything allowed. IBEX: everything allowed, crawl-delay 10 (kept).
  Synergy: "?_..." filter links are off limits, so the next pages are asked for the way the site's own
  "Load more" button does it (a POST to /businesses-for-sale/), never through those links.

What each list gives:
  vaid     /business-for-sale/?wpv_view_count=N&wpv_paged=P, 10 cards a page: price, cash flow, industry, location
  synergy  20 cards a page: price, revenue, net cash flow, industry, location, short text. Deals outside the US are left out
           and so are sold ones: on 2026-12-27 its list of 361 held 219 sold, 26 under contract and 81 open US deals
  viking   all cards on one page: price ("Market Price" = not given), revenue, cash flow or EBITDA, industry, location
  ibex     /buybusines/ (one "s") has the current deals; /buybusiness/ is an abandoned 2022 list and is not read.
           Cards have no figures, so each deal's page is opened: when it is new, then about once a week.
IBEX's "Adjusted EBITDA" goes into cash_flow, not ebitda: its older pages show the same number as "Cash Flow", so the
owner's pay is probably still in it. The screen then takes a manager's salary off, which is the careful reading.

A deal's page is opened once for its full description (the buy-box word matching reads it).
Blocked = keep what we have, change nothing. Writes out_<site>/listings.csv + run.json for bfs/publish.py.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import sys
import time
import zlib
from datetime import datetime, timezone

from bs4 import BeautifulSoup

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", d) for d in ("bfs", "link")]
from scrape_link import BLOCK_MARKERS, HEADERS, IMPERSONATE, STATES, http, state_in  # noqa: E402
from publish import stage_from_title  # noqa: E402
from text_store import load_texts  # noqa: E402

FIELDS = ["source", "kind", "url", "title", "asking_price", "cash_flow", "ebitda", "revenue", "location", "category",
          "page", "card_text", "status", "broker", "full_text"]
SITES = {
    "vaid": dict(name="V-AID", base="https://v-aidgroup.com/listing/", list="https://v-aidgroup.com/business-for-sale/", pause=3),
    "ibex": dict(name="IBEX", base="https://www.ibexbeyond.com/buybusines/", list="https://www.ibexbeyond.com/buybusines/", pause=10),
    "synergy": dict(name="Synergy", base="https://synergybb.com/listings/", list="https://synergybb.com/businesses-for-sale/", pause=3),
    "viking": dict(name="Viking", base="https://www.vikingmergers.com/listing/", list="https://www.vikingmergers.com/businesses-for-sale/", pause=3),
}
BLOCK_ALERT_DAYS = 14
MAX_PAGES = 60
AREAS = {"tampa": "FL", "orlando": "FL", "miami": "FL", "jacksonville": "FL", "atlanta": "GA", "savannah": "GA", "charlotte": "NC", "raleigh": "NC",
         "asheville": "NC", "triad": "NC", "charleston, sc": "SC", "greenville, sc": "SC", "nashville": "TN", "knoxville": "TN", "chattanooga": "TN",
         "new orleans": "LA", "baton rouge": "LA", "nyc": "NY", "austin": "TX", "dfw": "TX"}
WIDE = re.compile(r"(?i)\b(southeast|southwest|northeast|northwest|midwest|mid-atlantic|new england|carolinas|gulf coast|united states|usa|u\.s\.|nationwide|remote|relocatable)\b")
ABROAD = re.compile(r"(?i)\b(latin america|south america|central america|europe|africa|asia|middle east|caribbean|canada|australia|(?<!new )mexico)\b")
GONE = [(re.compile(r"(?i)\b(under contract|sale pending|pending|under loi|in escrow|finalizing)\b"), "under_contract"), (re.compile(r"(?i)\bsold\b"), "sold")]


class Blocked(Exception):
    pass


def log(m: str) -> None:
    print(f"[{datetime.now(timezone.utc):%H:%M:%S}] {m}", flush=True)


def clean(s) -> str:
    return " ".join(str(s or "").replace("\u00a0", " ").split())


def money(s: str) -> str:
    """'$ 1,854,147.00' -> '1854147'. Words ('Market Price') -> ''."""
    m = re.search(r"\$\s*([\d,]+(?:\.\d+)?)\s*(m(?:illion)?\b|k\b)?", s or "", re.I)
    if not m or not m.group(1).strip(","):
        return ""
    n = float(m.group(1).replace(",", "")) * {"m": 1e6, "k": 1e3}.get((m.group(2) or "")[:1].lower(), 1)
    return str(int(round(n))) if n > 0 else ""


def place(where: str, title: str = "") -> str:
    """Ends with the state code when one can be read, so publish.py finds it. Never guesses for a region of several states."""
    where = re.sub(r"\s*[.,]\s*([A-Z]{2})$", r", \1", clean(where))
    tail = where.split(",")[-1].strip()
    if tail.lower() in STATES or ("," in where and tail in STATES.values()):
        return where                             # "Denton County, Texas" and "Houston, TX" are fine as they are
    codes = {c for c in re.findall(r"\b[A-Z]{2}\b", where) if c in STATES.values()}
    if len(codes) == 1:                          # "Coastal SC Region"
        return f"{where}, {codes.pop()}"
    low = where.lower()
    names = {STATES[n] for n in STATES if re.search(rf"\b{re.escape(n)}\b", low.replace("west virginia", "") if n == "virginia" else low)}
    if len(names) > 1:                           # "Texas and Oklahoma": leave it, the text still says both
        return where
    code = next(iter(names), "") or next((c for a, c in AREAS.items() if re.search(rf"\b{re.escape(a)}\b", low)), "")
    if not code and not WIDE.search(where):
        code = state_in(where) or state_in(title)
    if not code:
        return where
    return f"{where}, {code}" if where else code


def slug(url: str, base: str) -> str:
    """The listing's link without a slash at the end: the form inquiries are saved in."""
    s = re.sub(r"^https?://(www\.)?[^/]+", "", url).split("?")[0].strip("/").split("/")[-1].lower()
    return base + s


def stage(text: str) -> str:
    return next((v for rx, v in GONE if rx.search(text or "")), "")


def row(site: str, url: str, title: str, **k) -> dict:
    out = {f: "" for f in FIELDS}
    out.update(source=SITES[site]["name"], kind="listing", url=slug(url, SITES[site]["base"]), title=clean(title), **k)
    return out


# ---------------------------------------------------------------- cards
def cards_vaid(html: str) -> list[dict]:
    out, seen = [], set()
    soup = BeautifulSoup(html, "lxml")
    for img in soup.select("div.status-holder"):
        a = img.select_one('a[href*="/listing/"]')
        box = img
        while a and box and not (box.select_one(".price-value") and box.select_one(".description-name")):
            box = box.parent
        if not a or box is None or a["href"] in seen:
            continue
        seen.add(a["href"])
        title = next((clean(x.get_text(" ")) for x in box.select('a[href*="/listing/"]') if clean(x.get_text(" ")) and "more information" not in x.get_text().lower()), "")
        val = {}
        for d in box.select(".description-name"):
            v = d.select_one(".description-value")
            if v:
                val[clean(d.get_text(" ").split(":")[0]).upper()] = clean(v.get_text(" "))
        if not title:
            continue
        out.append(row("vaid", a["href"], title, asking_price=money(clean(box.select_one(".price-value").get_text())), cash_flow=money(val.get("CASH FLOW", "")),
                       location=place(val.get("LOCATION", ""), title), category=val.get("INDUSTRY", ""),
                       status=stage(" ".join(clean(x.get_text(" ")) for x in img.select(".status-top-left")))))
    return out


def cards_synergy(html: str) -> list[dict]:
    out = []
    for c in BeautifulSoup(html, "lxml").select("div.sale-list-item"):
        a = c.select_one("a.sale-list-item-title")
        if not a:
            continue
        val = {}
        for s in c.select("h5 span"):
            k, _, v = clean(s.get_text(" ")).partition(":")
            val[k.lower()] = v
        loc = clean(c.select_one("h6").get_text(" ")) if c.select_one("h6") else ""
        if ABROAD.search(loc):
            continue
        title, price, text = clean(a.get_text(" ")), c.select_one(".sale-list-item-price"), c.select_one(".sale-list-item-content-dsec")
        out.append(row("synergy", a["href"], title, asking_price=money(clean(price.get_text()) if price else ""), revenue=money(val.get("annual revenue", "")),
                       cash_flow=money(val.get("net cash flow", "")), location=place(loc, title), category=" / ".join(clean(x.get_text()) for x in c.select(".sale-list-category a")),
                       card_text=clean(text.get_text(" ")) if text else "", status=stage(clean(price.get_text()) if price else "")))
    return out


def cards_viking(html: str) -> list[dict]:
    out, seen = [], set()
    for c in BeautifulSoup(html, "lxml").select("div.jet-listing-grid__item"):
        a, h = c.select_one('a[href*="/listing/"]'), c.select_one("h3")
        if not a or not h or a["href"] in seen:
            continue
        seen.add(a["href"])
        t = [clean(x) for x in c.stripped_strings if clean(x)]
        val = {t[i].rstrip(":").lower(): t[i + 1] for i in range(len(t) - 1) if t[i].endswith(":") and not t[i + 1].endswith(":")}
        title = clean(h.get_text(" "))
        kind = t[1] if len(t) > 1 and not t[1].endswith(":") else ""
        out.append(row("viking", a["href"], title, asking_price=money(val.get("price", "")), revenue=money(val.get("revenues", val.get("revenue", ""))),
                       cash_flow=money(val.get("cash flow", "")), ebitda=money(val.get("ebitda", "")), location=place(val.get("location", ""), title), category=kind.replace(", ", " / ")))
    return out


def cards_ibex(html: str) -> list[dict]:
    out, seen = [], set()
    for c in BeautifulSoup(html, "lxml").select("div.es-listing div.properties, div.properties.type-properties"):
        a = c.select_one('h2 a[href*="/buybusines/"]')
        if not a or a["href"] in seen:
            continue
        seen.add(a["href"])
        title, text = clean(a.get_text(" ")), c.select_one(".es-property-excerpt")
        out.append(row("ibex", a["href"], title, location=place("", title), card_text=clean(text.get_text(" ")) if text else "", status=stage(title)))
    return out


# ---------------------------------------------------------------- a deal's own page
def body(html: str):
    s = BeautifulSoup(html, "lxml")
    for t in s(["script", "style", "svg", "noscript", "header", "footer", "nav", "form"]):
        t.decompose()
    return s


def between(text: str, start: str, *ends: str) -> str:
    m = re.search(rf"{start}\s*(.+?)(?:{'|'.join(ends)}|$)", text, re.S)
    return clean(m.group(1).replace("|", " ")) if m else ""


def detail(site: str, html: str, r: dict) -> dict:
    t = clean(body(html).get_text(" | ", strip=True))
    if site == "vaid":                           # the footer names other deals ("Franchise sandwich shop"), so stop well before it
        text = between(t, r"DESCRIPTION \|", r"LISTING DETAILS \|", r"For more information on this listing", r"PLEASE FILL OUT", r"CONTACT DEAL OWNER")
        facts = between(t, r"LISTING DETAILS \|", r"CONTACT DEAL OWNER", r"© Copyright")
        fact = lambda k: between(facts, rf"\b{k}:", r"\s[A-Z][A-Za-z/&. -]{2,25}:", r"SUMMARY", r"OPERATION", r"LOCATION", r"For more information", r"PLEASE FILL OUT")
        r["revenue"] = money(fact("Total Sales"))
        text += " This is an existing franchise business." if fact("Franchise").lower().startswith("yes") else ""
        text += " Relocatable or home-based." if fact("Relocatable/Home-based").lower().startswith("yes") else ""
        text += f" Terms: {fact('Financing/Terms')[:200]}" if fact("Financing/Terms") else ""
    elif site == "viking":
        text = between(t, r"Overview: \|", r"Interested In This Business", r"Your Listing Advisor")
    elif site == "synergy":
        text = between(t, r"to view full details\. \|", r"Listing Broker", r"FILL OUT OUR NDA", r"Listings You May Be")
    else:
        text = between(t, r"\| Description \|(?! Basic facts)", r"Refer to File", r"Listing Price \|", r"This style property")
        val = {k.lower(): v for k, v in re.findall(r"\| ([A-Z][A-Za-z&/ ]{2,28}?) \| : \| ([^|]+)", t.split("This style property")[0])}
        r.update(asking_price=money(val.get("listing price", "")), revenue=money(val.get("gross revenue", "")),
                 cash_flow=money(val.get("adjusted ebitda", "") or val.get("cash flow", "")),
                 category=clean(val.get("industry", "")) or clean(val.get("primary business type", "")))
        code = clean(val.get("state", "")).upper()
        if code in STATES.values() and not re.search(r",\s*[A-Z]{2}$|^[A-Z][a-z]", r["location"]):
            r["location"] = code
    if len(text) > 60:
        r["full_text"] = text
        r["card_text"] = r["card_text"] if len(r["card_text"]) > 120 else text[:240]
    return r


# ---------------------------------------------------------------- crawling
class Web:
    def __init__(self, pause: float):
        self.s, self.pause, self.n = http.Session(), pause, 0

    def get(self, url: str, **post) -> str:
        if self.n:
            time.sleep(self.pause + random.uniform(0, 1.5))
        self.n += 1
        call = lambda: (self.s.post if post else self.s.get)(url, headers=HEADERS, timeout=45, **IMPERSONATE, **post)
        try:
            r = call()
        except Exception as e:                   # network hiccup: one retry
            log(f"  {type(e).__name__}, trying once more")
            time.sleep(8)
            r = call()
        if r.status_code in (403, 429, 503) or any(m in (r.text or "")[:6000].lower() for m in BLOCK_MARKERS if m != "challenge-platform"):
            raise Blocked(f"HTTP {r.status_code} on {url}")
        return r.text if r.status_code == 200 else ""


def crawl_list(site: str, web: Web, run: dict) -> dict[str, dict]:
    """Every card, by link. run['complete'] says whether the whole list was read."""
    url, found = SITES[site]["list"], {}
    parse = globals()[f"cards_{site}"]

    def take(html, page):
        cards = parse(html)
        new = [c for c in cards if c["url"] not in found]
        for c in new:
            found[c["url"]] = {**c, "page": page}
        run["pages"].append({"page": page, "cards": len(cards), "new": len(new)})
        log(f"page {page}: {len(cards)} deals, {len(new)} new (total {len(found)})")
        return new

    html = web.get(url)
    take(html, 1)
    if site == "viking":
        run["complete"] = bool(found)
    elif site == "vaid":
        ids = re.search(r"wpv_view_count=(\d+)", html)
        last = max([int(x) for x in re.findall(r"wpv_paged=(\d+)", html)] or [1])
        got = 1
        for p in range(2, min(last, MAX_PAGES) + 1):
            got += bool(take(web.get(f"{url}?wpv_view_count={ids.group(1)}&wpv_paged={p}"), p))
        run["complete"] = got == last
    elif site == "synergy":
        m = re.search(r"of ([\d,]+) businesses", html)
        total = int(m.group(1).replace(",", "")) if m else 0
        read, last = 20, -(-total // 20)
        for p in range(2, min(last, MAX_PAGES) + 1):
            ask = {"action": "facetwp_refresh", "data": {"facets": {}, "frozen_facets": {}, "http_params": {"get": [], "uri": "businesses-for-sale", "url_vars": []},
                                                         "template": "wp", "extras": {"sort": "default"}, "soft_refresh": 1, "is_bfcache": 1, "first_load": 0, "paged": p}}
            try:
                part = json.loads(web.get(url, json=ask) or "{}").get("template", "")
            except ValueError:
                part = ""
            n = part.count("sale-list-item-title")
            read += n
            take(part, p)
            if not n:
                break
        run["site_total_with_abroad"] = total
        run["complete"] = bool(total) and read >= .97 * total
    else:
        for p in range(2, MAX_PAGES + 1):
            page = web.get(f"{url}page/{p}/")
            if not page or not take(page, p):
                break
        run["complete"] = bool(found)
    return found


def old_rows(site: str) -> tuple[dict, dict]:
    """What the deal screen already has, by link."""
    try:
        d = json.load(open(os.path.join("docs", "data", f"{site}.json"), encoding="utf-8"))
        return {SITES[site]["base"] + r[0]: dict(zip(d["fields"], r)) for r in d["rows"]}, d.get("meta", {})
    except (OSError, ValueError):
        return {}, {}


def save(site: str, found: dict, run: dict) -> None:
    out = f"out_{site}"
    os.makedirs(out, exist_ok=True)
    if found:
        with open(os.path.join(out, "listings.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(found.values())
    json.dump(run, open(os.path.join(out, "run.json"), "w", encoding="utf-8"), indent=1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("site", choices=SITES)
    ap.add_argument("--max-details", type=int, default=120, help="deal pages to open in one run")
    ap.add_argument("--min-hours", type=float, default=0, help="do nothing if the site was read less than this many hours ago")
    a = ap.parse_args()
    site, cfg = a.site, SITES[a.site]
    run = {"started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "pages": [], "site_total": None, "blocked": False, "full": False, "complete": False}
    old, meta = old_rows(site)
    if a.min_hours and meta.get("updated_utc"):
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(meta["updated_utc"])).total_seconds() / 3600
        if age < a.min_hours:
            log(f"{cfg['name']}: read {age:.1f} hours ago, nothing to do")
            return 0
    texts = load_texts(site, os.path.join("docs", "data", "text"))
    web, found, opened = Web(cfg["pause"]), {}, 0
    try:
        found = crawl_list(site, web, run)
        # Sold deals stay on some lists for years (two thirds of Synergy's). Kept only to turn one we already show into "sold".
        for r in found.values():
            r["status"] = r["status"] or stage_from_title(r["title"])
        sold = [u for u, r in found.items() if r["status"] == "sold"]
        run["sold_on_site"] = len(sold)
        for u in sold:
            if u not in old:
                del found[u]
        today = datetime.now(timezone.utc).weekday()
        path = lambda u: u.replace(cfg["base"], "")
        for u, r in found.items():               # what only the deal's own page says: keep what was read before
            if u in old:
                o = old[u]
                r["card_text"] = o["teaser"] or r["card_text"]
                if site == "vaid":
                    r["revenue"] = o["revenue"] or ""
                if site == "ibex":
                    r.update(asking_price=o["price"] or "", revenue=o["revenue"] or "", cash_flow=o["cash_flow"] or "", category=o["category"] or "",
                             location=o["location"] or r["location"])
        want = [u for u in found if found[u]["status"] != "sold" and (u not in old or path(u) not in texts)]
        if site == "ibex":
            want += [u for u in found if u not in want and found[u]["status"] != "sold" and zlib.crc32(u.encode()) % 7 == today]
        for u in want[:a.max_details]:
            html = web.get(u + "/")
            if html:
                detail(site, html, found[u])
                opened += 1
        log(f"opened {opened} deal pages, {max(0, len(want) - a.max_details)} left for the next run")
    except Blocked as e:
        run.update(blocked=True, blocked_reason=str(e))
        log(f"BLOCKED: {e}")
    if site == "ibex":                           # never publish an IBEX deal whose figures were not read yet
        found = {u: r for u, r in found.items() if u in old or r["full_text"] or r["cash_flow"] or r["revenue"]}
    run.update(finished_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"), listings=len(found), details=opened, site_total=sum(r["status"] != "sold" for r in found.values()) if run["complete"] else None)
    run["full"] = bool(found) and run["complete"] and not run["blocked"]
    save(site, found, run)
    have = lambda k: sum(1 for r in found.values() if r[k])
    states = sum(1 for r in found.values() if re.search(r"(, |^)[A-Z]{2}$", r["location"]) or r["location"].lower() in STATES)
    log(f"{cfg['name']}: {len(found)} deals, price {have('asking_price')}, cash flow {have('cash_flow')}, EBITDA {have('ebitda')}, revenue {have('revenue')}, state {states}, text {have('full_text')}, full={run['full']}")
    if found:
        return 0
    if run["blocked"]:
        try:
            days = (datetime.now(timezone.utc) - datetime.fromisoformat(meta["updated_utc"])).days
        except (KeyError, ValueError):
            days = BLOCK_ALERT_DAYS              # blocked before anything was ever published
        if days >= BLOCK_ALERT_DAYS:
            print(f"::error::{cfg['name']} has blocked us for {days} days. Time to decide whether to remove it.")
            return 1
        print(f"::warning::{cfg['name']} blocked this run; the deal screen keeps the last listings.")
        return 0
    print(f"::error::{cfg['name']} returned no deals (the page layout may have changed).")
    return 1


if __name__ == "__main__":
    sys.exit(main())
