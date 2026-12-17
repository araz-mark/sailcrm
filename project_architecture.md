
Backend/
│
├── api_gateway/
│   └── src/
│       ├── routes/
│       │   ├── auth_routes.py
│       │   ├── users_routes.py
│       │   ├── cms_routes.py
│       │   ├── forms_routes.py
│       │   ├── pricing_routes.py
│       │   ├── analytics_routes.py
│       │   ├── consent_routes.py
│       │   ├── marketing_routes.py
│       │   ├── chatbot_routes.py
│       │   └── health_routes.py
│       │
│       ├── services/
│       │   └── auth_service.py
│       │
│       ├── middleware/
│       │   ├── request_context.py
│       │   └── security_headers.py
│       │
│       ├── dependencies/
│       │   ├── auth.py
│       │   └── permissions.py
│       │
│       └── main.py
│
├── libs/
│   ├── auth/
│   │   └── [existing authentication modules]
│   │
│   ├── cache/
│   │   └── [existing caching modules]
│   │
│   ├── common/
│   │   └── [existing utilities and exceptions]
│   │
│   ├── contracts/
│   │   ├── cms/
│   │   ├── forms/
│   │   ├── pricing/
│   │   ├── analytics/
│   │   ├── consent/
│   │   ├── marketing/
│   │   └── chatbot/
│   │
│   ├── db/
│   │   └── [existing DB engine and sessions]
│   │
│   ├── events/
│   │   ├── contracts/
│   │   ├── publisher.py
│   │   └── dispatcher.py
│   │
│   ├── governance/
│   │   ├── [existing governance modules]
│   │   ├── retention.py
│   │   └── audit.py
│   │
│   ├── integrations/
│   │   ├── ghl/
│   │   │   └── client.py
│   │   ├── google/
│   │   │   └── client.py
│   │   ├── meta/
│   │   │   └── client.py
│   │   └── publishing/
│   │       └── client.py
│   │
│   ├── observability/
│   │   └── [existing logging and tracing]
│   │
│   ├── security/
│   │   └── [existing security modules]
│   │
│   └── sitebuild/                  # static-site engine (implemented)
│       ├── renderer.py             # SiteBuilder: pages, blog, sitemap, manifest
│       ├── manifest.py             # sha256 manifest for incremental deploys
│       ├── deploy.py               # LocalDeployer / SftpDeployer + verify()
│       └── templates/
│           ├── base.html
│           ├── partials/           # _head, _announcement, _header, _footer, _scripts, _icons
│           ├── blog/               # index.html, post.html
│           └── deploy/             # htaccess.j2, robots.txt.j2, sitemap.xml.j2, webmanifest.j2
│
├── services/
│   │
│   ├── users/
│   │   └── src/
│   │       ├── api/
│   │       ├── domain/
│   │       ├── services/
│   │       └── main.py
│   │
│   ├── cms/
│   │   └── src/
│   │       ├── api/
│   │       │   ├── articles.py
│   │       │   ├── categories.py
│   │       │   ├── media.py
│   │       │   └── publishing.py
│   │       ├── domain/
│   │       │   ├── entities.py
│   │       │   ├── schemas.py
│   │       │   ├── enums.py
│   │       │   └── interfaces.py
│   │       ├── services/
│   │       │   ├── article_service.py
│   │       │   ├── media_service.py
│   │       │   ├── seo_service.py
│   │       │   └── publishing_service.py
│   │       ├── repositories/
│   │       │   └── article_repository.py
│   │       ├── infrastructure/
│   │       │   ├── renderer.py
│   │       │   └── deployment.py
│   │       ├── templates/
│   │       │   ├── admin/
│   │       │   └── blog/
│   │       └── main.py
│   │
│   ├── forms/
│   │   └── src/
│   │       ├── api/
│   │       │   ├── definitions.py
│   │       │   ├── submissions.py
│   │       │   ├── progress.py
│   │       │   └── admin.py
│   │       ├── domain/
│   │       │   ├── entities.py
│   │       │   ├── schemas.py
│   │       │   ├── enums.py
│   │       │   └── interfaces.py
│   │       ├── services/
│   │       │   ├── form_service.py
│   │       │   ├── submission_service.py
│   │       │   ├── abandonment_service.py
│   │       │   └── lead_service.py
│   │       ├── repositories/
│   │       │   ├── form_repository.py
│   │       │   └── submission_repository.py
│   │       ├── infrastructure/
│   │       │   └── ghl_delivery.py
│   │       └── main.py
│   │
│   ├── pricing/
│   │   └── src/
│   │       ├── api/
│   │       │   ├── sectors.py
│   │       │   ├── services.py
│   │       │   ├── fees.py
│   │       │   └── quotes.py
│   │       ├── domain/
│   │       │   ├── entities.py
│   │       │   ├── schemas.py
│   │       │   ├── enums.py
│   │       │   ├── interfaces.py
│   │       │   └── pricing_rules.py
│   │       ├── services/
│   │       │   ├── sector_service.py
│   │       │   ├── catalogue_service.py
│   │       │   ├── fee_service.py
│   │       │   └── quote_service.py
│   │       ├── repositories/
│   │       │   ├── catalogue_repository.py
│   │       │   └── quote_repository.py
│   │       └── main.py
│   │
│   ├── analytics/
│   │   └── src/
│   │       ├── api/
│   │       │   ├── sessions.py
│   │       │   ├── events.py
│   │       │   ├── attribution.py
│   │       │   └── reports.py
│   │       ├── domain/
│   │       │   ├── entities.py
│   │       │   ├── schemas.py
│   │       │   ├── enums.py
│   │       │   └── interfaces.py
│   │       ├── services/
│   │       │   ├── session_service.py
│   │       │   ├── event_service.py
│   │       │   ├── attribution_service.py
│   │       │   └── reporting_service.py
│   │       ├── repositories/
│   │       │   ├── session_repository.py
│   │       │   └── event_repository.py
│   │       └── main.py
│   │
│   ├── consent/
│   │   └── src/
│   │       ├── api/
│   │       │   ├── preferences.py
│   │       │   └── privacy_requests.py
│   │       ├── domain/
│   │       │   ├── entities.py
│   │       │   ├── schemas.py
│   │       │   └── interfaces.py
│   │       ├── services/
│   │       │   ├── consent_service.py
│   │       │   └── privacy_service.py
│   │       ├── repositories/
│   │       │   └── consent_repository.py
│   │       └── main.py
│   │
│   ├── marketing/
│   │   └── src/
│   │       ├── api/
│   │       │   ├── conversions.py
│   │       │   └── delivery_status.py
│   │       ├── domain/
│   │       │   ├── entities.py
│   │       │   ├── schemas.py
│   │       │   └── interfaces.py
│   │       ├── services/
│   │       │   ├── conversion_service.py
│   │       │   ├── google_service.py
│   │       │   └── meta_service.py
│   │       ├── repositories/
│   │       │   └── conversion_repository.py
│   │       └── main.py
│   │
│   └── chatbot_context/
│       └── src/
│           ├── api/
│           │   └── context.py
│           ├── domain/
│           │   ├── schemas.py
│           │   └── interfaces.py
│           ├── services/
│           │   ├── context_service.py
│           │   └── identity_service.py
│           ├── repositories/
│           │   └── context_repository.py
│           └── main.py
│
├── workers/
│   ├── main.py
│   ├── handlers/
│   │   ├── ghl_delivery.py
│   │   ├── conversion_delivery.py
│   │   ├── cms_publishing.py
│   │   ├── abandonment_detection.py
│   │   └── data_retention.py
│   └── scheduler.py
│
├── migrations/
│   └── versions/
│
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── api/
│   └── security/
│
├── scripts/
│   ├── build_site.py               # build | lint | serve | deploy the static site
│   └── [run_server / run_migration / seed_admin / test_db_connection]
├── docs/
├── .env.example
├── alembic.ini
├── pyproject.toml
├── Dockerfile
└── README.md


## Website tracking & attribution schema (implemented)

Migration `0005_website_tracking`
(`backend/libs/db/migrations/versions/005_add_website_tracking.py`, revises
`0004_leads_source`) adds ten tables. It **does not alter** `leads` or
`form_submissions`: both are only referenced by foreign key. ORM contracts live in
`backend/libs/contracts/models/tracking.py` and are registered in
`backend/libs/db/migrations/env.py`, so `alembic check` reports no drift.

### Table graph

```
tracking_visitors 1─* tracking_sessions 1─* tracking_page_views 1─* tracking_section_engagements
                              │                      └─* tracking_events
                              ├─* tracking_marketing_touches
                              └─* tracking_consent_events (visitor/session nullable)

form_submissions 1─1 form_submission_attributions *─1 leads
leads *─* tracking_visitors                (lead_visitor_links)
leads *─* ad_conversion_sync_events         (delivery audit, survives lead deletion)
```

| Table | Grain | Foreign keys |
| --- | --- | --- |
| `tracking_visitors` | first-party visitor id, spans sessions | — |
| `tracking_sessions` | one browsing session | visitor `CASCADE` |
| `tracking_marketing_touches` | one marketing touch (incl. direct/organic) | session `CASCADE` |
| `tracking_page_views` | one page view, SPA route changes included | session `CASCADE` |
| `tracking_section_engagements` | time per page section (upserted) | page view `CASCADE`, UNIQUE `(page_view_id, section_key)` |
| `tracking_events` | allowlisted behavioural event | session `CASCADE`, page view `SET NULL` |
| `tracking_consent_events` | append-only consent choice / withdrawal | visitor, session `SET NULL` |
| `form_submission_attributions` | exactly one row per submission | submission `NOT NULL UNIQUE CASCADE`, lead `SET NULL` |
| `lead_visitor_links` | lead ↔ visitor identity link | both `CASCADE`, PK `(lead_id, visitor_id)` |
| `ad_conversion_sync_events` | one scheduled/sent platform conversion | lead, submission, event, consent all `SET NULL` |

### Ownership and deletion rules

- A visitor owns their journey: deleting a `tracking_visitors` row cascades to
  sessions and, through them, touches, page views, sections and events. That is
  the erasure path for anonymous data.
- Attribute rows belong to the submission, exactly as the lead does. Deleting
  the raw evidence removes attribution; deleting the *lead* only nulls
  `lead_id`, so the submission's marketing history survives.
- `ad_conversion_sync_events` is also the audit trail of what a platform was
  told, so every reference is `SET NULL` and the row outlives the lead.
- A visitor with no `lead_visitor_links` row stayed anonymous. That table is
  the only place identity is joined to browsing.

### Collecting endpoints

| Route | Body | Limit | Answer |
| --- | --- | --- | --- |
| `POST /api/v1/public/tracking/collect` | one flushed batch, ≤ 20 events | 120/min per IP | `202 {received, stored, accepted}` |
| `POST /api/v1/public/consent` | one decision or withdrawal | 10/min per IP | `202 {received, recorded}` |

- Code: `backend/services/analytics/src` (domain schemas → service → routers),
  re-exported through `backend/api_gateway/src/routes/tracking.py`.
- Both are public: listed literally in `CSRF PUBLIC_ENDPOINTS` and in the rate
  limiter's strict-path map, which matches exact strings and never prefixes.
- The browser posts a JSON **string** as `text/plain;charset=UTF-8` so
  `navigator.sendBeacon` stays a CORS simple request. `BeaconBodyMiddleware`
  relabels exactly these two paths as `application/json` before routing;
  without it the body reaches Pydantic as a raw string and every batch is a 422.
- `202` is deliberate — a beacon cannot read a response, so no caller ever
  needs the body. A batch whose `consent.analytics` is `false` is answered
  `202 {received:true, stored:false, accepted:0}` and writes nothing; a rejected
  consent decision is recorded with null ids, which is the evidence the question
  was asked and answered.
- Idempotent on client ids, because a batch can be resent after a navigation:
  page views upsert on `id`, visitor/session merge with `GREATEST`/`COALESCE`,
  events resolve `page_view_id` through a session-scoped subselect (an unknown
  id becomes `NULL` instead of aborting the batch), and an identical consent row
  inside 10 s is collapsed.
- Client timestamps are clamped to `[now − 24 h, now + 5 min]`: the tables
  constrain `last_seen_at >= first_seen_at` and `ended_at >= started_at`, and a
  skewed clock must never turn a page view into a failed insert.

### Write path

1. The browser posts consent-gated batches to the analytics endpoints. The
   service upserts `tracking_visitors.last_seen_at`, opens/refreshes a session,
   and appends touches, page views, section upserts and allowlisted events.
2. `POST /api/v1/public/leads` keeps its current order — insert
   `form_submissions`, insert the `leads` row — then, in the **same
   transaction**, writes `form_submission_attributions` (visitor, session, page
   view, first and last touch) and `lead_visitor_links` when the browser sent a
   visitor id. Tracking references stay nullable for visitors who rejected
   analytics consent.
3. The conversion worker joins `ad_conversion_sync_events.lead_id` →
   `form_submission_attributions` → `last_touch_id` → `tracking_marketing_touches`
   to obtain `gclid`/`fbclid`/`fbp`/`fbc`, and retries on
   `(status, next_attempt_at)`. The UNIQUE `(platform, external_event_id)` pair
   makes a retry idempotent.

### Analytics index contract

Every table is written by a public endpoint, so indexes cover reports without
indexing the whole payload. All range/report indexes are declared ascending;
newest-first ordering rides a backward scan, per the repo convention.

| Report | Index |
| --- | --- |
| Anonymous visitors in a period / retention | `ix_tracking_visitors_last_seen` |
| Sessions per day, all visitors | `ix_tracking_sessions_started_at` |
| One visitor's sessions | `ix_tracking_sessions_visitor_started` |
| Page views per day / retention | `ix_tracking_page_views_started_at` |
| Top pages, page trend | `ix_tracking_page_views_path_started` |
| Channel/campaign trend | `ix_tracking_touches_occurred_at`, `ix_tracking_touches_campaign` |
| Click-id reconciliation (Google / Meta) | `ix_tracking_touches_gclid`, `ix_tracking_touches_fbclid` (partial) |
| Event volume by type / all events in range | `ix_tracking_events_type_occurred`, `ix_tracking_events_occurred_at` |
| Consent audit by period | `ix_tracking_consent_recorded` |
| Lead → attribution, visitor, session, page, touches | `ix_form_attributions_*` |
| Everything a visitor did after identifying | `ix_lead_visitor_links_visitor` |
| Conversion retry queue | `ix_ad_sync_status_retry` |
| Conversions per platform in range | `ix_ad_sync_platform_occurred` |

### Privacy posture

- Every table holds personal data (journey, consent, click identifiers) and
  gets `ENABLE ROW LEVEL SECURITY`, revoked `anon`/`authenticated` grants and a
  single `service_role` policy — the same deny-by-default posture as `leads`.
- `tracking_consent_events` is append-only; `visitor_id`/`session_id` are
  nullable because a rejection must be recorded without the ids it declines.
- `tracking_events.properties` must never carry submitted PII. Enquirer fields
  exist only in `form_submissions`.
- Retention pruning targets `last_seen_at` / `started_at` / `occurred_at`, all
  indexed for range deletes.


## Client-side tracking: first-party script + GTM (shipped; container id pending)

Both tags ship on every page. They are not alternatives and they must not
overlap: `track.js` is the system of record for visitor identity and journey
data, GTM is the delivery bus for third-party marketing tags.

Status: shipped. `website/assets/js/track.js` (collector),
`website/assets/js/consent.js` (banner), `partials/_consent.html`,
`partials/_consent_bootstrap.html`, the `/cookies/` policy page and both public
endpoints are in the build, and `website/data/site.json` ships
`tracking.enabled=true`. Remaining: paste a container id into `site.gtm_id`;
while it is empty the preconnect and the GTM snippet render nothing. Deploy the
API before the site once — the collector is silent on failure, so an old
backend only means lost batches, not broken pages.

| Concern | Owner | Never done by |
| --- | --- | --- |
| Visitor/session/page view/section/event/consent → `/api/v1/public/tracking/collect` and `/public/consent` | `website/assets/js/track.js` | GTM |
| Google Ads, Meta, GA4, remarketing | GTM container | `track.js` |
| Consent decision (one write, two sinks) | `window.SialTrack.consent(state)` | two unrelated banner handlers |
| `gclid` / `fbclid` capture | inline bootstrap in `partials/_head.html` | GTM URL variables |
| Platform conversion feedback | `ad_conversion_sync_events` worker | GTM pixels (supplementary only) |

Reason for running both: the visitor id, session and journey must survive a
blocked container and must be joinable to `leads`; vendor tags need GTM's
official integrations. Neither requirement is met by the other tool.

### Placement contract

Four edits. The order inside `_head.html` is part of the contract.

1. `website/data/site.json` — the container id beside the existing `api` block:

```json
"gtm_id": "GTM-XXXXXX",
"tracking": { "enabled": true, "site_key": "sial" }
```

2. `partials/_head.html` — `{% include "partials/_consent_bootstrap.html" %}`
   sits after the meta tags and **before** the stylesheet and any tag. The
   partial emits Consent Mode defaults, applies a stored decision as
   `gtag('consent','update')`, and — only when analytics was granted — writes
   and re-pushes `sial_landing`. The preconnect and the async container snippet
   are wrapped in `{% if site.gtm_id %}`, so an empty key ships no
   `googletagmanager.com` request at all. The bootstrap must stay ahead of GTM:
   the marketing site is multi-page, so the query string is gone on the next
   navigation. A `<noscript>` iframe is deliberately omitted — it would fire
   without a consent signal. The inline shapes, for reference:

```html
<link rel="preconnect" href="https://www.googletagmanager.com" crossorigin>

<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){dataLayer.push(arguments);}
  gtag('consent','default',{ad_storage:'denied',ad_user_data:'denied',
    ad_personalization:'denied',analytics_storage:'denied'});
  (function () {            // landing click ids + referrer, before GTM
    try {
      if (sessionStorage.getItem('sial_landing')) return;
      var q = new URLSearchParams(location.search), o = {ref: document.referrer || '',
        url: location.href, ts: Date.now()};
      ['gclid','gbraid','wbraid','gad_source','fbclid','utm_source','utm_medium',
       'utm_campaign','utm_id','utm_term','utm_content']
        .forEach(function (k) { var v = q.get(k); if (v) o[k] = v; });
      sessionStorage.setItem('sial_landing', JSON.stringify(o));
    } catch (e) {}
  })();
</script>

<!-- Google Tag Manager: standard async snippet, id from site.json -->
<script>(function(w,d,s,l,i){w[l]=w[l]||[];w[l].push({'gtm.start':
new Date().getTime(),event:'gtm.js'});var f=d.getElementsByTagName(s)[0],
j=d.createElement(s),dl=l!='dataLayer'?'&l='+l:'';j.async=true;j.src=
'https://www.googletagmanager.com/gtm.js?id='+i+dl;f.parentNode.insertBefore(j,f);})
(window,document,'script','dataLayer','{{ site.gtm_id }}');</script>
```

3. `partials/_scripts.html` — two more deferred first-party scripts, the
   collector then the banner; the build stamps `?v={{ asset_version }}`:

```html
<script src="/assets/js/track.js?v={{ asset_version }}" defer
        data-site="{{ site.tracking.site_key | default('sial') }}"
        data-endpoint="{{ site.api.base_url }}{{ site.api.tracking_endpoint }}"
        data-consent-endpoint="{{ site.api.base_url }}{{ site.api.consent_endpoint }}"
        data-enabled="{{ 'true' if site.tracking.enabled else 'false' }}"></script>
<script src="/assets/js/consent.js?v={{ asset_version }}" defer></script>
```

4. `website/assets/js/track.js` — no dependencies, ~5.4 KB gzipped (shipped).
   Reads `sial_landing`, owns `sial_vid` / `session_id` / `page_view_id`, batches
   and flushes (`sendBeacon` with a **plain string** body, `fetch(keepalive)` as
   fallback — a `Blob` with `application/json` forces a CORS preflight that a
   beacon cannot perform and the request is dropped), and exposes
   `window.SialTrack.consent(state)`, which both calls
   `gtag('consent','update', …)` and posts to `/public/consent`.

### Runtime contract

- `track.js` pushes `sial_ready`, `sial_visitor_id`, `sial_consent` and
  `sial_event` (`{name, props}`) into `dataLayer`; GTM only reads them.
- `forms.js` pushes `sial_form_success` (`{form_type, form_page_path}`) once per
  accepted submission and never on the error path, because Formspree and GA4
  would otherwise disagree about how many enquiries arrived. `form_type` names
  the surface: `free_consultation` for the inline question card in the hero of
  every sector and service page, `contact` for the `/contact/` form,
  `contact_pop` for the contact popup dialog (`#consultModal`, rendered with the
  shared `free_consultation` key and told apart by its DOM ancestor),
  `sector_enquiry` for the detailed form on sector and service pages and
  `booking` for a confirmed online booking;
  `form_page_path` is `location.pathname`, matching the canonical `/sector/.../`
  shape. The push only fills the queue: Consent Mode decides whether the GA4 tag
  may send it. While `sial_cs_v1.analytics` is not `true` the same entry is kept
  in `sessionStorage` under `sial_pending_conversions` (capped at 8) and replayed
  once when the decision is granted — `track.js` announces it with a
  `sial:consent` DOM event, and `flushSialFormSuccess()` also runs at load so a
  same-tab reload flushes. A rejection never replays: that cohort is counted from
  `form_submissions`, not from GA4.
- Exactly one loader per system. The script's primary path is `_scripts.html`;
  a GTM Custom HTML loader is allowed only as a fallback and must keep the
  `if (window.__sialTrack) return;` guard. Loading it through GTM as the only
  path means a blocked `googletagmanager.com` also erases first-party data.
- Consent defaults are `denied` before the container loads. The banner calls
  one function, so the dataLayer and `tracking_consent_events` cannot disagree.
- No `gtag.js` alongside GTM for the same GA4 property, and no second
  container.
- The visitor id is pseudonymous and spoofable: analytics only, never
  authorization.
- A future CSP must allow `googletagmanager.com` in `script-src`,
  `connect-src` and `img-src`; these two inline blocks are the only raw
  `<script>` content allowed in `_head.html`.

### Consent surface

- `partials/_consent.html` is one hidden `section.consent` rendered in
  `base.html`; `consent.js` reveals it when `sial_cs_v1` has no decision, and
  every `[data-consent-open]` control (footer "Cookie settings", the policy
  page) re-opens it with the saved values. Rejecting is a single button, one
  click, and it is styled the same as accepting.
- There is one writer: `SialTrack.consent({analytics, adsStorage, adUserData,
  adPersonalization, source, noticeVersion})` writes `sial_cs_v1`, calls
  `gtag('consent','update', …)` and posts `/public/consent` with the same
  values, so the dataLayer and `tracking_consent_events` cannot disagree.
- Withdrawing deletes `sial_vid` and the session, stops the queue, and the next
  collect is answered `stored:false`. Nothing marketing-side is loaded before a
  decision: `_consent_bootstrap.html` denies by default and `_head.html` ships
  no tag until `gtm_id` is set.
- `/cookies/` (page fragment + `seo.json` entry + footer/nav link) is the
  notice the banner points at; it lists the essential, analytics and marketing
  items with their lifetimes.

### No-double-counting rules

- **Meta:** the GTM pixel's `event_id` must equal
  `ad_conversion_sync_events.external_event_id`; Meta dedupes browser + CAPI on
  that id for 48 hours. If the id cannot be set, do not fire the browser
  conversion.
- **Google Ads:** one channel per conversion action. The "Lead" action is sent
  by the worker (click id + consent + retry); the GTM tag for that action stays
  off.
- **GA4:** the container is the only loader and `track.js` never calls `gtag`
  for events. One page view per hard navigation from each system, no more.
  `sial_form_success` fires from the transport's 2xx branch only, once per form
  instance (`reported`), so a double click, a retry after an error and a
  partially rendered page cannot file a second conversion.

### Performance budget

Measured on Moto G4 / Slow 4G. The script adds no DNS or TLS cost (same origin,
HTTP/2); GTM's own tag stack is the heavy half.

| Piece | Compressed | Notes |
| --- | --- | --- |
| `track.js` | ≤ 8 KB | same-origin, ≤ 10 ms main thread |
| GTM container | ~30–40 KB | one extra host, mitigated by the preconnect |
| GA4 + Meta tags | ~55–75 KB | consent-gated, never on All Pages |
| **Budget** | **≤ 100 KB, ≤ 120 ms TBT** | LCP and CLS identical to the no-tag baseline |

Consent gating helps performance as well as compliance: with defaults `denied`,
no vendor tag downloads before the visitor accepts.

### Deploy order

1. Backend first: `services/analytics` ingest + consent, the gateway route,
   `PUBLIC_ENDPOINTS`, exact-path rate limits (≈120/min for `collect`), CORS and
   trusted hosts. Verify with `curl` before anything points at it.
2. Build and upload the site with `track.js` and the `_head.html` block.
3. Publish the GTM container last, with tags consent-gated; nothing on
   *All Pages* except the consent initialisation.

### Acceptance checklist

- View-source: `gtm.js?id=GTM-` once, `track.js` once, no copy of `track.js`
  inside the container.
- Network: one `gtm.js`, one same-origin `track.js`, zero cross-origin calls to
  our script.
- Before consent: no `sial_vid`, no `_ga`, no `/collect` requests. A rejection
  writes one `tracking_consent_events` row with null visitor/session ids.
- After consent: `sial_vid` is `Secure; SameSite=Lax; Max-Age=31536000`; one
  visitor, one session, one page view, and one touch carrying the UTMs.
- GTM Preview: Ads/Meta/GA4 fire only after consent and interaction;
  `sial_visitor_id` is present in the dataLayer.
- uBlock on: GTM blocked, first-party rows still written.
- Lighthouse mobile: TBT delta ≤ 120 ms, LCP and CLS unchanged.

### Rollback

Remove the `_scripts.html` script tag and the `_head.html` block, rebuild and
upload; revert the GTM container version. The tables keep whatever was already
ingested — no schema change is involved.


## website/ - static marketing site (restructured)

Deployed as plain files to the cPanel document root. Nothing in this folder executes,
no build step runs on the host, and `website/dist/` maps 1:1 onto `public_html/`.

website/
│
├── pages/                  # 26 page bodies (25 marketing pages + 404), body markup only
│   ├── index.html          # no <head>, no header, no footer - base.html supplies those
│   ├── about.html
│   ├── contact.html
│   ├── 404.html
│   └── [audience and service pages]
│
├── data/                   # all content that used to be duplicated in 26 heads
│   ├── site.json           # canonical URL, brand, phone/email/address, announcement, API base
│   ├── nav.json            # mega-menu + footer columns; drives header, footer, active state
│   ├── seo.json            # per page: title, description, canonical path, robots, OG, JSON-LD, sitemap
│   ├── blog.json           # CMS publish source, rendered by the backend
│   └── redirects.json      # legacy URL -> new URL, emitted as Apache 301 rules
│
├── assets/
│   ├── css/styles.css
│   ├── img/
│   └── js/site.js          # footer year + Medics Money widget (layout.js removed)
│
├── dist/                   # BUILD OUTPUT - contents are what gets uploaded
├── Dockerfile              # multi-stage: Jinja render -> nginx (local preview only)
├── nginx.conf              # local rules kept in step with the generated .htaccess
├── _legacy/                # pre-restructure flat pages; delete once dist/ is verified
└── _design/                # design-system doc + homepage concept mock-up

Templates live in `backend/libs/sitebuild/templates/`, not here, so the CMS worker on
Railway and the CLI render the same `base.html`, header and footer.


# SIAL ACCOUNTANTS
## Master Project Overview & Core Requirements

**Project:** Rebuild sial-accountants.co.uk  
**Website:** Static HTML5, CSS3, Vanilla JavaScript  
**Frontend:** FastAPI backend dashboard to manage forms, blog posts
**Backend:** Python FastAPI  
**Database:** PostgreSQL  
**Blog rendering:** Jinja2 → Static HTML  
**Architecture:** Decoupled frontend + modular backend

### Project objective

Replace the existing WordPress/Divi website with a fast, SEO-optimized static website, supported by an independent FastAPI backend.

The backend will power four main systems:

1. **Forms and Blog CMS**
   - Store contact and enquiry submissions.
   - Track form progress and abandonment.
   - Integrate with GoHighLevel.
   - Manage articles through a private CMS.
   - Generate static HTML blog pages using Jinja2.

2. **Sector-Based Fee Calculator**
   - Manage sectors and accounting services.
   - Configure fees from the backend.
   - Fetch sectors and services through APIs.
   - Calculate authoritative prices on the server.
   - Store quotes and calculator enquiries.

3. **Advanced Visitor Analytics**
   - Track sessions, page views, navigation and engagement.
   - Record scroll-depth milestones and important actions.
   - Measure forms, calculator usage and conversions.
   - Attribute traffic using referrers and UTMs.
   - Record permitted device, browser and IP information.
   - Build administrative reporting dashboards.

4. **Advertising and Future Integrations**
   - Support consent-governed Google Ads and Meta conversion APIs.
   - Manage conversion events, delivery status and retries.
   - Provide authorized visitor context for a future chatbot.

### Architecture principles

The public website must remain lightweight and independently hosted.

All dynamic functionality must use secure FastAPI endpoints.

Published blogs must be delivered as static HTML, not rendered through browser-side API calls.

Pricing, form data, analytics and CMS content are managed in the backend.

Preserve the existing FastAPI architecture:

- `api_gateway/`
- `libs/`
- `services/`

Follow DRY, KISS, appropriate SOLID principles, modular code, strong security, privacy controls, and testable business logic.

**Important:** Qoder must inspect the actual project before making structural changes. Do not recreate existing authentication, database, security or event infrastructure.

## Static website pipeline (implemented)

Production host for the website is cPanel/Apache and runs nothing: it receives files.
Rendering happens locally, in CI, or inside the FastAPI image on Railway.

### Where the pieces live

| Concern | Location |
| --- | --- |
| Renderer (single source of layout) | `backend/libs/sitebuild/renderer.py` - `SiteBuilder` |
| Templates | `backend/libs/sitebuild/templates/` - `base.html`, `partials/`, `blog/`, `deploy/` |
| Content | `website/pages/*.html` (body only) + `website/data/*.json` |
| CLI | `backend/scripts/build_site.py` |
| Delivery | `backend/libs/sitebuild/deploy.py` (`LocalDeployer`, `SftpDeployer`) + `manifest.py` |
| Built output | `website/dist/` - byte-for-byte the cPanel `public_html/` |

### Commands

```
python backend/scripts/build_site.py                  # render + verify into website/dist
python backend/scripts/build_site.py --check          # lint only, no writes (gate for commits/CI)
python backend/scripts/build_site.py --serve          # build, then preview on :8090
python backend/scripts/build_site.py --deploy local --target <dir>
python backend/scripts/build_site.py --deploy sftp --dry-run
docker compose up website                             # preview on :8080 through nginx
```

`--check` exits non-zero on relative asset paths, links to `<slug>.html`, or extensionless
`/slug` links, and the build refuses to write until those are fixed. The Docker preview has
no bind mount, so any edit under `website/` or the templates needs
`docker compose build website` before it shows up on :8080; use `--serve` for fast iteration.

### URL contract (clean URLs)

- Output is directory-style: the page at `/about/` is written to `about/index.html`, so
  clean URLs are served natively and do not depend on `mod_rewrite`.
- One page = one URL = `/{path}/`. `/about`, `/about.html` and `/about/index.html` all
  301 to `/about/`.
- No `<slug>.html` file is ever produced: a page exists only as `<path>/index.html`.
  The single exception is the root `/404.html`, which Apache needs as an ErrorDocument.
- Every link and asset is root-relative (`/assets/...`, `/about/`). Relative `assets/...`
  links break on subdirectory pages and are rejected by the lint.

### Generated files (never edited by hand)

`.htaccess`, `robots.txt`, `sitemap.xml`, `site.webmanifest`, `site-manifest.json` and
`404.html` are all rendered from `website/data/` by the build.

- `.htaccess`: HTTPS 301, canonical-host 301, `index.html` 301, legacy `.html` 301,
  trailing-slash, `ErrorDocument 404`, `redirects.json` rules, security headers,
  deflate/brotli, expires (HTML 0s, assets 1 year), and denial of dotfiles plus
  `site-manifest.json`. Directives are wrapped in `<IfModule>` because one unknown
  directive in `.htaccess` returns 500 for the entire site.
- `site-manifest.json`: sha256 + size per built file plus the page list. It is what makes
  incremental uploads possible and it is blocked from public download.

### SEO invariants

- One canonical host, declared once in `website/data/site.json` -> `url`. Canonical tags,
  OG/Twitter URLs, JSON-LD, `sitemap.xml` and the host redirect all derive from it.
  The live host is `https://sial-accountants.co.uk` (hyphenated, no `www`): that one line
  is the only place the domain is configured, and `.htaccess` 301s `www` and the joined
  `sialaccountants.co.uk` spelling onto it. Nothing links to `/index.html` — the home page
  is always `/` — and the build lint fails if a page ever emits that link.
- `website/data/seo.json` is authoritative for title, description, canonical path, robots,
  OG/Twitter, JSON-LD and sitemap priority/changefreq. Adding a marketing page means three
  edits: `pages/<slug>.html`, an entry in `seo.json`, a link in `nav.json`.
- Header, mega-menu and footer are rendered into the HTML at build time (the old
  `<div data-layout="header">` + `layout.js` injection is gone), so crawlers see the full
  navigation and footer in the page source.
- CSS/JS URLs carry `?v=<sha256[:10]>`, so the one-year immutable cache never serves stale
  styles; HTML is served `no-cache` so publishes appear immediately. The hash is taken over
  the **minified** bytes the browser downloads, so changing the minifier busts it too.
- An empty `/blog/` and `/404.html` are `noindex,follow` and excluded from the sitemap.
- `website/data/site.json` -> `noindex` is the whole-site staging switch (currently on).
  While it is `true`, `renderer._robots()` forces `noindex,follow` on every page including
  CMS blog posts, `robots.txt` becomes `Disallow: /`, and `.htaccess` adds
  `X-Robots-Tag: noindex, nofollow` while dropping the HTTPS + canonical-host 301s (they
  would bounce a preview domain back to production). Titles, descriptions, OG/Twitter tags,
  canonical and JSON-LD are still emitted unchanged, so Lighthouse/speed checks on a dummy
  host see production markup. Set it to `false` and rebuild before a real publish.

### Page-weight invariants (PageSpeed)

- `website/assets/css/*.css` and `website/assets/js/*.js` are the readable sources. The build
  publishes `styles.min.css` and `<name>.min.js` through `libs/sitebuild/minify.py` (stdlib
  only, no npm step) and writes **only** the minified files into `dist/assets/` — the readable
  originals are deleted from `dist/` so an incremental deploy cannot upload them. Editing an
  asset means editing the source, never the `.min` output in `dist/`.
- The minifiers are whitespace/comment only: no identifier renaming, no rule reordering. That
  is what keeps the build runnable on a `python:3.12-slim` image. `main.js` is already a
  minified bundle, so re-minifying it is a no-op by design.
- Nothing third-party runs in `<head>`. Google Fonts is `preload` + `onload` swap (no
  `<noscript>`-only fallback gap) and reCAPTCHA v3 is injected by `forms.js` on the first
  `focusin`/`pointerdown` inside a lead form, with a 4 s resolve guard so a blocked script
  can never hold up a submit. Adding a synchronous `<script src>` to `_head.html` regresses
  FCP on every page, including the pages with no form.
- The only stylesheet request is render-blocking on purpose: it is one same-origin file with
  a one-year cache, so inlining or de-duplicating it per page buys nothing after the first
  visit and costs a FOUC on every page that is not the one you measured.

### Blog publishing from the CMS (Jinja2 + FastAPI on Railway)

1. CMS saves the article and renders it with `SiteBuilder.render_blog_post(post)`.
2. Writes `blog/<slug>/index.html`, regenerates `/blog/` and `sitemap.xml`, refreshes
   `site-manifest.json`.
3. Uploads only the changed files through `SftpDeployer` (the publishing worker reuses the
   same manifest diff, so a publish is a handful of small files - never a full site upload).

Post contract (items in `website/data/blog.json`, or the CMS row mapped to these keys):
`slug`, `title`, `description`, `summary`, `date` (`YYYY-MM-DD`), `updated`, `author`,
`category`, `reading_time`, `content_html`. Post pages get `BlogPosting` +
`BreadcrumbList` JSON-LD and `og:type=article` automatically.

`/blog/` stays `noindex,follow` while `blog.json` is empty; publishing the first post flips
it to indexable and adds it to the sitemap.

Deploy credentials come from the environment only: `SITE_DEPLOY_HOST`, `SITE_DEPLOY_USER`,
plus `SITE_DEPLOY_PASSWORD` or `SITE_DEPLOY_KEY`, and optionally `SITE_DEPLOY_PORT` (22),
`SITE_DEPLOY_ROOT` (`public_html`), `SITE_DEPLOY_PRUNE` (off by default - remote pruning
would delete cPanel-owned files such as `.well-known/`).

### Where to change what

| Change | File |
| --- | --- |
| Domain, phone, email, address, announcement, portal/Calendly links | `website/data/site.json` |
| Menu items, panel copy, footer columns, socials | `website/data/nav.json` |
| Page copy | `website/pages/<slug>.html` |
| Title, description, JSON-LD, sitemap priority | `website/data/seo.json` |
| Tags present on every page | `backend/libs/sitebuild/templates/partials/_head.html` |
| Header / footer markup | `partials/_header.html`, `partials/_footer.html` |
| Redirect, header, compression and cache rules | `templates/deploy/htaccess.j2` **and** `website/nginx.conf` (keep the two in step) |
| Old WordPress / legacy URLs | `website/data/redirects.json` |

### Go-live checklist (cPanel)

1. Decide the canonical host and set `website/data/site.json` -> `url`.
2. `python backend/scripts/build_site.py --check` returns 0 lint problems.
3. `python backend/scripts/build_site.py` builds with integrity verification passing.
4. Upload the **contents** of `website/dist/` into `public_html/`, including `.htaccess`.
   A hidden-dotfile-skipping uploader is the usual cause of a working site with dead
   clean URLs.
5. Confirm the Apache modules the generated config targets: `mod_rewrite`, `mod_headers`,
   `mod_deflate`/`mod_brotli`, `mod_expires`. The `<IfModule>` guards keep the site alive
   without them, but the behaviour is silently skipped.
6. Verify: `/`, `/about/`, `/about` -> 301 -> `/about/`, `/about.html` -> 301,
   unknown URL -> custom 404, `sitemap.xml`, `robots.txt`, `site.webmanifest`, and
   `/assets/*` returning a one-year cache header.
7. Submit `sitemap.xml` to Google Search Console and Bing; confirm the canonical host.
8. Publish one CMS article end to end and confirm `/blog/<slug>/` exists and appears in
   the sitemap.
9. Delete `website/_legacy/` and `website/_design/` once the uploaded output is verified.

### Local preview parity

`website/nginx.conf` deliberately reproduces the `.htaccess` behaviour (301 for
`index.html` and `.html`, trailing slash for directories, one-year asset cache, custom
404). When a URL or caching rule changes, update both files, then re-run the URL check
against `docker compose up website` before uploading.

