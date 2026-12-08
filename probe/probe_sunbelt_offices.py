"""One-off dry run, round 2: can Actions read Sunbelt LISTINGS (not just home pages)?
Writes probe/result2.md. Delete this folder and its workflow after the test."""
import re
import time

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
BLOCK = ("just a moment", "cf-challenge", "challenge-platform", "cf_chl_opt",
         "checking your browser", "awswaf")
s = requests.Session()
s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
out = ["# Round 2 — listing pages", ""]


def get(url):
    try:
        r = s.get(url, timeout=25)
        h = r.text or ""
        bl = [m for m in BLOCK if m in h[:6000].lower()]
        out.append(f"- {url} → {r.status_code} · {len(h):,} bytes · "
                   f"{'BLOCKED ' + ','.join(bl) if bl else 'ok'}")
        time.sleep(2)
        return h if r.status_code == 200 and not bl else ""
    except Exception as e:
        out.append(f"- {url} → ERR {type(e).__name__}")
        return ""


out.append("## sunbeltnetwork.com")
sm = get("https://www.sunbeltnetwork.com/listing-results-sitemap.xml")
locs = re.findall(r"<loc>([^<]+)</loc>", sm)
out.append(f"  - sitemap URLs: **{len(locs)}**; sample: {locs[:3]}")
idx = get("https://www.sunbeltnetwork.com/sitemap.xml")
out.append(f"  - sitemap index entries: {re.findall(r'<loc>([^<]+)</loc>', idx)[:15]}")
for p in ["https://www.sunbeltnetwork.com/business-search/business-results/",
          "https://www.sunbeltnetwork.com/business-search/business-results/page/2/",
          "https://www.sunbeltnetwork.com/business-search/business-results/page/50/"]:
    h = get(p)
    tot = re.search(r"found\s*(?:<[^>]+>)*\s*([\d,]+)\s*businesses", h)
    det = set(re.findall(r'href="([^"]*business-details/[^"]+)"', h))
    out.append(f"  - total shown: {tot.group(1) if tot else '?'}; detail links on page: {len(det)}")
    if det and "page/2" in p:
        d = sorted(det)[0]
        dh = get(d if d.startswith("http") else "https://www.sunbeltnetwork.com" + d)
        txt = re.sub(r"<[^>]+>", " ", dh)
        for k in ["Asking Price", "Cash Flow", "Gross Revenue"]:
            m = re.search(k + r"[^$\d]{0,40}(\$[\d.,]+[kmKM]?)", txt)
            out.append(f"    - detail {k}: {m.group(1) if m else 'not found'}")

out.append("\n## sunbeltsfl.com")
h = get("https://sunbeltsfl.com/businesses-for-sale/")
links = set(re.findall(r'https://sunbeltsfl.com/listing/[^"#?\s]+', h))
out.append(f"  - /listing/ links: {len(links)}")
for sm_url in re.findall(r"<loc>([^<]+)</loc>", get("https://sunbeltsfl.com/sitemap_index.xml")):
    if "listing" in sm_url:
        out.append(f"  - {sm_url}: {len(re.findall('<loc>', get(sm_url)))} URLs")

out.append("\n## sunbeltatlanta.com")
h = get("https://www.sunbeltatlanta.com/sitemap.xml")
fs = [u for u in re.findall(r"<loc>([^<]+)</loc>", h) if "/atlanta-businesses-for-sale/" in u]
out.append(f"  - for-sale URLs in sitemap: {len(fs)} (with 'sold' in URL: {sum('sold' in u for u in fs)})")

open("probe/result2.md", "w").write("\n".join(out))
print("\n".join(out))
