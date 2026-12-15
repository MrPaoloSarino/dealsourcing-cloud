"""BusinessesForSale.com (US) cloud scraper — plain HTTP, no browser.

Walks the public search pages:
    https://us.businessesforsale.com/us/search/businesses-for-sale        (page 1)
    https://us.businessesforsale.com/us/search/businesses-for-sale-2      (page 2) ...
(robots.txt only disallows /us/search? with query strings; these paths have none.)

Outputs (in ./out):
    bfs_listings.csv   one row per listing card
    bfs_run.json       run summary: pages fetched, HTTP statuses, blocks, counts
    page1.html         raw HTML of page 1 (for tuning the parser)

Usage:
    python bfs/scrape_bfs.py --pages 5          # quick test
    python bfs/scrape_bfs.py --pages 0          # all pages (stops when a page is empty)
    python bfs/scrape_bfs.py --ranges 1-5,45-110   # only these pages (where new listings appear)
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
from urllib.parse import urljoin

from bs4 import BeautifulSoup

try:  # curl_cffi mimics Chrome's TLS fingerprint; fall back to requests if missing
    from curl_cffi import requests as http
    IMPERSONATE = {"impersonate": "chrome"}
except ImportError:  # pragma: no cover
    import requests as http
    IMPERSONATE = {}

BASE = "https://us.businessesforsale.com"
FIRST_PAGE = f"{BASE}/us/search/businesses-for-sale"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

MONEY = r"\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(m|mm|million|k|thousand)?\b"
LABELS = {
    "asking_price": r"(?:asking\s+price|price)",
    "cash_flow": r"(?:cash\s*flow|sde|seller'?s\s+discretionary\s+earnings)",
    "ebitda": r"ebitda",
    "revenue": r"(?:revenue|sales\s+revenue|turnover|gross\s+revenue)",
}
LOCATION_RX = re.compile(r"Location:\s*(.+?)\s+(?:Details:|Asking|Revenue|Cash Flow|$)", re.I)
TOTAL_RX = re.compile(r"of\s+([0-9][0-9,]*)", re.I)
BLOCK_MARKERS = ("just a moment", "cf-chl", "attention required", "challenge-platform", "access denied")


def parse_ranges(spec: str) -> list[int]:
    """"1-5,45-110" -> [1, 2, 3, 4, 5, 45, ... 110]"""
    pages: list[int] = []
    for part in spec.split(","):
        lo, _, hi = part.strip().partition("-")
        pages += range(int(lo), int(hi or lo) + 1)
    if not pages or min(pages) < 1:
        raise ValueError(f"bad page ranges: {spec!r}")
    return list(dict.fromkeys(pages))


def page_url(n: int) -> str:
    return FIRST_PAGE if n == 1 else f"{FIRST_PAGE}-{n}"


def to_int(num: str, suffix: str | None) -> int | None:
    try:
        v = float(num.replace(",", ""))
    except ValueError:
        return None
    s = (suffix or "").lower()
    if s in ("m", "mm", "million"):
        v *= 1_000_000
    elif s in ("k", "thousand"):
        v *= 1_000
    v = int(v)
    return v if 1_000 <= v <= 1_000_000_000 else None


def labeled_amount(text: str, label_rx: str) -> int | None:
    m = re.search(label_rx + r"[^$\n]{0,40}" + MONEY, text, re.I)
    return to_int(m.group(1), m.group(2)) if m else None


def is_blocked(status: int, html: str) -> bool:
    head = html[:5000].lower()
    return status in (403, 429, 503) or any(mk in head for mk in BLOCK_MARKERS)


def classify(url: str) -> str:
    u = url.lower()
    if "/franchises/" in u:
        return "franchise_ad"
    if "/m-and-a-vault/" in u:
        return "mna_vault"
    if u.endswith(".aspx"):
        return "listing"
    return "other"


def parse_listings(html: str, page_no: int) -> tuple[list[dict], int | None]:
    """Each result is an <article class="result"> card; title link sits in its h2."""
    soup = BeautifulSoup(html, "lxml")
    total = None
    m = TOTAL_RX.search(soup.get_text(" ", strip=True)[:20000])
    if m:
        total = int(m.group(1).replace(",", ""))

    rows, seen = [], set()
    for header in soup.select("div.result-header"):
        a = header.select_one("h2 a[href]")
        if not a:
            continue
        # the card is the nearest <article>, else the header's parent block
        card = header.find_parent("article") or header.parent
        href = urljoin(BASE, a["href"].split("#")[0])
        if href in seen:
            continue
        seen.add(href)
        kind = classify(href)
        if kind in ("franchise_ad", "other"):
            continue
        text = card.get_text(" ", strip=True)
        loc_m = LOCATION_RX.search(text)
        rows.append({
            "source": "BusinessesForSale",
            "kind": kind,
            "url": href,
            "title": a.get_text(" ", strip=True),
            "asking_price": labeled_amount(text, LABELS["asking_price"]),
            "cash_flow": labeled_amount(text, LABELS["cash_flow"]),
            "ebitda": labeled_amount(text, LABELS["ebitda"]),
            "revenue": labeled_amount(text, LABELS["revenue"]),
            "location": loc_m.group(1).strip()[:120] if loc_m else "",
            "card_text": text[:600],
            "page": page_no,
        })
    return rows, total


def fetch(session, url: str, tries: int = 3) -> tuple[int, str]:
    last = (0, "")
    for i in range(tries):
        try:
            r = session.get(url, headers=HEADERS, timeout=40, **IMPERSONATE)
            last = (r.status_code, r.text)
            if r.status_code == 200 and not is_blocked(200, r.text):
                return last
            if r.status_code == 404:
                return last
        except Exception as e:  # network hiccup
            last = (0, f"ERROR: {e}")
        time.sleep(5 * (i + 1))
    return last


def write_outputs(out_dir: str, all_rows: dict, summary: dict) -> None:
    rows = list(all_rows.values())
    summary.update({
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "listings": len(rows),
        "with_price": sum(1 for r in rows if r["asking_price"]),
        "with_cash_flow": sum(1 for r in rows if r["cash_flow"]),
    })
    fields = ["source", "kind", "url", "title", "asking_price", "cash_flow", "ebitda", "revenue",
              "location", "page", "card_text"]
    with open(os.path.join(out_dir, "bfs_listings.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    with open(os.path.join(out_dir, "bfs_run.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", type=int, default=5, help="pages to fetch; 0 = all")
    ap.add_argument("--ranges", default="", help='only these pages, e.g. "1-5,45-110" (overrides --pages)')
    ap.add_argument("--delay", type=float, default=2.5, help="base seconds between pages")
    ap.add_argument("--out", default="out")
    ap.add_argument("--checkpoint-every", type=int, default=0,
                    help="every N pages, save results and run --checkpoint-cmd (0 = off)")
    ap.add_argument("--checkpoint-cmd", default="",
                    help="shell command run after each checkpoint, e.g. publish + git push")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    session = http.Session()
    started = datetime.now(timezone.utc)
    summary = {"started_utc": started.isoformat(), "pages": [], "blocked": False, "full": False,
               "site_total": None, "listings": 0, "with_price": 0, "with_cash_flow": 0}
    all_rows: dict[str, dict] = {}
    page_list = parse_ranges(args.ranges) if args.ranges else range(1, (args.pages if args.pages > 0 else 10_000) + 1)
    want_full = not args.ranges and args.pages <= 0
    empty_streak = 0

    for n in page_list:
        url = page_url(n)
        status, html = fetch(session, url)
        blocked = is_blocked(status, html) if html else True
        rows, total = ([], None) if blocked else parse_listings(html, n)
        if n == 1:
            with open(os.path.join(args.out, "page1.html"), "w", encoding="utf-8") as f:
                f.write(html)
            summary["site_total"] = total
        new = 0
        for r in rows:
            if r["url"] not in all_rows:
                all_rows[r["url"]] = r
                new += 1
        summary["pages"].append({"page": n, "status": status, "blocked": blocked,
                                 "cards": len(rows), "new": new})
        print(f"page {n:4d}  HTTP {status}  blocked={blocked}  cards={len(rows)}  new={new}", flush=True)

        if blocked:
            summary["blocked"] = True
            print("!! Blocked / challenge page detected — stopping.", flush=True)
            break
        empty_streak = empty_streak + 1 if new == 0 else 0
        if empty_streak >= 2:
            print("No new listings on 2 pages in a row — end of results.", flush=True)
            # only a crawl that really reached the last page counts as full (not two failed requests in a row)
            summary["full"] = want_full and all(p["status"] in (200, 404) for p in summary["pages"][-2:])
            break
        if args.checkpoint_every and n % args.checkpoint_every == 0 and all_rows:
            write_outputs(args.out, all_rows, summary)
            if args.checkpoint_cmd:
                print(f"-- checkpoint at page {n}: {len(all_rows)} listings so far", flush=True)
                subprocess.run(args.checkpoint_cmd, shell=True)
        time.sleep(args.delay + random.uniform(0, 1.5))

    write_outputs(args.out, all_rows, summary)
    print(json.dumps({k: v for k, v in summary.items() if k != "pages"}, indent=2))
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a", encoding="utf-8") as f:
            f.write("## BusinessesForSale cloud test\n\n")
            f.write(f"- Blocked by Cloudflare: **{summary['blocked']}**\n")
            f.write(f"- Site says total listings: **{summary['site_total']}**\n")
            f.write(f"- Pages fetched: **{len(summary['pages'])}**\n")
            f.write(f"- Listings parsed: **{summary['listings']}** "
                    f"(price: {summary['with_price']}, cash flow: {summary['with_cash_flow']})\n")
    return 1 if summary["blocked"] or not all_rows else 0


if __name__ == "__main__":
    sys.exit(main())
