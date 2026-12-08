"""One-off: save sample Sunbelt pages for parser development. Delete after."""
import time
from curl_cffi import requests as http
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
     "Accept-Language": "en-US,en;q=0.9"}
for name, url in [("results1", "https://www.sunbeltnetwork.com/business-search/business-results/"),
                  ("results138", "https://www.sunbeltnetwork.com/business-search/business-results/page/138/"),
                  ("results140", "https://www.sunbeltnetwork.com/business-search/business-results/page/140/"),
                  ("detail", "https://www.sunbeltnetwork.com/orlando-fl/buy-a-business/listings/listing-details/italian-restaurant-pizzeria-orlando-59139/"),
                  ("industries", "https://www.sunbeltnetwork.com/industries-sitemap.xml"),
                  ("details_sitemap", "https://www.sunbeltnetwork.com/listing-business-details-sitemap.xml")]:
    r = http.get(url, headers=H, impersonate="chrome", timeout=30)
    open(f"probe/{name}.html", "w").write(f"<!-- {r.status_code} {r.url} -->\n" + r.text)
    time.sleep(3)
