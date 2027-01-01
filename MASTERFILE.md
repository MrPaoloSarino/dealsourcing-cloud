# DealSourcing Cloud — Master File

Full context for any AI assistant or developer picking up this project. Read this first.
Last updated: 2027-01-02 (DealLedger added; follow-up lists in the Pipeline tab; BusinessesForSale pause rule).

> **Privacy rule (hard):** this repository is **public**. Never commit client names, buy-box
> criteria, inquiry/pipeline data, or any credentials. Client buy-boxes live only in the
> user's browser (localStorage). Secrets go in GitHub Actions **Secrets**, never in files.

---

## 1. What this is

A **$0, fully cloud deal-sourcing screen** for an M&A / PE analyst (Paolo, Philippines-based
freelancer) who sources small and lower-middle-market businesses for buy-side clients.

- **Sources:** BusinessesForSale.com, US site (`https://us.businessesforsale.com/us/`), **Tupelo** (`https://www.tupelosmb.com/marketplace/listings`, added 2026-11-19), **Baton** (`https://www.baton.com/market/businesses-for-sale`, added 2026-11-23), **FCBB** (`https://fcbb.com/businesses-for-sale`, added 2026-11-29), **Sunbelt** (`https://www.sunbeltnetwork.com/business-search/business-results/`, added 2026-12-08), **BizBen** (`https://www.bizben.com/business-for-sale/`, added 2026-12-15), and **LINK Business** (`https://linkbusiness.com/businesses-for-sale`, added 2026-12-15). Also V-AID, IBEX, Synergy and Viking (2026-12-27) and **DealLedger** (2027-01-02), a free public-domain list read from 600+ brokers' own sites. Each source has its own scraper, schedule and data file; the screen merges them.
- **What it does:** scrapes every listing on a schedule, publishes them to a web page where the
  user can search, filter, sort, export CSV, and see each client's matches ("buy-boxes") scored
  with the same SBA underwriting rules as the user's older desktop app.
- **Constraints the user set:** fully cloud (no PC needed), zero cost, a new UI (not the old
  app's UI), start with one source and add more later.

### The older desktop app (separate, still exists)

- Local repo `dealsourcing` (GitHub `MrPaoloSarino/dealsourcing`, private), at
  `C:\Users\Paolo\Documents\GitHub\dealsourcing` on the user's PC.
- FastAPI dashboard + ~53 scrapers (5 need a real Chrome to pass Cloudflare), SQLite `deals.db`,
  `matcher.py` (client matching + SBA underwriting), `buybox.json` (client buy-boxes),
  Excel exports. The user runs it **only via `DealSourcing.exe`**, never `python app.py`.
- A half-built earlier cloud attempt lives in `dealsourcing/dealscout_cloud/`; the user did not
  want its UI. This repo (`dealsourcing-cloud`) replaces that direction.
- `dealsourcing/cloud_mvp/` on the PC is an early copy of this repo's first test. Ignore it.

---

## 2. Architecture (all free)

```
 GitHub Actions (cron)                    GitHub repo (public)                 User's browser
 ─────────────────────                    ───────────────────                  ──────────────
 bfs/scrape_bfs.py  ── plain HTTP ──►  BusinessesForSale search pages
        │  (curl_cffi, Chrome TLS fingerprint, no browser)
        ▼
 out/bfs_listings.csv
        │
 bfs/publish.py  ── merge + first/last seen ──►  docs/data/bfs.json  ──raw.githubusercontent──┐
        │                                                                                      │
 scripts/save_data.sh ── git commit + push (every 50 pages and at the end)                     │
                                                                                               ▼
 Render static site (dealsourcing-cloud.onrender.com) serves docs/index.html  ── loader ──►  docs/app.html
   (tiny loader: fetches docs/app.html from GitHub raw on every visit, falls back to its own copy)     │
                                                                                              renders the
                                                                                              deal screen;
                                                                                              buy-boxes in
                                                                                              localStorage
```

### Why it's built this way (decisions and rejected options)

| Decision | Reason |
|---|---|
| **Plain HTTP, no browser** for BusinessesForSale | Tested from GitHub Actions on 2026-11-18: search pages return HTTP 200, no Cloudflare challenge. Full crawl of 711 pages, 0 blocked. (The old desktop scraper used a visible Chrome; not needed in the cloud.) |
| **GitHub Actions** as the scheduler/runner | Free; the repo is public so minutes are unlimited. |
| **Repo is public** | Claude's GitHub link could only see public repos; also gives unlimited Actions minutes. Only public listing data is stored. |
| **Data in a JSON file in the repo** (no database yet) | One source, ~15k rows, ~2.9 MB. A database is only needed for writable features (pipeline). |
| **Render** static site for hosting | `*.github.io` (GitHub Pages) is **blocked on the user's network** (connection reset, even `pages.github.com`; changing DNS to 1.1.1.1 didn't help). Cloudflare Pages: user believes their account is banned / can't reach the email. Netlify free: ~20 production deploys/month (credit model), too few. Vercel Hobby: non-commercial use only, and this is client work. Render free static sites work on the user's network and allow commercial use. |
| **Self-updating loader** (`docs/index.html` → fetches `docs/app.html` from GitHub raw) | Added when Render's auto-deploy wasn't firing (the repo had been added as a Public Git Repository). Kept as a safety net: the screen and data update from GitHub even if Render doesn't redeploy. `raw.githubusercontent.com` works on the user's network. Render auto-deploy now works too (see below). |
| **Data also read from GitHub raw** | Same reason: new data appears on refresh without any host redeploy. Falls back to `data/bfs.json` next to the page. |
| Rejected: paid VPS / residential proxy / scraping APIs | User chose zero cost. Researched for later: Vultr Regular 4 GB $20/mo; residential proxies ~$1–4/GB; Hetzner US became expensive and restricts new customers in 2026. |
| Rejected: Supabase free DB | Pauses projects after 7 days of low activity. Neon free (1 GB, scales to zero) is the preferred DB if one is added. |

Raw-URL gotcha: `raw.githubusercontent.com/<owner>/<repo>/main/...` briefly cached a 404 for a new
file; the `refs/heads/main/...` form worked immediately. The loader uses `refs/heads/main`.

---

## 3. Repository layout

| Path | What it is |
|---|---|
| `bfs/scrape_bfs.py` | Scraper. Walks `/us/search/businesses-for-sale`, `-2`, `-3`… (25 cards/page). Parses each `div.result-header` card: title, URL, kind, location, asking price, revenue, cash flow, EBITDA. Skips franchise ads. Stops on Cloudflare block, or after 2 pages with no new listings / 404. `--pages N` (0 = all), `--checkpoint-every 50 --checkpoint-cmd "..."` saves progress mid-crawl. Writes `out/bfs_listings.csv`, `out/bfs_run.json`, `out/page1.html`. |
| `tupelo/scrape_tupelo.py` | Tupelo scraper, plain HTTP. Walks `/marketplace/listings?page=1…N` (10 cards/page, ~175 pages; `page=0` and `page=1` are the same first page). Each card is an `<a href="/marketplace/listings/<cuid>">` with industry badges (`div.inline-flex`), `<h3>` title, two `span.line-clamp-1` location lines (long + short `City, County, ST, US`), a description `<p>`, and value/label span pairs (Asking Price, Revenue, Cash Flow; `-` = not given). robots.txt only disallows `/api/` and `/auth/`. Writes `out_tupelo/listings.csv` + `run.json`. |
| `baton/scrape_baton.py` | Baton scraper, plain HTTP (robots.txt allows all). Pages are Remix server-rendered; listing data is read from the JSON in `window.__remixContext` (no HTML parsing). Reads `/market/sitemap.xml` (all listing URLs + state pages `category/businesses-in-<state>`), walks each state page `?page=N` (14 listings each, `searchBusinesses.results[].listing`: name, asking_price, financials.adjusted_free_cash_flow / gross_revenue, locations, industries, status, display_region), then opens listing pages for sitemap listings no state page showed (`--max-details`, default 150). Status LIVE / PRIVATE / UNDER_CONTRACT goes into `teaser` ("Private listing", "Under contract", else the region). Writes `out_baton/listings.csv` + `run.json` (`full: true` on a full crawl). |
| `sunbelt/scrape_sunbelt.py` | Sunbelt scraper, plain HTTP (curl_cffi). Walks `/business-search/business-results/page/N/` (10 cards/page, ~137 pages, sorted by price). Card = `article.latestBusinesses__item`: link (office path `.../listing-details/<slug>-<id>/` or `/business-search/business-details/<slug>-<id>/`), `.latestBusinesses__item--title`, `.latestBusinesses__location`, description `<p>`, `.latestBusinesses__values--box` (Gross Revenue, Cash Flow), `.latestBusinesses__item--rightPrice`; money like `$7.600m`, `$750k`, `N/A`, `On request`. Listings deduped by the trailing number. Second pass walks the 19 industry pages `i-<industry>-for-sale-<n>/page/N/` to fill `category`. Blocked (403/429/503 or Cloudflare page) = stop and keep what was collected; a run with nothing writes only run.json and exits 0, or exits 1 once `docs/data/sunbelt.json` is 14+ days old (GitHub emails). Writes `out_sunbelt/listings.csv` + `run.json`. |
| `bizben/scrape_bizben.py` | BizBen scraper, plain HTTP (`curl_cffi`). Reads `/business-for-sale/sitemap-active.xml` for `site_total` (~5,390 active), then walks all 51 US state pages (`/business-for-sale/<state>-state-<abbr>`, `?page=2..N`, 40 listings/page, ~162 pages total, ~8 min). Pages are Next.js SSR; parses structured JSON from `self.__next_f.push([1,"..."])` (`categoryPageResult.results[]`: `entityId`, `urlPath`, `title`, `askingPrice`, `cashFlow`, `revenue`, `city`/`county`/`state`/`remote`, `businessCategory`/`businessTypes`, `description`, `businessStatus`, `postingType`, `updatedAt`). Skips `wanted`/`commercialForLease`/`commercialForSale`, maps `In Contract` → `under_contract`, dedupes by post ID, sorts newest-updated first. Writes `out_bizben/listings.csv` + `run.json`. |
| `link/scrape_link.py` | LINK Business scraper, plain HTTP (`curl_cffi`). robots.txt allows all. Walks `/businesses-for-sale`, `?page=2..N` (24 cards/page, ~19 pages, ~451 listings; site total from the page title "View 451 Profitable Businesses"). Card = `div.vertical-listing`: `h3 a` (link `/businesses-for-sale/<ID>/<slug>`, ID like `NYC00138`), labelled `<p>` lines Price, Profit* (SDE → `cash_flow`), Sales (→ `revenue`), Location (region link, "Brooklyn business for sale"), State (full name, sometimes missing), Industry (→ `category`), Broker. Location written as "Region, ST"; state from the State line, else a state named in the region, else `REGION_HINTS` (Long Island → NY, Fort Worth → TX, …). Status box `<figure><div class="Current">` (offer/contract → `under_contract`, sold skipped). Deduped by ID; stops when a page adds nothing. Blocked = keep last data, fail only after 14 days; a run with no listings and no block fails (layout change). `--html-file` parses a saved page offline. Writes `out_link/listings.csv` + `run.json`. Deal screen and `ds_api.py` key LINK deals as `link:<ID>`. |
| `dealledger/import_dealledger.py` | **DealLedger import** (2027-01-02). Opens no broker's website: downloads DealLedger's daily file (`github.com/jeffsosville/dealledger`, `data/public/listings.csv`, CC0, rebuilt ~16:00 UTC, ~22,500 rows) and sorts it into junk, deals we already show, and new deals. **Same-deal rule:** `same()` weighs words by how rare they are and figures by how exact they are; level 2 (certain) may fill blanks, level 1 only keeps a deal from showing twice. Blind test on deals whose figure we know: level 2 gives the same profit 95% of the time (4,218 deals), price and revenue 95%; level 1 only 66%, so it never fills anything. **Misread figures:** `misread()` compares DealLedger with our own deals site by site on every run and blanks a figure on a site where it is wrong more than 1 time in 5. Writes `out_dealledger/listings.csv` + `run.json` (its `drop` list = deals now shown as another source's card) and `docs/data/dealledger_same.json`. An unreachable, half-empty or 3-day-old file changes nothing. Tests: `dealledger/test_import_dealledger.py`. |
| `bfs/watch_new.py` | **15-minute watcher** for BusinessesForSale (2026-12-18). ~4 page loads: results page 1 and three "hot" pages where new listings appear (it follows them when they move, `meta.hot`), plus, about hourly, the site's own list (`/us/sitemap/listings/1` and `/2`, linked from robots.txt; the site rebuilds it hourly). Opens only listings we don't have and writes `docs/data/just_in.json` (format: `bfs/just_in.py`), never `bfs.json`. Refused once = stops and stays away 2 hours. Tests: `bfs/test_watch.py`. Saved by `scripts/save_just_in.sh`. |
| `bfs/publish.py` | Generic publisher (default BusinessesForSale; Tupelo passes `--data docs/data/tupelo.json --prefix https://www.tupelosmb.com/marketplace/listings/ --label Tupelo`). Merges a run into the source's data file: keeps `first_seen` from earlier runs, sets `last_seen` to today, derives US state code from location, keeps a short teaser for M&A Vault cards, **drops listings not seen for 21 days**. Row order in the file = the site's order (newest first): this run's listings in site order, then the rest in their previous order, stable-sorted by `first_seen` desc. Sets `meta.baseline_date` on first ever run (listings first seen after it are "New"). |
| `bfs/pause.py` | What the BusinessesForSale jobs do when the site refuses them (2027-01-02): sweeps and watcher share one 2-hour pause (`meta.refused_utc` in `bfs.json`, `meta.blocked_utc` in `just_in.json`). A refused or paused sweep ends quietly; it fails, so GitHub emails, only when no sweep has got through for 24 hours (`meta.last_good_utc`). The page the site showed is kept in the run's files as `refused_page.html`. Tests: `bfs/test_pause.py`. |
| `scripts/save_data.sh` | `save_data.sh "<commit msg>" [publish args…]`: runs publish, then commits and pushes `docs/data/*.json` as `dealsourcing-bot` (retries with `git pull --rebase`). |
| `.github/workflows/bfs_watch.yml` | Runs the watcher. Started every 15 minutes by Supabase job `sweep-bfs-watch` (`17_bfs_watcher.sql` on the PC). |
| `.github/workflows/tupelo_sweep.yml` | Tupelo schedule (below). |
| `.github/workflows/baton_sweep.yml` | Baton schedule (below). |
| `.github/workflows/bfs_sweep.yml` | Schedule + manual + push triggers (below). `permissions: contents: write`, `concurrency: bfs-sweep`. |
| `docs/index.html` | Loader page that hosts serve. |
| `docs/app.html` | The deal screen (single file: HTML + CSS + JS, no build step). |
| `docs/data/bfs.json`, `docs/data/tupelo.json`, `docs/data/baton.json` | Published listings per source (compact: `{meta, fields, rows:[[...]]}`). |
| `README.md` | Short user-facing summary. |
| `MASTERFILE.md` | This file. |

### Data file format (`docs/data/<source>.json`)

- `fields`: `path, title, kind, location, state, price, revenue, cash_flow, ebitda, first_seen, last_seen, teaser, category, status`
  - `status` = deal stage (Baton only, added 2026-11-25): `for_sale` (LIVE), `loi` (LIVE + status tag ACCEPTED_OFFER),
    `exploring` (PRIVATE: seller exploring interest, financials not released), `under_contract`; empty = for sale
  - `category` = industry (Tupelo badges, e.g. "Heavy Construction / Other Building & Construction"); empty for BusinessesForSale
  - `teaser` = M&A Vault pitch (BFS) or the card description (Tupelo, up to 240 chars)
  - `path` = listing URL minus the source's base URL (`meta.base`)
  - `kind`: `0` regular listing, `1` M&A Vault
  - money fields are integers (USD) or `null`; dates `YYYY-MM-DD`
- `meta`: `source, base, updated_utc, site_total, tracked, last_run_pages, last_run_new, last_run_dropped, baseline_date, last_full_crawl_utc, gone_before, full_crawl_seen`, plus `new_today_by_page` (BFS only)

---

## 4. Schedules (GitHub Actions, times in Manila / UTC+8)

**Since 2026-12-15 the timed runs are started by Supabase, not GitHub.** GitHub skipped ~70% of scheduled runs (48 h on Dec 13–15: BFS 3 of ~12, Baton 3 of 8, Sunbelt 2 of 8, BizBen 0). The workflows no longer have `schedule:`; Supabase `pg_cron` jobs `sweep-*` call `private.start_sweep(<workflow file>, <inputs>)`, which posts a GitHub `workflow_dispatch` with a fine-grained token (this repo only, Actions read/write) kept in Supabase Vault as `github_dispatch_token`. Same cron times (UTC) as below; full-crawl slots pass the full-crawl inputs (BFS `pages=0`, Tupelo `pages=0`, FCBB `full=true`). Setup SQL `dealsourcing/backups/cloud_setup/15_github_dispatch.sql` (not in this repo); it also has the check queries. The jobs also count as database activity, so the free Supabase project does not pause. If the token expires, runs stop: GitHub answers 401 in `net._http_response`; replace the Vault value.

| Trigger | Pages | Notes |
|---|---|---|
| Cron `17 */4 * * *` | 1–5 and 45–110 (where new listings appear; the timer sends `pages=20`, which means "quick check") | Every 4 h: 12:17am, 4:17am, 8:17am, 12:17pm, 4:17pm, 8:17pm. ~1–2 min. |
| Cron `41 18 * * 6` | all (~711) | Sunday 2:41am. ~45–50 min. Progress saved every 50 pages. Also what drops delisted listings (21-day rule). |
| Manual: Actions → *BusinessesForSale sweep* → Run workflow | input `pages` (0 = all) | |
| Push to `bfs/**`, `scripts/**`, `.github/workflows/**` | 3 pages, or all if the commit message contains `[full]` | |

**Tupelo** (`tupelo_sweep.yml`): every 4 h at :37 (12:37am/4:37/8:37 am/pm Manila) newest 10 pages; daily 03:53 Manila full crawl (~175 pages, ~10 min); push to `tupelo/**` runs a full crawl; manual dispatch with `pages`.

**Sunbelt** (`sunbelt_sweep.yml`): full crawl + industry pass every 6 h at :47 (2:47/8:47 am/pm Manila), ~17 min; push to `sunbelt/**` runs it; manual dispatch with `pages` (0 = full; N = quick test, no industry pass).

**LINK Business** (`link_sweep.yml`): full crawl every 6 h at :53 (7:53am/1:53pm/7:53pm/1:53am Manila), ~19 pages, ~2 min; push to `link/**` runs it; manual dispatch with `pages` (0 = full).

**BizBen** (`bizben_sweep.yml`): full 51-state crawl every 6 h at :03 (3:03am/9:03am/3:03pm/9:03pm Manila, cron `3 1-23/6 * * *`), ~162 pages (~8 min); push to `bizben/**` runs it; manual dispatch with `states` and `max_pages` (0 = full).

**Baton** (`baton_sweep.yml`): full crawl every 6 h at :07 (8:07am/2:07pm/8:07pm/2:07am Manila), ~140 pages + a few listing pages, ~9 min; push to `baton/**` runs it; manual dispatch with `states` (0 = full, N = first N states for a quick test).

**DealLedger** (`dealledger_import.yml`): starts after every Baton sweep and skips an import younger than 5 hours, so about every 6 hours; under a minute. It runs more often than DealLedger's own daily update because our other sources change in between. Push to `dealledger/**` runs it.

GitHub may start scheduled runs 5–30 min late. Listing order on the site is newest first (matches the
site's RSS feed `/us/search/businesses-for-sale.rss`, 25 newest items with pubDate; not used yet).

---

## 5. The deal screen (`docs/app.html`)

- **Sources:** `SOURCES` list in the script (key, label, data file, base URL). All files load in parallel from GitHub raw (fallback `data/<file>`); rows get `src`, `key` (`src:path`, used for buy-box results), `url`, and a search haystack (title + location + industry + teaser). Source filter + chip; each row shows the source name, and the industry on its own line. App bar shows the most recent update (tooltip lists each source; dot turns gold if any source is >8 h old) and the combined site totals. CSV export includes Source and Industry.

- **Three tabs under the masthead:** **1 Deal Sourcing** (mandates ribbon, filters, listings on the left,
  IC tearsheet on the right), **2 Client Buy Box** (every buy-box as a card with match counts, criteria, SBA max price,
  "View N deals" and Edit), and **3 Pipeline** (added 2026-12-04: full cloud inquiry tracker mirroring desktop `inquiries.html`
  for all Supabase inquiries across every source including Deal Capture and off-market deals — 4 customizable KPI cards,
  search/client/status/source/sort filters, "Needs follow-up" lists (below), Hide axed/passed toggle, collapsible
  "+ Add a deal" with duplicate checks and live-listing auto-fill, inline editing for date/title/client/status/price/SDE/revenue/location/notes,
  "IC Model →" jump back to Tab 1, and UTF-8 Excel-friendly CSV export). Keys `1` / `2` / `3` switch tabs; the open tab is
  remembered (`dealscreen-view`). With a profile lock, Tab 2 and Tab 3 scope strictly to the locked client.
- **Follow-up lists (2027-01-02, plain date rules, no AI).** A deal is due when it is still Inquired or NDA sent and 7 days
  (`FOLLOW_DAYS`) have passed since the inquiry or the last "Mark followed up" click. Setting NDA sent in the Pipeline also restarts
  the 7 days. "Needs follow-up" opens three lists (`listingState()`): **For sale**, **Can't check** (a site the app doesn't read,
  franchise ads, odd links) and **Likely gone** (sold, under contract, or not found although the site was read in full after the
  inquiry). A renamed listing gets a new link, so a missing one is matched by the same figures in the same state on the same site
  (`listingFor()`); without saved figures it lands in Likely gone, and its old link still forwards on BusinessesForSale.
  Click days are saved on the deal: `inquiries.presentation.followups` = `["2027-01-02", ...]`, no SQL needed. Keep that key when
  writing `presentation` (`presObj()` passes it on). The CSV export has Listing, Last Follow-up and Follow-ups at the end.
- **Layout ("Private Equity Origination Desk", designed by the user 2026-11-19, phone fixes by Claude):**
  dark racing-green masthead (`--pe #0B3D2E`, gold accent `--gold-bright #E4C162`, Newsreader serif + Public Sans)
  with freshness dot, site totals, Import Buy-Boxes / Back up / Export CSV; a **Mandates** ribbon (buy-boxes as tabs,
  "+ New Buy-Box", a **Deciding for** client picker, ✓ Accepted and Hide axed toggles with counts); one-line filter bar (search, source, state,
  asking min/max, cash flow min/max, multiple, first seen, type, has cash flow; collapses to "Search & Filters" on
  phones); results header with count and medians; filter chips incl. the active mandate (Edit / ×); table with a ✓ / ✕ (Accept / Axe) column; **IC tearsheet panel** on the right (slide-over drawer below 1120px) for the selected row: mandate verdict
  and confidence, description, figures, **target offer slider** ("Snap to SBA Max", manager-salary selector),
  10% equity / year-1 cash-on-cash / SBA DSCR, the 80/10/10 capital stack and annual cash flow, a private analyst
  note, a "Decisions on this deal" list (every client), Accept / Axe for the current client, Open listing.
  Keys: `/` search, J/K move, A accept, X axe, O open. Below 820px: header scrolls away (not sticky), mandate
  tabs and triage buttons on their own rows, rows become two-column cards, selected card highlighted evenly.
- **Accept / Axe per client** (added 2026-11-19, replaces the global Shortlist / Pass). Accepted = sourced or
  inquired for that client; Axed = rejected for that client. The client is the open mandate tab, or the
  "Deciding for" picker when "All listings" is open (changing the picker while a mandate is open switches the tab).
  Pressing the same button again undoes it. Rows show an Accepted/Axed tag for the current client and
  "Also: Client A ✓, Client B ✕" for other clients. CSV export adds Decision, Decided on, Other clients' decisions.
  Stored in the browser only: localStorage `dealscreen-decisions` =
  `{"<client name>": {"<source:path>" (Baton: "baton:<listing id>"): {"s": "accepted"|"axed", "d": "YYYY-MM-DD"}}}`, plus
  `dealscreen-decide-for`. Keyed by client name on purpose so it maps to the cloud inquiries table later
  (accepted → Inquired, axed → Axed). Back up / Import include it.
- **Cloud sign-in (added 2026-11-19; upgraded 2026-12-04).** Masthead "Sign in" → email + password (the user types them; Claude never
  does). Talks to Supabase directly with `fetch` (no library): `/auth/v1/token` (password + refresh), `/rest/v1/...`.
  Session in localStorage `dealscreen-sb-session`. On sign-in: checks `app_admins`, loads `clients` and all
  `inquiries` (paged by 1,000), adds missing buy-boxes from `clients.buybox`, uploads any
  browser-only decisions for cloud clients once (then deletes them locally), populates Tab 3 Pipeline, and shows the account badge.
  Signed in, Accept = upsert inquiry status **Inquired** (carrying over any local note), Axe = **Axed** (on conflict `client_id,link`); row tags show
  the real status and date ("NDA sent Oct 1"). Undo only reverts what the screen did (`dealscreen-cloud-undo`:
  delete a row it created, or restore the status it changed); older inquiries are never deleted from Tab 1 (deletable with confirmation on Tab 3).
  Two-way sync: IC tearsheet notes debounce-PATCH to `inquiries.notes` when an inquiry exists for the active client; editing a cloud client's buy-box PATCHes `clients.buybox` (preserving extra desktop fields like `target_radius`).
  Clients that aren't in the cloud keep browser-only decisions. Statuses Axed/Passed count as axed, all others as accepted.
- **Profile lock (added 2026-11-19).** With a mandate open, "🔓 Lock profile to <client>" stores
  localStorage `dealscreen-lock`. Locked: only "All listings" + that client's tab show, "+ New Buy-Box" and the
  "Deciding for" picker are disabled, and every Accept / Axe applies to that client. Unlock = type the client's
  name. **Cross-inquiry check** (locked or not): accepting a deal another client already has asks for confirmation.
- **Notes** stay in localStorage `dealscreen-triage` (`{starred, passed, notes:{key:text}}`); the old
  starred/passed sets are no longer shown but are kept and still included in Back up.
- **Brokerage sites: rating + priority (added 2026-12-19).** "★ Brokerages" button next to Sort opens a dialog listing the
  7 sites (sites only, not the broker firms named on listings). Each site: 1–5 stars (click the same star again to clear) and
  priority High / Normal / Low; checkbox "List high-priority sites first" (default on). The deal list puts High sites first, then
  Normal, then Low; the chosen Sort (incl. Best match) still orders deals inside each group (stable second sort in `apply()`).
  Ratings show in the dialog only. Buy-box matching, scores and the script API `getQueue` are untouched (no parity change).
  Saved in localStorage `dealscreen-brokerages` (`{sortFirst, sites:{<src>:{rating, priority}}, updated}`) and, signed in, in the
  Supabase table `user_settings` (key `brokerages`, one row per login, RLS owner-only; SQL `18_brokerage_settings.sql` on the PC),
  so every Chrome profile gets the same settings. On sign-in the newer of cloud and browser (`updated`) wins; a browser with settings
  uploads them if the cloud has none. If the table is missing the dialog says to run the SQL. Back up / Import include it.

- **Filters:** search (title, location, teaser), state, **deal stage** (default "Active deals only" = for sale; or All, Under LOI,
  Exploring interest, Under contract; Baton rows show a stage tag; mandate counts and the Client Buy Box tab follow it), type (all / listings / M&A Vault), asking
  min/max, cash flow min/max (type `500k`, `2.5m`), highest multiple, first seen (new / 24h / 7d / 30d),
  only with cash flow. Filters persist in localStorage (`bfs-filters`).
- **Sorting:** click column headers (▲/▼, `aria-sort`) or the Sort menu; every column both ways;
  empty values always last; ties keep the site's order (file order), so "Newest first" matches the site. First click direction: asking ↑, revenue ↓, cash flow ↓, multiple ↑,
  first seen ↓, name ↑.
- **Multiple** = asking ÷ cash flow, drawn as a gauge (≤3× green, 3–5× gold, >5× red).
- **Data-quality flag:** seller-typed cash flow is shown greyed with "?" and excluded from sorting and
  the multiple when: cash flow ≥ revenue, = asking price, > 2× asking price, or > $50M (~430 listings).
  Listings under ~$15K asking are mostly space/lease listings, not businesses (not filtered by default).
- **New tag:** `first_seen > meta.baseline_date` (baseline 2026-11-18, so the first crawl isn't "new").
- **Export CSV** of the current filtered view (adds buy-box columns when a buy-box is active).
- Responsive: below 900px the side panel collapses into "Buy-boxes and filters" and rows become two-column cards; above 900px the panel is always open (also when a narrow window is widened). Keyboard focus visible.
- Design tokens: paper `#F4F6F3`, ink `#1B2420`, pine `#23513F`, brass `#A87A1E`, rust `#A2513C`,
  line `#D6DED8`; fonts Bricolage Grotesque (headings) + Public Sans (body, tabular numbers).

### Buy-boxes (client matching)

Stored **only in the browser** (`localStorage` keys `dealscreen-buyboxes`, `dealscreen-active-box`).
Import from the desktop app's `buybox.json` (active `clients` only; `archived_clients` ignored) or from
a Back up file. Add / edit / delete in a dialog. Each browser/device needs its own import.

Buy-box fields: `name, states[] (codes), places[], industry[], exclude[], minEbitda, maxPrice,
freeCash, managerSalary (default 100000), maxMultiple, allowTbd, skipFoodLegal`.
Import mapping from desktop schema: `target_states`→codes, `location_keywords` + city names from
`target_cities`→`places`, `industry_keywords`, `exclude_keywords`, `min_ebitda`, `max_price`,
`target_free_cash`, `manager_salary` (missing → 100000, same as the desktop default),
`max_multiple`, `allow_tbd_financials`.

Matching mirrors desktop `matcher.py`:
1. Skip if title matches food/restaurant/bar/law-firm list (when `skipFoodLegal`), or any exclude keyword.
2. Geography: state in `states`; or a `places` keyword (word-bounded) in the location; or, if places
   include Online/Remote/Relocatable, those words in the location or title. No geo constraints = anywhere.
   **Not implemented:** radius-from-city (`target_radius`); places are matched by name instead.
3. Industry: any keyword in title + industry (category) + teaser. Alphabetic keywords of 4+ letters match as prefixes
   (`plumb` → plumbing); `word*` forces prefix; short ones are exact words. Empty = any industry.
   **Limitation:** only title/teaser are available (no description or category yet).
4. Profit: EBITDA if present (no deduction), else cash flow (treated as SDE) minus `managerSalary`.
   Missing profit → only kept if `allowTbd` (revenue ≥ min, asking between 2× min and max) → "Figures missing".
5. Underwriting (changed 2026-12-23). Each buy-box has a loan type (`LOANS` in `app.html`, same table in `ds_api.py`), which sets the
   yearly debt payments per $1 of price: `sba` 0.131 (75% SBA loan with fees, 15% seller note on hold, 10% buyer; the default),
   `sba80` 0.151 (80% SBA, 10% seller note paid over 5 years, 10% buyer), `unsecured` 0.324 (4-year loan, no SBA).
   Gates: price ≤ max price; price ≤ highest multiple (default 4×) × profit after the manager (or × listed profit when
   `multOnListed`); debt coverage ≥ `minDscr` (default 1.5, 0 = no minimum); cash left after debt ≥ target.
   Missing price → "Price not listed" with the highest price the rules allow (`priceLimit()`).
6. Stress test: haircut h ~ Triangular(0, 0.35, mode 0.10); stress score = P(the deal still passes every rule in 5 after the haircut).
   It ranks and never hides. Score = stress × industry fit × location fit, with caps. ≥85 Fast-track, ≥70 Pursue,
   stress ≥40 Conditional, stress under 40 "Tighter numbers" (passes the rules at the listed figures, little room for error).
   Cloud buy-box keys: `loan_type`, `min_dscr`, `max_multiple`, `max_multiple_on_listed`. On sign-in the cloud copy of a buy-box
   replaces the browser's (the old copy is kept in localStorage `dealscreen-buyboxes-prev`).
Rows show the decision tag and "Matched "keyword", supports up to $X, $Y left after debt".

---

## 6. Current numbers (BFS/Tupelo as of 2026-11-19; Baton as of 2026-11-23)

| | BusinessesForSale | Tupelo |
|---|---|---|
| Listings tracked | 14,671 (site shows ~17,750; gap is mostly franchise ads, skipped on purpose) | 1,747 (matches the site's "1,746 vetted businesses") |
| With asking price | 97% | 90% |
| With cash flow | 73% | 57% |
| With a US state | 89% | 89% |
| With an industry | 0% (not on search cards) | 100% |
| Tagged New since baseline (2026-11-18) | 5 | 1 |
| First full crawl | 2026-11-18: 711 pages + 2 trailing 404s, 0 blocked, ~50 min | 2026-11-18: 175 pages + 2 empty, 0 blocked, ~10 min |

- BusinessesForSale M&A Vault cards: ~31 (no dollar figures on search cards).
- Tupelo top industries: American Restaurants 110, Other Building & Construction 88, Auto Repair 69,
  HVAC Businesses 60; top states CA 433, FL 172, IL 141, TX 89.
- Tupelo's site total isn't parsed (`meta.site_total` is null); the screen counts Tupelo by `tracked`.
- **Baton (2026-11-23):** 1,613 of 1,615 sitemap listings; 1,445 "Private listing", 143 live, 25 under contract; 99.8% with
  asking price, 100% with cash flow (adjusted free cash flow) and revenue; industry on every row; first full crawl ~9 min, 0 blocked.
  The user's 49 past Baton inquiry links (some in `…/businesses-for-sale/<id>` form, no name part) use the same listing ID;
  32 were still on the site. Baton keys are therefore `baton:<listing id>`, not the full path.
- Scheduled sweeps for all sources are running and succeeding. GitHub starts them a few to ~15 minutes
  after the cron time.

---

## 7. Operating guide

- **See the screen:** https://dealsourcing-cloud.onrender.com (refresh; Ctrl+F5 if stale).
  https://mrpaolosarino.github.io/dealsourcing-cloud/ also works but is blocked on the user's network.
- **Run a sweep now:** GitHub → Actions → *BusinessesForSale sweep*, *Tupelo sweep* or *Baton sweep* → Run workflow → pages (0 = all).
- **If the screen looks stale:** hover "Updated…" in the app bar to see each source's last update, then check that
  source's latest Actions run; data files are `docs/data/bfs.json`, `docs/data/tupelo.json` and `docs/data/baton.json` (`meta.updated_utc`). Raw GitHub can cache up to ~5 min.
- **Render deploys automatically** on every push to `main` (Render's GitHub app has access to `dealsourcing-cloud`;
  linked 2026-11-19, first automatic deploy 4:07pm Manila). If it ever stops: Render → Manual Deploy → Deploy latest commit.
- **Failure signals:** a failed run (GitHub emails the account), `blocked=True` lines in the run log,
  or a sudden drop in `tracked`.
- Commits by the bot are `dealsourcing-bot`; code commits use the user's name with a
  `Co-Authored-By: Claude …` trailer.

---

## 8. Known gaps / roadmap

**Waiting on the user**
- Import buy-boxes (`buybox.json`) in the browser the user actually uses; each browser/device is separate.

**Next to build (priority order)**
1. **Industry for BusinessesForSale** — crawl the site's category search pages (e.g.
   `/us/search/services-businesses-for-sale`) and fill `category`. Tupelo already has it.
2. **Detail pages for new listings only** — fill missing cash flow (BFS ~27%, Tupelo ~43%) and descriptions,
   so keyword matching sees full text like the old desktop app.
3. **Cross-source duplicates** — the same business can be on BFS and Tupelo; merge by normalized title +
   location + asking price, show both sources on one row. DealLedger's deals are already compared with every other
   source (`same()` in `dealledger/import_dealledger.py`); the same rule can do this job.
4. **Daily email digest of new matches** — GitHub Actions + Gmail app password as an Actions secret. Buy-boxes
   are browser-only, so the digest needs its own private copy of criteria (e.g. an encrypted secret), never a
   file in this public repo.
5. **M&A Vault section crawl** — `/us/m-and-a-vault` shows revenue + profitability %; derive estimated profit.
6. **More sources** — checked 2026-11-30, all **blocked, do not rebuild**: Sunbelt **added 2026-12-08** (see section 3); it was blocked on 2026-11-30 (Cloudflare challenge on every page), **but a probe from GitHub Actions on 2026-12-08 opened everything**: `sunbeltnetwork.com` search results (1,356 listings, `/business-search/business-results/page/N/`), detail pages and `listing-results-sitemap.xml`; office sites on their own domains also open (sunbeltsfl.com `listing-sitemap.xml` 306 URLs; sunbeltatlanta.com sitemap 270 `/atlanta-businesses-for-sale/` URLs; sunbeltmidwest.com and tnma.com are Netlify sites, listings not located yet; hubcommercial.com none found; sunbeltorlando.com redirects to the main site). Desktop `scrapers/sunbelt.py` HTTP mode shows the page layout. BusinessBroker.net (opens fine on the user's PC, but every request from GitHub Actions got HTTP 405 = AWS WAF bot challenge; scraper built, pushed, failed its first run, reverted); Transworld (Cloudflare 403 to plain HTTP on the user's PC; built, removed before any run at the user's choice); BizBuySell/BizQuest (strong bot blocking; desktop app needs Chrome). BBMS skipped by the user. Remaining sites are small (<100 live listings). User's rule: a source that is blocked gets removed completely. Probe each from
   Actions first (one-off probe workflow, then delete it), reuse `bfs/publish.py` + `scripts/save_data.sh`,
   add a `SOURCES` entry in `docs/app.html`.
   **Services like ours, checked 2027-01-02:** DealLedger **added** (free, CC0, includes Transworld). SMB Listings
   (smblistings.ai: 83,000+ listings incl. BizBuySell; official API and Claude connector; free 100 listings a month,
   $49 for 2,500) is the best next one, but its terms forbid republishing the data in bulk: it may only ever go to the
   private database, **never to this public repo**. Kumo (withkumo.com) and Searcher OS work inside Claude only. Unofficial
   BizBuySell scrapers (Apify and the like): no.
7. **Clients & inquiries in the cloud** — DONE: database + import + deal-screen sign-in + Deal Capture extension + Tab 3 Cloud Pipeline + two-way notes/buy-box sync
   (see section 11). Next: nightly backup to a private
   repo (also keeps the free project from pausing), switch-over from the desktop app.
8. Housekeeping: alert when a sweep returns far fewer listings than usual (layout change); radius matching
   (needs a US cities lat/long table, the old app has `uscities.csv`); parse Tupelo's site total.

---

## 11. Cloud database (Supabase, private)

- Project `bfuczktomibpbzexkyah` (Singapore, free plan), URL `https://bfuczktomibpbzexkyah.supabase.co`,
  publishable key in `docs/app.html` (public by design). The service/secret key and DB password are never in chat
  or files; secrets go in GitHub Actions Secrets.
- Tables: `app_admins(user_id)`, `clients(id, name unique, active, buybox jsonb)`, `inquiries(id, client_id, link,
  listing_key, title, inquiry_date, price, sde, revenue, ebitda, location, status, notes, source_site, legacy_id,
  created_at, updated_at; unique(client_id, link))`. Status check: Inquired, NDA sent, Info received, Reviewing, LOI,
  Under contract, Passed, Axed, Closed.
- Security: RLS on all tables; policies allow only users in `app_admins` (via `is_admin()`); anon revoked; public
  sign-ups turned off. Only the user's account is an admin.
- `user_settings(owner_id default auth.uid(), key, value jsonb, updated_at; pk(owner_id, key))` (added 2026-12-19,
  `18_brokerage_settings.sql`): per-login screen settings, RLS `is_admin() and owner_id = auth.uid()`, anon revoked.
- Clients: the user's five active clients (names kept out of this public repo). Imported
  2026-11-19 from desktop `deals.db`: 2,324 inquiries (two duplicate Tupelo links merged); 784 have a deal-screen
  `listing_key` (BFS + Tupelo). `06_baton_listing_keys.sql` (2026-11-23) fills `baton:<id>` keys for past Baton inquiries. Setup SQL lives only on the user's PC in `dealsourcing/backups/cloud_setup/`
  (git-ignored). The cloud workspace and the user's PC VM can't reach `*.supabase.co`; SQL is run by the user in the
  Supabase SQL Editor, and the browser talks to Supabase directly.

### Deal Capture extension (switched to the cloud 2026-11-19)
- Lives on the user's PC: `dealsourcing/capture_extension/` (not in this repo). Pre-cloud copy kept in
  `dealsourcing/backups/capture_extension_pre_cloud/`.
- v2.0: `background.js` is the only part that talks to the tracker. It now calls Supabase (same publishable key)
  and returns the old local server's response shapes (`CHECK`, `CLIENTS`, `INQUIRIES`, `SAVE`, `AUTOFILL`), so
  `content.js` (overlay + company-portal auto-submit) and `popup.js` barely changed. New messages: `AUTH_STATUS`,
  `SIGNIN`, `SIGNOUT`, `SET_PROFILE_CLIENT`, `OPEN_TRACKER` (opens the deal screen).
- Sign-in once per Chrome profile (session in `chrome.storage.local.sbSession`); popup shows "This profile is for
  <client>" (`profileClient`, falls back to `lastClient`). Unknown client names are refused.
- Save = upsert on (client, link): matches the raw or canonical link (port of `core/normalize.canonicalize_link`,
  plus `inquirySuccess` stripped) and Transworld slugs (`transworld_dedupe_key`); updates only fields provided;
  sets `listing_key` for BFS/Tupelo/Baton (v2.2, 2026-11-23) so the deal screen shows the status. "Already inquired" checks link, canonical
  link, listing_key and Transworld slug, across all clients.
- v2.1 lock: "Lock this profile to <client>" (`profileClient`) makes the client field read-only in the popup,
  overlay and portal tab, and `background.js` refuses saves for any other client. Changing it = type the name.
- Each save is also mirrored best-effort to the desktop app (`127.0.0.1:8050/api/inquiries`) when it's running, so
  `deals.db` and the Excel export keep up during the switch-over.

## 9. Notes for an AI assistant

- The user is an analyst, not a full-time developer: explain in plain language, give exact click paths,
  prefer doing the work over describing it. Keep everything $0 unless the user agrees to spend.
- The user's network blocks `*.github.io`; test reachability from their side before suggesting a host.
- Don't add client data, buy-box contents, or secrets to this repo. Don't change the repo to private
  without checking Actions minutes and the Claude GitHub App access.
- Respect the site: sequential requests, 2.5–4 s between pages, robots.txt only disallows
  `/us/search?` query URLs (these paths have none). Marketplace terms may restrict automated access;
  saved-search email alerts are the fallback if scraping is ever blocked.
- When changing `docs/app.html`, test with real data (`docs/data/bfs.json`) in a headless browser:
  load, sort each column, filters, buy-box import, and check for JS errors.

---

## 10. Change log

| Date (Manila) | Change |
|---|---|
| 2027-01-02 | **DealLedger added** (source 12, `dealledger/import_dealledger.py`, `dealledger_import.yml`): about 11,600 deals no other source of ours shows, and for about 7,700 of our own cards the broker's own page plus the figures the source leaves out (most of BizBen's Transworld deals had no profit). Filled-in figures say where they come from; a figure a source shows is never changed. DealLedger's Transworld links all open under one agent in Oklahoma; they are turned into Transworld's own address. Deals keyed `dealledger:<listing number>`. `publish.py`: optional `first_seen` and `flags` columns, `drop` list in `run.json`. Screen API 1.6.0: `broker_page`, `from_broker_page`; links to a broker's own page are recognised. |
| 2027-01-02 | **Follow-up lists in the Pipeline tab:** dead listings no longer count, the days run from the last follow-up instead of the inquiry, one click marks a follow-up (section 5). **BusinessesForSale refusals:** shared 2-hour pause, quiet end, email only after a day without a good sweep, refusal page kept (`bfs/pause.py`). **Tupelo and BusinessesForSale runs check out the latest `main`:** a quick check queued behind the full crawl started from old data and could not save, which was behind Tupelo's nightly "Run failed" emails. |
| 2026-12-23 | **Bot data commits start with `[skip render]`**, so Render only rebuilds for code changes. It was rebuilding on every data save (up to ~270 a day) and had used 70% of its 500 free build minutes. The page loads the app and data from GitHub raw, so nothing goes stale; only the fallback copy on Render is older. |
| 2026-12-23 | **Matching follows the user's own valuation rules** (screen API 1.5.0): loan type per buy-box, 4× price cap, 1.5× debt coverage; the old 2.4× coverage and the stress-test cut-off hid deals that pass. New tag "Tighter numbers". Tearsheet, Client Desk and Presentation use the same loan math. Sign-in now refreshes buy-boxes already in the browser; before, it only added missing ones, so number changes never reached them. |
| 2026-12-27 | **V-AID, IBEX, Synergy and Viking added** (sources 8-11): `brokers/scrape_brokers.py <site>`, one workflow `brokers_sweep.yml` that starts after every Baton sweep and skips a site read less than 5 hours ago (no timer of its own). Tests: `brokers/test_brokers.py`. Deals keyed `vaid:<file number>`, `ibex:<file number>`, `synergy:<slug>`, `viking:<slug>`. Synergy keeps sold deals on its list for years (219 of 361); they are left out. IBEX has two lists: `/buybusines/` is the current one, `/buybusiness/` dates from 2022. |
| 2026-12-23 | **Quick checks every 15 minutes for BizBen, FCBB and Baton** (`bfs/watch_lists.py`, `list_watch.yml`, tests in `bfs/test_watch_lists.py`): one to four page loads per site, new listings saved to `docs/data/just_in_<site>.json` until the 2-hour sweep has them. Tupelo's quick sweep moves to every 15 minutes too (timer only). **A client's deals open newest first**, then the older ones by score. Listings that were on a site before we tracked it show "Before <date>" and no longer count as recent. |
| 2026-12-18 | **Faster updates.** (1) BusinessesForSale watcher every 15 minutes (`bfs/watch_new.py`, `just_in.json`); first live test found 29 listings the screen didn't have. (2) `publish.py` takes over the watcher's date, time and page details, and every source now records when a new listing was first seen to the minute (`meta.found`, last 3 days). (3) The deal screen updates itself: `just_in.json` every 2 minutes, the big files every 10, shown only when nobody is typing or clicking; open deal, filters and scroll position are kept. "Seen" shows "12 min ago"; "Last 24h" is a real 24 hours where the time is known; same-day listings sort by the minute. |
| 2026-11-19 | Repo `dealsourcing-cloud` created (public). BusinessesForSale plain-HTTP scraper tested from GitHub Actions: not blocked. |
| 2026-11-19 | First full BFS crawl (14,663 listings). Deal screen on GitHub Pages; GitHub Pages blocked on the user's network, moved to Render. |
| 2026-11-19 | Data and screen loaded from GitHub raw via a loader page, so the host never needs redeploys. |
| 2026-11-19 | Progress saves every 50 pages; sweeps every 4 h + weekly full crawl. |
| 2026-11-19 | Column-header sorting; flag impossible seller-entered cash flow. |
| 2026-11-19 | Buy-boxes (browser-only) with the desktop matcher's rules and SBA underwriting; import from `buybox.json`. |
| 2026-11-19 | UI redesign: app bar with freshness dot, side panel sections, medians summary, filter chips, sticky header, clickable rows. Fixed empty side panel after widening; "Newest first" follows site order. |
| 2026-11-19 | Render Deploy Hook workflow added (inactive until the secret exists). |
| 2026-11-19 | **Tupelo added** as second source (1,746 listings, industry on every card); generic publish/save scripts; Source filter; industry used in buy-box matching. |
| 2026-11-19 | User linked Render to GitHub (Render's GitHub app now has the repo): auto-deploy on commit works. Deploy Hook workflow removed. |
| 2026-11-19 | User's redesign published as `docs/app.html`: masthead, Mandates ribbon, one-line filters, IC tearsheet with offer slider and capital stack, shortlist/pass/notes triage. Claude fixed three phone issues (sticky header too tall, patchy selected-row highlight, triage buttons covering buy-box tabs). |
| 2026-11-19 | **Accept / Axe per client** replaces Shortlist / Pass on the deal screen (browser storage `dealscreen-decisions`, keyed by client name; A/X shortcuts; tearsheet shows decisions for every client; CSV and backup include them). |
| 2026-11-19 | **Cloud database live** (Supabase, RLS, admin-only): 5 clients and their inquiries imported; deal screen sign-in syncs Accept/Axe as Inquired/Axed and shows each deal's inquiry status per client. |
| 2026-11-19 | **Deal Capture extension v2.0 writes to the cloud** (per-profile sign-in and client, duplicate check across link variants, best-effort mirror to the desktop app). |
| 2026-11-19 | **Profile lock**: deal screen and Deal Capture extension (v2.1) can be locked to one client per Chrome profile; cross-inquiry confirmation on the deal screen. |
| 2026-11-23 | **Baton added** as third source (1,613 listings, data read from page JSON; full crawl every 6 h). Deal Capture extension v2.2 keys Baton links by listing ID; SQL `06_baton_listing_keys.sql` links past Baton inquiries. |
| 2026-11-25 | **Tabs on the deal screen:** 1 Deal Sourcing (as before) and 2 Client Buy Box (all buy-boxes as cards with match counts, criteria and View deals / Edit). Keys 1 / 2. |
| 2026-11-25 | **Deal stage filter:** Baton scraper records For sale / Under LOI / Exploring interest / Under contract (`status` field); screen defaults to active deals only. |
| 2026-11-29 | **FCBB added** as fourth source (~878 active listings from `fcbb.com/sitemap.xml`, plain HTTP, incremental 6 h sweeps + weekly full refresh, sold listings auto-tagged from `/sold-listing-page/`, US county/city geo-lookup in `fcbb/us_geo.json`). Deal Capture extension v2.3 + `07_fcbb_listing_keys.sql` normalize FCBB office subdomains and `/es/` links. |
| 2026-11-30 | Tried more sources: BusinessBroker.net (blocked from GitHub Actions, HTTP 405; reverted), Sunbelt (Cloudflare on every page; not built), Transworld (removed before running). No new source added. |
| 2026-12-08 | Sunbelt re-probed from Actions (one-off workflow, deleted after): main site and office sites all open, no block. |
| 2026-12-08 | **Sunbelt added** as fifth source: first full crawl 1,253 of the site's 1,356 listings (137 pages, ~17 min, 0 blocked); price 94%, cash flow 71%, revenue 82%, US state 85% (rest Canada or Confidential), industry 99%. Screen keys Sunbelt rows `sunbelt:<listing number>`. Not yet: Deal Capture extension keys and an SQL to link past Sunbelt inquiries. |
| 2026-12-15 | **BizBen added** as sixth source: probed from GitHub Actions (HTTP 200 on sitemap & state pages, 0 blocked); plain-HTTP Next.js RSC JSON scraper walks all 51 US states (~162 pages, ~5,300 active listings, full crawl every 6 h), skips wanted/lease/CRE ads, maps `In Contract` to `under_contract`. Screen + Deal Capture extension key BizBen rows `bizben:<post id>` (and Sunbelt rows `sunbelt:<id>`). |
| 2026-12-15 | **Client side + edit API:** Client Desk and Presentation get a "Hide axed" option (on by default, saved in `dealscreen-hide-axed-client`; the Axed tab / No filter still list them, and a "N axed deals hidden · Show them" line appears). Clickable Google Drive icon (folder icon for other links) wherever a deal has `presentation.cim_url`: Tab 1 rows + IC tearsheet (current client's deal first, else any client's), Pipeline rows, Presentation cards/slide/PDF, Client Desk rows + tearsheet. Fixed masthead client tabs and Client Desk tabs turning white on hover. New edit API: script API `ds_edit_deal` / `ds_list_deals` (SQL `14_edit_deal_api.sql` on the PC, `ds_api.py edit` / `deals`) and `window.DealSourcingAPI.editDeal` / `listDeals` (v1.3.0). See `docs/API.md` section 3b. |
| 2026-12-04 | **Tab 3 Cloud Pipeline & two-way sync:** added full inquiry tracker inside `docs/app.html` (all 9 statuses, 4 KPI cards, inline editing, 7+ day follow-up flags, "+ Add a deal" with duplicate checks & live auto-fill, "IC Model →" jump to Tab 1, profile lock support, CSV/Excel export) plus two-way cloud sync for IC tearsheet notes and buy-box edits. Verified via headless Playwright against all 4 real datasets. |
| 2026-12-15 | **LINK Business added** as seventh source: probed from GitHub Actions (HTTP 200, no block; Transworld confirmed blocked by Cloudflare from Actions). Plain-HTTP card scraper, every 6 h; `ds_api.py` source list updated (BizBen + LINK). |
| 2026-12-15 | **Timed runs moved to Supabase** (pg_cron → GitHub workflow_dispatch): GitHub was skipping ~70% of scheduled runs. `schedule:` removed from all 7 sweep workflows. |
| 2026-12-15 | **BFS quick check moved to pages 1–5 and 45–110**: new listings appear after the promoted ones, mostly on pages 51–100, so the old 20-page check missed ~80% until the weekly crawl. **Possibly gone**: listings missing from their site's latest full crawl (`last_seen < meta.gone_before`) are tagged and hidden from "Active deals only"; they stay in the file for 21 days and come back on their own if seen again. Mid-crawl, blocked and unusually short crawls (<90% of the last one) never mark anything as gone. |
| 2026-12-16 | **Feedback round.** (1) BFS prices: cards are read label by label; an undisclosed price used to take the next figure (836 listings had price = revenue, 211 price = cash flow, 453 revenue = cash flow). `fix_old_prices()` blanks the old ones once (`meta.price_reader` = 2). Price ranges use the high end. (2) Industry words rank, never hide: fit 100 (title/industry), 90 (neighbouring trade, `FAMILIES`), 80 (description only), 60 (none). (3) Dead deals: "IN CONTRACT" and similar in title or description, BFS "Under Offer", 404 pages = `gone`, BFS full crawl daily (`scrape_bfs.py` turns a quick check into a full crawl when the last is 20 h+ old; the workflow file is unchanged), FCBB marks gone on every run. (4) Score = stress test x fit; caps: 84 figures from ad text, 69 too good to be true (under 1x, or margin 60%+), 60 cash-only. Excluded industries, banned brokers and ticked deal types never score; "restaurant"/"food" covers all food. "deli" no longer matches DELIVERY. (5) `bfs/fetch_details.py` opens up to 400 BFS listing pages per run (backlog ~14,500, about a week): text, broker, industry, stage, figures, flags. Full texts in `docs/data/text/` (`bfs/text_store.py`), also for FCBB and BizBen. Flags `franchise, cash_only, licence, food` (`bfs/listing_flags.py`). New row fields `broker`, `flags`; new buy-box keys `skip_franchise, skip_cash_only, skip_licence, skip_food_legal, banned_brokers`. (6) API v1.4.0 / `ds_api.py` 1.2.0: searchListings, getListing, checkDeals, saveInquiries. Sort "Best match first" is the default inside a client tab. Tests: `bfs/test_bfs.py`; parity 64 queue calls + 64 searches + 582 link checks, 0 differences. |
| 2026-12-19 | **Brokerage rating + priority** for the 7 sites: "★ Brokerages" dialog next to Sort, High sites listed first (chosen sort applies inside each group), saved in Supabase `user_settings` (`18_brokerage_settings.sql`) with a browser fallback. Headless test: 41 checks (signed in/out, fresh profile, table missing, cloud down, 1440/1000/390 px, dark theme). |
