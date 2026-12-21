"""One-off check: can GitHub Actions open BizBuySell with plain HTTP? Delete after use."""
import re, time, json, datetime
from curl_cffi import requests as cr

BASE = "https://www.bizbuysell.com"
PATHS = ["/robots.txt", "/", "/businesses-for-sale/", "/businesses-for-sale/2/",
         "/california-businesses-for-sale/", "/sitemap.xml"]
BLOCK = ("access denied", "errors.edgesuite.net", "px-captcha", "perimeterx", "captcha-delivery",
         "_incapsula_", "are you a human", "unusual traffic", "request unsuccessful", "just a moment")

def check(sess, path, label):
    try:
        r = sess.get(BASE + path, timeout=30)
        body = r.text or ""
        low = body.lower()
        title = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
        return {
            "client": label, "path": path, "status": r.status_code, "bytes": len(body),
            "final_url": r.url, "server": r.headers.get("server", ""),
            "title": (title.group(1).strip()[:100] if title else ""),
            "block_signs": [s for s in BLOCK if s in low],
            "listing_links": len(set(re.findall(r"/business-opportunity/[^\"'\s<>]+", body))),
            "urlstub_json": low.count("urlstub"),
            "sitemap_locs": low.count("<loc>"),
        }
    except Exception as e:
        return {"client": label, "path": path, "error": repr(e)[:200]}

out = []
for label, kw in [("chrome", {"impersonate": "chrome"}), ("plain", {})]:
    s = cr.Session(**kw)
    if not kw:
        s.headers["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    for p in PATHS:
        out.append(check(s, p, label))
        time.sleep(3)

lines = [f"# BizBuySell probe from GitHub Actions, {datetime.datetime.utcnow():%Y-%m-%d %H:%M} UTC", ""]
for o in out:
    lines.append(json.dumps(o))
open("probe/bizbuysell_result.md", "w").write("\n".join(lines) + "\n")
print("\n".join(lines))
