"""Quick check for BizBen, FCBB and Baton: finds new listings within minutes. Runs every 15 minutes per site.

The sweeps read 90 to 160 pages. This reads one to four, and opens only listings we don't have yet:
  fcbb    the site's own list (sitemap.xml). Unchanged since last time = one tiny request.
  baton   the site's own list (market/sitemap.xml), entries dated in the last days.
  bizben  its list is only rebuilt about once a day, so this reads California's result pages instead (90% of
          BizBen's new listings). Paid listings come first, newest-updated first; then the order starts again with
          the ordinary ones, newest first. New listings sit right after that restart (page 8 in Dec 2026); the
          restart drifts, so the check follows it. The other states wait for the 2-hour sweep.

New listings go to docs/data/just_in_<site>.json (format: just_in.py; one file per site, so checks that run at the
same moment never edit the same file). The sweeps stay the only ones that change <site>.json, prices and stages.
If a site refuses a request the check stops at once and stays away for BACK_OFF_HOURS.

Usage: python bfs/watch_lists.py fcbb|baton|bizben   (add --dry-run to save nothing)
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

HERE = os.path.dirname(os.path.abspath(__file__))
for d in ("baton", "bizben", "fcbb"):
    sys.path.insert(0, os.path.join(HERE, "..", d))
sys.path.insert(0, HERE)
import just_in  # noqa: E402
import scrape_baton as baton  # noqa: E402
import scrape_bizben as bizben  # noqa: E402
import scrape_fcbb as fcbb  # noqa: E402
from listing_flags import flags_of  # noqa: E402
from publish import FIELDS, apply_details, build_row  # noqa: E402
from text_store import cut  # noqa: E402

DATA_DIR = os.path.join("docs", "data")
LIST_FRESH_DAYS = 3      # Baton: an unknown entry with an older date is one the sweep couldn't read, not a new one
MAX_OPEN = 40
BACK_OFF_HOURS = 2
KEEP_ROWS_DAYS = 2       # the sweeps run every 2 hours: what they still don't show by then was withdrawn
SKIP_DAYS = 30
CA_PAGE = bizben.BASE + "california-state-ca"
CA_START = 8             # where the restart was when this was written
CA_SEARCH = 12           # pages to look through when the restart has moved
CA_MORE = 4              # pages to read on when more new ones follow
REFUSED = (401, 403, 405, 429, 503)

SITES = {
    "fcbb": {"base": fcbb.PREFIX, "mod": fcbb, "id": re.compile(r"-(\d{4,6})/?$")},
    "baton": {"base": baton.BASE, "mod": baton, "id": re.compile(r"/([0-9a-f-]{36})/?$")},
    "bizben": {"base": bizben.BASE, "mod": bizben, "id": re.compile(r"-(\d{4,10})/?$")},
}


class Blocked(Exception):
    pass


def recent(iso: str | None, now: datetime, hours: float) -> bool:
    try:
        return (now - datetime.fromisoformat(iso)).total_seconds() < hours * 3600
    except (TypeError, ValueError):
        return False


class Watcher:
    def __init__(self, site: str, data_dir: str = DATA_DIR, get=None, delay: float = 2.0, now: datetime | None = None):
        self.site, self.cfg = site, SITES[site]
        self.base, self.mod = self.cfg["base"], self.cfg["mod"]
        self.now = now or datetime.now(timezone.utc)
        self.today = self.now.date().isoformat()
        self.delay, self.loads, self.changed = delay, 0, False
        self.get = get or self._http()
        with open(os.path.join(data_dir, f"{site}.json"), encoding="utf-8") as f:
            blob = json.load(f)
        i = blob["fields"].index("path")
        self.main = {self.key(r[i]) for r in blob["rows"]}
        self.file = os.path.join(data_dir, f"just_in_{site}.json")
        self.state = just_in.load(self.file)
        self.seen = self.main | {self.key(r["path"]) for r in self.state["rows"]} | {self.key(p) for p in self.state["skip"]}
        self.added = 0

    def key(self, path: str) -> str:
        """The listing's own number: the name part of a link can change."""
        m = self.cfg["id"].search(path)
        return m.group(1) if m else path

    def _http(self):
        session = self.mod.http.Session()

        def get(url, etag=None):
            headers = {**self.mod.HEADERS, **({"If-None-Match": etag} if etag else {})}
            for i in range(2):
                try:
                    r = session.get(url, headers=headers, timeout=45, **self.mod.IMPERSONATE)
                    if r.status_code < 500 or r.status_code == 503 or i:
                        return r.status_code, r.text, r.headers.get("etag")
                except Exception as e:  # noqa: BLE001 - a hiccup: once more, then the next check tries again
                    print(f"  hiccup on {url}: {e}")
                time.sleep(5)
            return 0, "", None
        return get

    def read(self, url: str, etag: str | None = None) -> tuple[int, str, str | None]:
        if self.loads and self.delay:
            time.sleep(self.delay + random.uniform(0, 1))
        self.loads += 1
        status, html, tag = self.get(url, etag)
        if status in REFUSED or (status == 200 and self.mod.is_blocked(status, html)):
            raise Blocked(f"HTTP {status} on {url}")
        return status, html, tag

    # ---------- saving ----------

    def add(self, card: dict) -> None:
        path = card["url"].replace(self.base, "")
        if self.key(path) in self.seen:
            return
        row = build_row(card, path, self.today, self.today, False)
        full = " ".join((card.get("full_text") or "").split())
        if full:                                              # same entry publish.py makes from the sweep
            entry = {"t": cut(full), "f": flags_of(row["title"], row["category"], full)}
            entry = {k: v for k, v in entry.items() if v}
            apply_details(row, entry)
            self.state["details"][path] = entry
        self.state["found"][path] = just_in.stamp(self.now)
        self.state["rows"].insert(self.added, row)            # straight away, so a refusal later on loses nothing
        self.seen.add(self.key(path))
        self.added += 1
        self.changed = True
        print(f"  NEW {row['title'][:70]} | {row['location']} | ask {row['price']} | cash flow {row['cash_flow']}", flush=True)

    def skip(self, path: str) -> None:
        self.state["skip"][path] = self.today
        self.seen.add(self.key(path))
        self.changed = True

    def tidy(self) -> None:
        """Drop what the sweeps have saved by now."""
        s = self.state
        before = [len(s[k]) for k in ("rows", "details", "found", "skip")]
        old = (self.now - timedelta(days=KEEP_ROWS_DAYS)).date().isoformat()
        for r in s["rows"]:
            if self.key(r["path"]) not in self.main and r["first_seen"] < old:
                s["skip"][r["path"]] = self.today
        s["rows"] = [r for r in s["rows"] if self.key(r["path"]) not in self.main and r["path"] not in s["skip"]]
        have = {r["path"] for r in s["rows"]}
        s["details"] = {p: d for p, d in s["details"].items() if p in have}
        s["found"] = just_in.recent_found(s["found"], self.now)
        cut_day = (self.now - timedelta(days=SKIP_DAYS)).date().isoformat()
        s["skip"] = {p: d for p, d in s["skip"].items() if d >= cut_day}
        self.changed = self.changed or before != [len(s[k]) for k in ("rows", "details", "found", "skip")]

    # ---------- the sites ----------

    def open_each(self, paths: list[str], parse) -> bool:
        """Open listings we only know from the list. True when nothing was left for the next check."""
        refused, clean = 0, len(paths) <= MAX_OPEN
        for path in paths[:MAX_OPEN]:
            url = self.base + path
            try:
                status, html, _ = self.read(url)
            except Blocked:
                refused += 1                                  # one odd page (FCBB has had one) isn't a block; three are
                if refused >= 3:
                    raise
                self.skip(path)
                continue
            refused = 0
            card = parse(html, url) if status == 200 else None
            if card:
                self.add(card)
            elif status in (200, 404, 410):
                self.skip(path)
            else:
                clean = False
        return clean

    def check_fcbb(self) -> None:
        meta = self.state["meta"]
        status, xml, tag = self.read(fcbb.SITEMAP, meta.get("etag"))
        if status == 304:
            print("the site's list hasn't changed")
            return
        urls = {u for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml) if u.startswith(self.base) and "/es/" not in u
                and not any(m in u.lower() for m in fcbb.SKIP_URL_MARKERS)}
        self.list_ok(status, len(urls), 200)
        new = [u[len(self.base):] for u in sorted(urls, key=fcbb.listing_sort_key, reverse=True)]
        new = [p for p in new if self.key(p) not in self.seen]
        print(f"site's list: {len(urls)} listings, {len(new)} new")
        done = self.open_each(new, lambda html, url: fcbb.parse_detail(html, url, 0))
        if status == 200 and done and urls and meta.get("etag") != tag:
            meta["etag"] = tag
            self.changed = True

    def check_baton(self) -> None:
        status, xml, _ = self.read(baton.SITEMAP)
        since = (self.now - timedelta(days=LIST_FRESH_DAYS)).date().isoformat()
        total, new = 0, []
        for block in re.findall(r"<url>(.*?)</url>", xml, re.S):
            loc = re.search(r"<loc>\s*([^<\s]+)\s*</loc>", block)
            mod = re.search(r"<lastmod>\s*([^<\s]+)", block)
            if not loc or not baton.LISTING_URL.search(loc.group(1)):
                continue
            total += 1
            path = loc.group(1).split("/businesses-for-sale/", 1)[1]
            if (mod.group(1)[:10] if mod else "") >= since and self.key(path) not in self.seen:
                new.append(path)
        self.list_ok(status, total, 300)
        print(f"site's list: {total} listings, {len(new)} new")
        self.open_each(new, lambda html, url: baton.detail_row(html))

    def list_ok(self, status: int, total: int, least: int) -> None:
        if total < least:
            print(f"::warning::{self.site}'s list looks empty or changed its layout (HTTP {status}, {total} listings)")

    def ca_page(self, n: int) -> list[int]:
        """Save what's new on one California page; returns the listings' update times, in page order."""
        status, html, _ = self.read(CA_PAGE + (f"?page={n}" if n > 1 else ""))
        items = [x for x in (bizben.parse_category_page(html)[0] if status == 200 else []) if isinstance(x, dict)]
        had = self.added
        for x in items:
            parsed = bizben.parse_item(x, "California", f"ca:p{n}")
            if parsed:
                self.add(parsed[1])
        times = []
        for x in items:
            try:
                t = int(x.get("updatedAt") or x.get("createdAt") or 0)
            except (TypeError, ValueError):
                t = 0
            times.append(t // 1000 if t > 10 ** 11 else t)
        print(f"California page {n}: {len(items)} listings, {self.added - had} new", flush=True)
        return times

    def check_bizben(self) -> None:
        meta = self.state["meta"]
        hot = int(meta.get("hot") or CA_START)
        pages = {1: self.ca_page(1)}
        if not pages[1]:
            print("::warning::BizBen's results page looks empty or changed its layout; only the sweep covers it now")
            return

        def restart() -> int | None:
            """The page where the order starts again with a newer listing (inside a page, or between two)."""
            for p in sorted(set(pages) - {1}):
                t = ([pages[p - 1][-1]] if pages.get(p - 1) else []) + pages[p]
                if any(b > a + 3600 for a, b in zip(t, t[1:])):
                    return p
            return None
        order = [hot] + [p for d in range(1, CA_SEARCH) for p in (hot - d, hot + d) if p > 1]
        found = restart()
        lost = recent(meta.get("lost_utc"), self.now, BACK_OFF_HOURS)     # looked everywhere not long ago: just the usual page
        for p in order[:1 if lost else CA_SEARCH]:
            if found:
                break
            if p not in pages:
                pages[p] = self.ca_page(p)
                found = restart()
        if not found:
            print("::warning::Couldn't find where BizBen's new listings start; the sweep still covers them")
            if not lost:
                meta["lost_utc"] = just_in.stamp(self.now)
                self.changed = True
            return
        if meta.pop("lost_utc", None):
            self.changed = True
        if found != meta.get("hot"):
            print(f"new listings start on page {found} (was {meta.get('hot')})")
            meta["hot"] = found
            self.changed = True
        # A busy day: more than one page of listings since the last check.
        try:
            since = datetime.fromisoformat(meta["checked_utc"]).timestamp() - 3600
        except (KeyError, TypeError, ValueError):
            since = self.now.timestamp() - 86400
        for p in range(found, found + CA_MORE):
            if p not in pages:
                pages[p] = self.ca_page(p)
            if not pages[p] or pages[p][-1] < since:
                break

    def run(self) -> int:
        meta = self.state["meta"]
        if recent(meta.get("blocked_utc"), self.now, BACK_OFF_HOURS):
            print(f"::warning::{self.site} refused us at {meta['blocked_utc']}; waiting {BACK_OFF_HOURS} hours before asking again")
            return 0
        self.tidy()
        try:
            getattr(self, f"check_{self.site}")()
            if meta.pop("blocked_utc", None):
                self.changed = True
        except Blocked as e:
            print(f"::warning::{self.site} refused a request ({e}); staying away for {BACK_OFF_HOURS} hours")
            meta["blocked_utc"] = just_in.stamp(self.now)
            self.changed = True
        meta["checked_utc"] = just_in.stamp(self.now)
        print(f"{self.added} new listings, {self.loads} pages loaded, {len(self.state['rows'])} waiting for the next sweep")
        return self.added


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("site", choices=sorted(SITES))
    ap.add_argument("--data-dir", default=DATA_DIR)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    w = Watcher(a.site, a.data_dir)
    w.run()
    if (w.changed or not os.path.exists(w.file)) and not a.dry_run:   # nothing new: no save
        just_in.save(w.state, FIELDS, w.file)
        print("saved", w.file)
    return 0


if __name__ == "__main__":
    sys.exit(main())
