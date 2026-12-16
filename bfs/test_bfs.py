"""Quick checks for the BusinessesForSale reader, deal stages and flags. Run: python bfs/test_bfs.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_details import parse_detail  # noqa: E402
from listing_flags import flags_of  # noqa: E402
from publish import apply_details, fix_old_prices, stage_of  # noqa: E402
from scrape_bfs import amount, labeled_amount, LABELS, parse_listings  # noqa: E402

CARD = """<article class="result"><div class="result-header"><h2><a href="/us/x.aspx">Sample Studio</a></h2></div>
<dl><div><dt>Asking Price:</dt><dd>Undisclosed</dd></div><div><dt>Revenue:</dt><dd>$1,180,656</dd></div>
<div><dt>Cash Flow:</dt><dd>On request</dd></div></dl>
<div class="result-middle-description"><p>A studio. <a>More details »</a></p></div></article>"""
PAGE = """<div class="listing-content"><a href="/us/search/a">Search more Maintenance Businesses For Sale in TX</a></div>
<h1>Sample Pest Control For Sale</h1><ul class="listing-status"><li>Under Offer</li></ul>
<div class="overview-details"><dl><dt>Asking Price:</dt><dd>Undisclosed</dd></dl><dl><dt>Sales Revenue:</dt><dd>$900,000</dd></dl></div>
<div id="main-listing-content"><p class="listing-paragraph">Cash buyers only. The buyer must hold a pest control license.</p></div>
<div class="broker-details"><h4>Sample Brokers</h4></div>"""

row = parse_listings(CARD, 1)[0][0]
assert (row["asking_price"], row["revenue"], row["cash_flow"]) == (None, 1180656, None), row
assert row["description"] == "A studio.", row
assert labeled_amount("Asking Price: Undisclosed Revenue: $5,000,000", LABELS["asking_price"]) is None
assert amount("$1M - $5M") == 1_000_000 and amount("$1M - $5M", high=True) == 5_000_000 and amount("Over $5M", high=True) == 5_000_000
assert amount("Under $50K") is None and amount("$3,495,000") == 3_495_000

d = parse_detail(PAGE)
assert d["b"] == "Sample Brokers" and d["c"] == "Maintenance" and d["s"] == "under_contract" and d["f"] == "cash_only,licence", d
assert d["p"] is None and d["r"] == 900000 and "cf" not in d, d
r = {"price": 900000, "revenue": 900000, "cash_flow": 5, "last_seen": "2026-01-01", "flags": ""}
apply_details(r, {"d": "2026-01-02", **d})
assert r["price"] is None and r["cash_flow"] == 5 and r["status"] == "under_contract", r
r = {"last_seen": "2026-01-03", "status": ""}
apply_details(r, {"d": "2026-01-02", "x": 1})
assert r["status"] == "", "shown again after the 404: not gone"
r = {"price": 7, "revenue": 7, "cash_flow": 3}
fix_old_prices(r)
assert r == {"price": None, "revenue": 7, "cash_flow": 3}

for title, want in {"Auto Repair Shop – [IN CONTRACT]": "under_contract", "In Contract Manufacturing Leader": "for_sale",
                    "UNDER CONTRACT: Bakery": "under_contract", "Sold Out Bar": "for_sale", "SOLD! Pizza": "sold"}.items():
    assert stage_of("for_sale", title) == want, title

for text, want in {"This is not a franchise, no royalties.": "", "Established franchise location with royalty of 6%": "franchise",
                   "Great potential to franchise the concept.": "", "All cash offers only.": "cash_only", "No SBA financing needed.": "",
                   "Strong cash flow.": "", "No license required.": "", "Buyer must be a licensed plumber.": "licence",
                   "Broker license number 123": "", "We clean restaurants.": ""}.items():
    assert flags_of("A business", "", text) == want, (text, flags_of("A business", "", text))
print("all checks passed")
