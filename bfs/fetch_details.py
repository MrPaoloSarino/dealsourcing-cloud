"""Open BusinessesForSale listing pages and save what the search cards leave out.

For each listing: the text, the broker's name, the industry, the real figures, "Under Offer", and
whether the page is gone (HTTP 404). publish.py merges the result into docs/data/bfs.json.

Saved in docs/data/text/bfs-*.json (format: text_store.py).

Only --max pages are opened per run. Order: new listings, deals that could pass a buy-box, the rest,
then pages read a while ago. Sequential requests, 2-3.5 s apart, like the search crawl.

Usage: python bfs/fetch_details.py --max 400
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import date, timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from listing_flags import flags_of  # noqa: E402
import pause  # noqa: E402
from scrape_bfs import REFUSED, REFUSED_EXIT, amount, card_figures, fetch, http, is_blocked  # noqa: E402
from text_store import cut, load_texts, save_texts  # noqa: E402

DATA = os.path.join("docs", "data", "bfs.json")
TEXT_DIR = os.path.join("docs", "data", "text")
REREAD_GOOD_DAYS = 4     # deals that could pass a buy-box: catch "Under Offer" and price changes
REREAD_DAYS = 45
MAX_BLOCKED_IN_ROW = 3
MAX_ERRORS_IN_ROW = 10   # server errors in a row: the site has trouble, try again next run
RETRY_ERROR_DAYS = 3     # a listing page that gave an error is skipped this long, so it can't hold up the others


def parse_detail(html: str) -> dict | None:
    """None when the page isn't a listing page (layout change, odd redirect): nothing is saved then."""
    soup = BeautifulSoup(html, "lxml")
    box = soup.select_one("#main-listing-content")
    overview = soup.select_one(".overview-details")
    h1 = soup.find("h1")
    if not (box and overview and h1):
        return None
    paras = [" ".join(p.get_text(" ", strip=True).split()) for p in box.select(".listing-paragraph")]
    text = "\n".join(p for p in paras if p)
    broker = soup.select_one(".broker-details h4")
    category = ""
    for a in soup.select(".listing-content > a[href*='/search/']"):
        m = re.match(r"Search more\s+(.+?)\s+(?:Businesses\s+)?For Sale\b", " ".join(a.get_text(" ", strip=True).split()), re.I)
        if m:
            category = m.group(1)
            break
    status = " ".join(x.get_text(" ", strip=True).lower() for x in soup.select(".listing-status li"))
    figs = card_figures(overview)
    title = re.sub(r"\s+For Sale$", "", h1.get_text(" ", strip=True))
    rec = {
        "b": " ".join(broker.get_text(" ", strip=True).split()) if broker else "",
        "c": category,
        "t": cut(text),
        "f": flags_of(title, category, text),
        "s": "sold" if "sold" in status else "under_contract" if "under offer" in status or "under contract" in status else "",
    }
    # Only figures the page really has a line for: "Undisclosed" -> None (blank it), no such line -> leave the row alone.
    for key, labels in (("p", ("asking price",)), ("r", ("sales revenue", "revenue")), ("cf", ("cash flow",))):
        label = next((x for x in labels if x in figs), None)
        if label:
            rec[key] = amount(figs[label], high=key == "p")
    return rec


def worth_it(r: dict) -> bool:
    """Figures good enough that some buy-box could want it."""
    cf, price = r.get("cash_flow") or r.get("ebitda") or 0, r.get("price")
    return cf >= 75_000 and (not price or price / cf <= 3)


def plan(rows: list[dict], details: dict[str, dict], gone_before: str, today: date, limit: int) -> list[str]:
    def age(p):
        return (today - date.fromisoformat(details[p]["d"])).days
    live = [r for r in rows if r.get("status") not in ("sold", "gone") and (r.get("last_seen") or "") >= (gone_before or "")
            and r.get("kind") == 0]
    todo = [r for r in live if r["path"] not in details]
    fresh_from = (today - timedelta(days=3)).isoformat()
    new = [r["path"] for r in todo if r["first_seen"] >= fresh_from]
    good = [r["path"] for r in todo if r["first_seen"] < fresh_from and worth_it(r)]
    rest = [r["path"] for r in todo if r["first_seen"] < fresh_from and not worth_it(r)]
    known = [r for r in live if r["path"] in details]
    again = sorted((r["path"] for r in known if age(r["path"]) >= (RETRY_ERROR_DAYS if details[r["path"]].get("e") else REREAD_GOOD_DAYS)
                    and (worth_it(r) or details[r["path"]].get("e"))), key=age, reverse=True)
    old = sorted((r["path"] for r in known if age(r["path"]) >= REREAD_DAYS and not worth_it(r)), key=age, reverse=True)
    # A quarter of the run always goes to re-reading good deals, so the backlog can't crowd that out.
    keep = min(len(again), limit // 4)
    first = (new + good + rest)[:limit - keep]
    return list(dict.fromkeys(first + again + old))[:limit]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=400)
    ap.add_argument("--data", default=DATA)
    ap.add_argument("--text-dir", default=TEXT_DIR)
    ap.add_argument("--delay", type=float, default=2.0)
    ap.add_argument("--out", default="out", help="where to keep the page the site showed when it refused us")
    args = ap.parse_args()

    with open(args.data, encoding="utf-8") as f:
        blob = json.load(f)
    rows = [dict(zip(blob["fields"], r)) for r in blob["rows"]]
    details = load_texts("bfs", args.text_dir)
    # forget listings that have dropped out of the data file
    have = {r["path"] for r in rows}
    details = {p: d for p, d in details.items() if p in have}
    today = date.today()
    todo = plan(rows, details, blob["meta"].get("gone_before", ""), today, args.max)
    print(f"{len(rows)} listings, {len(details)} already read, opening {len(todo)}")

    session = http.Session()
    read = removed = odd = errors = errors_in_row = blocked_in_row = 0
    refused = False
    for i, path in enumerate(todo, 1):
        # a few listings are on the site's UK, Canadian or Australian pages: their path is a full address already
        status, html = fetch(session, urljoin(blob["meta"]["base"], path), tries=2)
        if status in (404, 410):
            details[path] = {"d": today.isoformat(), "x": 1}
            removed += 1
            blocked_in_row = errors_in_row = 0
        elif pause.is_refusal(status, is_blocked(status, html)):
            blocked_in_row += 1
            if blocked_in_row >= MAX_BLOCKED_IN_ROW:
                what = pause.describe(status, REFUSED.get("headers"), html)
                print(f"::warning::{MAX_BLOCKED_IN_ROW} listing pages refused in a row: {what}. Stopping early")
                pause.save_page(args.out, REFUSED)
                refused = True
                break
        elif status != 200:
            errors += 1
            errors_in_row += 1
            blocked_in_row = 0
            if path not in details:
                details[path] = {"d": today.isoformat(), "e": 1}
            if errors_in_row >= MAX_ERRORS_IN_ROW:
                print(f"::warning::{MAX_ERRORS_IN_ROW} listing pages in a row gave an error (HTTP {status}); stopping early")
                break
        else:
            blocked_in_row = errors_in_row = 0
            rec = parse_detail(html)
            if rec:
                details[path] = {"d": today.isoformat(), **{k: v for k, v in rec.items() if v != ""}}
                read += 1
            else:
                odd += 1
        if i % 50 == 0:
            print(f"  {i}/{len(todo)}: {read} read, {removed} removed", flush=True)
            save_texts("bfs", details, args.text_dir)
        time.sleep(args.delay + random.uniform(0, 1.5))
    save_texts("bfs", details, args.text_dir)
    print(f"read {read}, removed from the site {removed}, not a listing page {odd}, gave an error {errors}; {len(details)} saved in total")
    if odd > 20 and odd > read:
        print("::warning::Most listing pages didn't parse. The site's layout may have changed: check parse_detail()")
    return REFUSED_EXIT if refused else 0


if __name__ == "__main__":
    sys.exit(main())
