"""DealLedger (dealledger.org): one free, public-domain (CC0) list of the businesses for sale on about 650 brokers'
own websites, Transworld included. It is rebuilt once a day (about 16:00 UTC) and published as a CSV file on GitHub.

    python dealledger/import_dealledger.py [--min-hours 5]

It gives title, asking price, cash flow, revenue, place, broker and the link to the broker's own page. No descriptions.
Every run reads the whole file and sorts each row into one of three piles:

  junk       blog posts, forms, buyer adverts, bare addresses, sold deals, and rows read off a page that holds many
             listings (their titles and figures are often mixed up). Left out.
  ours too   a deal one of our other sources already shows. Not shown twice. Saved in docs/data/dealledger_same.json with
             the broker's own page and figures, so the screen can fill in what our source leaves blank.
  new        everything else -> out_dealledger/listings.csv + run.json -> bfs/publish.py -> docs/data/dealledger.json

A deal's path is the broker's own page with DealLedger's listing number behind it ("https://broker.com/deal#1072452350").
The number never changes, so the screen uses it as the deal's key; the link it opens is the part before it.

Figures: DealLedger reads some sites wrongly (on one, the "price" is the yearly sales on 54 of 82 deals). Every run
compares it with our own deals, site by site, and blanks a figure on a site where it is often wrong (see misread()).
"""
from __future__ import annotations

import argparse
import csv
import html
import io
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bfs"))
from publish import CODES, STATES, stage_from_title, state_of  # noqa: E402

BASE = "https://raw.githubusercontent.com/jeffsosville/dealledger/main/data/public/"
DATA = os.path.join("docs", "data")
OUT = "out_dealledger"
SAME = os.path.join(DATA, "dealledger_same.json")
OURS = ["bfs", "tupelo", "baton", "fcbb", "sunbelt", "bizben", "link", "vaid", "ibex", "synergy", "viking"]
# Broker sites we read ourselves, more often than once a day: a deal there that we don't show was sold or withdrawn.
READ_BY_US = ("sunbeltnetwork.com", "fcbb.com", "linkbusiness.com", "v-aidgroup.com", "ibexbeyond.com", "synergybb.com", "vikingmergers.com")
FIELDS = ["source", "kind", "url", "title", "asking_price", "cash_flow", "ebitda", "revenue", "location", "category",
          "page", "card_text", "status", "broker", "first_seen", "flags"]
MAX_AGE_DAYS = 3        # an older file means DealLedger has stopped updating: keep what we have, the screen's dot turns gold
UNSEEN_DAYS = 14        # DealLedger keeps a deal it could not check for months; we don't
TITLE_MAX = 110
MAX_BYTES = 80_000_000


def log(m: str) -> None:
    print(f"[{datetime.now(timezone.utc):%H:%M:%S}] {m}", flush=True)


def fetch(name: str) -> str:
    req = urllib.request.Request(BASE + name, headers={"User-Agent": "Mozilla/5.0"})
    for wait in (5, 20, 0):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                body = r.read(MAX_BYTES + 1)
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if not wait:
                raise
            time.sleep(wait)
    if len(body) > MAX_BYTES:
        raise ValueError(f"{name} is larger than expected")
    return body.decode("utf-8")


# ---------- reading one row ----------

def clean(s) -> str:
    return " ".join(html.unescape(str(s or "")).replace("\u00a0", " ").split())


def money(v, low: int = 1000) -> int | None:
    """Whole dollars. Below $1,000 (and negative) is a misread number, not a figure to underwrite."""
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError, OverflowError):
        return None
    return n if low <= n < 5_000_000_000 else None


PLACE_WORDS = {w for n in STATES for w in n.split()} | {c.lower() for c in CODES}
EMPTY_WORDS = set("""a an the and or of in on at to for from with by near sale sales sell selling sold price prices priced asking list listed listing listings
business businesses company companies opportunity opportunities available new reduced now just confidential established profitable great excellent amazing turnkey
turn key well located location locations city county state area north south east west northern southern eastern western central northeast northwest southeast southwest
owner owners operator operated seller financing pending under contract inc llc sba approved qualified pre revenue revenues cash flow sde ebitda net gross income annual
year years yr more info details view click here all other us usa united states page home number no title""".split())
TOKEN = re.compile(r"[a-z0-9]+")


def tokens(s: str) -> list[str]:
    return TOKEN.findall((s or "").lower().replace("&", " and ").replace("'", "").replace("\u2019", ""))


def words(title: str) -> set[str]:
    """The words that say what a listing is: no filler, no state names."""
    return {w for w in tokens(title) if w not in EMPTY_WORDS and w not in PLACE_WORDS and not (w.isdigit() and len(w) < 3)}


NOT_A_DEAL = re.compile(
    r"(?i)\S+@\S+\.\w"
    r"|\b(frequently asked|non-?disclosure|confidentiality agreement|property search|homes for sale|search by|view all|buyer representation|step by step|"
    r"business valuation in|exit planning|(?:buying|selling) (?:a business on|course)|consultation|consulting for|ready to sell your|let us sell|"
    r"what is an?|is my .{0,40}business worth|odds of a sale|completes .{0,60}\bsale of|home buyer|join our team|now hiring)\b|\b\w+['\u2019]s blog\b"
    r"|^(how to|why your|sponsors|testimonials|about us|contact us|our team)\b"
    r"|\bbuy-side\b|\bbuyers? (seeking|looking)\b|\btarget (ebitda|revenue|purchase)\b")
NOT_A_DEAL_PAGE = re.compile(r"(?i)/(?:buy-side|blog|learn|staff|sponsors|consultation|ndaform|buyer-nda)(?:[/?#]|$)")
# "4200 Hillcrest Dr # 618", "2087 Main Street in Tewksbury": says nothing about the business.
ADDRESS = re.compile(
    r"(?i)^\W*\d[\d-]*\s+(?:[nsew]\.?\s+)?[\w.']+(?:\s+[\w.']+){0,2}?\s+(?:st|street|ave|avenue|dr|drive|rd|road|blvd|boulevard|ln|lane|way|ct|court|hwy|highway|pkwy|parkway|pl|plaza|cir|circle|trl|trail)\b\.?"
    r"(?:[,\s#]*\d*(?:\s*\bin\b)?[,\s]*[a-z .']+){0,3}[,\s#]*[\d-]*\W*$")
PROPERTY = re.compile(r"(?i)^(?:commercial (?:property|building|land)|shopping center|office building|retail (?:space|building)|vacant (?:land|lot)|warehouse space)\b"
                      r"|\b(?:office|retail) space\W*$|\boffice sublease\b|\bdevelopment (?:site|opportunity)\b|\bland deal\b|\bacres of (?:commercial )?land\b|\bwooded acres\b")
# "Sold! Sign Company", "Car Wash Sold by Jim ...". Not "Being Sold at Inventory Cost" or "$80 Mill Bagels Sold!".
SOLD = re.compile(r"(?i:^\W*sold\b(?!\s+(?:with|as|out)\b))|\b[Ss][Oo][Ll][Dd]\s+(?:by\s+[A-Z]|to\b|for\s+\$)|(?i:\bsold\s*$|\bclosed\s+(?:deal|transactions?)\b)")
PENDING = re.compile(r"(?i)\bpending(?:\s+offer)?\W*$|^\W*contract pending\b|^\W*under contract|\bunder agreement\b")


def is_junk(title: str, url: str, city: str = "") -> bool:
    if NOT_A_DEAL.search(title) or ADDRESS.match(title) or PROPERTY.search(title) or NOT_A_DEAL_PAGE.search(url):
        return True
    place = set() if any(p and re.search(p, city, re.I) for _, p in INDUSTRY.values()) else set(tokens(city))   # "Liquor Store" is no city
    return not {w for w in words(title) - place if len(w) > 2 and not w.isdigit()}


SPLIT = re.compile(r"\s+[|\u2013\u2014-]\s+")
BROKER_TAG = re.compile(r"(?i)\b(brokers?|brokerage|advisors?|listings?|inquire|inc|llc|real estate|property type|acquisition)\b")


def name_tags(rows: list[dict]) -> dict[str, set[str]]:
    """What a broker's site puts before or after every title ("... - River Brokers"), per site."""
    by = defaultdict(list)
    for r in rows:
        by[r["broker_domain"]].append(r["title"])
    out = defaultdict(set)
    for site, titles in by.items():
        if len(titles) < 4:
            continue
        flat = re.sub(r"[^a-z]", "", site.replace("www.", ""))
        ends = Counter(p for t in titles for p in {SPLIT.split(t)[0], *SPLIT.split(t)[-2:]} if len(SPLIT.split(t)) > 1)
        for part, n in ends.items():
            letters = re.sub(r"[^a-z]", "", part.lower())
            if n >= 0.5 * len(titles) and (BROKER_TAG.search(part) or (len(letters) > 4 and letters in flat)):
                out[site].add(part)
    return out


def tidy_title(title: str, tags: set[str]) -> str:
    parts = SPLIT.split(title)
    if tags and len(parts) > 1:
        left = [p for p in parts if p not in tags]
        if left and len(left) < len(parts):
            title = " - ".join(left)
    return title.strip(" |-\u2013\u2014")


def not_its_own(rows: list[dict]) -> set[tuple[str, str]]:
    """Titles that are not the deal's own: the broker's name, or one deal's headline, on three or more pages of a site.
    "Gas Station in Suffolk County, NY" twenty times is fine: short, and true of each."""
    n = Counter((r["broker_domain"], r["full"]) for r in rows)
    return {(site, t) for (site, t), c in n.items() if c >= 3 and (
        BROKER_TAG.search(t) or re.search(r"(?i)^(?:learn more|available for)\b|businesses? for sale$", t) or len(words(t)) >= 5)}


def short_title(title: str) -> str:
    """Some sites give a whole paragraph as the title: keep its first sentence, or what fits."""
    if len(title) <= TITLE_MAX:
        return title
    first = re.match(r"^(.{30,%d}?[.!?])\s" % TITLE_MAX, title)
    return first.group(1) if first else title[:TITLE_MAX - 10].rsplit(" ", 1)[0].rstrip(" ,;:-\u2013\u2014(") + "\u2026"


CITY_NOISE = re.compile(r"(?i)^(?:(?:in|near|across|the|sale|care|specialty)\s+)+(?=\S)(?!woodlands|villages|bronx|dalles|colony)")
SAINTS = {("louis", "MO"), ("paul", "MN"), ("petersburg", "FL"), ("augustine", "FL"), ("charles", "MO"), ("george", "UT"), ("lucie", "FL")}
STATE_NAMES = sorted(STATES, key=len, reverse=True)      # longest first, so "West Virginia" is not also Virginia
# "Delaware Valley", "Washington Heights", "New York style pizza": a state's name that is not about the state.
NOT_THE_STATE = r"(?!(?:\s|-)*(?:county|style|heights|valley|square|park|street|ave|blvd|rd|road|st\b|dc\b|d\.c))"


def state_in_title(title: str) -> str:
    """ "... in Flagler County, FL", "... South Texas". Nothing when two states are named."""
    found = {c for c in re.findall(r"(?:,\s*|\(|[-\u2013|]\s*)([A-Z]{2})(?=\W|$)", title) if c in CODES}
    found |= {c for c in re.findall(r"\bin\s+([A-Z]{2})(?=\W|$)", title) if c in CODES and c not in ("LA", "NE")}   # Los Angeles, north-east
    low = title.lower().replace("new york city", "new york").replace("oklahoma city", "oklahoma")
    for n in STATE_NAMES:
        low, hits = re.subn(rf"\b{n}\b(?!\s+city)" + NOT_THE_STATE, " ", low)
        if hits:
            found.add(STATES[n])
    return found.pop() if len(found) == 1 else ""


def fill_states(rows: list[dict], ours: list[dict]) -> int:
    """A deal without a state takes the one its city is always in, or the one its broker always works in.
    On deals whose state we know, the city rule is right 99 times in 100 and the broker rule 98."""
    city, site = defaultdict(Counter), defaultdict(Counter)
    for x in ours:
        if x["state"] and x["city"]:
            city[x["city"].lower()][x["state"]] += 1
    for r in rows:
        if r["state"]:
            city[r["city"].lower()][r["state"]] += 1
            site[r["site"]][r["state"]] += 1
    city.pop("", None)

    def sure(c: Counter | None, least: int, share: float) -> str:
        s, n = c.most_common(1)[0] if c else ("", 0)
        return s if n >= least and n >= share * sum(c.values()) else ""
    done = 0
    for r in rows:
        if not r["state"]:
            r["state"] = sure(city.get(r["city"].lower()), 3, 0.95) or sure(site.get(r["site"]), 10, 0.97)
            done += bool(r["state"])
    return done


def city_of(r: dict, state: str) -> str:
    city = CITY_NOISE.sub("", clean(r["city"])).strip(" ,.-")
    if (city.lower().split(" county")[0], state) in SAINTS:
        city = "St. " + city
    return "" if city.lower() in STATES or len(city) > 40 or not re.search(r"[A-Za-z]{2}", city) else city


# DealLedger's own industry label is a guess from the title. We keep it only when the title backs it up, because the
# screen's client matching trusts it. "Restaurant" is kept always: it hides food deals from clients who don't want them.
INDUSTRY = {
    "restaurant": ("Restaurant", ""),
    "hvac": ("HVAC", r"hvac|heating|air.?condition|cooling|furnace|refrigerat|\bac\b"),
    "plumbing": ("Plumbing", r"plumb|drain|sewer|septic|rooter|water heater"),
    "electrical": ("Electrical", r"electric|lighting|solar|generator|low voltage"),
    "roofing": ("Roofing", r"roof"),
    "landscaping": ("Landscaping", r"landscap|lawn|tree\b|irrigation|snow|mow|hardscap|sprinkler"),
    "pest_control": ("Pest Control", r"pest|termite|mosquito|exterminat|bed bug"),
    "cleaning": ("Cleaning Services", r"clean|janitor|maid|restoration|carpet"),
    "pressure_washing": ("Pressure Washing", r"wash"),
    "junk_removal": ("Junk Removal", r"junk|dumpster|haul|waste|trash"),
    "pool_service": ("Pool Service", r"pool"),
    "laundromat": ("Laundromat", r"laund|coin|wash"),
    "dry_cleaner": ("Dry Cleaner", r"clean"),
    "car_wash": ("Car Wash", r"wash|detail"),
    "vending": ("Vending", r"vend"),
    "atm": ("ATM Route", r"\batm"),
    "gas_station": ("Gas Station", r"gas|fuel|c-?store|convenience"),
    "delivery_route": ("Delivery Route", r"route|fedex|linehaul|amazon|\bups\b|courier|deliver"),
    "automotive": ("Automotive", r"auto|car\b|cars\b|truck|tire|collision|body shop|mechanic|brake|transmission|vehicle|repair|dealer|motor|rv\b|diesel|lube|oil change|tow"),
    "construction": ("Construction", r"construct|contract(?:or|ing)|build|remodel|concrete|pav(?:ing|ement)|excavat|floor|paint|kitchen|cabinet|window|door|fenc|mason|drywall|insulation|restoration|glass|home improvement|lumber|handyman|renovat|demolition"),
    "manufacturing": ("Manufacturing", r"manufactur|mfg|fabricat|machin|industrial|weld|plastic|metal|tool|packag|print"),
    "technology": ("Technology", r"tech|software|saas|\bapps?\b|(?-i:\bIT\b)|\bmsp\b|website|online|digital|cyber|e-?commerce|amazon fba|computer|telecom|internet"),
    "healthcare": ("Healthcare", r"health|medical|dental|dentist|practice|clinic|pharmac|home care|homecare|senior|assisted|therap|chiro|optom|veterin|medspa|med spa|hospice|physician|surg|nurs|urgent care|wellness|behavioral|lab\b"),
    "retail": ("Retail", r"store|shop|retail|boutique|market|liquor|salon|spa\b|barber|florist|jewel|vape|smoke|mart\b|supply|furniture|grocery|gift"),
    "amusement": ("Recreation & Entertainment", r"amuse|arcade|entertain|fitness|gym|golf|bowl|event|party|recreation|escape|trampoline|sport|dance|studio|club|play|marina|boat|tour"),
    "accounting": ("Accounting", r"account|tax|cpa|bookkeep"),
    "wholesale": ("Wholesale & Distribution", r"wholesale|distribut"),
    "pet": ("Pet Services", r"\bpet|dog|groom|kennel|vet"),
    "trucking": ("Trucking", r"truck|freight|transport|logistic"),
}


def industry(vertical: str, title: str) -> str:
    label, backed_by = INDUSTRY.get(vertical, ("", ""))
    return label if label and (not backed_by or re.search(backed_by, title, re.I)) else ""


COMPANY = re.compile(r"(?i)\b(brokers?|brokerage|business|businesses|advisors?|advisory|group|inc|llc|co|company|partners|capital|associates|realty|real estate|m&a|sales|services|"
                     r"practice|transitions|franchise|acquisitions?|restaurants?|solutions|consult\w*|consultants?|international|exchange|firm|properties|agency|routes?|listings?|mergers)\b|\.\w{2,4}$")


def broker_of(name: str, site: str) -> str:
    """The brokerage. Some sites give only a person's name: add their site, so a brokerage can still be recognised."""
    name, site = clean(name), site.replace("www.", "")
    if name.islower() and " " in name:
        name = name.title()
    return name if COMPANY.search(name) or not site else f"{name} ({site})" if name else site


# Transworld shows any deal under any agent's address, with that agent's name and phone on the page. DealLedger's links all
# go through one agent in Oklahoma. Transworld's own address for the same page shows its main line instead.
ONE_AGENT = re.compile(r"^(https://www\.tworld\.com)/agents/[^/]+/listings/", re.I)


def read_rows(text: str, today: date) -> tuple[list[dict], Counter]:
    """DealLedger's file as tidy deals, junk left out."""
    raw = [r for r in csv.DictReader(io.StringIO(text)) if re.match(r"https?://[^\s\"'<>]+$", r.get("url") or "")]
    left = Counter()
    for r in raw:
        r["url"] = ONE_AGENT.sub(r"\1/buy-a-business/listings/", r["url"])
    pages = Counter(r["url"] for r in raw)
    oldest = (today - timedelta(days=UNSEEN_DAYS)).isoformat()
    rows = []
    for r in raw:
        r["title"], r["broker_domain"] = clean(r["title"]), (r["broker_domain"] or "").lower()
        site = r["broker_domain"].replace("www.", "")
        if not r["listing_number"].isdigit():
            left["no listing number"] += 1
        elif pages[r["url"]] > 1:
            left["several listings on one page"] += 1
        elif r["last_seen"] < oldest:
            left[f"not seen for {UNSEEN_DAYS} days"] += 1
        elif any(site == s or site.endswith("." + s) for s in READ_BY_US):
            left["a site we read ourselves"] += 1
        else:
            rows.append(r)
    tags = name_tags(rows)
    for r in rows:
        r["full"] = tidy_title(r["title"], tags[r["broker_domain"]])
    shared = not_its_own(rows)
    out = []
    for r in rows:
        full = r["full"]
        stage = stage_from_title(full) or ("under_contract" if PENDING.search(full) else "")
        why = "not a business for sale" if is_junk(full, r["url"], r["city"]) else \
              "sold" if SOLD.search(full) or stage == "sold" else \
              "one title on many pages" if (r["broker_domain"], full) in shared else ""
        if why:
            left[why] += 1
            continue
        state = STATES.get(clean(r["state"]).lower()) or (clean(r["state"]).upper() if clean(r["state"]).upper() in CODES else "") or state_in_title(full)
        county = clean(r["state"]) if re.search(r"(?i)\bcounty$", r["state"] or "") else ""
        price, profit, revenue = money(r["asking_price"]), money(r["cash_flow"]), money(r["revenue"])
        out.append({
            "n": r["listing_number"], "url": r["url"], "full": full, "title": short_title(full), "state": state, "city": city_of(r, state), "county": county,
            "price": price, "profit": profit, "revenue": revenue, "category": industry(r["vertical"], full),
            "broker": broker_of(r["broker_name"], r["broker_domain"]), "site": site_name(r["broker_domain"]),
            "first_seen": min(r["age_date"] or today.isoformat(), today.isoformat()), "status": stage,
            # Only "window" is a real listing date (not there the day before). The rest were up when DealLedger first looked.
            "flags": "" if r["age_basis"] == "window" else "undated",
        })
    blank_repeats(out)
    return out, left


def blank_repeats(rows: list[dict]) -> int:
    """One figure on a quarter of a site's deals ($25,000 profit on 31 of 75) was read off the site's menu or footer."""
    done = 0
    for k in ("price", "profit", "revenue"):
        by = defaultdict(lambda: defaultdict(list))
        for r in rows:
            if r[k]:
                by[r["site"]][r[k]].append(r)
        for figures in by.values():
            total = sum(map(len, figures.values()))
            for same_figure in figures.values():
                if len(same_figure) >= 3 and len(same_figure) >= total / 4 and len({r["full"] for r in same_figure}) >= 3:
                    for r in same_figure:
                        r[k] = None
                        done += 1
    return done


def site_name(domain: str) -> str:
    return re.sub(r"^www\.", "", domain or "")


# ---------- our own deals ----------

def load_ours(data: str = DATA) -> list[dict]:
    """Every deal our other sources show, and the ones that have just disappeared from them ("gone")."""
    out = []
    for src in OURS:
        for name in (f"{src}.json", "just_in.json" if src == "bfs" else f"just_in_{src}.json"):
            try:
                with open(os.path.join(data, name), encoding="utf-8") as f:
                    blob = json.load(f)
            except (OSError, ValueError):
                continue
            gone_before = (blob.get("meta") or {}).get("gone_before") or ""
            for a in blob.get("rows", []):
                r = dict(zip(blob["fields"], a))
                loc = r.get("location") or ""
                out.append({"src": src, "path": r["path"], "title": r.get("title") or "", "state": r.get("state") or state_of(loc),
                            "city": loc.split(",")[0].split("(")[0].strip(), "price": money(r.get("price")), "revenue": money(r.get("revenue")),
                            "profit": money(r.get("cash_flow")), "ebitda": money(r.get("ebitda")), "broker": r.get("broker") or "",
                            "gone": bool(gone_before and (r.get("last_seen") or "9999") < gone_before and r.get("status") not in ("sold", "under_contract"))})
    return out


# ---------- are two listings the same business? ----------

def prepare(rows: list[dict], ours: list[dict]) -> dict[str, float]:
    """Adds the words and place names to compare. Returns what each word tells: "laundromat" little, "cremation" a lot."""
    seen = Counter()
    for r, title in [(r, r["full"]) for r in rows] + [(x, x["title"]) for x in ours]:
        r["words"], r["name"] = words(title), " ".join(tokens(title))
        r["place"] = set(tokens(f"{r['city']} {r.get('county', '')}"))
        seen.update(r["words"])
    total = len(rows) + len(ours)
    return {w: math.log(total / n) for w, n in seen.items()}


def close(a, b) -> bool:
    return bool(a and b) and abs(a - b) <= 0.005 * max(a, b)


def exact(a, b) -> bool:
    """The same number to the dollar, and not a round one: $208,303 is no coincidence, $200,000 or $199,999 may be."""
    return bool(a and a == b) and a % 500 != 0 and a % 1000 not in (900, 950, 990, 995, 999)


def same(d: dict, x: dict, tells: dict[str, float]) -> int:
    """0 = not the same business, 1 = the same as far as we can tell (shown once), 2 = certain (figures may be filled in)."""
    if d["state"] and x["state"] and d["state"] != x["state"]:
        return 0
    known = bool(d["state"] and x["state"])
    equal = precise = differ = 0
    for a, bs in ((d["price"], (x["price"],)), (d["profit"], (x["profit"], x["ebitda"])), (d["revenue"], (x["revenue"],))):
        if a and any(bs):
            equal += any(close(a, b) for b in bs)
            precise += any(exact(a, b) for b in bs)
            differ += not any(close(a, b) for b in bs)
    place = d["place"] | x["place"]
    one, two = d["words"] - place, x["words"] - place
    told = sum(tells.get(w, 9) for w in one & two)
    share = told / (sum(tells.get(w, 9) for w in one | two) or 1)
    if d["name"] == x["name"]:
        if equal and equal >= differ and told >= 6 or equal == 3:
            return 2
        if told >= 14 and known and not differ:
            return 2
        return 1 if told >= 10 or (equal and told >= 4) else 0
    if (precise >= 2 and (known or share >= 0.2)) or (precise and equal >= 2 and share >= 0.2) or (equal >= 2 and share >= 0.45 and told >= 7):
        return 2 if not differ or share >= 0.3 else 1
    if equal and share >= 0.6 and told >= 12 and known and not differ:
        return 2
    if equal == 3 or (precise and known and (share >= 0.1 or not differ)) or (equal >= 2 and share >= 0.25):
        return 1 if known or share >= 0.1 else 0
    if equal and share >= 0.45 and told >= (8 if known else 13):
        return 1
    return 1 if share >= 0.75 and told >= 16 and not differ else 0


def find_same(rows: list[dict], ours: list[dict], tells: dict[str, float]) -> list[tuple[int, int, int]]:
    """(row, ours, how sure) for every pair that is the same business. Only pairs that share a figure or a title are compared."""
    at = defaultdict(list)
    for i, x in enumerate(ours):
        for k in ("price", "profit", "ebitda", "revenue"):
            if x[k] and x[k] >= 10_000:
                at["profit" if k == "ebitda" else k, x[k] // 1000].append(i)
        at["name", x["name"]].append(i)
        if len(x["words"]) >= 4:
            at["words", frozenset(x["words"])].append(i)
    out = []
    for j, d in enumerate(rows):
        near = set(at.get(("name", d["name"]), ())) | set(at.get(("words", frozenset(d["words"])), ()))
        for k in ("price", "profit", "revenue"):
            if d[k] and d[k] >= 10_000:
                for step in (-1, 0, 1):
                    near.update(at.get((k, d[k] // 1000 + step), ()))
        for i in near:
            sure = same(d, ours[i], tells)
            if sure:
                out.append((j, i, sure))
    return out


def misread(rows: list[dict], ours: list[dict]) -> dict[tuple[str, str], tuple[int, int]]:
    """Which figure DealLedger reads wrongly on which broker's site, judged on deals we have too (same title, same state).
    On one site the "price" turned out to be the yearly sales on 54 of 82 deals. (site, figure) -> (right, wrong)"""
    by_name = defaultdict(list)
    for x in ours:
        by_name[x["name"]].append(x)
    score = defaultdict(lambda: [0, 0])
    for d in rows:
        if len(d["words"]) < 4:
            continue
        twin = next((x for x in by_name.get(d["name"], ()) if not (d["state"] and x["state"] and d["state"] != x["state"])), None)
        for k in ("price", "profit", "revenue") if twin else ():
            theirs = [v for v in ((twin["profit"], twin["ebitda"]) if k == "profit" else (twin[k],)) if v]
            if d[k] and theirs:
                score[d["site"], k][not any(close(d[k], v) for v in theirs)] += 1
    return {key: (ok, bad) for key, (ok, bad) in score.items() if bad >= 2 and ok < 0.8 * (ok + bad)}


def one_each(rows: list[dict], tells: dict[str, float], shown: set[str]) -> list[dict]:
    """A deal on two brokers' sites, or twice on one, is kept once: the one the screen already shows, else the fullest."""
    lead = list(range(len(rows)))

    def top(i: int) -> int:
        while lead[i] != i:
            lead[i] = lead[lead[i]]
            i = lead[i]
        return i

    def twice(a: dict, b: dict) -> bool:    # a broker with two alike deals gives them different figures
        pairs = [(a[k], b[k]) for k in ("price", "profit", "revenue") if a[k] and b[k]]
        return bool(pairs) and all(close(x, y) for x, y in pairs) and (len(pairs) >= 2 or a["name"] == b["name"])

    for r in rows:
        r["ebitda"] = None
    for j, i, _ in find_same(rows, rows, tells):
        if i < j and (rows[i]["site"] != rows[j]["site"] or twice(rows[i], rows[j])):
            lead[top(j)] = top(i)
    groups = defaultdict(list)
    for i, r in enumerate(rows):
        groups[top(i)].append(r)

    def rank(r: dict):
        return path_of(r) not in shown, -sum(bool(r[k]) for k in ("price", "profit", "revenue", "state")), int(r["n"])
    return [min(g, key=rank) for g in groups.values()]


# ---------- the run ----------

def path_of(r: dict) -> str:
    return f"{r['url']}#{r['n']}"


def read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def hours_since(iso: str) -> float:
    try:
        return (datetime.now(timezone.utc) - datetime.fromisoformat(iso.replace("Z", "+00:00"))).total_seconds() / 3600
    except (ValueError, AttributeError, TypeError):
        return float("inf")


SAME_FIELDS = ["src", "path", "n", "sure", "price", "cash_flow", "revenue", "broker", "url"]


def main() -> int:
    ap = argparse.ArgumentParser(description="DealLedger -> out_dealledger/listings.csv and docs/data/dealledger_same.json")
    ap.add_argument("--min-hours", type=float, default=0, help="do nothing if the last import is younger than this")
    a = ap.parse_args()
    started = datetime.now(timezone.utc)
    before = read_json(os.path.join(DATA, "dealledger.json"))
    if hours_since((before.get("meta") or {}).get("updated_utc", "")) < a.min_hours:
        log(f"imported less than {a.min_hours:g} hours ago: nothing to do")
        return 0
    try:
        made, text = json.loads(fetch("meta.json")).get("generated_at", ""), fetch("listings.csv")
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        print(f"::warning::DealLedger's file could not be downloaded ({e}); keeping the deals we have")
        return 0
    if hours_since(made) > MAX_AGE_DAYS * 24:
        print(f"::warning::DealLedger's file is from {made or 'an unknown date'}; keeping the deals we have")
        return 0
    rows, left = read_rows(text, started.date())
    last = (read_json(SAME).get("meta") or {}).get("read", 0)
    if len(rows) < 0.7 * last or not rows:
        print(f"::warning::DealLedger's file has only {len(rows)} usable deals, last time {last}; keeping the deals we have")
        return 0
    log(f"DealLedger's file of {made[:16]}: {len(rows)} usable deals. Left out: " + ", ".join(f"{n} {why}" for why, n in left.most_common()))

    ours = load_ours()
    placed = fill_states(rows, ours)
    tells = prepare(rows, ours)
    pairs = find_same(rows, ours, tells)
    wrong = misread(rows, ours)
    for r in rows:
        for k in ("price", "profit", "revenue"):
            if (r["site"], k) in wrong:
                r[k] = None
    log(f"state worked out for {placed}; figures not used: " + ", ".join(f"{s} {k} ({ok} right, {bad} wrong)" for (s, k), (ok, bad) in sorted(wrong.items())))

    # Our deal -> the DealLedger deal that is most surely the same one.
    best: dict[int, tuple] = {}
    for j, i, sure in pairs:
        r = rows[j]
        rank = (sure, sum(bool(r[k]) for k in ("price", "profit", "revenue")), -int(r["n"]))
        if i not in best or rank > best[i][0]:
            best[i] = (rank, j, sure)
    twins = []
    for i, (_, j, sure) in best.items():
        r, x = rows[j], ours[i]
        figures = [r["price"], r["profit"], r["revenue"]] if sure == 2 else [None] * 3   # only a certain twin may fill in figures
        twins.append([x["src"], x["path"], int(r["n"]), sure, *figures, r["broker"] if sure == 2 else "", r["url"]])
    twins.sort(key=lambda t: (t[0], t[1]))

    shown = {row[0] for row in before.get("rows", [])}
    have = {j for j, _, _ in pairs}
    new = one_each([r for j, r in enumerate(rows) if j not in have], tells, shown)
    new.sort(key=lambda r: (r["first_seen"], int(r["n"])), reverse=True)
    paths = {path_of(r) for r in new}
    numbers = {r["n"] for r in rows}
    drop = sorted(p for p in shown - paths if p.rsplit("#", 1)[-1] in numbers)   # still for sale, but now shown as another card

    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "listings.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS, restval="")
        w.writeheader()
        for r in new:
            w.writerow({"source": "DealLedger", "kind": "listing", "url": path_of(r), "title": r["title"],
                        "asking_price": r["price"] or "", "cash_flow": r["profit"] or "", "revenue": r["revenue"] or "",
                        "location": ", ".join(p for p in (r["city"] or r["county"], r["state"]) if p), "category": r["category"],
                        "card_text": r["full"] if r["full"] != r["title"] else "", "status": r["status"], "broker": r["broker"],
                        "first_seen": r["first_seen"], "flags": r["flags"]})
    done = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(os.path.join(OUT, "run.json"), "w", encoding="utf-8") as f:
        json.dump({"started_utc": started.isoformat(timespec="seconds"), "finished_utc": done, "pages": [], "site_total": len(new),
                   "listings": len(new), "blocked": False, "full": True, "complete": True, "drop": drop}, f)
    with open(SAME, "w", encoding="utf-8") as f:
        json.dump({"meta": {"source": "DealLedger", "generated_at": made, "updated_utc": done, "read": len(rows), "matched": len(have), "new": len(new)},
                   "fields": SAME_FIELDS, "rows": twins}, f, separators=(",", ":"), ensure_ascii=False)
    log(f"{len(have)} deals are ours too ({sum(t[3] == 2 for t in twins)} of our cards can be filled in), {len(new)} are new, {len(drop)} moved to another card")
    return 0


if __name__ == "__main__":
    sys.exit(main())
