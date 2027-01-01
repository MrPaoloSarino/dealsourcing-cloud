"""BusinessesForSale watcher: finds new listings within minutes. Runs every 15 minutes in the cloud.

The sweeps (scrape_bfs.py) read 71 to 700 pages. This reads about four:
  - results page 1, and three pages where new listings appear ("hot" pages; they drift, so it follows them)
  - about once an hour, the site's own list of listings (sitemap, linked from robots.txt; the site itself
    only rebuilds it once an hour), which catches new listings on any other page
Then it opens only the listings we don't have yet and saves them to docs/data/just_in.json (see just_in.py).

If the site refuses a request it stops at once and stays away for pause.PAUSE_HOURS, also when a sweep was refused.

Usage: python bfs/watch_new.py            (add --dry-run to save nothing)
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from html import unescape

from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import just_in  # noqa: E402
import pause  # noqa: E402
from fetch_details import parse_detail  # noqa: E402
from publish import FIELDS, PREFIX, apply_details, build_row  # noqa: E402
from scrape_bfs import REFUSED, fetch, http, is_blocked, page_url, parse_listings  # noqa: E402
from text_store import load_texts  # noqa: E402

DATA_DIR = os.path.join("docs", "data")
LISTS = [PREFIX + "sitemap/listings/1", PREFIX + "sitemap/listings/2"]
LIST_EVERY_MIN = 55
LIST_FRESH_DAYS = 3      # an unknown entry with an older date is a listing that left the results, not a new one
RECENT_DAYS = 3          # a page is "hot" when it shows several listings first seen in the last days
HOT_MIN = 3
MAX_EXTRA_PAGES = 6
MAX_OPEN = 60
KEEP_ROWS_DAYS = 2       # a full crawl runs daily: what it still doesn't show by then isn't in the results
SKIP_DAYS = 30


class Blocked(Exception):
    pass


def minutes_since(iso: str | None, now: datetime) -> float:
    try:
        return (now - datetime.fromisoformat(iso)).total_seconds() / 60
    except (TypeError, ValueError):
        return float("inf")


def first_hot(by_page: dict) -> int | None:
    """Where the last sweep saw today's new listings (pages 1-5 are promoted ones)."""
    pages = sorted(int(p) for p, n in (by_page or {}).items() if int(p) > 5 and n >= HOT_MIN)
    return pages[0] if pages else None


def parse_list(xml: str) -> dict[str, str]:
    """{path: last changed} for every listing in one sitemap file."""
    out = {}
    for block in re.findall(r"<url>(.*?)</url>", xml, re.S):
        loc = re.search(r"<loc>\s*(.*?)\s*</loc>", block, re.S)
        mod = re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block, re.S)
        url = unescape(loc.group(1)) if loc else ""
        if url.startswith(PREFIX) and url.endswith(".aspx") and "/franchises/" not in url:
            out[url[len(PREFIX):]] = mod.group(1)[:10] if mod else ""
    return out


def card_from_page(html: str, path: str, detail: dict) -> dict | None:
    """A listing we only know from the list: build its card from the listing page."""
    soup = BeautifulSoup(html, "lxml")
    h1 = soup.find("h1")
    if not h1:
        return None
    addr = soup.select_one("#address")
    loc = " ".join(addr.get_text(" ", strip=True).split()) if addr else ""
    return {"source": "BusinessesForSale", "kind": "listing", "url": PREFIX + path,
            "title": re.sub(r"\s+For Sale$", "", " ".join(h1.get_text(" ", strip=True).split())),
            "asking_price": detail.get("p"), "cash_flow": detail.get("cf"), "ebitda": None, "revenue": detail.get("r"),
            "location": re.sub(r"\s+,", ",", loc)[:120], "description": detail.get("t", ""), "status": ""}


class Watcher:
    def __init__(self, data_dir: str = DATA_DIR, get=None, delay: float = 2.0, now: datetime | None = None):
        self.now = now or datetime.now(timezone.utc)
        self.today = self.now.date().isoformat()
        self.delay = delay
        self.loads = 0
        self.get = get or self._site()
        with open(os.path.join(data_dir, "bfs.json"), encoding="utf-8") as f:
            blob = json.load(f)
        i, j = blob["fields"].index("path"), blob["fields"].index("first_seen")
        self.main = {r[i]: r[j] for r in blob["rows"]}
        self.main_meta = blob["meta"]
        self.texts = load_texts("bfs", os.path.join(data_dir, "text"))
        self.file = os.path.join(data_dir, "just_in.json")
        self.state = just_in.load(self.file)
        self.seen = {**self.main, **{r["path"]: r["first_seen"] for r in self.state["rows"]}}
        self.cards: dict[str, dict | None] = {}     # new path -> its card (None: only known from the list)
        self.changed = False

    def _site(self):
        session = http.Session()

        def get(url):
            return fetch(session, url, tries=2)
        return get

    def read(self, url: str) -> tuple[int, str]:
        if self.loads:
            time.sleep(self.delay + random.uniform(0, 1) if self.delay else 0)
        self.loads += 1
        status, html = self.get(url)
        if status in (401, 403, 405, 429) or (html and is_blocked(status, html)):
            raise Blocked(f"{pause.describe(status, REFUSED.get('headers'), html)} on {url}")
        return status, html

    def known(self, path: str) -> bool:
        return path in self.seen or path in self.cards or path in self.state["skip"]

    def results_page(self, n: int) -> tuple[int, int]:
        """(new listings, recent listings) on one results page."""
        status, html = self.read(page_url(n))
        if status != 200:
            return 0, 0
        new = recent = 0
        since = (self.now - timedelta(days=RECENT_DAYS)).date().isoformat()
        for row in parse_listings(html, n)[0]:
            path = row["url"].replace(PREFIX, "")
            if not self.known(path):
                self.cards[path] = row
                new += 1
            elif path in self.cards and self.cards[path] is None:
                self.cards[path] = row
            recent += path in self.cards or self.seen.get(path, "") >= since
        print(f"results page {n}: {new} new, {recent} recent", flush=True)
        return new, recent

    def follow_hot_pages(self) -> None:
        meta = self.state["meta"]
        hot = meta.get("hot") or first_hot(self.main_meta.get("new_today_by_page"))
        self.results_page(1)
        if not hot:
            print("No hot page known yet; the site's list still covers new listings")
            return
        pages = [p for p in (hot - 1, hot, hot + 1) if p > 1]
        counts = {p: self.results_page(p) for p in pages}
        # New ones at the edge of what was read: keep going that way.
        lo, hi, extra = min(pages), max(pages), 0
        while extra < MAX_EXTRA_PAGES and lo > 2 and counts[lo][1] >= HOT_MIN:
            lo, extra = lo - 1, extra + 1
            counts[lo] = self.results_page(lo)
        while extra < MAX_EXTRA_PAGES and counts[hi][0]:
            hi, extra = hi + 1, extra + 1
            counts[hi] = self.results_page(hi)
        warm = [p for p in sorted(counts) if counts[p][1] >= HOT_MIN]
        # Lost the trail: start again from where the next sweep finds new listings.
        new_hot = warm[0] if warm else None
        if new_hot != meta.get("hot"):
            print(f"hot page: {meta.get('hot')} -> {new_hot}")
            meta["hot"] = new_hot
            self.changed = True

    def read_list(self) -> None:
        meta = self.state["meta"]
        if minutes_since(meta.get("list_read_utc"), self.now) < LIST_EVERY_MIN:
            return
        since = (self.now - timedelta(days=LIST_FRESH_DAYS)).date().isoformat()
        total = new = 0
        for url in LISTS:
            status, xml = self.read(url)
            entries = parse_list(xml) if status == 200 else {}
            total += len(entries)
            for path, changed in entries.items():
                if changed >= since and not self.known(path):
                    self.cards[path] = None
                    new += 1
        print(f"site's list: {total} listings, {new} more new")
        if total < 1000:
            print("::warning::The site's list looks empty or changed its layout; only the results pages were checked")
        meta["list_read_utc"] = just_in.stamp(self.now)
        self.changed = True

    def open_new(self) -> int:
        added = []
        for path, card in list(self.cards.items())[:MAX_OPEN]:
            detail = None
            if not (card and card["kind"] == "mna_vault"):      # Vault pages hide their details
                status, html = self.read(PREFIX + path)
                if status in (404, 410):
                    self.skip(path)
                    continue
                detail = parse_detail(html) if status == 200 else None
                if detail and not card:
                    card = card_from_page(html, path, detail)
                if not card:
                    if status == 200:                           # opened fine, but it's no listing page
                        self.skip(path)
                    continue                                    # a hiccup: the next check tries again
            row = build_row(card, path, self.today, self.today, True)
            if detail:
                detail = {"d": self.today, **{k: v for k, v in detail.items() if v != ""}}
                apply_details(row, detail)
                self.state["details"][path] = detail
            self.state["found"][path] = just_in.stamp(self.now)
            self.state["rows"].insert(len(added), row)          # straight away, so a refusal later on loses nothing
            added.append(row)
            self.changed = True
            print(f"  NEW {row['title'][:70]} | {row['location']} | ask {row['price']} | cash flow {row['cash_flow']}", flush=True)
        return len(added)

    def skip(self, path: str) -> None:
        self.state["skip"][path] = self.today
        self.changed = True

    def tidy(self) -> None:
        """Drop what the sweeps have saved by now."""
        s = self.state
        before = [len(s[k]) for k in ("rows", "details", "found", "skip")]
        old = (self.now - timedelta(days=KEEP_ROWS_DAYS)).date().isoformat()
        for r in s["rows"]:
            if r["path"] not in self.main and r["first_seen"] < old:
                s["skip"][r["path"]] = self.today
        s["rows"] = [r for r in s["rows"] if r["path"] not in self.main and r["path"] not in s["skip"]]
        have = {r["path"] for r in s["rows"]}
        s["details"] = {p: d for p, d in s["details"].items() if p in have or (p in self.main and p not in self.texts)}
        s["found"] = just_in.recent_found(s["found"], self.now)
        cut = (self.now - timedelta(days=SKIP_DAYS)).date().isoformat()
        s["skip"] = {p: d for p, d in s["skip"].items() if d >= cut}
        self.changed = self.changed or before != [len(s[k]) for k in ("rows", "details", "found", "skip")]

    def run(self) -> int:
        meta = self.state["meta"]
        since = pause.paused_since(self.main_meta, meta, self.now)
        if since:
            print(f"::warning::The site refused us at {since}; waiting {pause.PAUSE_HOURS} hours before asking again")
            return 0
        self.tidy()
        added = 0
        try:
            self.follow_hot_pages()
            self.read_list()
            added = self.open_new()
            if meta.pop("blocked_utc", None):
                self.changed = True
        except Blocked as e:
            print(f"::warning::BusinessesForSale refused a request ({e}); staying away for {pause.PAUSE_HOURS} hours")
            meta["blocked_utc"] = just_in.stamp(self.now)
            self.changed = True
        meta["checked_utc"] = just_in.stamp(self.now)
        print(f"{added} new listings, {self.loads} pages loaded, {len(self.state['rows'])} waiting for the next sweep")
        return added


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    w = Watcher(a.data_dir)
    w.run()
    # Nothing new: leave the file alone, so quiet checks don't add a save. The hourly list read always saves,
    # which also tells the screen the watcher is alive.
    if w.changed and not a.dry_run:
        just_in.save(w.state, FIELDS, w.file)
        print("saved", w.file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
