# DealSourcing Cloud API

Other Chrome extensions, web apps, mobile apps, and scripts can connect to DealSourcing Cloud using two zero-cost surfaces:

1. **Private Pipeline & Clients API (Supabase REST + RPC)** — authenticated, Row-Level Security (RLS) isolated per account.
2. **Public Listing Feeds (Static JSON)** — unauthenticated, updated automatically by GitHub Actions.

A zero-dependency JavaScript client is available at [`docs/sdk/dealsourcing-api.js`](sdk/dealsourcing-api.js).

---

## 1. Authentication (Private API)

Base URL: `https://bfuczktomibpbzexkyah.supabase.co`  
Header required on every request: `apikey: sb_publishable_jCHIHI0ibe7UMKlf_pRlJg_ZcUjDYfC`

### Sign in (get a JWT)
```bash
curl -X POST "https://bfuczktomibpbzexkyah.supabase.co/auth/v1/token?grant_type=password" \
  -H "apikey: sb_publishable_jCHIHI0ibe7UMKlf_pRlJg_ZcUjDYfC" \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"YOUR_PASSWORD"}'
```

Include the returned `access_token` on all private API calls:
```
Authorization: Bearer <access_token>
```

Refresh before expiry (`expires_in` is typically 3600 seconds):
```bash
curl -X POST "https://bfuczktomibpbzexkyah.supabase.co/auth/v1/token?grant_type=refresh_token" \
  -H "apikey: sb_publishable_jCHIHI0ibe7UMKlf_pRlJg_ZcUjDYfC" \
  -H "Content-Type: application/json" \
  -d '{"refresh_token":"<refresh_token>"}'
```

---

## 2. RPC Endpoints (Recommended for Extensions & Apps)

All RPC functions run as `SECURITY INVOKER`, meaning Supabase automatically enforces your existing `app_admins` and per-account `owner_id` RLS policies.

### `POST /rest/v1/rpc/api_get_clients`
Returns your clients, buy-boxes, and inquiry counts.

```json
{ "p_active_only": true }
```

### `POST /rest/v1/rpc/api_check_deal`
Canonicalizes a listing URL, derives its `listing_key` (BFS, Tupelo, Baton, FCBB, Sunbelt), and checks if any of your clients have already inquired on it.

```json
{ "p_url": "https://www.baton.com/market/businesses-for-sale/example/12345678-1234-1234-1234-123456789abc?utm_source=email" }
```

Response:
```json
{
  "already_inquired": true,
  "canonical_link": "https://baton.com/market/businesses-for-sale/12345678-1234-1234-1234-123456789abc",
  "listing_key": "baton:12345678-1234-1234-1234-123456789abc",
  "source_site": "baton.com",
  "clients": ["Client A"],
  "existing": { "...": "..." },
  "entries": [ { "...": "..." } ]
}
```

### `POST /rest/v1/rpc/api_save_inquiry`
Creates or updates an inquiry for a client by name. Matches existing rows by canonical link, raw link, or `listing_key`. On update, only non-empty fields are overwritten (existing status and notes are preserved).

```json
{
  "p_client_name": "Client A",
  "p_link": "https://us.businessesforsale.com/us/example-hvac-business.aspx",
  "p_title": "Profitable HVAC Service Company",
  "p_status": "Inquired",
  "p_price": 1200000,
  "p_sde": 420000,
  "p_revenue": 1800000,
  "p_location": "Austin, TX",
  "p_notes": "Sent NDA request"
}
```

Valid statuses: `Inquired`, `NDA sent`, `Info received`, `Reviewing`, `LOI`, `Under contract`, `Passed`, `Axed`, `Closed`.

### `POST /rest/v1/rpc/api_list_inquiries`
Paginated, filterable pipeline query with client names already joined.

```json
{
  "p_client_name": null,
  "p_status": "Reviewing",
  "p_search": "HVAC",
  "p_limit": 50,
  "p_offset": 0
}
```

---

## 3. Direct Table Endpoints (PostgREST)

For custom queries, filters, or updates, you can also call PostgREST directly:

- `GET /rest/v1/clients?select=id,name,active,buybox&order=name`
- `GET /rest/v1/inquiries?select=*,clients(name)&status=eq.Reviewing&order=inquiry_date.desc`
- `PATCH /rest/v1/inquiries?id=eq.123` with JSON body `{"status": "NDA sent"}`

---

## 3b. Editing deals

Two ways to change an existing deal (an inquiry) without opening the Pipeline tab. Both only edit:
they never create or delete a deal, and only the fields you send change (`null` or `""` clears one;
`status` can't be cleared).

Fields: `title, status, inquiry_date, price, sde, revenue, ebitda, location, notes, source_site,
append_notes` (adds a line under the notes), `drive_url` (Google Drive / CIM folder link; alias `cim_url`),
`description, highlights, risks, year_founded, employees, real_estate, reason_for_selling` (the
Presentation brief) and `decision` (`"yes"`, `"maybe"`, `"no"` or `null`). Money accepts `1200000`,
`"1.2m"` or `"450k"`. When `drive_url` is set, the deal screen shows a clickable Drive icon on that deal
(Tab 1 rows and tearsheet, Pipeline, Presentation and the Client Desk).

`presentation.followups` holds the days marked "Followed up" in the Pipeline tab, e.g. `["2027-01-02"]`. Both edit calls leave it
alone; keep it if you write `presentation` directly.

**From a script (API key, no browser):** `POST /rest/v1/rpc/ds_edit_deal` and `ds_list_deals`, part of
the key-based script API. Setup SQL and the Python client live in the private desktop repo
(`backups/cloud_setup/14_edit_deal_api.sql`, `api_client/ds_api.py`, see `api_client/README.md` there).
```json
{ "p_api_key": "dsk_live_...", "p_client": "Client A", "p_id": 2412,
  "p_changes": { "status": "Info received", "drive_url": "https://drive.google.com/drive/folders/..." },
  "p_dry_run": true }
```

**From the open deal screen (signed in):** `window.DealSourcingAPI` (v1.4.0)
```js
const { items } = DealSourcingAPI.listDeals({ client: "Client A", status: "NDA sent", hasDrive: false });
await DealSourcingAPI.editDeal({ id: items[0].id, drive_url: "https://drive.google.com/drive/folders/...", dryRun: true });
await DealSourcingAPI.editDeal({ client: "Client A", link: "https://...", append_notes: "Broker call Fri" });
```
Both return `{ ok, action: "updated" | "unchanged" | "would_update", changed: [...], ... }`.

---

### Search, read and bulk calls (v1.4.0, signed-in deal screen)

```js
// Every listing, shown or hidden, and why. hidden_by counts the reasons.
DealSourcingAPI.searchListings({ client: "Client A", filters: { state: "TX", q: "roofing" }, limit: 100 });
DealSourcingAPI.searchListings({ client: "Client A", show: "hidden", filters: { hiddenBy: "debt" } });
// Full text, broker, stage, flags, real price (null = not disclosed), and the client's score or hidden_reason.
await DealSourcingAPI.getListing("https://...", { client: "Client A" });
// Any number of links, one request. listing_status: for_sale / under_contract / gone / ... / not_tracked
await DealSourcingAPI.checkDeals(["https://...", "https://..."], { client: "Client A" });
// Up to 200 deals. One bad row never stops the rest. Use dryRun: true to preview.
await DealSourcingAPI.saveInquiries([{ link: "https://...", notes: "..." }], { client: "Client A", dryRun: true });
```
Since v1.6.0 every listing also has `broker_page` (the broker's own page, when known) and `from_broker_page` (which of
`price, revenue, cash_flow, broker` were blank at the source and come from that page). Every call that takes a link also
accepts a broker's own page.

Search filters: `q, source, state, stage, priceMin, priceMax, cashFlowMin, cashFlowMax, maxMultiple, broker, flag,
firstSeenDays, minScore, hiddenBy`. Reason codes: `stage, inquired, axed, industry, broker, franchise, cash_only,
licence, location, figures, profit, price, debt`. `saveInquiries` fills missing figures of a **new** deal from the
listing; for an existing deal only the fields you send change and its status stays unless you send one.

Full texts are public too: `docs/data/text/<source>-<n>.json` for `bfs`, `fcbb` and `bizben`
(`n` = sum of the path's character codes, mod 32; texts are cut at 1,500 characters).

---

## 4. Public Scraped Listing Feeds (No Auth Required)

Each source publishes a compact JSON file (`{ meta, fields, rows }`):

| Source | Primary (GitHub Raw — fastest updates) | Mirror (Render) |
|---|---|---|
| BusinessesForSale | `https://raw.githubusercontent.com/MrPaoloSarino/dealsourcing-cloud/refs/heads/main/docs/data/bfs.json` | `https://dealsourcing-cloud.onrender.com/data/bfs.json` |
| Tupelo | `.../docs/data/tupelo.json` | `https://dealsourcing-cloud.onrender.com/data/tupelo.json` |
| Baton | `.../docs/data/baton.json` | `https://dealsourcing-cloud.onrender.com/data/baton.json` |
| FCBB | `.../docs/data/fcbb.json` | `https://dealsourcing-cloud.onrender.com/data/fcbb.json` |
| Sunbelt | `.../docs/data/sunbelt.json` | `https://dealsourcing-cloud.onrender.com/data/sunbelt.json` |
| DealLedger (600+ broker sites) | `.../docs/data/dealledger.json` | `https://dealsourcing-cloud.onrender.com/data/dealledger.json` |

**DealLedger** rows: `path` is the broker's own page plus `#<listing number>`; open the part before the `#`. The key is
`dealledger:<listing number>`. The flag `undated` means the deal was already up when DealLedger first read that site, so
`first_seen` is not its listing date. There is no description.

`.../docs/data/dealledger_same.json` lists the deals of the **other** sources that DealLedger also found on the broker's own
site: `src`, `path` (as in that source's file), `n` (listing number), `sure` (2 = certain, 1 = probably), `price`,
`cash_flow`, `revenue`, `broker`, `url` (the broker's page). The deal screen fills a source's blank figures from rows with
`sure` 2 and never changes a figure the source does show.

---

## 5. Quick Start with the JS SDK

```js
import { DealSourcingClient } from "./sdk/dealsourcing-api.js";

const api = new DealSourcingClient();
await api.signIn("you@example.com", "YOUR_PASSWORD");

const clients = await api.getClients();
const check = await api.checkDeal("https://www.tupelosmb.com/marketplace/listings/abc123");

if (!check.already_inquired) {
  await api.saveInquiry({
    client: clients[0].name,
    link: "https://www.tupelosmb.com/marketplace/listings/abc123",
    title: "Commercial Plumbing Contractor",
    price: 950000,
    sde: 340000,
    location: "Tampa, FL",
  });
}

// Public listings (no sign-in needed)
const listings = await api.fetchListings(["tupelo", "baton"]);
```
