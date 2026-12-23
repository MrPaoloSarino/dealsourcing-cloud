"""Checks for the BizBen / FCBB / Baton quick check, with pretend sites. Run: python bfs/test_watch_lists.py"""
import csv
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import just_in  # noqa: E402
import watch_lists as wl  # noqa: E402
from publish import FIELDS  # noqa: E402

NOW = datetime(2026, 12, 23, 1, 0, tzinfo=timezone.utc)
later = lambda m: NOW + timedelta(minutes=m)  # noqa: E731


def setup(site, paths):
    d = tempfile.mkdtemp()
    rows = [[{"path": p, "title": p, "first_seen": "2026-12-01", "last_seen": "2026-12-22", "location": "", "kind": 0}.get(k) for k in FIELDS] for p in paths]
    with open(os.path.join(d, f"{site}.json"), "w") as f:
        json.dump({"meta": {"baseline_date": "2026-11-18", "last_full_crawl_utc": "2026-12-22T23:00+00:00"}, "fields": FIELDS, "rows": rows}, f)
    return d


def check(site, d, pages, now=NOW):
    asked = []

    def get(url):
        asked.append(url.replace(wl.SITES[site]["base"], ""))
        return pages.get(url, (404, "not found"))
    w = wl.Watcher(site, d, get=get, delay=0, now=now)
    w.run()
    if w.changed:
        just_in.save(w.state, FIELDS, w.file)
    return w, asked


# ---------- FCBB ----------
P = wl.fcbb.PREFIX
known = [f"shop-{i}-10-{20000 + i}" for i in range(250)]
xml = lambda extra=(): "".join(f"<url><loc>{P}{p}</loc></url>" for p in [*known, *extra]) + f"<url><loc>{P}test-sample-1-99999</loc></url><url><loc>https://fcbb.com/es/listing-property/x-1-88888</loc></url>"  # noqa: E731
DETAIL = ("<h1>Reno Vape Shop</h1><p>Request Information</p><p>Established franchise location with royalty of 6%.</p><p>Listing Number:</p><p>1</p><p>Location:</p><p>Reno, NV</p>"
          "<p>Listed Price:</p><p>$300,000</p><p>Total Income:</p><p>$120,000</p>")
d = setup("fcbb", known)
w, asked = check("fcbb", d, {wl.fcbb.SITEMAP: (200, xml())})
assert w.added == 0 and not w.changed and asked == ["https://fcbb.com/sitemap.xml"], "quiet check: one page, no save"
site = {wl.fcbb.SITEMAP: (200, xml(["vape-1-26172", "dead-1-26173"])), P + "vape-1-26172": (200, DETAIL)}
w, asked = check("fcbb", d, site, later(30))
r = w.state["rows"][0]
assert w.added == 1 and (r["title"], r["state"], r["price"], r["cash_flow"]) == ("Reno Vape Shop", "NV", 300000, 120000), r
assert r["broker"].startswith("First Choice") and "franchise" in r["flags"] and w.state["details"]["vape-1-26172"]["t"]
assert w.state["found"] == {"vape-1-26172": "2026-12-23T01:30+00:00"} and list(w.state["skip"]) == ["dead-1-26173"]
w, asked = check("fcbb", d, site, later(45))
assert not w.changed and len(asked) == 1, "a dead page isn't opened again"

# The sweep then publishes it: keeps our time, one row, and the quick check lets go of its copy.
run = tempfile.mkdtemp()
with open(os.path.join(run, "listings.csv"), "w", newline="") as f:
    c = csv.DictWriter(f, fieldnames=wl.fcbb.FIELDS)
    c.writeheader()
    c.writerow({**wl.fcbb.parse_detail(DETAIL, P + "vape-1-26172", 1)})
subprocess.run([sys.executable, os.path.join(HERE, "publish.py"), os.path.join(run, "listings.csv"), "--data", os.path.join(d, "fcbb.json"),
                "--prefix", P, "--label", "FCBB"], check=True, stdout=subprocess.DEVNULL)
blob = json.load(open(os.path.join(d, "fcbb.json")))
assert blob["meta"]["found"]["vape-1-26172"] == "2026-12-23T01:30+00:00"
assert sum(x[0] == "vape-1-26172" for x in blob["rows"]) == 1
w, _ = check("fcbb", d, site, later(60))
assert w.added == 0 and w.state["rows"] == [] and w.changed

# Refused: stops, stays away two hours, then asks again. One odd page is not a block.
w, asked = check("fcbb", d, {wl.fcbb.SITEMAP: (403, "")}, later(75))
assert "blocked_utc" in w.state["meta"]
assert check("fcbb", d, site, later(90))[1] == [] and len(check("fcbb", d, site, later(200))[1]) == 1
odd = {wl.fcbb.SITEMAP: (200, xml(["odd-1-26180", "ok-1-26179"])), P + "odd-1-26180": (403, ""), P + "ok-1-26179": (200, DETAIL)}
w, _ = check("fcbb", d, odd, later(215))
assert w.added == 1 and "blocked_utc" not in w.state["meta"], w.state["meta"]
many = [f"no-{i}-{26200 + i}" for i in range(5)]
w, asked = check("fcbb", d, {wl.fcbb.SITEMAP: (200, xml(many)), **{P + p: (403, "") for p in many}}, later(230))
assert "blocked_utc" in w.state["meta"] and len(asked) == 4

# ---------- Baton ----------
uid = lambda i: f"{i:08d}-0000-4000-8000-000000000000"  # noqa: E731
kb = [f"biz-{i}/{uid(i)}" for i in range(320)]
B = wl.baton.BASE
L = {"slug": "gym-fl", "business_id": uid(900), "name": "Gym", "status": "LIVE", "asking_price": 500000,
     "financials": {"adjusted_free_cash_flow": 200000, "gross_revenue": 900000}, "locations": [{"address": {"city": "Tampa", "state": "FL"}}]}
ctx = {"state": {"loaderData": {"features/search/listing/Listing": {"dehydratedState": {"queries": [{"state": {"data": {"listing": L}}}]}}}}}
page = f"<script>window.__remixContext = {json.dumps(ctx)};</script>"
loc = lambda p, day: f"<url><loc>{B}{p}</loc><lastmod>{day}</lastmod></url>"  # noqa: E731
sm = "".join(loc(p, "2026-12-22") for p in kb) + loc(f"renamed/{uid(5)}", "2026-12-22") + loc(f"old-one/{uid(901)}", "2026-06-30") + loc(f"gym-fl/{uid(900)}", "2026-12-22")
d = setup("baton", kb)
w, asked = check("baton", d, {wl.baton.SITEMAP: (200, sm), f"{B}gym-fl/{uid(900)}": (200, page)})
assert w.added == 1 and len(asked) == 2, (asked, "renamed and old entries must not be opened")
r = w.state["rows"][0]
assert (r["title"], r["state"], r["price"], r["cash_flow"], r["status"]) == ("Gym", "FL", 500000, 200000, "for_sale"), r
w, asked = check("baton", d, {wl.baton.SITEMAP: (200, sm)}, later(15))
assert not w.changed and len(asked) == 1

# ---------- BizBen ----------
Z = wl.bizben.BASE
t = lambda hours: int((NOW - timedelta(hours=hours)).timestamp() * 1000)  # noqa: E731


def ca(n, *items, extra=""):
    res = [{"entityId": f"#POST#{i}", "urlPath": f"biz-{i}", "title": f"Biz {i}" + extra, "status": "active", "postingType": kind, "askingPrice": 250000,
            "cashFlow": 90000, "city": "Fresno", "state": "California", "description": "A shop.", "updatedAt": t(h), "createdAt": t(h)} for i, h, kind in items]
    s = json.dumps('"categoryPageResult":' + json.dumps({"results": res, "itemCount": 400, "pageCount": 10}))
    return {wl.CA_PAGE + (f"?page={n}" if n > 1 else ""): (200, f'self.__next_f.push([1,{s}])')}


S = "forSale"
paid = {}
for n in range(1, 13):
    paid.update(ca(n, *[(1000 * n + i, 10 + 20 * n + i, S) for i in range(4)]))
known = [f"biz-{1000 * n + i}" for n in range(1, 13) for i in range(4)] + ["biz-5001", "biz-5002"]
site = {**paid, **ca(8, (8000, 170, S), (8001, 171, S), (77001, 0.6, S), (77002, 1, "commercialForLease"), (5001, 30, S))}
d = setup("bizben", known)
w, asked = check("bizben", d, site)
assert [r["path"] for r in w.state["rows"]] == ["biz-77001"] and len(asked) == 2 and w.state["meta"]["hot"] == 8, (asked, w.state["rows"])
r = w.state["rows"][0]
assert (r["location"], r["state"], r["price"], r["cash_flow"]) == ("Fresno, California", "CA", 250000, 90000), r
w, asked = check("bizben", d, site, later(15))
assert not w.changed and len(asked) == 2, "quiet check: two pages, no save"
# The restart moved to the edge between pages 9 and 10: found again, and remembered.
site = {**paid, **ca(10, (77003, 0.2, S), (77001, 0.6, S), (5001, 30, S))}
w, asked = check("bizben", d, site, later(30))
assert w.added == 1 and w.state["meta"]["hot"] == 10 and len(asked) <= 6, (asked, w.state["meta"])
# A busy day: the new ones run over onto the next page. A new paid listing sits on page 1.
site = {**paid, **ca(1, (77009, 0.1, S), (1001, 31, S)), **ca(10, (10000, 400, S), (77010, 0.1, S), (77011, 0.2, S)), **ca(11, (77012, 0.3, S), (5001, 30, S))}
w, asked = check("bizben", d, site, later(45))
assert w.added == 4 and len(asked) == 3, (asked, w.added)
# No restart anywhere: gives up after a fixed number of pages and says so.
w, asked = check("bizben", d, paid, later(60))
assert w.added == 0 and len(asked) <= wl.CA_SEARCH + 1
w, asked = check("bizben", d, paid, later(75))
assert len(asked) == 2 and not w.changed, "lost: one full look, then only the usual page for two hours"

# Half an emoji in an ad must not stop the save (it crashed the BizBen sweep on 23 Dec 2026).
d = setup("bizben", known)
w, asked = check("bizben", d, {**paid, **ca(8, (8000, 170, S), (77020, 0.6, S), extra=" \ud83d deal \U0001F525")})
saved = just_in.load(w.file)["rows"]
assert w.added == 1 and "deal \U0001F525" in saved[0]["title"] and "\ud83d" not in saved[0]["title"], saved

print("all quick-check checks passed")
