"""Merge a scrape run into a published data file (one per source).

Defaults are BusinessesForSale: out/bfs_listings.csv -> docs/data/bfs.json.
Other sources pass their own paths, e.g. Tupelo:
    python bfs/publish.py out_tupelo/listings.csv --data docs/data/tupelo.json \
        --prefix https://www.tupelosmb.com/marketplace/listings/ --label Tupelo

Tracks first_seen / last_seen per listing so the screen can show what's new,
and drops listings nobody has seen for DROP_AFTER_DAYS (sold or delisted).

Compact format (keeps the file small for the browser):
    {"meta": {...}, "fields": [...], "rows": [[...], ...]}
"""

from __future__ import annotations

import csv
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import just_in  # noqa: E402
from listing_flags import flags_of, merge_flags  # noqa: E402
from text_store import cut, load_texts, save_texts  # noqa: E402

PREFIX = "https://us.businessesforsale.com/us/"
DATA = os.path.join("docs", "data", "bfs.json")
DROP_AFTER_DAYS = 21
GONE_MIN_SHARE = 0.9
FIELDS = ["path", "title", "kind", "location", "state", "price", "revenue",
          "cash_flow", "ebitda", "first_seen", "last_seen", "teaser", "category", "status",
          "broker", "flags"]

# Sources that are one brokerage: every listing on them is that broker's.
HOUSE_BROKER = {"Sunbelt": "Sunbelt Business Brokers", "FCBB": "First Choice Business Brokers (FCBB)", "LINK": "LINK Business",
                "V-AID": "V-AID Group", "IBEX": "IBEX Business Exchange", "Synergy": "Synergy Business Brokers", "Viking": "Viking Mergers & Acquisitions"}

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


CODES = set(STATES.values())


def state_of(location: str) -> str:
    # "California (Remote)", "TX (Remote)" (BizBen): drop the bracketed note first.
    location = re.sub(r"\s*\([^)]*\)", "", location or "")
    parts = [p.strip() for p in (location or "").split(",") if p.strip()]
    for p in reversed(parts):
        # Handle regional suffixes like "California - South", "Florida - Central", "New York - Upstate"
        head = p.split(" - ", 1)[0].split(" \u2013 ", 1)[0].split(" \u2014 ", 1)[0].strip()
        for cand in (p, head):
            code = STATES.get(cand.lower()) or (cand.upper() if cand.upper() in CODES and len(cand) == 2 else None)
            if code:
                return code
    return ""


# Deal stage from a listing title, for brokers that mark it there ("UNDER CONTRACT - ...", "* Sold* ...").
# Conservative on purpose: "Sold With Real Estate", "Bagels Sold!" and "Sold Out Bar" are not sold listings.
_UC = re.compile(r"\b(under\s+contract|in\s+escrow|sale\s+pending|pending\s+sale|under\s+offer|under\s+loi|"
                 r"accepted\s+offer|offer\s+accepted)\b|^\W*pending\b|\bpending\s*sale\b"
                 r"|\bin\s+contract(?=\W*$|\s*[\])|*!:–—-])", re.I)     # "... – [IN CONTRACT]", not "in contract manufacturing"
_SOLD = re.compile(r"^\W*sold\b(?!\s+(?:with|by|at|as|out|to|in|on|for|via|under)\b)"   # "SOLD! ...", "* Sold* ..."
                   r"|[-–—.|:,]\s*sold\W*$"                                               # "... - SOLD", "....SOLD"
                   r"|\(\s*sold\s*\)|\bjust\s+sold\b", re.I)
_SOLD_CAPS = re.compile(r"\bSOLD\b(?!\s+(?:WITH|BY|AT|AS|OUT|TO|IN|ON|FOR)\b)")       # "SOLD" in capitals anywhere


# The same news at the very start of the description ("UNDER CONTRACT. This established ...").
_UC_TEXT = re.compile(r"^\W*(?:this\s+(?:business|listing)\s+is\s+)?(?:now\s+|currently\s+)?"
                      r"(?:under\s+contract|in\s+contract\b(?!\s+\w)|in\s+escrow|sale\s+pending|under\s+loi|under\s+offer|"
                      r"no\s+longer\s+(?:available|for\s+sale))\b", re.I)


def stage_of(status: str, title: str, teaser: str = "") -> str:
    """The scraper's stage, unless it only says "for sale" and the title or description knows better."""
    if status not in ("", "for_sale"):
        return status
    return stage_from_title(title) or ("under_contract" if _UC_TEXT.search(teaser or "") else "") or status


def fix_old_prices(r: dict) -> None:
    """Before 2026-12-16 the BusinessesForSale scraper filled an undisclosed figure with the next one on the
    card: price = revenue (or cash flow), revenue = cash flow. Blank those until the card is read again."""
    price, rev, cf = r.get("price"), r.get("revenue"), r.get("cash_flow")
    if price and price in (rev, cf):
        r["price"] = None
    if rev and rev == cf:
        r["revenue"] = None


def apply_details(r: dict, d: dict | None) -> None:
    """Merge what fetch_details.py read from the listing's own page into its row."""
    if not d:
        return
    if d.get("x"):   # the page was gone (404): hide it, unless the site has shown the listing again since
        if d["d"] >= (r.get("last_seen") or ""):
            r["status"] = "gone"
        return
    r["broker"] = d.get("b") or r.get("broker") or ""
    r["category"] = d.get("c") or r.get("category") or ""
    r["flags"] = merge_flags(r.get("flags"), d.get("f"))
    if d.get("s"):
        r["status"] = d["s"]
    if "d" in d and d["d"] >= (r.get("last_seen") or ""):
        for key, field in (("p", "price"), ("r", "revenue"), ("cf", "cash_flow")):
            if key in d:
                r[field] = d[key]


def stage_from_title(title: str) -> str:
    t = title or ""
    if _SOLD.search(t) or _SOLD_CAPS.search(t):
        return "sold"
    if _UC.search(t):
        return "under_contract"
    return ""


def to_int(v: str):
    try:
        return int(float(v)) if v not in ("", None) else None
    except ValueError:
        return None


def teaser_of(row: dict) -> str:
    """M&A Vault cards carry no dollar figures; keep their one-line pitch instead.
    Sources with a short description on every card (Tupelo, Baton, FCBB, Sunbelt, BizBen) keep it for all rows."""
    if row.get("source") in ("Tupelo", "Baton", "FCBB", "Sunbelt", "BizBen", "V-AID", "IBEX", "Synergy", "Viking", "DealLedger"):
        return " ".join((row.get("card_text") or "").split())[:240]
    if row.get("kind") != "mna_vault":   # BusinessesForSale cards: the card's own description
        return " ".join((row.get("description") or "").split())[:240]
    text = row.get("card_text", "")
    title = row.get("title", "")
    if text.startswith(title):
        text = text[len(title):]
    for cut in ("More details", "Learn more"):
        text = text.split(cut)[0]
    return text.replace("United States", "").replace("High Value", "").strip()[:220]


def build_row(row: dict, path: str, first_seen: str, today: str, is_bfs: bool) -> dict:
    """One scraped card as a row of the data file."""
    return {
        "path": path,
        "title": row["title"],
        "kind": 1 if row["kind"] == "mna_vault" else 0,
        "location": row["location"],
        "state": state_of(row["location"]),
        "price": to_int(row["asking_price"]),
        "revenue": to_int(row["revenue"]),
        "cash_flow": to_int(row["cash_flow"]),
        "ebitda": to_int(row["ebitda"]),
        "first_seen": first_seen,
        "last_seen": today,
        "teaser": teaser_of(row),
        "category": (row.get("category") or "").strip(),
        # deal stage (Baton): for_sale / loi / exploring / under_contract; empty = for sale
        # The scraper's stage wins; otherwise read "UNDER CONTRACT" / "SOLD" from the title.
        "status": stage_of((row.get("status") or "").strip(), row["title"], row.get("description") or row.get("card_text") or ""),
        "broker": (row.get("broker") or "").strip() or HOUSE_BROKER.get(row.get("source") or "", ""),
        "flags": merge_flags(row.get("flags") or "", flags_of(row["title"], row.get("category") or "",
                             row.get("description") or (row.get("card_text") if not is_bfs else "") or "")),
    }


def write_data(data_path: str, meta: dict, rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(data_path), exist_ok=True)
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "fields": FIELDS,
                   "rows": [[r.get(k) for k in FIELDS] for r in rows]},
                  f, separators=(",", ":"), ensure_ascii=False)


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("run_csv", nargs="?", default="out/bfs_listings.csv")
    ap.add_argument("--data", default=DATA)
    ap.add_argument("--prefix", default=PREFIX)
    ap.add_argument("--label", default="BusinessesForSale.com (US)")
    ap.add_argument("--partial", action="store_true", help="mid-crawl save: the run is not finished yet")
    a = ap.parse_args()
    run_csv, data_path, prefix = a.run_csv, a.data, a.prefix
    run_dir = os.path.dirname(run_csv)
    run_json = next((os.path.join(run_dir, n) for n in ("bfs_run.json", "run.json")
                     if os.path.exists(os.path.join(run_dir, n))), os.path.join(run_dir, "run.json"))
    today = date.today().isoformat()

    existing: dict[str, dict] = {}
    meta = {}
    if os.path.exists(data_path):
        with open(data_path, encoding="utf-8") as f:
            blob = json.load(f)
        meta = blob.get("meta", {})
        for r in blob.get("rows", []):
            rec = {k: None for k in FIELDS}
            rec.update(dict(zip(blob["fields"], r)))
            existing[rec["path"]] = rec

    is_bfs = os.path.basename(data_path) == "bfs.json"
    src_key = os.path.splitext(os.path.basename(data_path))[0]
    text_dir = os.path.join(os.path.dirname(data_path), "text")
    details = load_texts(src_key, text_dir)
    if is_bfs:
        if meta.get("price_reader", 1) < 2:
            for r in existing.values():
                fix_old_prices(r)
            meta["price_reader"] = 2
    with open(run_csv, encoding="utf-8") as f:
        scraped = list(csv.DictReader(f))
    run = json.load(open(run_json, encoding="utf-8")) if os.path.exists(run_json) else {}

    # FCBB and BizBen read the whole description themselves; BusinessesForSale's come from fetch_details.py.
    new_text = False
    for row in scraped:
        full = " ".join((row.get("full_text") or "").split())
        if full:
            entry = {"t": cut(full), "f": flags_of(row["title"], row.get("category") or "", full)}
            entry = {k: v for k, v in entry.items() if v}
            path = row["url"].replace(prefix, "")
            if details.get(path) != entry:
                details[path] = entry
                new_text = True

    # What the 15-minute checks (watch_new.py, watch_lists.py) already found: keep their time, and for
    # BusinessesForSale the listing page they read.
    just_file = "just_in.json" if is_bfs else f"just_in_{src_key}.json"
    watcher = just_in.load(os.path.join(os.path.dirname(data_path), just_file))
    early: dict[str, str] = watcher["found"]
    if is_bfs:
        here = set(existing) | {row["url"].replace(prefix, "") for row in scraped}
        for path, d in watcher["details"].items():
            if path in here and path not in details:
                details[path] = d
                new_text = True
    now = just_in.stamp()
    found = dict(meta.get("found") or {})

    for path in run.get("drop") or []:      # DealLedger: a deal that is now shown as another source's card
        existing.pop(path, None)
    existing_before = [dict(r) for r in existing.values()]
    added = 0
    for row in scraped:
        path = row["url"].replace(prefix, "")
        prev = existing.get(path)
        since = row.get("first_seen") or early.get(path, today)[:10]    # DealLedger knows its listing dates
        rec = build_row(row, path, prev["first_seen"] if prev else since, today, is_bfs)
        apply_details(rec, details.get(path))
        if not prev:
            added += 1
            if since == today or path in early:
                found[path] = early.get(path, now)
        existing[path] = rec

    cutoff = (date.today() - timedelta(days=DROP_AFTER_DAYS)).isoformat()
    # Order = the site's own order (newest first): listings from this run in the order the
    # site showed them, then everything else in its previous order. The screen uses this
    # order to break ties, so "Newest first" matches the site.
    run_paths = [row["url"].replace(prefix, "") for row in scraped]
    seen_now = set(run_paths)
    ordered = [existing[p] for p in dict.fromkeys(run_paths)] + \
              [r for p, r in existing.items() if p not in seen_now]
    kept = [r for r in ordered if r["last_seen"] >= cutoff]
    for r in kept:   # rows this run did not re-read: still pick up "UNDER CONTRACT" / "SOLD" titles
        if r["path"] in seen_now:
            continue
        r["status"] = stage_of(r.get("status") or "", r.get("title") or "", r.get("teaser") or "")
        r["flags"] = merge_flags(r.get("flags"), flags_of(r.get("title"), r.get("category"), r.get("teaser")))
        apply_details(r, details.get(r["path"]))
    dropped = len(existing) - len(kept)
    kept.sort(key=lambda r: r["first_seen"], reverse=True)   # stable: keeps site order within a day

    full = bool(run.get("full", len(run.get("pages", [])) > 100)) and not a.partial and not run.get("blocked")
    # Everything in the very first crawl is "already on the market", not new.
    meta.setdefault("baseline_date", today)
    meta.update({
        "source": a.label,
        "base": prefix,
        "updated_utc": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "site_total": run.get("site_total") or meta.get("site_total"),
        "tracked": len(kept),
        "last_run_pages": len(run.get("pages", [])),
        "last_run_new": added,
        "last_run_dropped": dropped,
    })
    # When each new listing was first seen, to the minute (first_seen only has the day). Not for a source's very
    # first crawl: nothing on it is new.
    meta["found"] = {} if meta["baseline_date"] == today else just_in.recent_found(found)
    # gone_before: a listing last seen before this date was missing from the latest full crawl, so the
    # screen marks it "Possibly gone". Kept (not deleted) until DROP_AFTER_DAYS, because some come back.
    if not meta.get("gone_before") and meta.get("last_full_crawl_utc"):
        meta["gone_before"] = meta["last_full_crawl_utc"][:10]
    if full:
        # A crawl that found far fewer listings than the last one is more likely a site hiccup than a
        # mass delisting: don't mark anything gone unless the next full crawl finds the same.
        before = meta.get("full_crawl_seen") or sum(
            1 for r in existing_before if r["last_seen"] >= (meta.get("last_full_crawl_utc") or "9999")[:10])
        if len(scraped) >= GONE_MIN_SHARE * before:
            meta["gone_before"] = (run.get("started_utc") or today)[:10]
        else:
            print(f"::warning::Full crawl found {len(scraped)} listings, last one {before}; not marking any as gone")
        meta["full_crawl_seen"] = len(scraped)
        meta["last_full_crawl_utc"] = meta["updated_utc"]
    if is_bfs and run and not a.partial:   # for the shared pause and the "no good sweep for a day" email (pause.py)
        if not run.get("blocked"):
            meta["last_good_utc"] = meta["updated_utc"]
        meta.pop("refused_utc", None)       # an earlier form of the note below
        if run.get("refused"):
            meta["refused"] = run["refused"]
        else:
            meta.pop("refused", None)
    if a.data == DATA:   # BusinessesForSale: which result pages today's new listings were on (to tune --ranges)
        by_page: dict[str, int] = {}
        for row in scraped:
            if row.get("page") and existing[row["url"].replace(prefix, "")]["first_seen"] == today:
                by_page[row["page"]] = by_page.get(row["page"], 0) + 1
        meta["new_today_by_page"] = by_page
        print(f"new today by results page: {by_page}")

    write_data(data_path, meta, kept)
    if new_text:
        have = {r["path"] for r in kept}
        save_texts(src_key, {p: d for p, d in details.items() if p in have}, text_dir)
    print(f"published {len(kept)} listings ({added} new, {dropped} dropped) -> {data_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
