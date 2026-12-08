"""One-off dry run: can GitHub Actions open Sunbelt office websites (own domains)?

For each site: fetch robots.txt, the home page and a few likely listing pages,
record status, Cloudflare/WAF markers, size, and listing-like links found.
Writes probe/result.md. Delete this folder and its workflow after the test.
"""
import re
import time
import urllib.parse

import requests

SITES = [
    "https://www.sunbeltmidwest.com",
    "https://www.tnma.com",
    "https://www.sunbeltatlanta.com",
    "https://sunbeltsfl.com",
    "https://www.sunbeltorlando.com",
    "https://www.hubcommercial.com",
    "https://www.sunbeltnetwork.com",  # control: expected blocked
]
GUESS_PATHS = ["/businesses-for-sale/", "/listings/", "/buy-a-business/", "/sitemap.xml",
               "/sitemap_index.xml"]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
BLOCK_MARKERS = ("just a moment", "cf-challenge", "challenge-platform", "cf_chl_opt",
                 "checking your browser", "captcha", "access denied", "awswaf")
LISTING_WORDS = ("listing", "business-for-sale", "businesses-for-sale", "for-sale", "opportunit")

s = requests.Session()
s.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})


def fetch(url):
    try:
        r = s.get(url, timeout=25, allow_redirects=True)
        html = r.text or ""
        low = html[:6000].lower()
        blocked = [m for m in BLOCK_MARKERS if m in low]
        return r.status_code, r.url, len(html), blocked, html, r.headers.get("server", "")
    except Exception as e:
        return "ERR", url, 0, [type(e).__name__], "", ""


def listing_links(base, html):
    host = urllib.parse.urlparse(base).netloc.replace("www.", "")
    out = set()
    for href in re.findall(r'href=["\']([^"\'#]+)', html):
        u = urllib.parse.urljoin(base, href)
        p = urllib.parse.urlparse(u)
        if host in p.netloc and any(w in p.path.lower() for w in LISTING_WORDS):
            out.add(u.split("?")[0])
    for loc in re.findall(r"<loc>([^<]+)</loc>", html):
        if any(w in loc.lower() for w in LISTING_WORDS):
            out.add(loc.strip())
    return sorted(out)


lines = ["# Sunbelt office sites — GitHub Actions dry run", ""]
for site in SITES:
    lines.append(f"## {site}")
    found = set()
    for path in ["/robots.txt", "/"] + GUESS_PATHS:
        code, final, size, blocked, html, server = fetch(site + path)
        flag = "BLOCKED " + ",".join(blocked) if blocked else "ok"
        lines.append(f"- `{path}` → {code} · {size:,} bytes · server={server or '-'} · {flag}"
                     + (f" · ended at {final}" if final.rstrip('/') != (site + path).rstrip('/') else ""))
        if path == "/robots.txt" and code == 200 and not blocked:
            dis = [l.strip() for l in html.splitlines() if l.lower().startswith(("disallow", "sitemap"))]
            lines.append("  - robots: " + ("; ".join(dis[:12]) or "(no rules)"))
        elif code == 200 and not blocked:
            found.update(listing_links(final, html))
        time.sleep(1.5)
    lines.append(f"- listing-like links found: **{len(found)}**")
    for u in list(found)[:12]:
        lines.append(f"  - {u}")
    lines.append("")

open("probe/result.md", "w").write("\n".join(lines))
print("\n".join(lines))
