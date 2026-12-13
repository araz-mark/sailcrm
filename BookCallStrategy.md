# Book a Call — Implementation Strategy

Replaces the outbound Calendly link ("Discuss your query" / "Discuss your query online") with a
five/six-step booking wizard hosted on our own site, backed by a new `booking` service that talks
to the Calendly Scheduling API and writes the lead, the answers and the appointment into our
database.

Status: **P0, P1, P2 and P4 complete and applied to the development database (2026-12-11); P3's
quote seam is parked until the calculator page exists; P5 is next.** §12 carries the per-phase
state. Everything below is grounded in the current repo state and in the Calendly API as
verified against the live account on 2026-12-10 — see §7.1 for the constraints that were confirmed
empirically (two of them are not in the docs) and §7.3 for the phone-location answer.

Revision 2 (after your answers): Personal Access Token confirmed; a **single** 30-minute event
type with Zoom/Teams attached replaces the three-event-type design (D4, §6.1, §7.2, §7.3); the
quote handoff is now written as a contract for a same-origin static page (D11, §9.3); reCAPTCHA
verification is sequenced for the production move off Formspree (D10, §11). §14 is now an
answered table plus five non-blocking items.

Revision 3 (after P0): the config classes, migration, ORM mirror, middleware joints, Calendly client
and setup probe are built and verified. §5 and §7 now record what the implementation proved about
the real account rather than what the docs claimed, and two of those facts affect the plan:
availability rejects any `start_time` that is not *strictly* in the future, and the event type
exposes `outbound_call` instead of `inbound_call`, so the phone method ships on the documented
fallback. §14's phone question is answered; the reCAPTCHA secret is the only P0-adjacent value still
outstanding.

---

## 1. Scope

In scope:

1. A step-wise booking flow on the marketing site: **Sector → Availability → Details → Services →
   Requirements → Review**.
2. Sector-aware qualification questions (universal + profession-specific) from `content.md`.
3. Server-side booking through the Calendly API — no redirect, no iframe. We hold the slot, we
   store the result.
4. Persistence in our database: lead (create-or-update), questionnaire answers, appointment
   (date, time, slot, method, Calendly links).
5. Resumable drafts, so the "Get my quote" detour and back works, and a closed modal can be
   re-opened where it stopped. The quote page itself is out of scope; its handoff contract is
   §9.3.
6. The "close without answering" escape hatch: offer to book anyway, then book with
   `skip_questions`.
7. A staff-facing Bookings surface in the CRM (`frontend/`), plus the answers on the lead.

Out of scope for this plan (seams defined, not built): the quotation/fee calculator page itself —
its deferred build plan is **§16** — Calendly webhooks, cancellation/reschedule from the CRM, and the
outbound notification email.

---

## 2. What already exists (verified, not assumed)

| Area | Fact |
| --- | --- |
| Booking CTA | `site.calendly` = `https://calendly.com/usman-sial/30min`. Used in 5 templates (`partials/_header.html` ×3, `blog/index.html`, `blog/post.html`) **and hardcoded in ~40 page files** (`website/pages/*.html`, "Discuss your query online"). |
| Static site | `backend/libs/sitebuild/renderer.py` renders `website/pages/<slug>.html` for every key in `website/data/seo.json` into `dist/<path>/index.html`. New page = new template + new `seo.json` key. Build lints every internal link, so a dead booking route fails the build. |
| Assets | Minifier auto-publishes `assets/{css,js}/*` as `*.min.*` with a content hash (`asset_version`). `partials/_scripts.html` loads `main`, `site`, `forms`, `track`, `consent`. `base.html` currently has **no** extra `head`/`scripts` block. |
| Lead intake | `POST /api/v1/public/leads` → `services/forms/src/services/submission_service.py`. Always inserts `form_submissions` then exactly one `leads` row (`leads.submission_id` is `NOT NULL UNIQUE`). Dedupe is by `idempotency_key` only, never by email. |
| Lead model | `leads`: stage/source/owner/priority/tags/role/business_name/… `role` is a free-text job title, `form_submissions.sector` is an option slug. `services/forms/src/domain/site_taxonomy.py` maps page slug → (role, sector). |
| Pipeline | `lead_stages` and `lead_sources` are staff-owned tables; intake resolves a preferred slug and falls back. |
| Middleware | CSRF blocks every POST not in `CSRFProtectionMiddleware.PUBLIC_ENDPOINTS`; rate limits are **exact-path** entries in `api_gateway/src/main.py::auth_limits`; both must be updated for every new public POST. |
| Migrations | Alembic, head is `0010_bookings` (added in P0, applied — §5). ORM classes live in `libs/contracts/models/` only so Autogenerate can see metadata; services use raw psycopg. |
| CRM frontend | `features/forms` (list + drawer + lead patch), `features/bookings` (the diary, its drawer and the lead's discovery-call block — P4), `features/stages`, `features/sources`, `features/settings`. Routes are feature-local arrays spread into `app/router/index.tsx`. |
| Config | `libs/common/config.py::Config` composes one `BaseSettings` class per concern; `get_config()` is global. |

Consequences that shape the design:

- We cannot attach a booking to an existing lead without also owning a `form_submissions` row
  (or relaxing a `NOT NULL UNIQUE` invariant we do not want to relax). A booking that finds an
  existing lead must **not** create a second submission; a booking that finds none must create
  exactly one.
- `FORM_KEYS` is a closed set (`libs/contracts/models/form_submission.py`) and mirrored in
  `frontend/src/features/forms/types.ts` and `website/assets/js/forms.js::GA4_FORM_TYPES`.
  Adding a booking key is a three-sided change.
- The ~40 hardcoded Calendly URLs are the single biggest mechanical risk in this change. They
  must be replaced in one scripted pass and the build lint must still pass.

---

## 3. Decisions locked before coding

**D1 — Booking state lives on our server, not in the browser.** A draft row is created at step 1
and patched on every step transition. `localStorage` only holds the draft token. Reload, back
button, another tab and the quote detour all resolve to the same row.

**D2 — Calendly remains the source of truth for slots.** We render our own calendar from
`GET /event_type_available_times` (never from a schedule we cache in Postgres). We cache the
response for 45 seconds in-process to protect the API budget; availability is never stored long
term.

**D3 — Booking is a server-side `POST /invitees`, authenticated by a Personal Access Token.**
Calendly's Create Event Invitee endpoint books directly with no redirect, iframe or hosted UI, and
returns the invitee URI, cancel URL and reschedule URL. The PAT is confirmed available, so
`CALENDLY_API_TOKEN` is the only credential: no OAuth dance, no refresh job, no per-user tokens.

**D4 — One Calendly event type; the meeting method selects the location.** The account has a single
30-minute discovery call with Zoom and Microsoft Teams connected directly and no required
booking-page questions. So there is one `event_type_uri`, one availability feed, and the method
only decides the `location` object sent with the invitee (`zoom` → `zoom_conference`, `teams` →
`microsoft_teams_conference`, `phone` → a configured kind or omitted). Three event types would
triple the availability traffic and let three calendars drift apart on duration, buffers and
working hours. The constraint that replaces it: Calendly answers `400 "Specified location kind is
not configured for this event type."` when the kind is not on the event type, so the mapping is
**config verified by the probe**, and a phone choice the event type cannot honour falls back to
its default location with `location_fallback = true` recorded rather than failing the booking
(§7.3).

**D5 — The questionnaire is one JSON data file, consumed by two runtimes.**
`backend/services/booking/src/domain/booking_form.json` is read by the backend validator *and*
baked into the page at build time by `build_site.py`/`renderer.py`. No duplicated question lists,
no runtime fetch for step 1, and the client and server cannot disagree about what is valid.

**D6 — Questions are skippable, booking is not.** Steps 1–3 (sector, slot, details) are the
minimum viable booking. Closing the modal at step 4+ raises an in-modal prompt offering
"Book without answering". Confirm is one endpoint with `skip_questions: true`.

**D7 — A draft is not a lead.** Leads are created only on a confirmed booking (or by staff
promoting a draft). Avoids polluting the pipeline with abandoned forms, which the existing intake
deliberately does not do either.

**D8 — The wizard is a page first, a modal second.** `/book-a-call/` is a real, linkable page
(works without JS via a `<noscript>` fallback to Calendly + phone). The same JS mounts into a
`<dialog>` on demand for `[data-booking-open]` buttons — that is how the quote page re-opens a
saved draft without shipping the wizard markup on 40 pages.

**D9 — Visual language is the site's, not the mock's.** The reference screenshots are a dark
demo. Build with `styles.css` tokens (`--ink`, `--teal`, `--teal-dark`, `--navy`, `--surface`,
`--line`, `--mist`, `--radius-*`, `--font-display`) so the wizard looks like `/contact/`.

**D10 — Guest booking, no account, with a server-side reCAPTCHA verdict.** Email + phone (E.164) +
reCAPTCHA v3 verified **server side** for `/confirm` — a deliberate first for this codebase, where
the two existing forms let Formspree own the verdict and the intake API never sees a token. The
site key already ships in `site.json`; `RECAPTCHA_SECRET_KEY` lands on the backend at the same
moment the booking flow goes to production and leads start posting to the CRM instead of Formspree.
Behaviour is explicit per environment: secret present → verify and enforce the score; secret absent
in development → allow with a loud `recaptcha.disabled` warning; secret absent in **production** →
`/confirm` answers `503 {error_code: "BOOKING_UNAVAILABLE"}` rather than silently passing. A
booking creates a real calendar event, so this endpoint is the most abuse-sensitive surface we
will own.

**D11 — The quote page is a sibling static page on the same origin, and no answer ever rides in a
URL.** `/get-a-quote/` will be built by the same `build_site.py` pipeline, so it shares the
deployed origin with `/book-a-call/`; the handoff is `localStorage` only. Two keys, deliberately
separate: `sial_quote_seed` (non-personal — profession, sector, chosen services, config version)
and `sial_booking_draft` (the opaque draft token). The calculator reads the seed to preselect; the
booking resume reads the token and asks the server for everything else. Names, emails, phone
numbers and answers never leave the server, which satisfies content.md §10's ban on transmitting
questionnaire answers through public query parameters, and it survives the quote page being written
by somebody else later. A cross-host move (a `calculator.` subdomain already exists in the
topology) needs the 10-minute single-use handoff code in §9.3 — noted, not built.

---

## 4. Flow

```
[Discuss your query]  →  /book-a-call/            (or [data-booking-open] → <dialog>)
        │
        ├─1 Sector ────────► POST /public/booking/drafts   (token created)
        ├─2 Availability ──► GET  /public/booking/availability?from=&days=
        │                    (one event type; calendly: GET /event_type_available_times, cached 45s)
        ├─3 Details ───────► POST /public/booking/drafts   (contact + method + slot)
        ├─4 Services ──────► POST /public/booking/drafts   (answers: services, accountant, motivation)
        │      └─ [Get my quote] ──► draft saved, seed + token in localStorage ──► /get-a-quote/
        │                                   └─ [Book a call] ──► dialog, GET draft, resume at step 5
        ├─5 Requirements ──► POST /public/booking/drafts   (objective, pricing, timeframe, story, source)
        │      └─ close/back ──► "Book without answering?" ── yes ──► confirm(skip_questions=true)
        └─6 Review ────────► POST /public/booking/confirm
                             ├─ resolve/create lead
                             ├─ calendly POST /invitees
                             ├─ store booking + answers + links
                             └─ 201 {booking_ref, start, method, cancel_url, reschedule_url, join_url}
```

On success the modal/page swaps to a confirmation panel: date, time in Europe/London, duration,
method, reference (`SIAL-YYMMDD-XXXXXX`), add-to-calendar via the Calendly links, and the promise
that Calendly has emailed a confirmation.

---

## 5. Data model — migration `0010_bookings`

New revision file `backend/libs/db/migrations/versions/0010_bookings.py`, `down_revision =
"0009_consent_personalization"`.

Write `revision = "0010_bookings"` **without** a type annotation: the repo's AST head parser in
`libs/db/migration_graph.py` does not see annotated module variables and will report the wrong
head.

ORM classes mirror the DDL in `libs/contracts/models/booking.py` (registered in
`migrations/env.py`), services use raw psycopg — same split as `forms`.

**Status: applied.** `alembic upgrade head` moved the development database from
`0009_consent_personalization` to `0010_bookings` on 2026-12-10, and `alembic check` reports no
remaining autogenerate diff, so the ORM mirror and the DDL agree column for column. Verified
afterwards in the live catalog:

- `booking_drafts`, `bookings` and `booking_question_answers` all have `relrowsecurity = true`;
- one `*_service_role_all` policy each, and **no** `anon`/`authenticated` grant;
- every index listed above exists (4 on drafts, 9 on bookings, 3 on answers);
- `booking_drafts` and `bookings` carry their `set_updated_at` trigger.
  `booking_question_answers` deliberately has none: an answer is append-only evidence, so it has no
  `updated_at` column and is never edited after confirm.

### `booking_drafts` — resumable, not a lead

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid pk | `gen_random_uuid()` |
| `token_hash` | text unique not null | SHA-256 of a 32-byte URL-safe token; the token itself is only ever returned once, to the client |
| `status` | text not null | `draft` \| `confirming` \| `booked` \| `abandoned` \| `expired` |
| `profession` | text | option slug from `booking_form.json` |
| `meeting_method` | text | `phone` \| `teams` \| `zoom` |
| `slot_start` | timestamptz | UTC |
| `invitee_timezone` | text | default `Europe/London` |
| `first_name` / `last_name` / `email` / `telephone` / `telephone_raw` | text | |
| `answers` | jsonb not null default `'{}'` | `{question_id: string[]}` + `answers_text` inside |
| `quote_reference` | text | written by the future quote flow; nullable |
| `source_page` | text | page the wizard was opened from (e.g. `/gp-partners/`) |
| `lead_id` | uuid null → `leads(id)` `ON DELETE SET NULL` | set at confirm |
| `expires_at` | timestamptz not null | `now() + 14 days`; a sweep (or read-time check) expires old drafts |
| `created_at` / `updated_at` | timestamptz | `set_updated_at()` trigger, as in `0002` |

Indexes: `uq_booking_drafts_token_hash`, `ix_booking_drafts_expires_at`,
`ix_booking_drafts_lead_id`.

### `bookings` — one confirmed appointment

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid pk | |
| `booking_ref` | text unique not null | `SIAL-261215-K7QP2M` — shown to the visitor and used in staff search |
| `draft_id` | uuid null unique → `booking_drafts` | one booking per draft |
| `lead_id` | uuid not null → `leads(id)` `ON DELETE CASCADE` | |
| `provider` | text not null default `'calendly'` | keeps the door open for another provider |
| `meeting_method` | text not null | `phone` \| `teams` \| `zoom` |
| `profession` | text | slug, for reporting |
| `start_utc` / `end_utc` | timestamptz not null | `end_utc` from the Calendly event, not `start + 30` |
| `invitee_timezone` | text not null | |
| `event_type_uri` | text not null | `https://api.calendly.com/event_types/…` — one event type today (D4), stored per row so a future second type is data, not a migration |
| `location_kind` | text | what we asked Calendly for: `zoom_conference` \| `microsoft_teams_conference` \| `inbound_call` \| `custom`, or null for the event type default |
| `location_value` | text | the location string sent, when the kind needs one (phone number, custom text) |
| `location_fallback` | boolean not null default `false` | true when the requested kind was not configured on the event type and Calendly's default was used — staff must know before dialling |
| `invitee_uri` | text unique | `…/scheduled_events/…/invitees/…` |
| `event_uri` | text | `…/scheduled_events/…` |
| `cancel_url` / `reschedule_url` / `join_url` | text | the "generated link(s)" the requirement asks us to store |
| `status` | text not null default `'booked'` | `booked` \| `cancelled` \| `rescheduled` \| `failed` |
| `questions_skipped` | boolean not null default `false` | the D6 escape hatch |
| `qualification` | jsonb not null default `'{}'` | `{"tags": [...], "priority": "high"}` — internal only |
| `idempotency_key` | text unique not null | double-submit protection |
| `raw_response` | jsonb not null default `'{}'` | invitee + event payloads, the evidence |
| `created_at` / `updated_at` | timestamptz | |

Indexes: `ix_bookings_start_utc`, `ix_bookings_lead_id_start`, `ix_bookings_status_start`,
`ix_bookings_meeting_method_start`.

### `booking_question_answers` — the questionnaire against the lead

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid pk | |
| `booking_id` | uuid not null → `bookings` `ON DELETE CASCADE` | |
| `lead_id` | uuid not null → `leads` `ON DELETE CASCADE` | denormalised so "all answers for a lead" needs no join |
| `question_id` | text not null | stable id, e.g. `current_accountant_status` |
| `section` | text not null | `universal` \| `a` … \| `j` |
| `question_label` | text not null | snapshot, so a later wording change does not rewrite history |
| `answer_type` | text not null | `single` \| `multi` \| `text` \| `number` |
| `answer_values` | text[] not null default `'{}'` | option slugs as chosen |
| `answer_text` | text | free text and the "Other — please specify" detail |
| `position` | integer not null default 0 | render order |
| `created_at` | timestamptz | |

Unique `(booking_id, question_id)`; `ix_booking_answers_lead_id`.

RLS: copy the deny-by-default block from `0001_baseline` for all three tables (staff tables are
service-role only), plus `GRANT` for the application role.

---

## 6. Backend: `backend/services/booking`

Same layout as `services/forms`: `src/api/{routers,public_routers,schemas}.py`,
`src/domain/{schemas,questionnaire,qualification,refs}.py`, `src/services/{draft_service,
availability_service,booking_service,lead_service}.py`. Wire through
`api_gateway/src/routes/{booking,public_booking}.py` re-export shims and `app.include_router` in
`api_gateway/src/main.py`.

### 6.1 Public endpoints (all literal paths, no path parameters)

Rate-limit strict paths are exact strings (`libs/security/rate_limit.py`), so nothing here may
carry a path parameter.

| Method | Path | CSRF allowlist | Rate limit |
| --- | --- | --- | --- |
| GET | `/api/v1/public/booking/availability` | n/a (GET) | 60/min/IP |
| POST | `/api/v1/public/booking/drafts` | **required** | 30/min/IP |
| GET | `/api/v1/public/booking/draft` | n/a (GET) | 60/min/IP |
| POST | `/api/v1/public/booking/confirm` | **required** | 5/min/IP |

The draft token travels in a header (`X-Booking-Draft: <token>`), never in the URL and never in a
query string.

**`GET /availability`** — `?from=YYYY-MM-DD&days=1..31`. No `method` parameter: there is one event
type, so the slots are identical whichever meeting method the visitor picks.
→ `{event_type, duration_minutes, timezone: "Europe/London", slots: ["2026-12-15T10:00:00Z", …], cached_at}`.
Groups `event_type_available_times` by UTC instant; the client buckets them into London dates.
45-second in-process cache keyed by `(from, days)` — one entry per fortnight, not one per method;
on an upstream failure answer `503` with `Retry-After: 30` and `error_code:
"CALENDAR_UNAVAILABLE"`.

**`POST /drafts`** — body:
```json
{ "token": "…", "profession": "salaried-gp", "method": "zoom",
  "slot_start": "2026-12-15T14:30:00Z",
  "contact": {"first_name": "…", "last_name": "…", "email": "…", "telephone": "…"},
  "answers": {"current_accountant_status": ["yes-changing"], "additional_circumstances": "…"},
  "quote_reference": "…", "source_page": "/gp-partners/" }
```
Every field optional except on create. Response `{token, status, updated_at}` — `token` only on
create. Validation: profession/method must exist in `booking_form.json`; `slot_start` must be a
currently available time for that event type (checked against availability, not trusted);
unknown question ids are dropped; answers belonging to a section that no longer matches the
chosen profession are dropped (content.md §2: "If the prospect changes their profession, remove
answers relating to the previous profession"). `Other` free text is stored as
`{"<qid>__other": "…"}`.

**`GET /draft`** — header token → the whole resumable state, or `404` when unknown/expired.

**`POST /confirm`** — body:
```json
{ "token": "…", "skip_questions": false, "idempotency_key": "…",
  "recaptcha_token": "…", "consent": true }
```
Answers are read from the stored draft, never from the request body (a client cannot swap them
between save and confirm). Flow, in one transaction plus one network hop:

1. Lock the draft (`SELECT … FOR UPDATE`); if `status='booked'` return the existing booking (200).
2. Validate completeness: contact fields, method, slot present. If `skip_questions=false`,
   re-validate every required question for the chosen section. Reject with the platform envelope
   (`{error, error_code, details}`) naming the first field, exactly as intake does.
3. Verify reCAPTCHA v3 against `RECAPTCHA_SECRET_KEY` (score threshold configurable, default 0.5).
   No token → reject; that is the difference from the Formspree path. Environment behaviour per D10:
   development without a secret logs `recaptcha.disabled` and continues, production without a secret
   answers `503 BOOKING_UNAVAILABLE`. A v3 token is single-use and is verified exactly once, by us.
4. Re-check the slot is still available; if not, `409 {error_code: "SLOT_UNAVAILABLE"}` so the UI
   can jump back to availability instead of showing a generic error.
5. Resolve or create the lead (§6.2).
6. `POST /invitees` (§7) with the method's `location` (§7.3). On a location-kind `400`, retry once
   without `location`, set `location_fallback`, and log it — the visitor's slot matters more than
   the room. On any other `400`, map Calendly's message to our envelope; on timeout do **not**
   retry blindly — mark the draft `confirming` and return `502 {error_code:
   "BOOKING_UNCERTAIN"}` with the reference, so the visitor is told we will confirm by phone.
7. Best-effort `GET /scheduled_events/{uuid}` (2s timeout) for canonical `end_utc` and
   `join_url`; never fail the booking if this fails.
8. Insert `bookings` + `booking_question_answers`, set `drafts.status='booked'`,
   `drafts.lead_id`, apply qualification tags/priority (§8.4), commit.
9. Respond `201 {booking_ref, status, start_utc, end_utc, duration_minutes, timezone, method,
   join_url, cancel_url, reschedule_url, lead_id}`.

`201` on success, `200` on an idempotent replay, `409` on slot loss, `400` on validation, `502` on
an uncertain Calendly outcome.

### 6.2 Lead resolution (`lead_service.resolve_or_create`)

Lookup, newest first, excluding `stage='spam'`:
```sql
SELECT fs.id, l.id FROM form_submissions fs JOIN leads l ON l.submission_id = fs.id
WHERE (lower(fs.email) = %s OR fs.telephone = %s)
ORDER BY fs.created_at DESC LIMIT 1
```
- **Found** → reuse. Update only: `leads.role`/`leads.business_name` **if null**, append booking
  tags, `leads.priority` only if the classification is higher and the lead has never been worked.
  Do not touch `stage`, `owner`, `source`, `followers` — staff own those.
- **Not found** → insert `form_submissions` with `form_key='booking_request'`,
  `source_page='/book-a-call/'`, contact fields, `message = NULL`, `services = []`, `payload` =
  the draft snapshot (evidence, exactly like intake), `idempotency_key = draft token hash`;
  then insert `leads` with the profession's `role` and the profession's `sector`.
- `FORM_KEYS` gains `"booking_request"`; mirror it in `frontend/src/features/forms/types.ts`
  (`FormKey` union + `formKeyLabels`) and in `website/assets/js/forms.js::GA4_FORM_TYPES`.

---

## 7. Calendly integration (`libs/integrations/calendly`)

A thin async client (`httpx`, already a dependency) — no SDK. `libs/integrations/` is currently
empty, which is exactly what it was reserved for.

### 7.1 Endpoints used (verified today)

| Call | Endpoint | Scope |
| --- | --- | --- |
| Availability | `GET https://api.calendly.com/event_type_available_times?event_type=…&start_time=…&end_time=…` | `event_types:read` |
| Book | `POST https://api.calendly.com/invitees` | `scheduled_events:write` |
| Enrich | `GET https://api.calendly.com/scheduled_events/{uuid}` | `scheduled_events:read` |
| Setup probe | `GET /users/me`, `GET /event_types?organization=…` | read |

Hard constraints from the docs that the implementation must encode:

- Availability windows are **at most 31 days** — verified: a 32-day request answers
  `400 {"parameter": "end_time", "message": "date range can be no greater than 31 days."}`. A
  31-day window is inclusive and accepted → the client asks for `from` … `from + 31d` and the UI
  pages by fortnight.
- `start_time` must be **strictly in the future**, compared against Calendly's clock when the
  request is parsed. Not "not in the past" as the docs imply: `now`, and even a timestamp one second
  ahead, can answer `400 {"parameter": "start_time", "message": "start_time must be in the future"}`.
  This is why `CalendlyClient.get_available_times` clamps the window forward by a 90-second lead and
  drops microseconds before sending (§7.1). Found by the probe, not by reading the docs.
- Both `…Z` and `…+00:00` are accepted, so the format is not the hazard it looks like; the past
  start and the >31-day span are the only two rejections in this call.
- Availability has no keyset pagination; there is no `next_page_token`.
- `POST /invitees` body requires `event_type`, `start_time` (UTC) and
  `invitee{email, timezone}`; `start_time` must be one of the returned available times.
- `location` may only be sent when that kind is configured **on this event type**; omitting it means
  "use the event type's default location". One event type can expose several location options,
  which is exactly how D4 gets Zoom and Teams out of a single calendar: the kind is chosen per
  booking, and a kind that is not configured answers `400` and triggers the §7.3 fallback.
- The live "30 Minute Discovery Call" (`EFEMWEUOT6A5QHVS`, active, 30 min fixed, one **optional**
  free-text question) exposes exactly three location kinds: `zoom_conference`,
  `microsoft_teams_conference` and `outbound_call`. There is no `inbound_call` and no `custom`, which
  settles §14's phone question — see §7.3 for the consequence.
- `questions_and_answers` is only for booking-page questions, must match the question string
  exactly, and required ones cannot be blank → the event type is configured with no required
  questions, and we send none.
- `tracking` requires all six keys present (nulls allowed) — send the full object with nulls, or
  omit `tracking` entirely. Omit it.
- `400` messages to map explicitly: `"Specified location kind is not configured for this event
  type."`, `"Required Questions and Answers cannot be blank."`, `"Event types that require payment
  cannot be scheduled via the API."` — the last becomes a configuration error we alert on, never a
  user-facing message.
- The invitee response gives `uri`, `status`, `cancel_url`, `reschedule_url`, `event`,
  `scheduling_method: "api"`.

### 7.2 Config (`libs/common/config.py`)

```python
class CalendlyConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CALENDLY_", extra="ignore")

    enabled: bool = False                        # master switch; UI falls back to Calendly
    api_token: Optional[str] = None              # Personal Access Token (confirmed available)
    organization_uri: Optional[str] = None       # https://api.calendly.com/organizations/…
    event_type_uri: Optional[str] = None         # the single 30-minute discovery call
    duration_minutes: int = 30                   # display only; the event type is authoritative
    timezone: str = "Europe/London"
    availability_ttl_seconds: int = 45
    request_timeout_seconds: float = 8.0
    # method → Calendly location kind; None means "send no location, use the event type default"
    location_phone: Optional[str] = None
    location_teams: str = "microsoft_teams_conference"
    location_zoom: str = "zoom_conference"
    location_phone_value: Optional[str] = None   # set only for inbound_call / custom


class RecaptchaConfig(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RECAPTCHA_", extra="ignore")

    secret_key: Optional[str] = None             # server-side verify; see D10
    score_min: float = 0.5
    verify_url: str = "https://www.google.com/recaptcha/api/siteverify"
    timeout_seconds: float = 3.0
```
Composed on `Config` as `self.calendly = CalendlyConfig()` and `self.recaptcha =
RecaptchaConfig()` — the same per-concern `BaseSettings` pattern as `database`, `auth`, `security`.
`CALENDLY_ENABLED=false` must leave the site working: the wizard shows a "call us / open Calendly"
panel instead of a broken calendar. `CALENDLY_API_TOKEN` and `CALENDLY_EVENT_TYPE_URI` are the only
two values that must be right for a booking to succeed; everything else has a working default.

**Implemented (P0).** Both classes exist exactly as above, and two predicates keep the "is it
configured?" question in one place instead of in every caller:

- `CalendlyConfig.is_ready` — true only when `enabled`, a non-empty `api_token` **and** a non-empty
  `event_type_uri` are all present;
- `RecaptchaConfig.is_configured` — true only when `secret_key` is non-empty (D10's fail-closed
  switch).

`_validate_config` warns rather than raises: `calendly.enabled` without `is_ready`, and a production
environment without a reCAPTCHA secret. Both are configuration mistakes that must not stop the API
from booting. `backend/env.development` and `backend/env.template` carry the full `CALENDLY_*` and
`RECAPTCHA_*` blocks with identical names. `RECAPTCHA_SITE_KEY` appears in the env file as a
reference only — the backend never reads it; the browser gets it from `site.json`.

`scripts/calendly_probe.py` (one-off, run by whoever owns the Calendly account) prints the
authenticated user URI, the event type's URI, duration, **its configured location list** and its
required questions, then asserts that `CALENDLY_EVENT_TYPE_URI` resolves and that every non-null
`CALENDLY_LOCATION_*` value appears in that list. Its output is the authoritative answer to "can a
phone call be booked on this event type" — if `inbound_call` is absent, either add the Phone option
in the Calendly UI (a two-minute change) or leave `CALENDLY_LOCATION_PHONE` empty and accept the
documented fallback.

**Implemented and run (P0).** The script is read-only (no invitee, no booking) and exits `0` pass,
`1` misconfiguration, `2` auth/network failure. Beyond the checks above it also: masks the token
before printing it; warns when the event type's duration disagrees with
`CALENDLY_DURATION_MINUTES`; **fails** when the event type carries a *required* booking-page
question, because `POST /invitees` cannot answer one; reads `--availability-days 1..31` of real
slots as the final proof; and distinguishes a usable phone kind (`inbound_call` / `custom`, printed
as "set `CALENDLY_LOCATION_PHONE` to it") from `outbound_call`, which it reports as unusable rather
than as a pass. Its verdict on this account is recorded in §7.3.

### 7.3 Location resolution (D4)

```python
def location_for_method(method: str, config: CalendlyConfig | None = None) -> dict | None:
    kind = _KINDS.get(method)                       # None = event type default
    if not kind:
        return None
    if kind in {"inbound_call", "custom"}:
        return {"kind": kind, "location": settings.calendly.location_phone_value}
    if kind == "outbound_call":
        return None                                 # cannot be satisfied via POST /invitees
    return {"kind": kind}                          # conference kind: Calendly mints the link
```

Only `kind` is sent for the conference kinds (Calendly generates the join link); `kind` plus
`location` is sent for `inbound_call`/`custom`.

**What the probe proved (P0) — the phone answer.** The event type's three location kinds are
`zoom_conference`, `microsoft_teams_conference` and `outbound_call`. `outbound_call` means
**Calendly dials the invitee's number**, and that number is a booking-page field: `POST /invitees`
has no way to supply it. Sending `{"kind": "outbound_call"}` on its own would answer `400` on every
phone booking and burn a retry each time, so `location_for_method` treats it as unmapped and returns
`None`. A phone booking is therefore created with the event type's default location and
`location_fallback = true`, and staff ring the lead — which is why the fallback column exists at all.

To make the phone method first-class, add an `inbound_call` location kind to the event type in the
Calendly UI and set `CALENDLY_LOCATION_PHONE=inbound_call` plus
`CALENDLY_LOCATION_PHONE_VALUE=<our number>`. **No code change is needed**, and
`scripts/calendly_probe.py` will then print that kind as usable instead of warning. Until then
`CALENDLY_LOCATION_PHONE` stays blank in both env files — the documented fallback, not a
half-configured booking.

The wizard states the outcome **before** confirming — "Zoom link in your invitation" / "Teams link
in your invitation" / "We will call you on the number you give us" — and if `phone` resolves to the
event type's default location the copy becomes "video link in your invitation, and we will also
call you". Staff see `location_fallback` in the CRM drawer (§10), so nobody opens a Teams room for a
call that was meant to be a phone call.

---

## 8. Questionnaire

### 8.1 Source of truth

`backend/services/booking/src/domain/booking_form.json` — a versioned document, consumed by:

- `backend/services/booking/src/domain/questionnaire.py` (validation, `show_if` evaluation,
  `other` handling, section pruning);
- `backend/libs/sitebuild/renderer.py` (loaded by path, no import of `services`), baked into
  `/book-a-call/` as `<script type="application/json" id="booking-config">`, so step 1 renders
  without a network call.

Shape:

```json
{
  "version": 1,
  "timezone": "Europe/London",
  "methods": [
    { "id": "phone", "label": "Phone call", "hint": "We call the number you give us" },
    { "id": "teams", "label": "Microsoft Teams", "hint": "Invitation includes the Teams link" },
    { "id": "zoom", "label": "Zoom meeting", "hint": "Invitation includes the Zoom link" }
  ],
  "quote": { "enabled": false, "url": "/get-a-quote/", "seed_key": "sial_quote_seed" },
  "professions": [
    { "id": "salaried-gp", "label": "Salaried GP", "section": "b",
      "sector": "medical-gp", "role": "Salaried GP" }
  ],
  "steps": [
    { "id": "services", "title": "How can we help?", "questions": ["services_required", "current_accountant_status", "enquiry_motivation"] },
    { "id": "requirements", "title": "Your requirements", "questions": ["meeting_objective", "pricing_review_status", "engagement_timeframe", "additional_circumstances", "marketing_source"] }
  ],
  "sections": {
    "universal": [ … ],
    "a": { "title": "Hospital consultants", "questions": [ … ] }
  }
}
```

Question object:

```json
{ "id": "income_sources", "section": "a", "type": "multi", "required": true,
  "label": "Which of the following income sources apply to you?",
  "options": [ { "value": "nhs-employment", "label": "NHS employment" } ],
  "exclusive": ["no-current-concerns"],          // cannot be combined with others
  "other": { "value": "other", "field": "income_sources__other", "required": false },
  "show_if": [{ "question": "private_work", "in": ["yes-limited-company"] }],
  "max_items": 12 }
```

Field ids are exactly the ones content.md §10 prescribes (`medical_profession`, `income_sources`,
`working_arrangements`, `services_required`, `current_accountant_status`, `enquiry_motivation`,
`meeting_objective`, `pricing_review_status`, `quote_reference`, `engagement_timeframe`,
`additional_circumstances`, `marketing_source`, `referral_name`), plus the A–J section ids.

### 8.2 Content mapping

- Step 1 sector list = U1 (11 medical options) + a "Not listed / another sector" option.
- Non-medical selections (dental, optical, pharmacy, SME) are allowed to book, but show **only**
  the universal questions plus a "general circumstances" free text — content.md §1 is explicit
  that dental/optical/pharmacy questionnaires are not in this phase.
- U2 is *not* a separate question: the sector's services question (A3, B3, C3, D3, E3, F2, G2, H2,
  I3, J3) fulfils it (content.md §7.2). For "Other", the U2 fallback list is used.
- E5 replaces U4 for GP practice enquiries (content.md §7.3).
- U10 is behind `"enabled": false` in the config, per content.md §5.
- A4–A8 are optional and individually flagged.
- Where the prospect already came from a sector page (`?from=gp-partners`), step 1 is
  pre-selected via a baked `page_slug → profession` map (`gp-partners` → `gp-partner`,
  `gp-practices` → `gp-practice`, `salaried-gps` → `salaried-gp`,
  `accountants-for-locum-doctors` → `locum-gp`,
  `accountant-for-hospital-consultants` → `nhs-consultant`, `private-consultants` →
  `private-consultant`, `accountants-for-trainee-doctors` → `trainee-doctor`,
  `primary-care-networks` → `pcn`). The visitor can change it.

### 8.3 Validation rules to implement in `questionnaire.py`

Required/optional per config; option values must be in the question's allowlist; `exclusive`
values cannot coexist with another selection; `other` requires the free-text field when configured
as required; hidden questions (`show_if` false) are dropped from the payload before storage; a
profession change prunes answers from the previous section; `max_items` per multi-select;
sensitive fields (income, turnover, NI/UTR) are never defined in the config at all.

### 8.4 Qualification (`qualification.py`)

Deterministic, derived, never shown to the prospect (content.md §11). Produces
`{"tags": [...], "priority": "high|medium|low"}` from a rule table, e.g.:

| Signal | Tag | Priority |
| --- | --- | --- |
| `meeting_objective = discuss-appointing` | `ready_to_proceed` | high |
| `meeting_objective = compare-fees` | `pricing_inquiry` | low |
| `current_accountant_status = yes-changing` | `switching_accountant` | high |
| `meeting_objective = specific-advice` | `technical_advice` | medium |
| `services_required` = nothing / `unsure` | `needs_guidance` | medium |
| `engagement_timeframe` in next-7-days + any high tag | `ready_to_proceed` | high |

Written to `bookings.qualification` and mirrored into `leads.tags` (prefixed `booking:`) and
`leads.priority` when the lead is newly created or untouched.

---

## 9. Website changes

### 9.1 Files

| File | Change |
| --- | --- |
| `website/data/site.json` | add `"booking": {"url": "/book-a-call/", "fallback_calendly": "https://calendly.com/usman-sial/30min"}`, add `"quote": {"enabled": false, "url": "/get-a-quote/"}`; keep `calendly` as the fallback only |
| `website/data/seo.json` | new `book-a-call` entry: `/book-a-call/`, title, description, `"robots": "noindex,follow"`, `"sitemap": false` |
| `website/pages/book-a-call.html` | new page: hero + `{% include "partials/_booking.html" %}` |
| `backend/libs/sitebuild/templates/partials/_booking.html` | new: wizard shell, baked config script, `<noscript>` fallback (Calendly link + phone) |
| `backend/libs/sitebuild/templates/base.html` | add `{% block head %}` after `_head.html` and `{% block scripts %}` after `_scripts.html` |
| `backend/libs/sitebuild/templates/partials/_header.html` | 3 × `site.calendly` → `site.booking.url` |
| `backend/libs/sitebuild/templates/blog/{index,post}.html` | 2 × `site.calendly` → `site.booking.url` |
| `website/pages/*.html` (≈40) | scripted replace of `https://calendly.com/usman-sial/30min` → `{{ site.booking.url }}`; discover with `grep` and verify zero occurrences remain |
| `website/assets/css/booking.css` | new, built on the existing tokens |
| `website/assets/js/booking.js` | new, vanilla, ~700–900 lines |
| `backend/libs/sitebuild/renderer.py` | load `booking_form.json`, expose as `booking_form` in `_globals`/`render_template` |

`booking.js` is loaded only on `/book-a-call/` (and on `/get-a-quote/` when the modal variant is
needed) via the new `scripts` block — not from `partials/_scripts.html`, so the other 43 pages pay
nothing for it.

### 9.2 Steps and behaviour

1. **Sector** — card grid of radio options (2 columns desktop, 1 mobile), pre-selected from
   `?from=<page-slug>` when known. Continue is disabled until chosen.
2. **Availability** — month grid in `Europe/London`, fetched fortnight by fortnight
   (`days<=31`), day cells disabled when empty, slot buttons in a grid, timezone label switches
   GMT/BST from `Intl`. Empty state offers "call 0208 532 9999".
3. **Details** — first/last name, email, phone, meeting method radio (Phone call / Microsoft
   Teams / Zoom meeting) rendered from the config's `methods` array with its `hint`, privacy line
   linking `/privacy/`. Changing the method does **not** re-fetch availability — one event type
   means one slot list (D4); it only changes the `location` sent at confirm and the hint copy.
4. **Services** — `services_required` (the sector's A3…J3), `current_accountant_status`,
   `enquiry_motivation` (or `practice_motivation` for GP practice), optional U10. Carries the
   **Get my quote** secondary button and the U5/U6 supporting copy.
5. **Requirements** — `meeting_objective` (+ the conditional "Get a Quote" / "specialist
   consultation" notes), `pricing_review_status`, `engagement_timeframe`,
   `additional_circumstances`, `marketing_source` with its conditional referrer/other fields.
6. **Review** — summary table (sector, date, time, duration, method, name, email, phone) plus
   "Edit" links per row, privacy/consent checkbox, **Confirm booking**.

Cross-cutting:

- Autosave on `step → step` and on field blur (debounced 800 ms), one `POST /drafts`.
- Back/next never loses state; `aria-live` announces the step change; the `<dialog>` traps focus.
- Validation mirrors `booking.json` (same rules) so the user sees errors without a round trip; the
  server is still authoritative.
- Close/`Escape`/backdrop at steps 4–5 raises an **in-modal** prompt (not `window.confirm`):
  "You can still book without answering these — we will cover them on the call." → **Book without
  answering** (confirm with `skip_questions: true`) or **Finish the questions**.
  At steps 1–3 there is nothing bookable yet: offer "Email us instead" (`/contact/`) and keep the
  draft.
- Resume: on mount, `localStorage['sial_booking_draft']` → `GET /draft` → jump to the furthest
  valid step, everything prefilled.
- Failure states: `CALENDAR_UNAVAILABLE` → inline notice + phone; `SLOT_UNAVAILABLE` → back to
  availability with a toast; `BOOKING_UNCERTAIN` → "we have your request, we will confirm by phone
  within the hour".
- Analytics: on `201`, `window.trackSialFormSuccess('booking')` (reuses the existing consent-gated
  replay buffer in `forms.js`), plus `booking_step` events only when analytics consent is granted.
- Accessibility: no colour-only state, visible focus, 44 px targets, reduced-motion respected.

### 9.3 Quote handoff (the page does not exist yet — this is its contract)

`quote.enabled=false` today: U5 renders without the button and the "Get a Quote" paragraph stays
hidden, exactly as content.md asks. Nothing below ships until the calculator page exists.

**Same origin, two localStorage keys, zero PII in the URL** (D11):

| Key | Written by | Content | Read by |
| --- | --- | --- | --- |
| `sial_quote_seed` | booking wizard, just before navigating | `{version, profession, sector, services: [...], quote_reference?, saved_at}` — no name, email, phone or free text. `version` is the pricing basis (§16.3), not a timestamp | `/get-a-quote/` |
| `sial_booking_draft` | booking wizard, at the same moment | the opaque draft token (32 bytes, base64url) | `booking.js` on resume |

Flow:

1. **Get my quote** → flush the pending autosave (`POST /drafts`), write both keys, then
   `location.assign('/get-a-quote/')`. The answers are already server-side; the token is a
   reference, not data.
2. `/get-a-quote/` reads the seed, preselects profession and services, and shows fees. If the seed
   is missing (deep link, cleared storage, older browser) it simply starts empty — no error, no
   redirect, no prompt.
3. The quote page carries `<button data-booking-open="resume">Book this call</button>`. None of the
   wizard markup is embedded there: `booking.js` loads on that page, builds the `<dialog>`, calls
   `GET /draft` with the token, and lands on **step 5 (Requirements)** — steps 1–4 are answered and
   prefilled, with Review one click away.
4. The calculator writes `quote_reference` (and `quote.version`) into the seed. On resume the
   wizard folds it into its next autosave, so the reference reaches `drafts` → `bookings` → the
   lead. The wizard stays the **single writer** of the draft, which is what keeps ownership and
   conflict handling trivial.
5. If the visitor prices the job and never books, nothing is created: the draft expires (D7).

**Why not put the answers in the URL:** content.md §10 forbids it, and query strings leak into
history, referrers and analytics. **Why not read the draft directly on the quote page:** that would
make the calculator a second consumer of a PII-bearing API to obtain values it already has locally.
The calculator keeps its own fee data (`website/data/pricing.json`) and its own markup; the seed
schema in this section is the **only** coupling between the two features, so either side can be
changed by someone who has not read this document.

**If the page ever moves to a `calculator.` host** — different origin, so neither `localStorage` key
is visible — add the 10-minute single-use code instead: `POST
/api/v1/public/booking/handoff` (authenticated by the draft token) → `{code}`, then `POST
/handoff/exchange` → `{token}`, single-use, rate-limited, code stored hashed. Referenced in D11,
not built.

**The page itself** — pricing data, calculator behaviour, seed read/write, persistence decision and
phases — is specified in **§16**, so it can be built later without re-reading this section.

---

## 10. CRM surface (`frontend/`)

| File | Change |
| --- | --- |
| `src/lib/api/endpoints.ts` | add `bookings.list`, `bookings.detail(bookingId)` |
| `src/features/bookings/types.ts` | `BookingSummary`, `BookingDetail`, `BookingAnswer`, `UnansweredQuestion`, `BookingListParams`, the filter unions and `BookingWindow` (mirror the wire shape, camelCased like `forms/api.ts`) |
| `src/features/bookings/catalog.ts` | method, status and sector wording, the 24 profession labels, the qualification tag labels |
| `src/features/bookings/dates.ts` | London-only formatting (`formatBookingDay/Time/Zone/Slot`) and `isUpcoming` |
| `src/features/bookings/api.ts` | wire types; `listBookings` (window → `from`/`to`/`sort`), `getBooking` |
| `src/features/bookings/hooks.ts` | `useBookings`, `useBooking`, `useLeadBookings`; keys `['bookings', 'list' \| 'detail', …]` |
| `src/features/bookings/pages/BookingsPage.tsx` | table: when, who, sector/profession, method, status, reference; tabs Upcoming / Past / All; search by name/email/reference; the open drawer held in `?booking=<id>` |
| `src/features/bookings/components/{BookingFilters,BookingDrawer}.tsx` | filters; drawer with the appointment, the Calendly links (cancel/reschedule/join) and the answers grouped by section, with "not answered" marked |
| `src/features/bookings/routes.tsx` | `/bookings` |
| `src/app/router/index.tsx` | spread `bookingsRoutes` |
| `src/config/navigation.ts` | `Bookings` → `/bookings`, `CalendarOutlined`, between Forms and Inbox |
| `src/features/bookings/components/LeadBookingBlock.tsx` | the lead's own call, rendered inside the submission drawer |
| `src/features/forms/components/SubmissionDrawer.tsx` | "Discovery call" block when the lead has a booking: date/time, method, reference, qualification tags, answers link |

Staff API: `GET /api/v1/bookings` (`status`, `method`, `profession`, `from`, `to`, `lead_id`,
`search`, `sort`, `page`, `page_size`), `GET /api/v1/bookings/{booking_id}` — read-only, guarded by
`require_role(ADMIN, EDITOR, VIEWER)`.

The payload is shaped for the drawer, not just for the table. `BookingSummary` already carries the
derived `qualification` and the `location_fallback` flag, so a lead's page shows its call in one
request; `BookingDetail` adds `answer_labels`, `section_label` and `unanswered`, resolved on read
from `booking_form.json` (D5) instead of the CRM keeping its own copy of the wording. Delivered in
P4 — §12 records the files and the evidence.

---

## 11. Security and operations

- **Four middleware joints** for each new public POST: `CSRFProtectionMiddleware.PUBLIC_ENDPOINTS`
  (`libs/security/csrf.py`), `auth_limits` in `api_gateway/src/main.py`, the request-body cap, and
  the client-IP header order (`cf-connecting-ip` before `x-forwarded-for`, already correct in
  `public_routers._client_ip`).
- **reCAPTCHA v3 verified server side** for `/confirm` only. The site key already exists in
  `site.json`. `RECAPTCHA_SECRET_KEY` is production-blocking: without it in production `/confirm`
  answers `503 BOOKING_UNAVAILABLE` (fail closed), while development logs `recaptcha.disabled` and
  proceeds. The same secret is what lets the other two forms leave Formspree for CRM intake later.
- **The token is verified exactly once, by us.** A v3 token is single-use; we never hand it to
  Calendly or forward the submission anywhere that would spend it. The score and action are logged
  and kept in the booking's `raw_response`, never shown to the visitor.
- **Double-submit protection**: `idempotency_key` unique on `bookings`, plus a draft row lock, plus
  the `confirming` status guard. Calendly's `POST /invitees` is not idempotent, so this is the only
  thing standing between a double click and a double booking.
- **PII**: drafts hold name/email/phone/answers; expire them after 14 days (`expires_at`, swept on
  read and by a small periodic task). Client IP is stored only as the same salted hash intake uses.
- **Secrets**: `CALENDLY_API_TOKEN` only ever on the server. It never appears in HTML, JS or logs;
  log the event type and the Calendly error title, never the token or the raw response body. As of
  P0 the token sits in `backend/env.development`, **which is tracked** — move it to an untracked env
  file or the deployment's secret store, and rotate it before production: it carries
  `scheduled_events:write` and `webhooks:write` against the live calendar, so a leaked value books
  real meetings.
- **Observability**: log `booking.confirmed` / `booking.failed` with method, profession, and
  Calendly error title; a `booking.confirm.duration` metric; alert when `CALENDAR_UNAVAILABLE`
  exceeds 5% for 10 minutes.
- **Failure posture**: if anything in the booking service is unhealthy, `/book-a-call/` and the
  modal must degrade to the phone number + Calendly fallback link. The three hardcoded CTAs are
  replaced by one config value precisely so this degradation is a config flip, not a code change.

---

## 12. Phased delivery

### P0 — Foundations (no user-visible change) — **DONE (2026-12-10)**

Delivered:

- `CalendlyConfig` (PAT + single `event_type_uri` + location map) and `RecaptchaConfig`, composed on
  `Config`, with the `is_ready` / `is_configured` predicates and non-fatal validation warnings;
  `backend/env.development` and `backend/env.template` carry both blocks.
- `libs/integrations/calendly/` — async `httpx` client with typed errors
  (`CalendlyAuthError` / `NotFound` / `RateLimit` / `Unavailable` / `Validation` /
  `LocationKindError`), `location_for_method`, and the future-start clamp from §7.1.
- Migration `0010_bookings`, `libs/contracts/models/booking.py`, `migrations/env.py` registration,
  RLS, grants and both `set_updated_at` triggers.
- `FORM_KEYS += "booking_request"` and its two mirrors (`frontend/src/features/forms/types.ts`,
  `website/assets/js/forms.js::GA4_FORM_TYPES`).
- CSRF allowlist entries and the four exact-path rate limits in `api_gateway/src/main.py`
  (harmless before the routes exist).
- `scripts/calendly_probe.py`.

Evidence:

- `alembic upgrade head`: `0009_consent_personalization → 0010_bookings` applied; `alembic check`
  answers "No new upgrade operations detected" (model/migration parity).
- Catalog: three tables with RLS on, one `service_role` policy each, no `anon`/`authenticated`
  grants, 4/9/3 indexes, both update triggers — see §5.
- `python backend/scripts/calendly_probe.py` exits 0: `CALENDLY_EVENT_TYPE_URI` resolves to
  "30 Minute Discovery Call", its 30-minute duration agrees with config, it has no required
  booking-page questions, both conference kinds are configured, and 129 bookable slots were read
  over the next 14 days.
- `pytest backend/tests/unit`: **89 passed**, including 8 new tests in
  `backend/tests/unit/integrations/test_calendly_client.py` covering the future-start clamp, the
  31-day cap, slot filtering, `outbound_call` rejection and location omission. A
  `backend/tests/conftest.py` was added because `config.py` builds `DatabaseConfig` at import time —
  without it no test touching config could even be collected.
- Carry-over for P1: `outbound_call` is unusable (§7.3), so the phone method is served by
  `location_fallback` until an `inbound_call` kind is added in Calendly.

### P1 — Booking API — **DONE (2026-12-11)**

Delivered:

- `booking_form.json` (universal + A–J) and `booking.json` moved out of `website/data/` into
  `backend/services/booking/src/domain/`, because the backend image is built from the `backend/`
  context and can never see a sibling `website/`; `renderer.py` and `website/Dockerfile` follow.
- `questionnaire.py` (per-profession bank, `show_if` / `hide_if`, `exclusive` / `other`, single-select
  folded into one-element lists, stale-section pruning) and `qualification.py` (rule table → CRM
  tags and priority, defaulting to medium).
- Availability service (45 s cache, 31-day window, `503` + `Retry-After` on calendar failure, day
  membership check for the pre-book re-test), draft service (hashed token, merge-on-save so an
  omitted field is not an erased one), booking service, lead resolution.
- Public routes (`availability`, `drafts`, `draft`, `confirm`) and staff reads under
  `/api/v1/bookings` guarded by `require_role(ADMIN, EDITOR, VIEWER)`.
- `libs/security/recaptcha.py` (v3 siteverify; fail-closed `503` in production, log-and-continue in
  development), `http_status` / `headers` overrides on `HUPlatformException` so the API can answer
  `502` / `503` at all, and `normalise_phone` / `normalise_email` / `hash_client_ip` promoted to
  `libs/common/utils.py` with the submission service delegating to them.
- `scripts/booking_smoke.py` — the round trip below, scripted (`--confirm` books for real; without it
  only the diary is read and one draft written).

Evidence:

- `pytest backend/tests/unit`: **158 passed**, including the confirm orchestration, the location-kind
  `400` → single retry without `location` + `location_fallback`, and the questionnaire rules.
- `alembic check` reports no ORM drift against head `0010_bookings`; the smoke script's dry run read
  48 real slots and created then resumed a draft with 9 answers, booking nothing.
- The live round trip was then completed from the site (see P2's evidence): one booking, one lead,
  one submission, N answer rows, and a replay of the same key returns `200` without booking again.

### P2 — Website wizard — **DONE (2026-12-11)**

Delivered:

- **Rewired the wizard that already existed** rather than building the `_booking.html` +
  `booking.css` pair this section originally planned. The four-step `<dialog>` in
  `partials/_booking_modal.html` and its `website/assets/js/booking.js` were kept, because the site
  had shipped that modal long before this strategy was written; P2 replaced what the steps *read
  from* and *end in*, not the steps themselves.
- `/book-a-call/` page (`website/pages/book-a-call.html`) with `seo.json` entry (`noindex,follow`,
  `sitemap: false`, BreadcrumbList) and the `site.json` `booking` block (`url` + `thanks`). The
  dialog opens itself on that page (`data-booking-autoopen`) and lists via phone/`<noscript>`
  fallback without JavaScript.
- `booking.js`: slots now come from `GET /public/booking/availability` (31-day windows, 50 s client
  cache, UTC instants bucketed into London dates, months fetched on demand) instead of being
  invented from office hours. Drafts autosave to `/public/booking/drafts` and resume from
  `localStorage['sial_booking_draft']` via `GET /public/booking/draft`; the final press posts
  `consent: true` and a reCAPTCHA v3 token to `/public/booking/confirm`. Telephone is required only
  when the visitor picks a phone call, and every failure (`CALENDAR_UNAVAILABLE`,
  `SLOT_UNAVAILABLE`, `BOOKING_UNCERTAIN`, `DRAFT_EXPIRED`) renders the phone number, the external
  calendar and a retry instead of a dead end.
- Modal markup: `data-booking-{fallback,thanks,source,api,site-key,phone,phone-display,autoopen}`,
  the telephone field with its conditional hint, an inline `[data-booking-error]` line, and the
  consent fine print above the final button.
- **60 of the 73** `{{ site.calendly }}` CTAs repointed to `{{ site.booking.url }}` across 39 files
  (36 pages, `partials/_header.html` ×3, `blog/index.html`, `blog/post.html`). The two remaining
  references are deliberate: the dialog's `data-booking-fallback` and the `<noscript>` link.
- `_booking_confirm_limit` and the CORS origin `http://localhost:8090` (the `build_site.py --serve`
  preview loop) are the only gateway/config changes P2 needed, plus one fix found while testing: the
  gateway now runs an error-envelope middleware *inside* `CORSMiddleware`, because an unhandled 500
  previously returned without `Access-Control-Allow-Origin` and the browser reported it as a CORS
  failure instead of the crash it was.

Evidence:

- `python backend/scripts/build_site.py --check`: **46 pages** (45 + `book-a-call`), **0 lint
  problems**; full build emits 78 pages / 155 files; `node --check website/assets/js/booking.js`
  clean; `pytest backend/tests` **158 passed**.
- Rendered `/book-a-call/index.html` carries `noindex,follow`, the real API base, the live site key
  and the Calendly fallback; the built `sectors`, `contact` and header CTAs all point at
  `/book-a-call/`; `grep site\.calendly` over templates and pages returns only the two intentional
  fallbacks.
- End-to-end on the local stack (`localhost:3000` site → `localhost:8000` API): live slots from the
  real diary, draft autosave/resume, telephone enforcement, questions step, then a completed booking
  — Calendly invitee created, confirmation email received, redirect to
  `/onlineMeeting-thank-you/`.

Carry-overs for P4/P5:

- The **phone** method still books via `location_fallback` because `CALENDLY_LOCATION_PHONE` is
  empty (no `inbound_call` kind on the event type); the strategy's §7.3 note stands.
- reCAPTCHA v3 cannot be minted on `localhost`, so local testing needs
  `RECAPTCHA_SECRET_KEY` blanked (dev logs `recaptcha.disabled`); production keeps it.
- `website/dist` must be rebuilt **without** `SITE_API_BASE_URL` before deploying, or the static site
  posts to the local API host.

### P3 — Resume, quote seam, escape hatch — **PARKED (blocked on the calculator page)**

Parked deliberately: the only unbuilt part is the **quote seam**, whose contract (§9.3) returns a
visitor from the calculator page to the wizard with profession, services and a `quote_reference`
already filled in. There is no calculator page yet, so the seam has nothing to return from and
`quote.enabled` stays `false` in both `booking_form.json` and `site.json`.

The rest of this phase shipped inside P2 and is therefore done, not parked:

- Draft resume on mount — `localStorage['sial_booking_draft']` → `GET /public/booking/draft`,
  restoring profession, contact, method, timeline and answers.
- The `[data-booking-open]` dialog variant is the only entry point now; every CTA on the site opens
  the same wizard in place instead of leaving for Calendly.
- The close prompt on the questions step plus `skip_questions` ("book without answering" →
  `questions_skipped=true`, zero answer rows).

- **Done when (remaining):** a quote detour returns to the wizard with everything prefilled and the
  booking stored against its `quote_reference`. Revisit once §16's calculator exists.

### P4 — CRM surface — **DONE (2026-12-11)**

Delivered:

- `features/bookings`, in the shape `features/forms` already had: `types.ts`, `catalog.ts` (method,
  status and sector wording, the 24 profession labels, qualification tags), `api.ts` (the wire types
  and their camelCase mapping), `hooks.ts` (`['bookings', 'list' \| 'detail', …]`, `useBookings` /
  `useBooking` / `useLeadBookings`), `pages/BookingsPage.tsx`,
  `components/{BookingFilters,BookingDrawer}.tsx` and `routes.tsx`.
- `/bookings` spread into `app/router/index.tsx` and **Bookings** in `config/navigation.ts`
  (`CalendarOutlined`, between Forms and Inbox). The route inherits the app's authenticated shell and
  the endpoints stay guarded by `require_role(ADMIN, EDITOR, VIEWER)` — an appointment is contact
  data, so every staff role that may read a submission may read a booking.
- Upcoming / Past / All are windows on the one list endpoint, not three queries: `from=now&sort=asc`,
  `to=now&sort=desc`, and `sort=desc`. "Now" is read client-side, so a tab left open still answers
  the window it was opened with. Search (reference, email or full name, through the list endpoint's
  `search`), method, profession and status live on `BookingFilters`, and every change returns to
  page 1.
- The drawer is addressed by `?booking=<id>` rather than component state, so the same URL opens the
  same appointment from the table, from a pasted link, or from a lead.
- `SubmissionDrawer` gains a **Discovery call** block (`LeadBookingBlock`) between the pipeline
  controls and the "General" section: the lead's call in UK time (the next one, or the most recent
  when every call has passed), status, method and reference, qualification tags, the
  location-fallback warning, and a link to `/bookings?booking=<id>`. A lead without a booking renders
  nothing, and the block reads the list projection — one request, no detail hop.
- Two read-only additions to P1's staff endpoints, because the CRM must not keep its own copy of the
  questionnaire (D5):
  - `BookingAnswer` now carries `answer_labels` and `section_label`, and `BookingDetail` carries
    `unanswered`, all resolved on read by `_answer_evidence()` via `questions_for()` and the new
    `questionnaire.section_labels()`. The drawer shows the wording the visitor read, names the
    questions that were put and left blank, and never reports a section-replaced universal question
    as skipped. A profession retired from the catalogue logs `booking.detail.unknown_profession` and
    falls back to the stored slug rather than failing the read.
  - `qualification` and `location_fallback` were promoted from the detail onto `BookingSummary`, so a
    lead's block can show triage tags and the phone-call warning without a second request per lead.
- Four status keys (`booked`, `cancelled`, `rescheduled`, `failed`) added to the shared `StatusTag`,
  and `features/bookings/dates.ts` pins every rendered instant to `Europe/London` with the GMT/BST
  label the visitor saw.

Evidence:

- `npx tsc -b --force` and `npm run build` exit 0 (tsc + vite, `BookingsPage` emitted as its own
  12.7 kB chunk); `npx eslint` over the new slice plus `SubmissionDrawer.tsx`, `StatusTag.tsx`,
  `navigation.ts`, `router/index.tsx` and `endpoints.ts` reports nothing.
- `pytest backend/tests/unit`: **164 passed**, including `test_answer_evidence.py` — option labels,
  section headings, section pruning on a practice booking, a retired profession, and a
  projection/model parity test that fails if `_summary()` and `BookingSummary` disagree in either
  direction. That last one matters because the router answers with `BookingDetail(**detail)` and
  pydantic ignores unknown keys, so a plain parse would not notice a selected-but-undeclared column.
- The build reports the antd vendor chunk (1.33 MB) above the configured 1.2 MB warning limit — a
  pre-existing size warning, not an error, and nothing this phase set out to change.
- **Done when** holds: the Upcoming tab opens on the next calls, a row opens the drawer, the answers
  are grouped by section with blanks marked, and Join / Reschedule / Cancel are links taken from the
  booking's own Calendly handles.

Carry-overs for P5:

- The drawer is read-only: cancelling and rescheduling still leave for the Calendly URLs it shows.
  Doing either in-product needs the `POST /scheduled_events/{uuid}/cancellation` work listed below.
- A cancellation made in Calendly appears when the row is next read, not before; the webhooks are
  what close that gap.

### P5 — Hardening (post-launch)
- Calendly webhooks (`invitee.created` / `invitee.canceled`) with signature verification, to
  reconcile staff-created bookings and cancellations.
- CRM-side cancel/reschedule via `POST /scheduled_events/{uuid}/cancellation`.
- Notification email/queue on `booking.confirmed` through the existing publisher + notification
  worker (never inline in the request).
- Draft-expiry sweep, reporting on conversion by profession, quote-to-booking attribution.

### P6 — Get a Quote page (deferred, separate schedule)
- The whole of §16. One config flip (`booking_form.json → quote.enabled = true` plus
  `site.json → quote.enabled = true`) switches the wizard's "Get my quote" button and the U5/U6
  support copy on; that flip is the last step of Q2, never an early one.
- **Done when:** a visitor can price a job without giving a name, then book the call in one click
  with profession and services already in the wizard.

---

## 13. Test plan

Unit (`backend/tests/unit/services/booking/`):
- `test_calendly_client.py` (P0, **written** — `backend/tests/unit/integrations/`) — the
  future-start clamp, the 31-day cap, availability filtering (`status`, `invitees_count`, dedupe),
  `Z` formatting without microseconds, `outbound_call` rejected, and `location` omitted when the
  method is unmapped.
- `test_questionnaire_validation.py` — required, allowlist, exclusive options, other-text,
  `show_if`, max_items, section pruning on profession change.
- `test_qualification.py` — every rule, and that priority never lowers an existing high.
- `test_lead_resolution.py` — email match, phone match, spam excluded, no-match creates exactly
  one submission + one lead.
- `test_availability_cache.py` — 31-day guard, TTL, upstream failure → 503.
- `test_booking_service.py` — idempotent replay, slot lost → 409, uncertain → 502 + `confirming`,
  answers snapshot rows written, `skip_questions` path, and the location-kind `400` → single retry
  without `location` + `location_fallback = true`.
- `test_answer_evidence.py` (P4, **written**) — the staff drawer's labelling: option labels, section
  headings, section pruning on a practice booking, a profession retired from the catalogue, and a
  projection/model parity check (`_summary()` ↔ `BookingSummary`) that fails if a selected column and
  a declared field ever disagree.

Frontend (`frontend/`): there is no test runner in the CRM, so the gates are `npx tsc -b --force`,
`npm run build` and `npx eslint` over the touched slice — type-level correctness plus the manual pass
below. `npm run format:check` is not a gate: the checkout mixes CRLF and LF files and prettier's
`endOfLine` default disagrees with the majority of them.

Manual matrix (content.md §12), for each of the 11 professions plus "Other":
step navigation, back/forward state, single/multi/other/conditional fields, required-field
errors, method switch keeping the same slots but changing the stated location, mobile layout,
close prompt at every step, resume after reload, quote detour and return, and a real end-to-end
booking that appears in Calendly, in `/bookings` and on the lead.

Non-regression: existing contact/enquiry forms still post, `build_site.py --check` is clean, and
`/book-a-call/` is absent from `sitemap.xml` while `noindex` is expected.

---

## 14. Answered, and what is still open

| Question | Answer | Effect on the plan |
| --- | --- | --- |
| Calendly credentials | Personal Access Token in hand | `CALENDLY_API_TOKEN` only; no OAuth, no refresh job (D3) |
| Event types | **One** 30-minute discovery call, Zoom + Teams connected, no booking questions | Single `event_type_uri`, method → `location`; availability loses its `method` parameter (D4, §6.1, §7.3) |
| Quote page | Not built yet; will be a static page that computes a fee from selected options | `/get-a-quote/` on the same origin, seeded through `localStorage`; the full contract is written in §9.3 (D11) |
| reCAPTCHA | Secret moves to our server when booking goes live and leads post to the CRM instead of Formspree | Enforced in production, degraded in development, fail-closed in production when absent (D10, §11) |
| Phone location | **Answered by the probe (P0):** the event type exposes `outbound_call` — Calendly dials the invitee — and no `inbound_call` or `custom` | `location_for_method` returns `None` for it, so phone bookings are created with the event type's default location plus `location_fallback = true`; `CALENDLY_LOCATION_PHONE` stays blank. Adding an `inbound_call` kind in Calendly later is a config change, not a code change (§7.3) |

Still open, none of them blocking P1:

1. **Abandoned drafts** — left as drafts (D7) unless you want those with contact details promoted to
   leads after 24 h.
2. **Retention** — 14 days for an unanswered draft is the current default; say so if your privacy
   policy implies otherwise.
3. **Quote page timing** — §9.3 is the handoff contract, §16 is the deferred build plan. The seam
   stays behind `quote.enabled=false` until the calculator exists.
4. **When the reCAPTCHA secret lands** — `RECAPTCHA_SECRET_KEY` is still empty in
   `backend/env.development`. Development logs `recaptcha.disabled` and continues, so P1 can be
   built and tested without it, but production `/confirm` answers `503 BOOKING_UNAVAILABLE` until it
   is set. Sequence it deliberately, before the first real booking.
5. **Calendly PAT handling** — the token currently sits in the tracked `backend/env.development`.
   Move it to an untracked env file or the deployment's secret store and rotate it before production
   (§11).

---

## 15. Definition of done

- A prospect can go from any "Discuss your query" button to a confirmed Calendly appointment
  without leaving the site, on mobile and desktop.
- The appointment exists in Calendly **and** in `bookings`, with the cancel/reschedule/join links
  and the location actually used (`location_kind`, `location_fallback`).
- The lead exists once — created if new, updated if known by email or phone — with the profession,
  sector and every applicable answer stored as rows in `booking_question_answers`.
- Closing the modal never loses work, and never blocks a booking that the visitor wants to make.
- "Get my quote" and back resumes the same draft at the same step.
- Staff can see the call and the answers in the CRM (**P4**): the diary is `/bookings`, the answers
  are read in the drawer, and the lead carries a link to its own call.
- With `CALENDLY_ENABLED=false` the site still works: phone number and Calendly fallback, no
  broken calendar.

---

## 16. Deferred build — the Get a Quote page (`/get-a-quote/`)

Status: **not built, not scheduled.** This section exists so the page can be written later — by you,
by me, or by somebody who has not read anything above — without either side breaking. Booking ships
first (P0–P5); nothing here is a prerequisite for it.

The six-step wizard, the Calendly integration, the draft API and the CRM surface are unchanged by
this section. Only two things cross the boundary, and both are already fixed in §9.3.

### 16.1 The only two couplings

| Coupling | Direction | Fixed by |
| --- | --- | --- |
| `sial_quote_seed` in `localStorage` — `{version, profession, sector, services[], quote_reference?, estimate?, saved_at}`, **no PII** | wizard → calculator (prefill), calculator → wizard (reference and totals) | §9.3, D11 |
| `<button data-booking-open="resume">Book a call to confirm</button>` | calculator renders it; `booking.js` (loaded on that page by the `scripts` block added in P2) mounts the `<dialog>` and resumes at step 5 | §9.3, D8 |

If either changes, §9.3 changes with it. Everything inside the page is free.

### 16.2 Files

| File | Change |
| --- | --- |
| `website/pages/get-a-quote.html` | page shell: hero + `{% include "partials/_quote.html" %}` |
| `backend/libs/sitebuild/templates/partials/_quote.html` | calculator markup + baked config `<script type="application/json" id="quote-config">` (same trick as the booking config, so step 1 renders with no network call) |
| `website/data/pricing.json` | the fee data — content, not code (§16.3) |
| `website/assets/js/quote.js` | new, vanilla, ~400–600 lines |
| `website/assets/css/quote.css` | new, built on the existing `styles.css` tokens |
| `website/data/seo.json` | new `get-a-quote` entry — `noindex,follow`, `sitemap: false` until the fees are approved (§16.7) |
| `website/data/site.json` | `"quote": {"enabled": true, "url": "/get-a-quote/"}` |
| `backend/libs/sitebuild/renderer.py` | load and expose `pricing.json` the same way `booking_form.json` is exposed |

The deployment switch is a **config flip, not code**: `booking_form.json → quote.enabled = true`
(plus the same in `site.json`) makes the wizard's "Get my quote" button, the U5 supporting text and
the U6 conditional paragraph appear. Flip it as the last step of Q2, once the page genuinely works.

### 16.3 `website/data/pricing.json` — the one file that needs your numbers

Values below are **placeholders**, shaped so the page can be built and reviewed before the real fee
schedule exists. The reason it is a range and not a number: we cannot price a practice without a
human, and a single figure becomes a promise you have to honour.

```json
{
  "version": 1,
  "currency": "GBP",
  "vat": { "registered": true, "rate": 0.2, "prices_are": "ex_vat" },
  "updated": "2026-12-09",
  "services": [
    { "id": "annual-accounts", "label": "Annual accounts and tax return",
      "professions": ["gp-partner", "salaried-gp"],
      "unit": "year", "from": 900, "to": 1400,
      "includes": ["Statutory accounts", "Corporation tax return", "Year-end review"],
      "excludes": ["Bookkeeping", "VAT returns"] }
  ],
  "modifiers": [
    { "id": "vat-registered", "label": "VAT registered", "adds": 300 },
    { "id": "limited-company", "label": "Limited company", "adds": 250 }
  ],
  "notes": {
    "estimate": "This is an estimate based on the services you selected, not a fixed quote.",
    "confirmed": "Fees are confirmed in writing after we have reviewed your circumstances."
  }
}
```

Rules the implementation must hold:

- **Service ids are the ids the questionnaire already uses** (A3…J3 / `services_required`), so a quote
  and a booking describe the same thing and `services_required` can be pre-ticked from a quote.
- **Ranges only**, always with `unit` (`year` | `one-off` | `month`) and the VAT basis. The page says
  "from £X to £Y + VAT per year" and labels it an estimate.
- **`includes` / `excludes` on every service.** The exclusions are what make the estimate defensible
  when the call happens.
- **Modifiers are structural, never monetary** — VAT registered, limited company, number of
  properties, number of NHS pension schemes. content.md §2 forbids asking income or turnover, and a
  "what is your turnover" slider would be the same question wearing a hat.
- **`version` is mandatory** and is copied into the seed, so a later price change cannot silently
  reinterpret an estimate somebody is discussing on a call.
- A service with no `from`/`to` ("POA") renders as "price on application" and adds nothing to the
  total rather than adding zero — the two look different to a visitor.

### 16.4 Behaviour

1. **Profession** — the same 11 options + "Other" from the baked config (single source, D5),
   preselected from the seed when present.
2. **Services** — multi-select cards, the profession's own service set, preselected from the seed.
3. **Modifiers** — optional checkboxes.
4. **Estimate** — itemised table (service, unit, from–to), subtotal range, modifiers, VAT line,
   total range, an includes/excludes breakdown, the `notes` copy, then two actions:
   **Book a call to confirm** (§9.3 step 3) and — only if §16.6 option B is built — **Email me this
   estimate**.

Cross-cutting:

- Recalculates on every change; no reload, no network call, no state in the URL.
- `aria-live="polite"` on the total; table semantics preserved; 44 px targets; reduced motion
  respected.
- Seed absent, cleared, or from an older `version` → starts at step 1 silently. Never an error, never
  a redirect back to booking, never an empty total shown as £0.
- The page is useful with JS disabled in the sense that it must not look broken: a `<noscript>`
  panel lists the service headings and offers the phone number and `/contact/`.
- No personal data is collected here at all — that is the point of the design.

### 16.5 The seed, exactly

```js
const SEED_KEY  = 'sial_quote_seed';          // must equal booking_form.json → quote.seed_key
const TOKEN_KEY = 'sial_booking_draft';       // written by the wizard, read by booking.js — never here

function readSeed() {
  try {
    const seed = JSON.parse(localStorage.getItem(SEED_KEY) || 'null');
    return seed && seed.version === PRICING.version ? seed : null;   // stale price basis → ignore
  } catch { return null; }                                          // private mode, no crash
}
```

On **Book a call to confirm**:

```js
const seed = {
  ...readSeed(),
  version: PRICING.version,       // the price basis this estimate was calculated against (§16.3)
  saved_at: new Date().toISOString(),
  profession, services: selectedServiceIds,
  estimate: { from: 2400, to: 3100, currency: 'GBP', vat: 'ex_vat' },
  quote_reference: REF        // null under §16.6 option A
};
localStorage.setItem(SEED_KEY, JSON.stringify(seed));
// booking.js then mounts the dialog and folds the seed into its next draft autosave
```

On mount, `booking.js` maps a seed onto answers so the wizard opens showing the quote state:
`pricing_review_status = yes-received-quote` when a reference exists, `yes-reviewed-pricing` when only
an estimate was seen, and `services_required` pre-ticked from `services` (ignoring ids the profession
does not offer). The wizard remains the **single writer** of the draft; the calculator never talks to
the draft API.

Never: the seed in a query string; answers in the seed; the draft token in the seed.

### 16.6 Persistence — the decision to make when we get there

| | **A — client-only** (recommended first) | **B — persisted quote** |
| --- | --- | --- |
| Reference | none; `quote_reference` stays null | `SIAL-Q-261215-K7QP2M`, issued by the server |
| Retrieve it later | only in the same browser | any device; staff can look it up |
| Email the estimate | no | yes |
| New backend | none | migration `0011_quotes`, `POST /api/v1/public/quotes` (+ the four middleware joints, reCAPTCHA, retention, `quotes(id, ref unique, profession, services text[], estimate jsonb, version, created_at, expires_at, lead_id null)`) |
| Quote→booking conversion reporting | manual | queryable |

**Recommendation: ship A, build B only when you want §8 Journey 1 to actually work** — "the prospect
has already obtained a quote, retrieve their existing quote reference" cannot be honoured across
devices or sessions without a server row. Under A the provision is honest: the seed carries the
services and the estimate, so the call still starts informed; nothing is stored on our side beyond
the draft that already exists, which keeps content.md §10 satisfied by construction.

### 16.7 SEO, legal, tracking

- Until you approve the fee data: `noindex,follow`, `sitemap: false` — the same posture as
  `/book-a-call/`.
- Then: index it, add it to the sitemap, and give it an FAQ block whose answers appear **verbatim**
  in the rendered page (the repo's FAQPage parity rule). No schema claims a price, and no
  `Offer`/`priceRange` markup ships while the figures are ranges.
- Copy rules: "estimate based on the services you selected"; "fees depend on the complexity of your
  affairs and are confirmed in writing"; the VAT statement; never the word "quote" as a noun
  without "estimate" beside it.
- Analytics, consent-gated through the existing helper: `sial_quote_generated` on first estimate
  render, `sial_quote_handoff` when the booking modal opens. Send `{profession, service_count}` —
  never the fee values.

### 16.8 Phases

- **Q0 — Data and page shell.** `pricing.json` from you, renderer lift, page + SEO (`noindex`).
  *Done when:* all 11 professions render their service list and `build_site.py --check` is clean.
- **Q1 — Calculator.** Selection, itemised estimate, VAT, includes/excludes, disclaimers, mobile.
  *Done when:* every service × modifier combination renders a sensible range, and a browser with
  `localStorage` blocked still quotes.
- **Q2 — Handoff.** Seed read/write, `data-booking-open` resume at step 5, then flip
  `quote.enabled` in both config files. *Done when:* a quote → booking → confirm round trip lands on
  a lead whose answers carry the services and the estimate.
- **Q3 — Option B.** Quote persistence, email, conversion reporting. Only if wanted.

### 16.9 Tests

- Node harness over `quote.js` (the same pattern used for the forms helper): seed round-trip, version
  mismatch ignored, unknown profession → clean start, modifier maths, VAT display, POA services not
  contributing to the total.
- Manual: 11 professions × 3 modifiers; private-mode storage blocked; deep link with no seed; seed
  from an older version; quote → booking lands at step 5 with services ticked and the review table
  showing the estimate; and `/book-a-call/` with `quote.enabled=true` shows the U5 text and button.
- Non-regression: `build_site.py --check` clean, `/get-a-quote/` absent from the sitemap while
  `noindex` is expected, and the booking flow behaves identically whether or not the visitor came
  through the quote page.

### 16.10 Definition of done

- A visitor can price a job without giving us a name, then book the call in one click with their
  profession and services already in the wizard.
- No figure is presented as a quote; every one is a range with a stated basis and its exclusions.
- The booking flow behaves identically whether the visitor arrived from the quote page or from a
  sector page.
