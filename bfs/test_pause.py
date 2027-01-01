"""Checks for what the BusinessesForSale jobs do when the site refuses them, with a pretend site.
Run: python bfs/test_pause.py"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fetch_details  # noqa: E402
import pause  # noqa: E402
import scrape_bfs  # noqa: E402
import watch_new  # noqa: E402
from publish import FIELDS, PREFIX  # noqa: E402

NOW = datetime.now(timezone.utc)
ago = lambda h: (NOW - timedelta(hours=h)).isoformat(timespec="minutes")  # noqa: E731
REFUSAL = "<html><head><title>Access &amp; denied</title></head><body>no</body></html>"
card = lambda p: (f'<article class="result"><div class="result-header"><h2><a href="/us/{p}.aspx">{p}</a></h2></div>'  # noqa: E731
                  "Location: Tulsa, Oklahoma, US Details: <dl><dt>Asking Price:</dt><dd>$500,000</dd></dl></article>")
pages = lambda n: {scrape_bfs.page_url(i): card(f"p{i}-a") + card(f"p{i}-b") for i in range(1, n + 1)}  # noqa: E731
asked: list[str] = []


def sweep(site, meta, watched=None, details_exit=0, args=("--pages", "0")):
    """Run one cloud sweep in an empty folder; returns (exit code, log, bfs.json meta after the save step, folder)."""
    d = tempfile.mkdtemp()
    os.makedirs(os.path.join(d, "docs", "data"))
    os.chdir(d)
    json.dump({"meta": {"baseline_date": "2026-11-18", "last_full_crawl_utc": ago(5), **meta}, "fields": FIELDS, "rows": []}, open("docs/data/bfs.json", "w"))
    if watched:
        json.dump({"meta": watched}, open("docs/data/just_in.json", "w"))
    asked.clear()
    scrape_bfs.REFUSED.clear()

    class Session:
        def get(self, url, **_):
            asked.append(url)
            if url in site:
                return SimpleNamespace(status_code=200, text=site[url], headers={})
            return SimpleNamespace(status_code=site.get("else", 404), text=REFUSAL, headers={"Server": "pretend", "Set-Cookie": "secret=1", "Retry-After": "60"})

    real_run, ran = subprocess.run, []

    def run(cmd, **k):
        ran.append(cmd)
        return SimpleNamespace(returncode=details_exit if isinstance(cmd, list) else 0)
    scrape_bfs.http = SimpleNamespace(Session=Session)
    scrape_bfs.time = SimpleNamespace(sleep=lambda s: None)
    scrape_bfs.subprocess = SimpleNamespace(run=run)
    sys.argv = ["scrape_bfs.py", *args, "--checkpoint-cmd", "true"]
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        code = scrape_bfs.main()
    if os.path.exists("out/bfs_listings.csv"):      # the workflow's last step
        p = real_run([sys.executable, os.path.join(HERE, "publish.py")], capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
    return code, log.getvalue(), json.load(open("docs/data/bfs.json"))["meta"], d


# 1. Refused on page 3, last good sweep 5 hours ago: ends quietly, keeps what it read, notes the time and the page.
code, log, meta, d = sweep({**pages(2), "else": 403}, {"last_good_utc": ago(5)})
assert code == 0 and "::error::" not in log, (code, log)
assert meta["refused"]["utc"] >= ago(0.1) and meta["refused"]["status"] == 403 and meta["refused"]["where"] == "results page 3", meta
assert meta["last_good_utc"] == ago(5) and meta["tracked"] == 4, meta
assert 'HTTP 403, page title "Access & denied" (server: pretend, retry-after: 60)' in log, log
saved = json.load(open("out/refused_page.json"))
assert open("out/refused_page.html").read() == REFUSAL and saved["status"] == 403 and "set-cookie" not in saved["headers"], saved
assert meta["last_full_crawl_utc"] == ago(5), "a refused run never counts as a full crawl"

# 2. The same, but nothing has got through for more than a day: fails, so GitHub sends an email.
code, log, meta, _ = sweep({"else": 403}, {"last_good_utc": ago(25)})
assert code == 1 and "::error::BusinessesForSale has refused every sweep since" in log and meta["refused"], (code, log)

# 3. Refused an hour ago, by a sweep or by the 15-minute watcher: the sweep doesn't ask the site anything.
for m, w in (({"refused": {"utc": ago(1)}}, None), ({}, {"blocked_utc": ago(1.9)})):
    code, log, meta, _ = sweep(pages(2), {"last_good_utc": ago(5), **m}, w)
    assert code == 0 and not asked and "no sweep until 2 hours after that" in log, (code, asked, log)
code, _, _, _ = sweep(pages(2), {"last_good_utc": ago(30), "refused": {"utc": ago(1)}})
assert code == 1 and not asked, "paused, and a day without a good sweep"

# 4. The pause is over and the site answers: a normal sweep, and the refusal is forgotten.
code, log, meta, _ = sweep(pages(4), {"last_good_utc": ago(30), "refused": {"utc": ago(2.1)}, "refused_utc": ago(1)}, {"blocked_utc": ago(3)})
assert code == 0 and asked and "refused" not in meta and "refused_utc" not in meta and meta["last_good_utc"] >= ago(0.1) and meta["last_full_crawl_utc"] >= ago(0.1), meta

# 5. The results pages were fine but the listing pages were refused: a good sweep, and everyone pauses.
code, log, meta, _ = sweep(pages(3), {"last_good_utc": ago(5)}, details_exit=scrape_bfs.REFUSED_EXIT)
assert code == 0 and meta["refused"]["utc"] >= ago(0.1) and meta["last_good_utc"] >= ago(0.1), meta

# 5b. The site has an error (HTTP 500) instead: the sweep stops, but that is no refusal, so nobody pauses.
code, log, meta, _ = sweep({**pages(2), "else": 500}, {"last_good_utc": ago(5)})
assert code == 0 and "refused" not in meta, (code, meta)

# 6. Not refused but nothing could be read (a new layout): still fails, as before. Older data without last_good_utc works.
code, _, _, _ = sweep({scrape_bfs.page_url(1): "<p>new look</p>", scrape_bfs.page_url(2): "<p>new look</p>"}, {})
assert code == 1
code, _, _, _ = sweep({"else": 403}, {})
assert code == 0, "falls back to the last full crawl, 5 hours ago"

# 7. The watcher stays away after a sweep was refused, and asks again when the pause is over.
for hours, loads in ((1, False), (2.1, True)):
    d = tempfile.mkdtemp()
    json.dump({"meta": {"baseline_date": "2026-11-18", "refused": {"utc": ago(hours)}}, "fields": FIELDS, "rows": []}, open(os.path.join(d, "bfs.json"), "w"))
    n = []
    with contextlib.redirect_stdout(io.StringIO()):
        watch_new.Watcher(d, get=lambda u: (n.append(u), (404, ""))[1], delay=0, now=NOW).run()
    assert bool(n) == loads, (hours, n)

# 8. fetch_details.py tells the sweep when it was refused.
d = tempfile.mkdtemp()
os.chdir(d)
row = lambda i: [{"path": f"x{i}.aspx", "title": "x", "first_seen": "2026-12-01", "last_seen": NOW.date().isoformat(), "kind": 0}.get(k) for k in FIELDS]  # noqa: E731
json.dump({"meta": {"base": PREFIX, "gone_before": ""}, "fields": FIELDS, "rows": [row(i) for i in range(9)]}, open("bfs.json", "w"))
for status, want, opened in ((403, scrape_bfs.REFUSED_EXIT, 3), (404, 0, 9)):
    calls = []
    fetch_details.fetch = lambda s, u, tries=2: (calls.append(u), (status, REFUSAL))[1]
    fetch_details.time = SimpleNamespace(sleep=lambda s: None)
    fetch_details.REFUSED.update(url="u", status=status, headers={}, page=REFUSAL)
    sys.argv = ["fetch_details.py", "--data", "bfs.json", "--text-dir", "text", "--out", "out"]
    with contextlib.redirect_stdout(io.StringIO()):
        assert fetch_details.main() == want, status
    assert len(calls) == opened, calls
assert os.path.exists("out/refused_page.html")

# 9. Broken pages (HTTP 500) are skipped and left alone for 3 days, so the ones behind them still get read.
#    A path that is a full address is opened as it is.
PAGE = '<h1>x For Sale</h1><div class="overview-details"></div><div id="main-listing-content"><p class="listing-paragraph">Good text.</p></div>'
UK = "https://uk.businessesforsale.com/uk/shop.aspx"
rows = [row(i) for i in range(6)] + [[UK if k == "path" else v for k, v in zip(FIELDS, row(0))]]
json.dump({"meta": {"base": PREFIX, "gone_before": ""}, "fields": FIELDS, "rows": rows}, open("bfs.json", "w"))
calls = []
fetch_details.fetch = lambda s, u, tries=2: (calls.append(u), (500, "oops") if u.split("/")[-1] in ("x0.aspx", "x1.aspx", "x2.aspx", "x3.aspx") else (200, PAGE))[1]
sys.argv = ["fetch_details.py", "--data", "bfs.json", "--text-dir", "text2", "--out", "out"]
with contextlib.redirect_stdout(io.StringIO()) as log:
    assert fetch_details.main() == 0
assert UK in calls and len(calls) == 7 and "read 3," in log.getvalue() and "gave an error 4" in log.getvalue(), (calls, log.getvalue())
calls.clear()
with contextlib.redirect_stdout(io.StringIO()):
    fetch_details.main()
assert not calls, "nothing to open again the same day"
texts = fetch_details.load_texts("bfs", "text2")
assert texts["x0.aspx"]["e"] == 1 and "e" not in texts["x5.aspx"] and texts[UK]["t"] == "Good text."
texts["x0.aspx"]["d"] = (NOW.date() - timedelta(days=4)).isoformat()
blob = [dict(zip(FIELDS, r)) for r in rows]
assert fetch_details.plan(blob, texts, "", NOW.date(), 10) == ["x0.aspx"], "tried again after 3 days"
r = {"path": "x0.aspx", "last_seen": "2026-01-01", "status": "", "broker": "B", "category": "C", "flags": "", "price": 5}
from publish import apply_details  # noqa: E402
apply_details(r, texts["x0.aspx"])
assert (r["broker"], r["category"], r["price"], r["status"]) == ("B", "C", 5, ""), r
# the site itself is down: gives up after 10 errors in a row, without a pause
json.dump({"meta": {"base": PREFIX, "gone_before": ""}, "fields": FIELDS, "rows": [row(i) for i in range(30)]}, open("bfs.json", "w"))
calls.clear()
fetch_details.fetch = lambda s, u, tries=2: (calls.append(u), (500, "challenge-platform"))[1]
sys.argv[4] = "text3"
with contextlib.redirect_stdout(io.StringIO()):
    assert fetch_details.main() == 0 and len(calls) == 10, calls

assert pause.describe(0, None, "") == 'HTTP 0, page title "none"'
print("all pause checks passed")
