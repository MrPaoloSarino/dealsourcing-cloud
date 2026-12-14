"""One-off probe: can GitHub Actions open each candidate brokerage? (delete after use)

Loads each site's listing page(s) with plain HTTP (curl_cffi, Chrome fingerprint) and records
HTTP status, size, page title, bot-block signs and how many listing-like links the page has.
Transworld also gets its listings sitemap, one listing page and its JSON API (the old desktop path).
Writes probe/results.json (committed by the workflow so it can be read without signing in).
"""
from __future__ import annotations
import json, re, time
from datetime import datetime, timezone
from curl_cffi import requests

BLOCK = ("just a moment", "cf-chl", "attention required", "access denied", "captcha",
         "request unsuccessful", "incapsula", "_incapsula_", "px-captcha", "perimeterx",
         "awswaf", "akamai", "are you a robot", "verify you are human")

SITES = {
    "Transworld": ["https://www.tworld.com/businesses-for-sale/",
                   "https://www.tworld.com/sitemap/office-listings.xml"],
    "LINK Business": ["https://linkbusiness.com/businesses-for-sale",
                      "https://linkbusiness.com/businesses-for-sale?page=2"],
    "Viking Mergers": ["https://www.vikingmergers.com/businesses-for-sale/"],
    "Murphy Business": ["https://murphybusiness.com/businesses-for-sale/",
                        "https://murphybusiness.com/business-brokerage/view-our-listings/?pg=1"],
    "Synergy BB": ["https://synergybb.com/businesses-for-sale/"],
    "KC Apex": ["https://www.kcapex.com/", "https://www.kcapex.com/businesses-for-sale/"],
    "Calder Group": ["https://www.caldergr.com/businesses-for-sale/"],
    "Hedgestone": ["https://hedgestoneadvisors.com/businesses-for-sale/"],
    "Website Closers": ["https://www.websiteclosers.com/businesses-for-sale/"],
    "Quiet Light": ["https://quietlight.com/listings/"],
    "AZ Business Brokers": ["https://www.azbusinessbrokers.com/"],
    "PBS Brokers": ["https://www.pbsbrokers.com/businesses/?_sft_status=for-sale"],
}

HEAD = {"Accept-Language": "en-US,en;q=0.9"}


def look(s, url, method="GET", **kw):
    t = time.time()
    try:
        r = s.request(method, url, headers={**HEAD, **kw.pop("headers", {})}, timeout=30,
                      impersonate="chrome", **kw)
        txt = r.text or ""
        low = txt[:20000].lower()
        title = re.search(r"<title[^>]*>(.*?)</title>", txt, re.S | re.I)
        links = set(re.findall(r'href="([^"]*(?:listing|business-for-sale|businesses-for-sale|/business/|/businesses/)[^"]*)"', txt, re.I))
        locs = re.findall(r"<loc>\s*([^<\s]+)", txt)
        return {
            "url": url, "method": method, "status": r.status_code, "final_url": str(r.url),
            "bytes": len(txt), "secs": round(time.time() - t, 1),
            "title": (title.group(1).strip()[:90] if title else ""),
            "block_signs": [m for m in BLOCK if m in low],
            "listing_links": len(links), "sitemap_urls": len(locs),
            "json": txt.lstrip()[:1] in ("{", "["),
            "_text": txt, "_locs": locs,
        }
    except Exception as e:
        return {"url": url, "method": method, "status": 0, "error": str(e)[:200]}


def verdict(rs):
    ok = [r for r in rs if r.get("status") == 200 and not r.get("block_signs") and r.get("bytes", 0) > 3000]
    return "OPENS" if len(ok) == len(rs) else "PARTIAL" if ok else "BLOCKED"


out = {"run_utc": datetime.now(timezone.utc).isoformat(), "sites": {}}
for name, urls in SITES.items():
    s = requests.Session()
    rs = [look(s, u) for u in urls]
    if name == "Transworld":
        locs = next((r.get("_locs") for r in rs if r.get("_locs")), [])
        lst = [u for u in locs if "/listings/" in u]
        if lst:
            u = lst[0]
            rs.append(look(s, u))
            look(s, "https://www.tworld.com/sanctum/csrf-cookie")
            xs = s.cookies.get("XSRF-TOKEN")
            h = {"Referer": u, "Accept": "application/json"}
            if xs:
                from urllib.parse import unquote
                h["X-XSRF-TOKEN"] = unquote(xs)
            rs.append(look(s, f"https://www.tworld.com/api/listings/{u.rstrip('/').split('/')[-1]}",
                           method="POST", json={}, headers=h))
            rs[-1]["listings_in_sitemap"] = len(lst)
    for r in rs:
        r.pop("_text", None); r.pop("_locs", None)
    out["sites"][name] = {"verdict": verdict(rs), "checks": rs}
    print(f"{out['sites'][name]['verdict']:8} {name}", flush=True)
    for r in rs:
        print(f"    {r.get('status')} {r.get('method')} {r['url']}  {r.get('bytes','')}b "
              f"links={r.get('listing_links','')} sitemap={r.get('sitemap_urls','')} "
              f"block={r.get('block_signs','')} {r.get('error','')}", flush=True)
    time.sleep(2)

with open("probe/results.json", "w", encoding="utf-8") as f:
    json.dump(out, f, indent=2)
