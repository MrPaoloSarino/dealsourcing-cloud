"""Offline tests: python dealledger/test_import_dealledger.py"""
import csv, io, json, os, sys, tempfile
from datetime import date, datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import import_dealledger as d

# ---------- titles: a deal or not ----------
for t in ["5031 E Mayflower Lane", "4200 Hillcrest Dr # 618", "2087 Main Street in Tewksbury", "How to Sell Your Business", "JOIN OUR TEAM! Business Broker",
          "Historic, One of a Kind Office Space", "Prime 4.2 Acre Development Opportunity", "info@broker.com", "Georgia", "For Sale"]:
    assert d.is_junk(t, "https://x.com/a"), t
for t in ["#1 Dive Bar Low Rent Busy Road", "Liquor Store", "12 Gas Stations", "Vendor Marketplace W/ 150+ Rented Retail Spaces", "Profitable NC Land Surveying Company", "7 Day Gym"]:
    assert not d.is_junk(t, "https://x.com/a"), t
assert not d.is_junk("Liquor Store", "https://x.com/a", "Liquor Store") and d.is_junk("Health Torrance", "https://x.com/blog/a")
for t in ["Sold! Sign Company", "Car Wash Sold by Jim Smith", "Montessori School Sold", "Sold to – Amar Kitchen"]:
    assert d.SOLD.search(t), t
for t in ["Beauty Supply Sold at Inventory Cost", "$80 Mill Bagels Sold!", "Catering Brand, Sold With Real Estate", "Car Wash Being Sold As-Is"]:
    assert not d.SOLD.search(t), t
assert d.PENDING.search("Liquor Store $200,000 / Pending") and not d.PENDING.search("$330K Pending Project | Owner Retiring")

# ---------- places, industries, brokers ----------
assert d.state_in_title("Laundromat in Flagler County, FL") == "FL" and d.state_in_title("South Texas HVAC") == "TX" and d.state_in_title("West Virginia Deli") == "WV"
assert d.state_in_title("New York style pizza in LA") == "" and d.state_in_title("Routes in TX and OK, Texas, Oklahoma") == "" and d.state_in_title("Washington Heights Deli") == ""
assert d.industry("plumbing", "Drain Cleaning Company") == "Plumbing" and d.industry("plumbing", "Nail Salon") == "" and d.industry("restaurant", "Corner Spot") == "Restaurant"
assert d.broker_of("jane doe", "www.janesells.com") == "Jane Doe (janesells.com)" and d.broker_of("Murphy Business", "murphybusiness.com") == "Murphy Business" and d.broker_of("", "www.x.com") == "x.com"
assert d.money("999") is None and d.money("") is None and d.money("-5000") is None and d.money("250000.4") == 250000

# ---------- the same business? ----------
deal = lambda title, price=None, profit=None, revenue=None, state="TX", city="", **k: {"full": title, "title": title, "price": price, "profit": profit, "revenue": revenue, "ebitda": None, "state": state, "city": city, "county": "", **k}


def sure(a, b):
    """How sure same() is, with the usual words of 400 other ads around the two."""
    filler = [deal(f"{w} {v}", state="OH") for w in ("Established", "Profitable") for v in ("Restaurant", "Gas Station", "Laundromat", "Hair Salon", "Bread Route", "Liquor Store", "Auto Repair Shop", "Cleaning Company") for _ in range(25)]
    return d.same(a, b, d.prepare([a], [b, *filler]))


assert sure(deal("Custom Cabinet Shop, 40 Years", 2_000_000, 625_308), deal("40 Year Old Cabinet Maker", 2_000_000, 625_308)) == 2, "two figures equal to the dollar"
assert sure(deal("Boise Day Spa with Retail Corner", 300_000), deal("Boise Day Spa with Retail Corner", 300_000)) == 2, "same title, same price"
assert sure(deal("Boise Day Spa with Retail Corner", 300_000), deal("Boise Day Spa with Retail Corner", 300_000, state="ID")) == 0, "another state"
assert sure(deal("Gas Station", 350_000), deal("Gas Station", 900_000)) == 0, "a common title says nothing"
assert sure(deal("Gas Station in Waco", 350_000, 100_000), deal("Hair Salon in Waco", 350_000, 100_000)) < 2, "round figures alone never fill anything in"

# One broker's site on which the "price" is really the yearly sales: that figure is not used, the others are.
ours = [deal(f"Deal number {w} trucks boats", 100_000 + i, 50_000 + i) for i, w in enumerate("alpha bravo carrot delta eagle".split())]
theirs = [deal(x["title"], 900_000 + i * 7, x["profit"], site="mixed.com") for i, x in enumerate(ours)]
d.prepare(theirs, ours)
assert set(d.misread(theirs, ours)) == {("mixed.com", "price")}

# ---------- a whole run ----------
COLS = "listing_number,title,asking_price,cash_flow,revenue,city,state,vertical,broker_name,broker_domain,url,age_basis,age_date,last_seen".split(",")
TODAY = date.today().isoformat()
OLD = (date.today() - timedelta(days=30)).isoformat()


def file(*rows):
    out = io.StringIO()
    w = csv.DictWriter(out, COLS, restval="")
    w.writeheader()
    for n, r in rows:
        w.writerow({"listing_number": n, "url": f"https://{r.get('broker_domain', 'a.com')}/deal-{n}", "broker_domain": "a.com", "broker_name": "A Brokers", "state": "TX",
                    "vertical": "retail", "age_basis": "window", "age_date": TODAY, "last_seen": TODAY, **r})
    return out.getvalue()


ROWS = [
    (1, {"title": "Cremation Services Company", "asking_price": "1250500", "cash_flow": "410222", "revenue": "1900111"}),                 # ours too, ours has no profit
    (2, {"title": "Seaside Kayak Rental", "asking_price": "150000", "cash_flow": "80123", "city": "Austin", "age_date": "2026-11-20"}),    # new, listed on a known day
    (3, {"title": "Mobile Welding Shop", "asking_price": "90000", "cash_flow": "45555", "age_basis": "observed"}),                         # new, age unknown
    (4, {"title": "Mobile Welding Shop, Trucks Included", "asking_price": "90000", "cash_flow": "45555", "broker_domain": "b.com"}),       # the same one on another broker's site
    (5, {"title": "Sold! Bike Shop", "asking_price": "70000"}),
    (6, {"title": "Old Bike Shop", "asking_price": "70000", "last_seen": OLD}),
    (7, {"title": "Pet Groomer", "asking_price": "60000", "url": "https://a.com/all"}), (8, {"title": "Dog Kennel", "asking_price": "65000", "url": "https://a.com/all"}),
    (9, {"title": "Deli we read ourselves", "asking_price": "65000", "broker_domain": "fcbb.com"}),
    (10, {"title": "Garage Door Company - UNDER CONTRACT", "asking_price": "500000", "broker_domain": "tworld.com", "url": "https://www.tworld.com/agents/someone/listings/garage-door"}),
]
meta = {"generated_at": datetime.now(timezone.utc).isoformat()}
text = file(*ROWS)
d.fetch = lambda name: json.dumps(meta) if name == "meta.json" else text
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(tempfile.mkdtemp())
os.makedirs("docs/data")
FIELDS = ["path", "title", "location", "state", "price", "revenue", "cash_flow", "ebitda", "last_seen", "status", "broker"]
OTHERS = [[f"deli-{i}", f"Corner Deli {i}", "Columbus, Ohio", "OH", 50000 + 7 * i, None, None, None, TODAY, "", ""] for i in range(300)]
bizben = lambda *rows: json.dump({"meta": {"gone_before": TODAY}, "fields": FIELDS, "rows": [*rows, *OTHERS]}, open("docs/data/bizben.json", "w"))
mine = ["cremation-tw:5", "Cremation Services Company", "Austin, Texas", "TX", 1250500, None, None, None, TODAY, "", ""]
bizben(mine)
publish = f'"{sys.executable}" "{root}/bfs/publish.py" out_dealledger/listings.csv --data docs/data/dealledger.json --prefix "" --label DealLedger > /dev/null'
run = lambda *a: (setattr(sys, "argv", ["x", *a]), d.main())[-1]


def load():
    blob = json.load(open("docs/data/dealledger.json"))
    return blob["meta"], {r[0].rsplit("#", 1)[1]: dict(zip(blob["fields"], r)) for r in blob["rows"]}


twins = lambda: [dict(zip(s["fields"], r)) for s in [json.load(open("docs/data/dealledger_same.json"))] for r in s["rows"]]
assert run() == 0 and os.system(publish) == 0
m, got = load()
assert set(got) == {"2", "3", "10"}, got.keys()
t, = twins()
assert (t["src"], t["path"], t["n"], t["sure"], t["cash_flow"], t["revenue"], t["broker"]) == ("bizben", "cremation-tw:5", 1, 2, 410222, 1900111, "A Brokers"), t
assert got["2"]["first_seen"] == "2026-11-20" and got["2"]["flags"] == "" and got["2"]["location"] == "Austin, TX" and got["2"]["path"] == "https://a.com/deal-2#2"
assert got["3"]["flags"] == "undated" and got["3"]["cash_flow"] == 45555
assert got["10"]["status"] == "under_contract" and got["10"]["path"] == "https://www.tworld.com/buy-a-business/listings/garage-door#10", "Transworld's own address, not one agent's"

# Another source starts to show the kayak deal: its DealLedger card goes, and nothing is called "possibly gone".
bizben(mine, ["kayak-9", "Seaside Kayak Rental", "Austin, Texas", "TX", 150000, None, 80123, None, TODAY, "", "Somebody"])
assert run() == 0 and os.system(publish) == 0
m, got = load()
assert set(got) == {"3", "10"} and {t["path"] for t in twins()} == {"cremation-tw:5", "kayak-9"}

# Nothing to do, an old file, or a file that came in half empty: what we have stays.
before = open("docs/data/dealledger.json").read(), open("docs/data/dealledger_same.json").read()
os.remove("out_dealledger/listings.csv")
assert run("--min-hours", "5") == 0
meta["generated_at"] = (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()
assert run() == 0
meta["generated_at"] = datetime.now(timezone.utc).isoformat()
text = file(ROWS[1])
assert run() == 0
assert not os.path.exists("out_dealledger/listings.csv") and before == (open("docs/data/dealledger.json").read(), open("docs/data/dealledger_same.json").read())
print("dealledger: all passed")
