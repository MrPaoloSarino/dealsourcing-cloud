"""First Choice Business Brokers (fcbb.com) scraper — plain HTTP, no browser.

robots.txt allows everything and advertises https://fcbb.com/sitemap.xml.
Active listings live at /listing-property/<slug> (while sold listings move to
/sold-listing-page/<slug>). Each listing page is server-rendered HTML with:
  <h1> title, Listing Number, Category, Location, Gross Revenue, Listed Price,
  Total Income (SDE / cash flow), Office phone, and meta description.

Incremental mode (default when --cache docs/data/fcbb.json exists):
  1. Reads sitemap.xml to get all currently active /listing-property/ URLs
     (sorted newest listing number first) and all /sold-listing-page/ IDs.
  2. Fetches detail HTML for every brand-new URL plus a rotating batch of
     --refresh cached URLs so price/figure edits stay up to date in ~3 min.
  3. Carries forward unchanged live listings from the cache and tags listings
     that moved to /sold-listing-page/ as status='sold'.
When --full is passed (or no cache exists yet on the first crawl), every
active listing page in the sitemap is fetched with mid-crawl checkpoints.

Writes the standard CSV + run.json for bfs/publish.py:
    out_fcbb/listings.csv, out_fcbb/run.json
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as http
    IMPERSONATE = {"impersonate": "chrome"}
except ImportError:  # pragma: no cover
    import requests as http
    IMPERSONATE = {}

PREFIX = "https://fcbb.com/listing-property/"
SITEMAP = "https://fcbb.com/sitemap.xml"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
BLOCK_MARKERS = ("just a moment", "cf-chl", "attention required", "access denied", "captcha")
# FCBB's own dummy/test listings (e.g. ".../land-las-vegas-nevada-test-sample-business-do-not-place-inquiry....-101-23358").
# The "...." in that URL is refused by the site's firewall, which used to stop every run as "blocked".
SKIP_URL_MARKERS = ("test-sample", "do-not-place-inquiry")
# Stop the crawl only after this many refused pages in a row; a single refused page is skipped.
MAX_BLOCKED_IN_ROW = 3
FIELDS = ["source", "kind", "url", "title", "asking_price", "cash_flow", "ebitda", "revenue",
          "location", "category", "page", "card_text", "status", "full_text"]

MONEY = re.compile(r"\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(m|mm|million|k|thousand)?\b", re.I)
LISTING_ID_RE = re.compile(r"-(\d{4,6})/?$")

STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "district of columbia": "DC",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID", "illinois": "IL",
    "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR",
    "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA",
    "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "puerto rico": "PR",
}
CODES = set(STATES.values())

# Regional / metro phrases FCBB offices commonly type into Location without a state suffix
REGION_HINTS = {
    "san francisco bay area": "CA", "bay area": "CA", "silicon valley": "CA",
    "east bay": "CA", "south bay": "CA", "north bay": "CA", "inland empire": "CA",
    "southern california": "CA", "northern california": "CA", "central valley": "CA",
    "coachella valley": "CA", "antelope valley": "CA", "san fernando valley": "CA",
    "san gabriel valley": "CA", "conejo valley": "CA", "riverside county": "CA",
    "san bernardino county": "CA", "san diego county": "CA", "alameda county": "CA",
    "contra costa county": "CA", "santa clara county": "CA", "sacramento county": "CA",
    "ventura county": "CA", "placer county": "CA", "sonoma county": "CA",
    "los angeles": "CA", "san diego": "CA", "sacramento": "CA",
    "tampa bay": "FL", "emerald coast": "FL", "space coast": "FL", "treasure coast": "FL",
    "first coast": "FL", "suncoast": "FL", "gold coast": "FL", "southwest florida": "FL",
    "south florida": "FL", "central florida": "FL", "north florida": "FL",
    "pinellas county": "FL", "pinnellas county": "FL", "hillsborough county": "FL",
    "hillisborough": "FL", "broward county": "FL", "palm beach county": "FL",
    "miami-dade": "FL", "sarasota county": "FL", "manatee county": "FL", "pasco county": "FL",
    "hampton roads": "VA", "tidewater": "VA", "northern virginia": "VA",
    "dfw": "TX", "dallas/fort worth": "TX", "dallas-fort worth": "TX", "dallasfort worth": "TX",
    "dallas county": "TX", "tarrant county": "TX", "collin county": "TX", "denton county": "TX",
    "harris county": "TX", "bexar county": "TX", "travis county": "TX", "fort bend county": "TX",
    "chicagoland": "IL", "cook county": "IL", "dupage county": "IL",
    "puget sound": "WA", "king county": "WA", "snohomish county": "WA", "pierce county": "WA",
    "clark county": "NV", "las vegas": "NV", "southern nevada": "NV",
    "maricopa county": "AZ", "pima county": "AZ", "phoenix": "AZ", "tucson": "AZ",
    "front range": "CO", "denver metro": "CO",
    "twin cities": "MN", "lehigh valley": "PA", "delaware valley": "PA",
    "research triangle": "NC", "piedmont triad": "NC", "charlotte": "NC", "asheville": "NC",
    "upstate": "SC", "lowcountry": "SC",
    "wasatch front": "UT", "treasure valley": "ID",
}

# Standard US geographic area codes -> 2-letter state (excludes toll-free 800/833/844/855/866/877/888)
AREA_CODE_STATE = {
    "205": "AL", "251": "AL", "256": "AL", "334": "AL", "938": "AL",
    "907": "AK",
    "480": "AZ", "520": "AZ", "602": "AZ", "623": "AZ", "928": "AZ",
    "479": "AR", "501": "AR", "870": "AR",
    "209": "CA", "213": "CA", "279": "CA", "310": "CA", "323": "CA", "341": "CA", "350": "CA",
    "408": "CA", "415": "CA", "424": "CA", "442": "CA", "510": "CA", "530": "CA", "559": "CA",
    "562": "CA", "619": "CA", "626": "CA", "628": "CA", "650": "CA", "657": "CA", "661": "CA",
    "669": "CA", "707": "CA", "714": "CA", "747": "CA", "760": "CA", "805": "CA", "818": "CA",
    "820": "CA", "831": "CA", "840": "CA", "858": "CA", "909": "CA", "916": "CA", "925": "CA",
    "949": "CA", "951": "CA",
    "303": "CO", "719": "CO", "720": "CO", "970": "CO", "983": "CO",
    "203": "CT", "475": "CT", "860": "CT", "959": "CT",
    "302": "DE", "202": "DC",
    "239": "FL", "305": "FL", "321": "FL", "324": "FL", "352": "FL", "386": "FL", "407": "FL",
    "448": "FL", "561": "FL", "645": "FL", "656": "FL", "689": "FL", "727": "FL", "754": "FL",
    "772": "FL", "786": "FL", "813": "FL", "850": "FL", "863": "FL", "904": "FL", "941": "FL",
    "954": "FL",
    "229": "GA", "404": "GA", "470": "GA", "478": "GA", "678": "GA", "706": "GA", "762": "GA",
    "770": "GA", "912": "GA", "943": "GA",
    "808": "HI", "208": "ID", "986": "ID",
    "217": "IL", "224": "IL", "309": "IL", "312": "IL", "331": "IL", "447": "IL", "464": "IL",
    "618": "IL", "630": "IL", "708": "IL", "730": "IL", "773": "IL", "779": "IL", "815": "IL",
    "847": "IL", "861": "IL", "872": "IL",
    "219": "IN", "260": "IN", "317": "IN", "463": "IN", "574": "IN", "765": "IN", "812": "IN", "930": "IN",
    "319": "IA", "515": "IA", "563": "IA", "641": "IA", "712": "IA",
    "316": "KS", "620": "KS", "785": "KS", "913": "KS",
    "270": "KY", "364": "KY", "502": "KY", "606": "KY", "859": "KY",
    "225": "LA", "318": "LA", "337": "LA", "504": "LA", "985": "LA",
    "207": "ME",
    "227": "MD", "240": "MD", "301": "MD", "410": "MD", "443": "MD", "667": "MD",
    "339": "MA", "351": "MA", "413": "MA", "508": "MA", "617": "MA", "774": "MA", "781": "MA", "857": "MA", "978": "MA",
    "231": "MI", "248": "MI", "269": "MI", "313": "MI", "517": "MI", "586": "MI", "616": "MI",
    "679": "MI", "734": "MI", "810": "MI", "906": "MI", "947": "MI", "989": "MI",
    "218": "MN", "320": "MN", "507": "MN", "612": "MN", "651": "MN", "763": "MN", "952": "MN",
    "228": "MS", "601": "MS", "662": "MS", "769": "MS",
    "235": "MO", "314": "MO", "417": "MO", "557": "MO", "573": "MO", "636": "MO", "660": "MO", "816": "MO", "975": "MO",
    "406": "MT", "308": "NE", "402": "NE", "531": "NE",
    "702": "NV", "725": "NV", "775": "NV",
    "603": "NH",
    "201": "NJ", "551": "NJ", "609": "NJ", "640": "NJ", "732": "NJ", "848": "NJ", "856": "NJ", "862": "NJ", "908": "NJ", "973": "NJ",
    "505": "NM", "575": "NM",
    "212": "NY", "315": "NY", "329": "NY", "332": "NY", "347": "NY", "363": "NY", "516": "NY",
    "518": "NY", "585": "NY", "607": "NY", "624": "NY", "631": "NY", "646": "NY", "680": "NY",
    "716": "NY", "718": "NY", "838": "NY", "845": "NY", "914": "NY", "917": "NY", "929": "NY", "934": "NY",
    "252": "NC", "336": "NC", "472": "NC", "704": "NC", "743": "NC", "828": "NC", "910": "NC", "919": "NC", "980": "NC", "984": "NC",
    "701": "ND",
    "216": "OH", "220": "OH", "234": "OH", "283": "OH", "326": "OH", "330": "OH", "380": "OH",
    "419": "OH", "436": "OH", "440": "OH", "513": "OH", "567": "OH", "614": "OH", "740": "OH", "937": "OH",
    "405": "OK", "539": "OK", "572": "OK", "580": "OK", "918": "OK",
    "458": "OR", "503": "OR", "541": "OR", "971": "OR",
    "215": "PA", "223": "PA", "267": "PA", "272": "PA", "412": "PA", "445": "PA", "484": "PA",
    "570": "PA", "582": "PA", "610": "PA", "717": "PA", "724": "PA", "814": "PA", "835": "PA", "878": "PA",
    "401": "RI",
    "803": "SC", "839": "SC", "843": "SC", "854": "SC", "864": "SC",
    "605": "SD",
    "423": "TN", "615": "TN", "629": "TN", "731": "TN", "865": "TN", "901": "TN", "931": "TN",
    "210": "TX", "214": "TX", "254": "TX", "281": "TX", "325": "TX", "346": "TX", "361": "TX",
    "409": "TX", "430": "TX", "432": "TX", "469": "TX", "512": "TX", "621": "TX", "682": "TX",
    "713": "TX", "726": "TX", "737": "TX", "806": "TX", "817": "TX", "830": "TX", "832": "TX",
    "903": "TX", "915": "TX", "936": "TX", "940": "TX", "945": "TX", "956": "TX", "972": "TX", "979": "TX",
    "385": "UT", "435": "UT", "801": "UT",
    "802": "VT",
    "276": "VA", "434": "VA", "540": "VA", "571": "VA", "686": "VA", "703": "VA", "757": "VA", "804": "VA", "826": "VA", "948": "VA",
    "206": "WA", "253": "WA", "360": "WA", "425": "WA", "509": "WA", "564": "WA",
    "304": "WV", "681": "WV",
    "262": "WI", "274": "WI", "353": "WI", "414": "WI", "534": "WI", "608": "WI", "715": "WI", "920": "WI",
    "307": "WY",
}


def amount(text: str) -> int | None:
    m = MONEY.search(text or "")
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    s = (m.group(2) or "").lower()
    v *= 1e6 if s in ("m", "mm", "million") else 1e3 if s in ("k", "thousand") else 1
    v = int(round(v))
    return v if 1_000 <= v <= 1_000_000_000 else None


def is_blocked(status: int, html: str) -> bool:
    head = (html or "")[:6000].lower()
    return status in (403, 429, 503) or any(mk in head for mk in BLOCK_MARKERS)


def fetch(session, url: str, tries: int = 3) -> tuple[int, str]:
    last = (0, "")
    for i in range(tries):
        try:
            r = session.get(url, headers=HEADERS, timeout=35, **IMPERSONATE)
            last = (r.status_code, r.text)
            if (r.status_code == 200 and not is_blocked(200, r.text)) or r.status_code == 404:
                return last
        except Exception as e:
            last = (0, f"ERROR: {e}")
        time.sleep(4 * (i + 1))
    return last


def find_state_in_text(text: str) -> str:
    if not text:
        return ""
    low = text.lower()
    # Explicit ", ST" or trailing " ST"
    for p in reversed([x.strip() for x in text.split(",") if x.strip()]):
        code = STATES.get(p.lower()) or (p.upper() if p.upper() in CODES and len(p) == 2 else None)
        if code:
            return code
        toks = p.split()
        if toks and len(toks[-1]) == 2 and toks[-1].upper() in CODES:
            return toks[-1].upper()
    # Full state name anywhere in text (skip "<State> City" except New York City)
    best, best_pos = "", -1
    for name, code in STATES.items():
        for m in re.finditer(r"\b" + re.escape(name) + r"\b", low):
            after = low[m.end():m.end() + 6].strip()
            if after.startswith("city") and name != "new york":
                continue
            if m.start() > best_pos:
                best, best_pos = code, m.start()
    if best:
        return best
    # Known FCBB regional phrases
    for phrase, code in REGION_HINTS.items():
        if phrase in low:
            return code
    return ""


_GEO_CACHE: dict | None = None


def _load_us_geo() -> dict:
    global _GEO_CACHE
    if _GEO_CACHE is not None:
        return _GEO_CACHE
    geo_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "us_geo.json")
    try:
        with open(geo_path, encoding="utf-8") as f:
            _GEO_CACHE = json.load(f)
    except Exception:
        _GEO_CACHE = {"counties": {}, "cities": {}}
    return _GEO_CACHE


def resolve_location_and_state(loc_raw: str, slug: str, full_desc: str, office_phone: str, license_txt: str) -> str:
    loc = (loc_raw or "").strip()
    if loc.lower() in ("n/a", "na", "none", "tbd", "confidential", "undisclosed"):
        loc = ""

    # Already ends with a valid state component that publish.py's state_of() understands?
    parts = [p.strip() for p in loc.split(",") if p.strip()]
    for p in reversed(parts):
        if STATES.get(p.lower()) or (p.upper() in CODES and len(p) == 2):
            return loc

    geo = _load_us_geo()
    counties = geo.get("counties", {})
    cities = geo.get("cities", {})

    # 1. Explicit state or regional phrase in Location
    st = find_state_in_text(loc)

    # 2. Unambiguous US county or city name in Location (from uscities.csv)
    if not st and loc:
        for chunk in re.split(r"[,/–\-]", loc.lower()):
            chunk = chunk.strip()
            if chunk.endswith(" county"):
                cname = chunk[:-7].strip()
                if cname in counties:
                    st = counties[cname]
                    break
            if chunk in counties:
                st = counties[chunk]
                break
            if chunk in cities:
                st = cities[chunk]
                break

    # 3. URL slug state name or hyphenated code (-tx-, -nc-, -az-, etc.)
    if not st:
        st = find_state_in_text(slug.replace("-", " "))
        if not st:
            for m in re.finditer(r"-(al|ak|az|ar|ca|co|ct|fl|ga|id|il|ia|ks|ky|md|ma|mi|mn|ms|mo|mt|ne|nv|nh|nj|nm|ny|nc|nd|ri|sc|sd|tn|tx|ut|vt|va|wa|wv|wi|wy)-", slug.lower()):
                st = m.group(1).upper()
                break

    # 4. Full listing description text
    if not st and full_desc:
        st = find_state_in_text(full_desc)

    # 5. State broker license prefix (e.g. CADRE, WADOL, TREC)
    if not st and license_txt:
        lic_u = license_txt.upper()
        if "CADRE" in lic_u or "CA DRE" in lic_u or "CALBRE" in lic_u:
            st = "CA"
        elif "WADOL" in lic_u:
            st = "WA"
        elif "TREC" in lic_u:
            st = "TX"

    # 6. Office area code ONLY for local territorial offices (never national -101- or -248-
    #    unless the location is Henderson, which is FCBB HQ #101's own backyard).
    is_national_office = bool(re.search(r"-(101|248)-\d+$", slug))
    if not st and loc.lower() == "henderson" and "-101-" in slug:
        st = "NV"
    elif not st and office_phone and not is_national_office:
        if not loc or loc.lower() in ("metro area", "local", "tri-county", "tri-valley"):
            m = re.search(r"\(?([2-9][0-9]{2})\)?[-.\s]*[0-9]{3}[-.\s]*[0-9]{4}", office_phone)
            if m:
                st = AREA_CODE_STATE.get(m.group(1), "")

    if st:
        return f"{loc}, {st}" if loc else st
    return loc


def parse_detail(html: str, url: str, page_no: int) -> dict | None:
    soup = BeautifulSoup(html, "lxml")
    h1 = soup.find("h1")
    title = h1.get_text(" ", strip=True) if h1 else ""
    if not title:
        og = soup.find("meta", attrs={"property": "og:title"})
        title = (og.get("content") or "").strip() if og else ""
    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True).split("|")[0].strip()
    if not title:
        return None

    desc = ""
    for attr in ({"property": "og:description"}, {"name": "description"}):
        m = soup.find("meta", attrs=attr)
        if m and (m.get("content") or "").strip():
            desc = " ".join(m["content"].split())
            break

    lines = [ln.strip() for ln in soup.get_text("\n").splitlines() if ln.strip()]
    kv: dict[str, str] = {}
    labels = {
        "category:": "category",
        "location:": "location",
        "gross revenue:": "revenue",
        "listed price:": "price",
        "asking price:": "price",
        "total income:": "cash_flow",
        "cash flow:": "cash_flow",
        "sde:": "cash_flow",
        "ebitda:": "ebitda",
        "office:": "office",
        "license #:": "license",
    }
    for i, ln in enumerate(lines[:-1]):
        key = labels.get(ln.lower())
        if key and key not in kv:
            kv[key] = lines[i + 1]

    cat = (kv.get("category") or "").strip()
    if cat.lower() in ("n/a", "none"):
        cat = ""

    # Full body description sits between 'Request Information' and 'Listing Number:'
    body_desc = desc
    try:
        r_idx = lines.index("Request Information")
        l_idx = lines.index("Listing Number:", r_idx)
        body_desc = " ".join(lines[r_idx + 1 : l_idx])
    except ValueError:
        pass

    slug = url.replace(PREFIX, "").strip("/")
    loc = resolve_location_and_state(
        kv.get("location", ""),
        slug,
        body_desc or desc,
        kv.get("office", ""),
        kv.get("license", ""),
    )

    return {
        "source": "FCBB",
        "kind": "listing",
        "url": url,
        "title": title,
        "asking_price": amount(kv.get("price", "")),
        "cash_flow": amount(kv.get("cash_flow", "")),
        "ebitda": amount(kv.get("ebitda", "")),
        "revenue": amount(kv.get("revenue", "")),
        "location": loc,
        "category": cat,
        "page": page_no,
        "card_text": desc[:400],
        "full_text": body_desc,
        "status": "for_sale",
    }


def load_cache(cache_path: str) -> dict[str, dict]:
    """Load previously published docs/data/fcbb.json rows keyed by full URL."""
    if not cache_path or not os.path.exists(cache_path):
        return {}
    try:
        with open(cache_path, encoding="utf-8") as f:
            blob = json.load(f)
        fields = blob.get("fields", [])
        base = (blob.get("meta") or {}).get("base") or PREFIX
        out = {}
        for r in blob.get("rows", []):
            rec = dict(zip(fields, r))
            path = rec.get("path") or ""
            if not path:
                continue
            url = base + path
            out[url] = {
                "source": "FCBB",
                "kind": "mna_vault" if rec.get("kind") == 1 else "listing",
                "url": url,
                "title": rec.get("title") or "",
                "asking_price": rec.get("price"),
                "cash_flow": rec.get("cash_flow"),
                "ebitda": rec.get("ebitda"),
                "revenue": rec.get("revenue"),
                "location": rec.get("location") or "",
                "category": rec.get("category") or "",
                "page": 0,
                "card_text": rec.get("teaser") or "",
                "status": rec.get("status") or "for_sale",
            }
        return out
    except Exception:
        return {}


def listing_sort_key(url: str) -> tuple[int, str]:
    m = LISTING_ID_RE.search(url)
    return (int(m.group(1)) if m else 0, url)


def write_outputs(out_dir: str, rows: dict, summary: dict) -> None:
    vals = list(rows.values())
    summary.update({
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "listings": len(vals),
        "with_price": sum(1 for r in vals if r["asking_price"]),
        "with_cash_flow": sum(1 for r in vals if r["cash_flow"]),
        "with_state_hint": sum(1 for r in vals if "," in (r["location"] or "") or (r["location"] or "").upper() in CODES),
    })
    with open(os.path.join(out_dir, "listings.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(vals)
    with open(os.path.join(out_dir, "run.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="max live sitemap listings to include; 0 = all")
    ap.add_argument("--refresh", type=int, default=90, help="cached listings to re-fetch per incremental run")
    ap.add_argument("--full", action="store_true", help="re-fetch HTML for every listing in sitemap")
    ap.add_argument("--cache", default=os.path.join("docs", "data", "fcbb.json"))
    ap.add_argument("--delay", type=float, default=1.4)
    ap.add_argument("--out", default="out_fcbb")
    ap.add_argument("--checkpoint-every", type=int, default=0)
    ap.add_argument("--checkpoint-cmd", default="")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    session = http.Session()
    cached = {} if args.full else load_cache(args.cache)
    is_full = args.full or not cached

    summary = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "pages": [],
        "blocked": False,
        "site_total": None,
        "full": is_full,
        "cached_loaded": len(cached),
    }
    rows: dict[str, dict] = {}

    status, xml = fetch(session, SITEMAP)
    if status != 200 or is_blocked(status, xml):
        print(f"!! Sitemap failed: HTTP {status}", flush=True)
        summary["blocked"] = True
        write_outputs(args.out, rows, summary)
        return 1

    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml)
    live_urls = sorted(
        {
            u for u in locs
            if u.startswith(PREFIX) and "/es/" not in u
            and not any(mk in u.lower() for mk in SKIP_URL_MARKERS)
        },
        key=listing_sort_key,
        reverse=True,
    )
    sold_ids = {
        m.group(1)
        for u in locs
        if "/sold-listing-page/" in u and "/es/" not in u and (m := LISTING_ID_RE.search(u))
    }
    summary["site_total"] = len(live_urls)
    if args.limit > 0:
        live_urls = live_urls[: args.limit]

    # Decide which URLs need an HTTP detail fetch on this run
    new_urls = [u for u in live_urls if u not in cached]
    known_live = [u for u in live_urls if u in cached]
    if is_full:
        to_fetch = set(live_urls)
    else:
        # Deterministic rotating slice based on current 6-hour bucket so the full
        # catalog refreshes cleanly every ~2 days without hammering fcbb.com.
        refresh_n = max(0, min(args.refresh, len(known_live)))
        if refresh_n and known_live:
            bucket = int(time.time() // 21600)
            start = (bucket * refresh_n) % len(known_live)
            rotated = known_live[start:] + known_live[:start]
            refresh_slice = rotated[:refresh_n]
        else:
            refresh_slice = []
        to_fetch = set(new_urls) | set(refresh_slice)

    print(
        f"sitemap: {summary['site_total']} active listings | cached={len(cached)} | "
        f"new={len(new_urls)} | fetching_now={len(to_fetch)} (full={is_full})",
        flush=True,
    )

    # Seed rows in newest-first order with cached entries so checkpoints preserve the full set
    for idx, u in enumerate(live_urls, 1):
        if u in cached and u not in to_fetch:
            c = dict(cached[u])
            c["page"] = idx
            c["status"] = "for_sale"
            rows[u] = c

    fetched = 0
    blocked_in_row = 0
    summary["blocked_pages_skipped"] = []
    for idx, u in enumerate(live_urls, 1):
        if u not in to_fetch:
            continue
        if fetched > 0:
            time.sleep(args.delay + random.uniform(0, 0.8))
        st_code, html = fetch(session, u)
        fetched += 1
        blocked = is_blocked(st_code, html) if html else True
        parsed = None if blocked or st_code != 200 else parse_detail(html, u, idx)
        summary["pages"].append({
            "page": u[len(PREFIX):],
            "status": st_code,
            "blocked": blocked,
            "cards": 1 if parsed else 0,
            "new": 1 if (parsed and u not in cached) else 0,
        })
        if blocked:
            blocked_in_row += 1
            if blocked_in_row >= MAX_BLOCKED_IN_ROW:
                summary["blocked"] = True
                print(f"!! Blocked {blocked_in_row} pages in a row, last #{fetched} ({u}) HTTP {st_code} — stopping.", flush=True)
                break
            summary["blocked_pages_skipped"].append(u[len(PREFIX):])
            if u in cached:
                rows[u] = cached[u]
            print(f"[{fetched:3d}/{len(to_fetch)}] HTTP {st_code} refused — skipping this page {u[len(PREFIX):][:60]}", flush=True)
            continue
        blocked_in_row = 0
        if parsed:
            rows[u] = parsed
            print(
                f"[{fetched:3d}/{len(to_fetch)}] HTTP {st_code} | "
                f"price={str(parsed['asking_price']):>9} | cf={str(parsed['cash_flow']):>8} | "
                f"{parsed['location'][:26]:26} | {parsed['title'][:45]}",
                flush=True,
            )
        elif u in cached:
            rows[u] = cached[u]
            print(f"[{fetched:3d}/{len(to_fetch)}] HTTP {st_code} (kept cached) {u[len(PREFIX):][:60]}", flush=True)
        else:
            print(f"[{fetched:3d}/{len(to_fetch)}] HTTP {st_code} (skipped) {u[len(PREFIX):][:60]}", flush=True)

        if args.checkpoint_every and fetched % args.checkpoint_every == 0 and rows:
            ordered_rows = {k: rows[k] for k in live_urls if k in rows}
            write_outputs(args.out, ordered_rows, summary)
            if args.checkpoint_cmd:
                print(f"-- checkpoint at {fetched} fetched ({len(ordered_rows)} rows)", flush=True)
                subprocess.run(args.checkpoint_cmd, shell=True)

    # Re-order strictly newest-first, and tag any cached listings that moved to /sold-listing-page/
    final_rows: dict[str, dict] = {}
    for u in live_urls:
        if u in rows:
            final_rows[u] = rows[u]

    sold_marked = 0
    if cached and not args.limit:
        live_set = set(live_urls)
        for u, c in cached.items():
            if u in live_set:
                continue
            m = LISTING_ID_RE.search(u)
            if m and m.group(1) in sold_ids:
                sc = dict(c)
                sc["status"] = "sold"
                final_rows[u] = sc
                sold_marked += 1
    summary["sold_marked"] = sold_marked
    summary["pages_fetched_http"] = fetched
    # Every run reads the whole sitemap, so a listing missing from it is gone, whether or not this run
    # re-opened every page. (The weekly --full run only refreshes figures.)
    summary["full"] = not args.limit and not summary["blocked"]

    write_outputs(args.out, final_rows, summary)
    print(json.dumps({k: v for k, v in summary.items() if k != "pages"}, indent=2))
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a", encoding="utf-8") as f:
            f.write("## FCBB sweep\n\n")
            f.write(f"- Blocked: **{summary['blocked']}**\n")
            if summary.get("blocked_pages_skipped"):
                f.write(f"- Single refused pages skipped: {len(summary['blocked_pages_skipped'])}\n")
            f.write(f"- Detail pages fetched this run: **{fetched}** (new: {len(new_urls)}, full: {is_full})\n")
            f.write(f"- Active listings published: **{summary['listings'] - sold_marked}** of {summary['site_total']} in sitemap "
                    f"(price: {summary['with_price']}, cash flow: {summary['with_cash_flow']}, state resolved: {summary['with_state_hint']})\n")
            if sold_marked:
                f.write(f"- Marked Sold (moved to `/sold-listing-page/`): **{sold_marked}**\n")
    return 1 if summary["blocked"] or not final_rows else 0


if __name__ == "__main__":
    sys.exit(main())
