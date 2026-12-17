"""Checks for the 15-minute watcher, with a pretend site. Run: python bfs/test_watch.py"""
import csv
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import just_in  # noqa: E402
import watch_new  # noqa: E402
from publish import FIELDS, PREFIX  # noqa: E402
from scrape_bfs import page_url  # noqa: E402
from text_store import save_texts  # noqa: E402

NOW = datetime(2026, 12, 18, 4, 34, tzinfo=timezone.utc)
PAGE = """<h1>{t} For Sale</h1><div id="address"><span>Tulsa</span> , <span>Oklahoma</span> , US</div><ul class="listing-status"></ul>
<div class="overview-details"><dl><dt>Asking Price:</dt><dd>$500,000</dd></dl><dl><dt>Cash Flow:</dt><dd>$200,000</dd></dl></div>
<div id="main-listing-content"><p class="listing-paragraph">Established franchise location with royalty of 6%.</p></div>
<div class="broker-details"><h4>Sample Brokers</h4></div>"""


def card(p):
    return (f'<article class="result"><div class="result-header"><h2><a href="/us/{p}.aspx">{p}</a></h2></div>Location: Tulsa, Oklahoma, US Details: '
            "<dl><dt>Asking Price:</dt><dd>$500,000</dd></dl></article>")


def results(*paths):
    return "".join(card(p) for p in paths)


def sitemap(**entries):
    return "".join(f"<url><loc>{PREFIX}{p.replace('_', '-')}.aspx</loc><lastmod>{d}</lastmod></url>" for p, d in entries.items())


def setup(site, rows, meta=None, just=None):
    d = tempfile.mkdtemp()
    full = [[{"path": p + ".aspx", "title": p, "first_seen": fs, "last_seen": fs, "location": "", "kind": 0}.get(k) for k in FIELDS] for p, fs in rows]
    with open(os.path.join(d, "bfs.json"), "w") as f:
        json.dump({"meta": {"baseline_date": "2026-11-18", **(meta or {})}, "fields": FIELDS, "rows": full}, f)
    if just:
        with open(os.path.join(d, "just_in.json"), "w") as f:
            json.dump(just, f)
    asked = []

    def get(url):
        asked.append(url.replace(PREFIX, ""))
        return site.get(url, (404, "not found"))
    return d, asked, watch_new.Watcher(d, get=get, delay=0, now=NOW)


RECENT = [(f"r{i}", "2026-12-17") for i in range(30)]
OLD = [(f"o{i}", "2026-11-18") for i in range(30)]
o = [p for p, _ in OLD]
site = {page_url(1): (200, results("o1", "top-new")), page_url(78): (200, results(*o[:9])), page_url(79): (200, results(*o[9:18])),
        page_url(80): (200, results("fresh-a", "r1", "r2", "r3")), page_url(81): (200, results("r4", "r5", "r6")),
        PREFIX + "sitemap/listings/1": (200, sitemap(o2="2026-12-18", back_again="2026-05-01")),
        PREFIX + "sitemap/listings/2": (200, sitemap(fresh_a="2026-12-18", only_in_list="2026-12-18", dead="2026-12-18"))}
for p in ("top-new", "fresh-a", "only-in-list"):
    site[PREFIX + p + ".aspx"] = (200, PAGE.format(t=p))

# 1. Finds new ones on page 1, on the hot pages and in the list; ignores known, old and dead ones.
d, asked, w = setup(site, RECENT + OLD, {"new_today_by_page": {"1": 5, "80": 13, "81": 9}})
assert w.run() == 3, w.state["rows"]
got = {r["path"]: r for r in w.state["rows"]}
assert set(got) == {"top-new.aspx", "fresh-a.aspx", "only-in-list.aspx"}, got
r = got["only-in-list.aspx"]
assert (r["title"], r["location"], r["state"], r["price"], r["cash_flow"]) == ("only-in-list", "Tulsa, Oklahoma, US", "OK", 500000, 200000), r
assert r["broker"] == "Sample Brokers" and r["flags"] == "franchise" and r["first_seen"] == "2026-12-18", r
assert w.state["found"]["fresh-a.aspx"] == "2026-12-18T04:34+00:00" and w.state["skip"] == {"dead.aspx": "2026-12-18"}
assert w.state["meta"]["hot"] == 80 and w.changed
just_in.save(w.state, FIELDS, w.file)

# 2. A check 15 minutes later: nothing new, five pages at most, nothing to save, the list is left alone.
n = []
w2 = watch_new.Watcher(d, get=lambda u: (n.append(u), site.get(u, (404, "")))[1], delay=0, now=NOW.replace(minute=49))
assert w2.run() == 0 and not w2.changed and len(n) == 4 and not any("sitemap" in u for u in n), (n, w2.changed)

# 3. The next sweep saves them with the watcher's date, time, broker and text.
run = os.path.join(d, "out")
os.makedirs(run)
with open(os.path.join(run, "bfs_listings.csv"), "w", newline="") as f:
    wr = csv.DictWriter(f, ["source", "kind", "url", "title", "asking_price", "cash_flow", "ebitda", "revenue", "location", "page", "description", "status", "card_text"])
    wr.writeheader()
    for p in ("fresh-a", "seen-by-sweep", "r1"):
        wr.writerow({"source": "BusinessesForSale", "kind": "listing", "url": PREFIX + p + ".aspx", "title": p, "location": "Tulsa, Oklahoma, US", "page": 80})
out = subprocess.run([sys.executable, os.path.join(HERE, "publish.py"), os.path.join(run, "bfs_listings.csv"), "--data", os.path.join(d, "bfs.json")],
                     capture_output=True, text=True)
assert out.returncode == 0, out.stderr
blob = json.load(open(os.path.join(d, "bfs.json")))
rows = {r[0]: dict(zip(blob["fields"], r)) for r in blob["rows"]}
assert rows["fresh-a.aspx"]["first_seen"] == "2026-12-18" and rows["fresh-a.aspx"]["broker"] == "Sample Brokers", rows["fresh-a.aspx"]
assert set(blob["meta"]["found"]) <= {"fresh-a.aspx", "seen-by-sweep.aspx"} and "seen-by-sweep.aspx" in blob["meta"]["found"], blob["meta"]
assert any("fresh-a.aspx" in json.load(open(os.path.join(d, "text", x))) for x in os.listdir(os.path.join(d, "text")))

# 4. After the sweep the watcher forgets what the sweep saved, and keeps the rest.
w3 = watch_new.Watcher(d, get=lambda u: site.get(u, (404, "")), delay=0, now=NOW.replace(minute=49))
w3.run()
assert {r["path"] for r in w3.state["rows"]} == {"top-new.aspx", "only-in-list.aspx"} and "fresh-a.aspx" not in w3.state["details"]
assert "fresh-a.aspx" in w3.state["found"] and w3.changed

# 5. New listings moved two pages up overnight: it follows them.
moved = {**site, page_url(77): (200, results(*o[18:26])), page_url(78): (200, results("n1", "n2", "n3", "n4")), page_url(79): (200, results("n5", "n6", "n7"))}
d5, asked, w5 = setup(moved, RECENT + OLD, {"new_today_by_page": {"80": 13}})
w5.run()
assert w5.state["meta"]["hot"] == 78, w5.state["meta"]

# 6. Refused halfway: keeps what it had, then stays away for two hours, then tries again.
stop = {**site, PREFIX + "fresh-a.aspx": (403, "Attention Required")}
d6, asked, w6 = setup(stop, RECENT + OLD, {"new_today_by_page": {"80": 13}})
w6.run()
assert [r["path"] for r in w6.state["rows"]] == ["top-new.aspx"] and w6.state["meta"]["blocked_utc"] and w6.changed
just_in.save(w6.state, FIELDS, w6.file)
for hour, loads in ((5, False), (7, True)):
    n = []
    watch_new.Watcher(d6, get=lambda u: (n.append(u), site.get(u, (404, "")))[1], delay=0, now=NOW.replace(hour=hour)).run()
    assert bool(n) == loads, (hour, n)

# 7. The very first check, without any hint of where new listings are, still works from the list.
d7, asked, w7 = setup(site, RECENT + OLD)
assert w7.run() == 3 and w7.loads < 10
save_texts("bfs", {}, os.path.join(d7, "text"))
print("all watcher checks passed")
