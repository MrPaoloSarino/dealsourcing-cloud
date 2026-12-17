import sys, re, json, time
sys.path.insert(0, "bfs")
from scrape_bfs import http, HEADERS, IMPERSONATE, is_blocked
blob = json.load(open("docs/data/bfs.json")); have = {r[0] for r in blob["rows"]}
print("our data:", blob["meta"]["updated_utc"], len(have))
s = http.Session(); B = "https://us.businessesforsale.com/us/"
for u in ["sitemap/listings/1", "sitemap/listings/2", "search/businesses-for-sale.rss", "search/businesses-for-sale-in-florida.rss"]:
    t = time.time(); r = s.get(B + u, headers=HEADERS, timeout=60, **IMPERSONATE); x = r.text
    print("PROBE", u, "HTTP", r.status_code, "blocked", is_blocked(r.status_code, x), len(x), "bytes", round(time.time() - t, 1), "s",
          {k: r.headers.get(k) for k in ("cache-control", "age", "last-modified", "etag", "cf-cache-status", "date")})
    if "listings" in u:
        l = [a.split("/us/", 1)[1] for a in re.findall(r"<loc>\s*(\S+?)\s*</loc>", x) if a.endswith(".aspx") and "/us/" in a]
        new = [p for p in l if p not in have]
        print("PROBE   links", len(l), "unknown to us", len(new), "last:", l[-3:])
        for p in new[-30:]: print("PROBE     ", p)
    else:
        print("PROBE   items", x.count("<item>"), re.findall(r"<pubDate>(.*?)</pubDate>", x)[:8])
    time.sleep(3)
