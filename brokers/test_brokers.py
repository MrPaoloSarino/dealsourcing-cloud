"""Offline tests: python brokers/test_brokers.py"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scrape_brokers as b

assert b.money("$ 1,854,147.00") == "1854147" and b.money("Market Price") == "" and b.money("$1.2M") == "1200000" and b.money("") == ""
assert b.place("Denton County, Texas") == "Denton County, Texas" and b.place("Tysons Corner. VA") == "Tysons Corner, VA"
assert b.place("Greater Tampa Bay Area") == "Greater Tampa Bay Area, FL" and b.place("Southeast U.S.", "Texas plumbing") == "Southeast U.S."
assert b.place("", "#74020CEH – Central Texas Fencing Company, Texas") == "TX" and b.place("Remote") == "Remote"
assert b.ABROAD.search("Portugal, Europe") and b.ABROAD.search("Mexico") and not b.ABROAD.search("New Mexico")
assert b.slug("https://ibexbeyond.com/buybusines/74002ds-x-texas/?es-pdf=1", b.SITES["ibex"]["base"]) == "https://www.ibexbeyond.com/buybusines/74002ds-x-texas"

card = lambda n, title, loc="Texas", price="$1,000,000": f'<div class="sale-list-item"><a class="sale-list-item-title" href="https://synergybb.com/listings/deal-{n}/">{title}</a><div class="sale-list-item-price">{price}</div><h5><span>Annual Revenue: <strong>$2,000,000</strong></span><span>Net Cash Flow: <strong>$400,000</strong></span></h5><div class="sale-list-item-content-dsec">Text</div><h6>{loc}</h6></div>'
first = "".join(card(n, f"Deal {n}") for n in range(20))
SECOND = card(20, "Old Business – Sold") + card(21, "Lisbon Firm", "Portugal, Europe") + card(22, "Last one")
page = '<p>Signed NDA is required to view full details.</p><p>A steady company with loyal customers, trained staff and room to grow in new areas nearby.</p><p>Listing Broker</p>'
calls = []


class Fake:
    blocked, second = False, SECOND

    def __init__(self, pause):
        pass

    def get(self, url, **post):
        calls.append(url)
        if Fake.blocked:
            raise b.Blocked("HTTP 403")
        if post:
            return json.dumps({"template": Fake.second if post["json"]["data"]["paged"] == 2 else ""})
        return f"<p>Showing 20 of 23 businesses</p>{first}" if url.endswith("businesses-for-sale/") else page


b.Web = Fake
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(tempfile.mkdtemp())
pub = f'"{sys.executable}" "{root}/bfs/publish.py" out_synergy/listings.csv --data docs/data/synergy.json --prefix https://synergybb.com/listings/ --label Synergy > /dev/null'
load = lambda: (lambda d: {r[0]: dict(zip(d["fields"], r)) for r in d["rows"]})(json.load(open("docs/data/synergy.json")))
run = lambda *a: (setattr(sys, "argv", ["x", "synergy", *a]), calls.clear(), b.main())[-1]
assert run() == 0 and os.system(pub) == 0
d = load()
assert len(d) == 21 and "deal-20" not in d and "deal-21" not in d and d["deal-22"]["state"] == "TX" and d["deal-22"]["price"] == 1000000 and d["deal-22"]["broker"].startswith("Synergy")
assert json.load(open("out_synergy/run.json"))["full"] and sum("listings/deal" in c for c in calls) == 21
Fake.second = SECOND.replace("Last one", "Last one – Sold")
assert run() == 0 and os.system(pub) == 0 and not any("listings/deal" in c for c in calls), "pages are opened once"
assert load()["deal-22"]["status"] == "sold", "a deal we show turns into sold"
assert run("--min-hours", "5") == 0 and not calls, "read a moment ago: skipped"
Fake.blocked = True
before = open("docs/data/synergy.json").read()
os.remove("out_synergy/listings.csv")
assert run() == 0 and not os.path.exists("out_synergy/listings.csv") and open("docs/data/synergy.json").read() == before, "blocked: nothing changes"
print("brokers: all passed")
