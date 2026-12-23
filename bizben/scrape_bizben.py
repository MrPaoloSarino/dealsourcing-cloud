"""BizBen (bizben.com) marketplace scraper — plain HTTP, no browser.

robots.txt allows all /business-for-sale/ pages (only disallows /dashboard, /draft,
/cim-management, /*?offset=, /*?orderby=, and legacy PHP endpoints; these paths use none).

Pages are Next.js server-rendered and embed the full structured listing records as JSON
in `self.__next_f.push([1,"..."])` under `categoryPageResult.results[]` (40 listings/page):
  entityId (#POST#<id>), urlPath, title, askingPrice, hideAskingPrice, cashFlow, revenue,
  city, county, state, remote, businessCategory, businessTypes[], description, shortProfile,
  postingType, status, businessStatus, createdAt, updatedAt.

How it walks the site:
  1. Reads /business-for-sale/sitemap-active.xml for the active site_total count.
  2. Walks all 51 US state pages (/business-for-sale/<state>-state-<abbr>, then ?page=2..N;
     note ?page=1 duplicates page 0, while ?page=2 is page index 1). ~162 pages total (~8 min).
  3. Filters out non-business ads (wanted, commercialForLease, commercialForSale) and maps
     businessStatus ("Available", "In Contract", "Sold") into Deal Screen's `status` field.
  4. Deduplicates by BizBen post ID and sorts newest-updated first across all states so
     "Newest first" in the deal screen surfaces fresh deals nationwide.

Writes the standard CSV + run.json for bfs/publish.py:
    out_bizben/listings.csv, out_bizben/run.json
Usage:
    python bizben/scrape_bizben.py                    # full nationwide crawl (~162 pages, ~8 min)
    python bizben/scrape_bizben.py --states 2         # quick test: first 2 states only
    python bizben/scrape_bizben.py --states 1 --max-pages 2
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

try:
    from curl_cffi import requests as http
    IMPERSONATE = {"impersonate": "chrome"}
except ImportError:  # pragma: no cover
    import requests as http
    IMPERSONATE = {}

BASE = "https://www.bizben.com/business-for-sale/"
SITEMAP = BASE + "sitemap-active.xml"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
BLOCK_MARKERS = ("just a moment", "cf-chl", "challenge-platform", "checking your browser",
                 "attention required", "access denied", "aws waf")
FIELDS = ["source", "kind", "url", "title", "asking_price", "cash_flow", "ebitda", "revenue",
          "location", "category", "page", "card_text", "status", "full_text"]

SKIP_POSTING_TYPES = {"wanted", "commercialForLease", "commercialForSale"}
POST_ID_RE = re.compile(r"(?:#POST#|-)(\d{4,10})/?$")
NEXT_F_NEEDLE = 'self.__next_f.push([1,"'

# Ordered by inventory size (largest states first) so mid-crawl checkpoints publish the bulk early.
STATES: list[tuple[str, str, str]] = [
    ("california", "ca", "California"),
    ("florida", "fl", "Florida"),
    ("texas", "tx", "Texas"),
    ("new-york", "ny", "New York"),
    ("new-jersey", "nj", "New Jersey"),
    ("illinois", "il", "Illinois"),
    ("michigan", "mi", "Michigan"),
    ("georgia", "ga", "Georgia"),
    ("nevada", "nv", "Nevada"),
    ("colorado", "co", "Colorado"),
    ("virginia", "va", "Virginia"),
    ("north-carolina", "nc", "North Carolina"),
    ("arizona", "az", "Arizona"),
    ("massachusetts", "ma", "Massachusetts"),
    ("ohio", "oh", "Ohio"),
    ("pennsylvania", "pa", "Pennsylvania"),
    ("washington", "wa", "Washington"),
    ("tennessee", "tn", "Tennessee"),
    ("maryland", "md", "Maryland"),
    ("minnesota", "mn", "Minnesota"),
    ("indiana", "in", "Indiana"),
    ("missouri", "mo", "Missouri"),
    ("wisconsin", "wi", "Wisconsin"),
    ("south-carolina", "sc", "South Carolina"),
    ("oregon", "or", "Oregon"),
    ("utah", "ut", "Utah"),
    ("connecticut", "ct", "Connecticut"),
    ("alabama", "al", "Alabama"),
    ("louisiana", "la", "Louisiana"),
    ("kentucky", "ky", "Kentucky"),
    ("oklahoma", "ok", "Oklahoma"),
    ("iowa", "ia", "Iowa"),
    ("kansas", "ks", "Kansas"),
    ("arkansas", "ar", "Arkansas"),
    ("idaho", "id", "Idaho"),
    ("new-mexico", "nm", "New Mexico"),
    ("nebraska", "ne", "Nebraska"),
    ("mississippi", "ms", "Mississippi"),
    ("new-hampshire", "nh", "New Hampshire"),
    ("hawaii", "hi", "Hawaii"),
    ("maine", "me", "Maine"),
    ("montana", "mt", "Montana"),
    ("delaware", "de", "Delaware"),
    ("rhode-island", "ri", "Rhode Island"),
    ("west-virginia", "wv", "West Virginia"),
    ("south-dakota", "sd", "South Dakota"),
    ("north-dakota", "nd", "North Dakota"),
    ("district-of-columbia", "dc", "District of Columbia"),
    ("alaska", "ak", "Alaska"),
    ("vermont", "vt", "Vermont"),
    ("wyoming", "wy", "Wyoming"),
]

BLOCK_ALERT_DAYS = 14


def is_blocked(status: int, html: str) -> bool:
    if status in (403, 429, 503):
        return True
    low = (html or "")[:6000].lower()
    return any(m in low for m in BLOCK_MARKERS)


def fetch(session, url: str) -> tuple[int, str]:
    for attempt in range(3):
        try:
            r = session.get(url, headers=HEADERS, timeout=25, allow_redirects=True, **IMPERSONATE)
            if r.status_code in (500, 502, 504) and attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            return r.status_code, r.text
        except Exception as e:
            if attempt == 2:
                print(f"  ! fetch error {url}: {e}", flush=True)
                return 0, ""
            time.sleep(3 * (attempt + 1))
    return 0, ""


def extract_next_f(html: str) -> str:
    """Decode all Next.js RSC flight string chunks (`self.__next_f.push([1,"..."])`)."""
    out: list[str] = []
    pos = 0
    dec = json.JSONDecoder()
    while True:
        i = html.find(NEXT_F_NEEDLE, pos)
        if i == -1:
            break
        j = i + len(NEXT_F_NEEDLE)
        try:
            s, end = dec.raw_decode(html, j - 1)
            if isinstance(s, str):
                out.append(s)
            pos = end
        except Exception:
            pos = j + 1
    return "".join(out)


def fix_text(v):
    """Ads sometimes contain half an emoji (a cut-off character), which can't be saved to a file: replace it."""
    if isinstance(v, str):
        return v.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    if isinstance(v, list):
        return [fix_text(x) for x in v]
    if isinstance(v, dict):
        return {k: fix_text(x) for k, x in v.items()}
    return v


def parse_category_page(html: str) -> tuple[list[dict], int | None, int | None]:
    """Return (results, itemCount, pageCount) from a BizBen state search page."""
    nf = extract_next_f(html)
    idx = nf.find('"categoryPageResult":{')
    if idx == -1:
        return [], None, None
    start = nf.find("{", idx)
    try:
        obj, _ = json.JSONDecoder().raw_decode(nf, start)
    except Exception:
        return [], None, None
    if not isinstance(obj, dict):
        return [], None, None
    results = fix_text(obj.get("results") or [])
    item_count = obj.get("itemCount")
    page_count = obj.get("pageCount")
    return results if isinstance(results, list) else [], item_count, page_count


def clean_money(v) -> str:
    if v is None or isinstance(v, bool):
        return ""
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        return ""
    return str(n) if 0 < n <= 5_000_000_000 else ""


def map_stage(item: dict) -> str:
    st = str(item.get("status") or "").strip().lower()
    if st in ("sold", "closed"):
        return "sold"
    bs = str(item.get("businessStatus") or "").strip().lower()
    if not bs or bs in ("available", "active", "for sale", "new"):
        return "for_sale"
    if "contract" in bs or "escrow" in bs or "pending" in bs:
        return "under_contract"
    if "loi" in bs or "offer" in bs:
        return "loi"
    if "sold" in bs or "closed" in bs:
        return "sold"
    if "pause" in bs or "hold" in bs or "off" in bs:
        return "paused"
    return "for_sale"


def _as_str(v) -> str:
    if isinstance(v, list):
        v = next((x for x in v if x and str(x).strip()), "")
    return " ".join(str(v or "").split())


def format_location(item: dict, fallback_state: str) -> str:
    city = _as_str(item.get("city"))
    county = _as_str(item.get("county"))
    state = _as_str(item.get("state")) or fallback_state
    vis = _as_str(item.get("locationVisibility"))
    parts: list[str] = []
    if city and vis != "showCountyState" and vis != "showStateOnly":
        parts.append(city)
    elif county and vis != "showStateOnly":
        parts.append(county if county.lower().endswith("county") else f"{county} County")
    if state:
        parts.append(state)
    loc = ", ".join(parts)
    if item.get("remote"):
        loc = f"{loc} (Remote)" if loc else "Remote"
    return loc


def format_category(item: dict) -> str:
    raw_cat = item.get("businessCategory")
    cats = (
        [_as_str(x) for x in raw_cat if _as_str(x)]
        if isinstance(raw_cat, list)
        else ([_as_str(raw_cat)] if _as_str(raw_cat) else [])
    )
    types = [
        _as_str(t)
        for t in (item.get("businessTypes") or [])
        if _as_str(t)
    ]
    pieces: list[str] = []
    seen_low: set[str] = set()
    for c in cats[:2]:
        if c.lower() not in seen_low:
            pieces.append(c)
            seen_low.add(c.lower())
    for t in types[:2]:
        if t.lower() not in seen_low:
            pieces.append(t)
            seen_low.add(t.lower())
    return " / ".join(pieces)


def listing_id(item: dict) -> str:
    for candidate in (str(item.get("entityId") or ""), str(item.get("urlPath") or "")):
        m = POST_ID_RE.search(candidate)
        if m:
            return m.group(1)
    return str(item.get("urlPath") or "")


def parse_item(item: dict, fallback_state: str, page_label: str) -> tuple[str, dict] | None:
    if not isinstance(item, dict):
        return None
    status_raw = str(item.get("status") or "").strip().lower()
    if status_raw and status_raw not in ("active", "sold"):
        return None
    ptype = str(item.get("postingType") or "").strip()
    if ptype in SKIP_POSTING_TYPES:
        return None
    url_path = str(item.get("urlPath") or "").strip().lstrip("/")
    if not url_path:
        return None
    title = " ".join(str(item.get("title") or "").split())
    if not title:
        return None
    lid = listing_id(item)
    price = "" if item.get("hideAskingPrice") else clean_money(item.get("askingPrice"))
    cf = clean_money(item.get("cashFlow"))
    rev = clean_money(item.get("revenue"))
    desc = " ".join(str(item.get("shortProfile") or item.get("description") or "").split())[:240]
    full = re.sub(r"<[^>]+>", " ", str(item.get("description") or ""))
    try:
        ts = int(item.get("updatedAt") or item.get("createdAt") or 0)
    except (TypeError, ValueError):
        ts = 0

    return lid, {
        "source": "BizBen",
        "kind": "listing",
        "url": BASE + url_path,
        "title": title,
        "asking_price": price,
        "cash_flow": cf,
        "ebitda": "",
        "revenue": rev,
        "location": format_location(item, fallback_state),
        "category": format_category(item),
        "page": page_label,
        "card_text": desc,
        "full_text": " ".join(full.split()),
        "status": map_stage(item),
        "_ts": ts,
        "_ptype": ptype,
        "_bstatus": str(item.get("businessStatus") or ""),
    }


def data_age_days(path: str) -> float | None:
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            updated = json.load(f).get("meta", {}).get("updated_utc")
        if not updated:
            return None
        dt = datetime.fromisoformat(updated.replace("Z", "+00:00"))
        return (datetime.now(timezone.utc) - dt).total_seconds() / 86400
    except Exception:
        return None


def write_outputs(out_dir: str, rows: dict[str, dict], summary: dict, write_csv: bool = True) -> None:
    vals = sorted(rows.values(), key=lambda r: r.get("_ts", 0), reverse=True)
    summary.update({
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "listings": len(vals),
        "with_price": sum(1 for r in vals if r["asking_price"]),
        "with_cash_flow": sum(1 for r in vals if r["cash_flow"]),
        "with_revenue": sum(1 for r in vals if r["revenue"]),
        "with_category": sum(1 for r in vals if r["category"]),
        "by_stage": {s: sum(1 for r in vals if r["status"] == s) for s in sorted({r["status"] for r in vals})},
        "by_posting_type": {t: sum(1 for r in vals if r["_ptype"] == t) for t in sorted({r["_ptype"] for r in vals})},
        "by_business_status": {s: sum(1 for r in vals if r["_bstatus"] == s) for s in sorted({r["_bstatus"] for r in vals})},
    })
    if write_csv and vals:
        with open(os.path.join(out_dir, "listings.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(vals)
    with open(os.path.join(out_dir, "run.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--states", type=int, default=0, help="US states to crawl; 0 = all 51")
    ap.add_argument("--max-pages", type=int, default=0, help="max pages per state; 0 = all")
    ap.add_argument("--delay", type=float, default=2.0, help="base seconds between requests")
    ap.add_argument("--out", default="out_bizben")
    ap.add_argument("--data", default="docs/data/bizben.json", help="published file, for stale-block alert")
    ap.add_argument("--checkpoint-every", type=int, default=0)
    ap.add_argument("--checkpoint-cmd", default="")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    session = http.Session()
    summary = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "pages": [],
        "blocked": False,
        "site_total": None,
        "skipped_non_business": 0,
        "full": args.states == 0 and args.max_pages == 0,
    }
    rows: dict[str, dict] = {}

    # 1. Read sitemap-active.xml for site_total (and early block check).
    st_sm, xml = fetch(session, SITEMAP)
    if st_sm == 200 and not is_blocked(st_sm, xml):
        summary["site_total"] = len(re.findall(r"<loc>", xml))
        print(f"sitemap-active.xml: {summary['site_total']} active URLs", flush=True)
    elif is_blocked(st_sm, xml):
        print(f"!! Sitemap blocked: HTTP {st_sm}", flush=True)
        summary["blocked"] = True
        write_outputs(args.out, rows, summary, write_csv=False)
        age = data_age_days(args.data)
        return 1 if (age is None or age >= BLOCK_ALERT_DAYS) else 0
    else:
        print(f"  ! sitemap-active.xml returned HTTP {st_sm}; continuing with state pages", flush=True)

    states = STATES[: args.states] if args.states else STATES
    fetched = 0

    def pause():
        if args.delay > 0:
            time.sleep(args.delay + random.uniform(0, 1.0))

    for slug, abbr, state_name in states:
        state_path = f"{slug}-state-{abbr}"
        page_cap = args.max_pages if args.max_pages else 120
        n = 1
        while n <= page_cap:
            url = BASE + state_path + (f"?page={n}" if n > 1 else "")
            if fetched > 0:
                pause()
            status, html = fetch(session, url)
            fetched += 1
            blocked = is_blocked(status, html) if html else (status != 200)
            if blocked:
                summary["pages"].append({"page": f"{abbr}:p{n}", "status": status, "blocked": True, "cards": 0, "new": 0})
                print(f"{abbr.upper()} p{n:<3d} HTTP {status} BLOCKED — stopping.", flush=True)
                summary["blocked"] = True
                break

            items, item_count, page_count = parse_category_page(html)
            if page_count is not None:
                effective_cap = min(page_cap, page_count) if page_count > 0 else 0
            else:
                effective_cap = page_cap

            new = 0
            skipped = 0
            for it in items:
                if isinstance(it, dict) and str(it.get("postingType") or "") in SKIP_POSTING_TYPES:
                    skipped += 1
                    continue
                parsed = parse_item(it, state_name, f"{abbr}:p{n}")
                if not parsed:
                    continue
                lid, rec = parsed
                if lid not in rows:
                    rows[lid] = rec
                    new += 1
                else:
                    # Keep the fresher / richer record if seen across pages
                    prev = rows[lid]
                    if rec["_ts"] > prev["_ts"] or (not prev["cash_flow"] and rec["cash_flow"]):
                        rows[lid] = rec
            summary["skipped_non_business"] += skipped
            summary["pages"].append({
                "page": f"{abbr}:p{n}",
                "status": status,
                "blocked": False,
                "cards": len(items),
                "new": new,
                "skipped": skipped,
            })
            print(f"{abbr.upper()} p{n:<3d}/{page_count or '?':<3} HTTP {status} cards={len(items):2d} new={new:2d} skip={skipped} total={len(rows)}", flush=True)

            if not items or (new == 0 and skipped == 0) or n >= effective_cap:
                break

            if args.checkpoint_every and fetched % args.checkpoint_every == 0 and rows:
                write_outputs(args.out, rows, summary, write_csv=True)
                if args.checkpoint_cmd:
                    subprocess.run(args.checkpoint_cmd, shell=True)
            n += 1

        if summary["blocked"]:
            break

    # If sitemap didn't give site_total, fall back to kept listings
    if not summary["site_total"] and summary["full"] and not summary["blocked"]:
        summary["site_total"] = len(rows)

    write_outputs(args.out, rows, summary, write_csv=bool(rows))
    print(json.dumps({k: v for k, v in summary.items() if k != "pages"}, indent=2))

    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a", encoding="utf-8") as f:
            f.write("## BizBen sweep\n\n")
            f.write(f"- Blocked: **{summary['blocked']}**\n")
            f.write(f"- Pages fetched: **{len(summary['pages'])}**\n")
            f.write(f"- Listings kept: **{summary['listings']}** of {summary['site_total']} active "
                    f"(price: {summary['with_price']}, cash flow: {summary['with_cash_flow']}, "
                    f"revenue: {summary['with_revenue']}, category: {summary['with_category']})\n")
            f.write(f"- Skipped non-business ads (wanted/lease/CRE): **{summary['skipped_non_business']}**\n")
            f.write(f"- By deal stage: {summary['by_stage']}\n")
            f.write(f"- By posting type: {summary['by_posting_type']}\n")

    if not rows:
        age = data_age_days(args.data)
        return 1 if (age is None or age >= BLOCK_ALERT_DAYS) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
