/**
 * DealSourcing Cloud — Lightweight Client SDK (Zero Dependencies)
 * Works in Chrome extensions, browsers, and Node 18+.
 *
 * Uses Supabase's built-in Auth + PostgREST RPC endpoints for private pipeline data,
 * and Render / GitHub Raw JSON feeds for public scraped listings.
 *
 * No secrets are stored here (the Supabase publishable key is public by design;
 * all private data is protected by Row-Level Security per authenticated user).
 */

export const DEFAULTS = {
  supabaseUrl: "https://bfuczktomibpbzexkyah.supabase.co",
  supabaseKey: "sb_publishable_jCHIHI0ibe7UMKlf_pRlJg_ZcUjDYfC",
  feedsBaseUrl: "https://dealsourcing-cloud.onrender.com/data",
  feedsFallbackUrl: "https://raw.githubusercontent.com/MrPaoloSarino/dealsourcing-cloud/refs/heads/main/docs/data",
  sources: ["bfs", "tupelo", "baton", "fcbb", "sunbelt"],
};

export class DealSourcingClient {
  constructor(options = {}) {
    this.supabaseUrl = (options.supabaseUrl || DEFAULTS.supabaseUrl).replace(/\/+$/, "");
    this.supabaseKey = options.supabaseKey || DEFAULTS.supabaseKey;
    this.feedsBaseUrl = (options.feedsBaseUrl || DEFAULTS.feedsBaseUrl).replace(/\/+$/, "");
    this.feedsFallbackUrl = (options.feedsFallbackUrl || DEFAULTS.feedsFallbackUrl).replace(/\/+$/, "");
    this.session = options.session || null; // { access_token, refresh_token, expires_at, email }
    this.onSessionChange = options.onSessionChange || null;
  }

  /* ---------------- Auth ---------------- */

  async _auth(grantType, body) {
    const res = await fetch(`${this.supabaseUrl}/auth/v1/token?grant_type=${grantType}`, {
      method: "POST",
      headers: { apikey: this.supabaseKey, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error_description || data.msg || `Auth failed (${res.status})`);
    }
    this.session = {
      access_token: data.access_token,
      refresh_token: data.refresh_token,
      expires_at: Date.now() + (data.expires_in || 3600) * 1000,
      email: (data.user && data.user.email) || (this.session && this.session.email) || "",
    };
    if (this.onSessionChange) await this.onSessionChange(this.session);
    return this.session;
  }

  async signIn(email, password) {
    return this._auth("password", { email: String(email).trim(), password });
  }

  async signOut() {
    this.session = null;
    if (this.onSessionChange) await this.onSessionChange(null);
  }

  async _getAccessToken() {
    if (!this.session || !this.session.access_token) {
      throw new Error("Not signed in. Call signIn(email, password) first.");
    }
    if (Date.now() < (this.session.expires_at || 0) - 60_000) {
      return this.session.access_token;
    }
    if (!this.session.refresh_token) {
      throw new Error("Session expired and no refresh token is available.");
    }
    const refreshed = await this._auth("refresh_token", { refresh_token: this.session.refresh_token });
    return refreshed.access_token;
  }

  /* ---------------- Low-level REST & RPC ---------------- */

  async rest(path, { method = "GET", body, prefer, range } = {}) {
    const token = await this._getAccessToken();
    const headers = {
      apikey: this.supabaseKey,
      Authorization: `Bearer ${token}`,
    };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (prefer) headers.Prefer = prefer;
    if (range) {
      headers["Range-Unit"] = "items";
      headers.Range = range;
    }

    const res = await fetch(`${this.supabaseUrl}/rest/v1/${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });

    if (res.status === 401) {
      throw new Error("Unauthorized (401). Sign in again.");
    }
    const text = await res.text();
    const json = text ? JSON.parse(text) : null;
    if (!res.ok) {
      throw new Error((json && json.message) || `API error (${res.status})`);
    }
    return json;
  }

  async rpc(fnName, params = {}) {
    return this.rest(`rpc/${fnName}`, { method: "POST", body: params });
  }

  /* ---------------- Private Pipeline API (RPC) ---------------- */

  /** Get active (or all) clients + buy-boxes + inquiry counts. */
  async getClients({ activeOnly = true } = {}) {
    return this.rpc("api_get_clients", { p_active_only: activeOnly });
  }

  /** Check whether a URL has already been inquired across any of your clients. */
  async checkDeal(url) {
    return this.rpc("api_check_deal", { p_url: url });
  }

  /** Create or update an inquiry for a client by name. */
  async saveInquiry({
    client,
    link,
    title = null,
    status = null,
    inquiryDate = null,
    price = null,
    sde = null,
    revenue = null,
    ebitda = null,
    location = null,
    notes = null,
    sourceSite = null,
  }) {
    return this.rpc("api_save_inquiry", {
      p_client_name: client,
      p_link: link,
      p_title: title,
      p_status: status,
      p_inquiry_date: inquiryDate,
      p_price: price,
      p_sde: sde,
      p_revenue: revenue,
      p_ebitda: ebitda,
      p_location: location,
      p_notes: notes,
      p_source_site: sourceSite,
    });
  }

  /** Paginated, filtered pipeline list. */
  async listInquiries({ client = null, status = null, search = null, limit = 100, offset = 0 } = {}) {
    return this.rpc("api_list_inquiries", {
      p_client_name: client,
      p_status: status,
      p_search: search,
      p_limit: limit,
      p_offset: offset,
    });
  }

  /* ---------------- Public Scraped Listing Feeds ---------------- */

  /**
   * Fetch and unpack one or more public listing feeds into plain objects.
   * No authentication required.
   */
  async fetchListings(sources = DEFAULTS.sources) {
    const results = await Promise.all(
      sources.map(async (src) => {
        let res = await fetch(`${this.feedsFallbackUrl}/${src}.json`).catch(() => null);
        if (!res || !res.ok) {
          res = await fetch(`${this.feedsBaseUrl}/${src}.json`);
        }
        if (!res.ok) throw new Error(`Failed to fetch ${src}.json (${res.status})`);
        const payload = await res.json();
        const fields = payload.fields || [];
        const base = (payload.meta && payload.meta.base) || "";
        return (payload.rows || []).map((row) => {
          const obj = { source: src };
          fields.forEach((f, i) => {
            obj[f] = row[i];
          });
          if (obj.path && base) obj.url = base + obj.path;
          return obj;
        });
      })
    );
    return results.flat();
  }
}
