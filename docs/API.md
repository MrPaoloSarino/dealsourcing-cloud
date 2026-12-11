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

## 4. Public Scraped Listing Feeds (No Auth Required)

Each source publishes a compact JSON file (`{ meta, fields, rows }`):

| Source | Primary (GitHub Raw — fastest updates) | Mirror (Render) |
|---|---|---|
| BusinessesForSale | `https://raw.githubusercontent.com/MrPaoloSarino/dealsourcing-cloud/refs/heads/main/docs/data/bfs.json` | `https://dealsourcing-cloud.onrender.com/data/bfs.json` |
| Tupelo | `.../docs/data/tupelo.json` | `https://dealsourcing-cloud.onrender.com/data/tupelo.json` |
| Baton | `.../docs/data/baton.json` | `https://dealsourcing-cloud.onrender.com/data/baton.json` |
| FCBB | `.../docs/data/fcbb.json` | `https://dealsourcing-cloud.onrender.com/data/fcbb.json` |
| Sunbelt | `.../docs/data/sunbelt.json` | `https://dealsourcing-cloud.onrender.com/data/sunbelt.json` |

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
