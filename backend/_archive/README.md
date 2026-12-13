# Legacy archive — Hajj & Umrah / solar-CRM backend

These files were moved out of the active backend on **2026-11-17** so the backend
reflects only the SIAL Accountants website. **Relative paths are preserved**, so
any item can be restored by moving it back:

```powershell
Move-Item backend\_archive\legacy_hajj_umrah_solar\<path> backend\<path>
```

Nothing here is imported by the running application. The repository had no git
history at the time of the move, so this folder is the only rollback path —
**do not delete it** until the new domains are live and verified.

## Why these were removed

The backend was built for a multi-tenant Hajj & Umrah booking / solar-sales CRM
(leads, WhatsApp, Facebook lead ads, inbox, product catalogue, invoices,
quotations, travel chatbot). The SIAL Accountants website needs a much smaller
surface: auth, users and the website domains (CMS, forms, pricing, site
analytics, consent, marketing, chatbot context).

## What was moved

### Services (13)
`analytics` (sales/lead reports), `branches`, `channels`, `chatbot`,
`chatbot_testing`, `contacts` (leads), `documents`, `facebook` (lead ads),
`inbox`, `notes`, `products` (solar catalogue), `settings`, `whatsapp`.

> `services/chatbot` is archived **intact**. Its travel domain packs
> (`domains/flights|hotels|umrah|visas`) are legacy, but `src/core/`
> (orchestrator, RAG, guardrails, memory, workflow, tools) is the reusable
> engine for the new `chatbot_context` domain — restore selectively in Phase 8
> instead of rewriting it.

### API gateway
`routes/{analytics,branches,channels,chatbot_proxy,chatbot_testing,contacts,documents,facebook_leads,inbox,notes,platform,products,realtime,settings,whatsapp,whatsapp_proxy}.py`
and `services/platform_service.py` (Super Admin tenant console).

### Shared libs — domain-specific modules only
- `strix/` — study-visa / travel sales playbooks
- `contracts/models/{lead,package_catalog,inbox,whatsAppChat,whatsAppMessage}.py`,
  `contracts/healthcare_vertical.py`
- `cache/{lead_cache,lead_cache_keys}.py`
- `db/repositories/` — "module6" knowledge/governance repositories
- `db/{drop_invoice_enum,example_usage}.py`
- `common/{transport_route_codes,pakistan_cities,city_normalization,lead_scoring,follow_up_time}.py`

### Database migrations (52 revision files)
`libs/db/migrations/versions/*.py` (22 revisions, single head `c5d6e7f8g9h0`) and
`libs/db/migrations/pending_versions/*.py` (30 files, 13 heads, 13 dangling
`down_revision` parents — this chain was never applicable).

The live database still holds those tables. A single baseline revision is
generated in Phase 0.3 and `alembic stamp`ed to the current DB; the old history
stays here for reference only.

### Scripts, workers, docs, logs
`scripts/dev/seed_platform_admin.*`, `scripts/prod/update_subscription.py`,
`scripts/{debug_gcp_files,setup_gcp_cors}.py`, `scripts/audit_strixsol_output.txt`,
`worker_services/booking_worker`, `docs/WHATSAPP_GUPSHUP_VERTEX_INTEGRATION.md`,
`libs/db/logs/`, `logs/`.

### Second pass — venv / GCP-era tooling

Moved once the local runtime was settled on Docker Desktop (no host venv, no GCP):

- `scripts/dev/*.ps1` (`run_server`, `setup`, `run_migration`, `run_notification_worker`)
  and `scripts/prod/*.sh` (`run_server`, `setup`, `run_migration`) — all activate
  `backend/venv` and hardcode `D:\Projects\HU-Portal`; the container image and
  `docker compose` replace them.
- `scripts/{check_file_exists,verify_cors_status}.py` — GCS bucket diagnostics
  (`MEDIA_GCP_*`); media now lives in Supabase Storage.
  `scripts/ensure_supabase_bucket_mime_types.py` — widened the bucket whitelist for
  WhatsApp/Gupshup chat attachments; that channel is gone.
- `requirements/` (`base.txt`, `dev.txt`) — duplicate of `requirements.txt` /
  `requirements-dev.txt`; the Dockerfile installs `/app/backend/requirements.txt` only.
- `media/` (static/, uploads/) — `.gitkeep` placeholders only. `main.py` recreates
  `backend/media` at startup whenever `MEDIA_STORAGE_BACKEND=local`; production uses
  Supabase Storage.
- `infra/setup_load_balancer.ps1` — GCP Cloud Run + HTTPS load balancer for
  `hu-portal-481210` / `app.aainfotec.com`.
- `docs/media_bucket.md` (GCS runbook for "Haulers Track") and `docs/security_review.md`
  (review of the archived SaaS surface — its still-binding rules live in
  `docs/must_follow_rules.md`).

### Third pass — de-tenancy (one company, no email)

The backend serves a single company, so every tenant concept and the whole
email verification/reset flow were dropped. Scope decisions locked with the client:

- **Fresh schema in a new database** — `0001_baseline` is generated from the new
  Supabase project; no legacy Hajj tables are carried over.
- **Admin-created accounts only** — no public signup. The first ADMIN is seeded by a
  CLI script, staff accounts are created from the admin panel.
- **No email at all** — no SMTP, no verification or reset tokens. An admin sets a
  password (`POST /api/v1/users/{id}/password`) and staff change their own
  (`POST /api/v1/auth/change-password`).

Moved here:

- `libs/contracts/models/tenant.py`, `libs/db/tenant_context.py`,
  `libs/auth/{rls_middleware,data_access,visibility,service_auth}.py`,
  `libs/events/tenant_events.py` — tenant scoping, RLS session variables and the
  internal service tokens that carried `tenant_id`.
- `libs/common/email_service.py`, `docs/EMAIL_SETUP.md`, `docs/must_follow_rules.md` —
  email delivery plus its runbooks (the rules doc is referenced from
  `.cursor/rules/backend.mdc` by its archived path).
- `libs/common/{audit_log,secrets_crypto,media_handler}.py` — imported by nothing once
  the tenant/settings services were archived.

Rewritten in place rather than routed around:

- `libs/contracts/models/user.py` — `User` + `UserRole` (ADMIN/EDITOR/VIEWER) and
  `UserStatus`, replacing `Tenant` / platform-tenant users.
- `libs/auth/{jwt_handler,permissions}.py` — payload is `{user_id, email, role}`;
  `require_role` / `require_admin` / `require_editor` guard the routes.
- `libs/db/connection.py` — no `tenant_id` parameters, no `set_config` calls.
- `libs/common/{config,logging,exceptions,utils}.py` — RLS/tenant settings, tenant log
  fields, `Tenant*` exceptions, `EmailConfig` and the Hajj/booking helpers removed.
- `api_gateway/src/services/auth_service.py`, `api_gateway/src/routes/auth.py`,
  `services/users/` — login / refresh / logout / me / change-password plus admin user
  CRUD; the last active ADMIN can be neither demoted nor deactivated.
- `libs/governance/lifecycle.py` — kept as the CMS publishing state machine
  (DRAFT → VALIDATED → PUBLISHED → ACTIVE → ARCHIVED).

### Fourth pass — baseline schema, seed CLI, dead config

- `libs/db/migrations/versions/0001_baseline.py` — first revision: `userrole` enum,
  `users` table (uuid PK, `timestamptz` timestamps, unique lower-cased email,
  `(role, status)` index) and the shared `set_updated_at()` trigger. Verified with
  `alembic history` → `<base> -> 0001_baseline (head)`.
- `scripts/seed_admin.py` — creates or resets the first ADMIN from
  `--email/--password` or `ADMIN_EMAIL/ADMIN_PASSWORD` (prompts otherwise), never
  prints the password, and needs no SMTP.
- `libs/contracts/models/base.py` — `BaseModel` now declares the same server
  defaults as the migration (`gen_random_uuid()`, `now()`, `timestamptz`), so the
  raw-SQL inserts and Alembic cannot drift.
- `libs/common/config.py` (1212 → 774 lines) — dropped `LeadCacheConfig`,
  `ShopifyConfig`, the platform/Groq/Gemini/Vertex LLM configs, the
  CommerceBot/Strix RAG configs, the commented `ExternalAPIConfig`,
  `get_service_config()` / `get_api_gateway_config()` (flights/hotels/visas/
  ziyarats/packages/leads) and the travel fields on `MicroserviceConfig`
  (`whatsapp_url`, `chatbot_url`, `public_gateway_base_url`,
  `bookings_service_url`, `package_url`).
- Rate limiting — `auth_signin_limit` / `auth_signup_limit` became
  `auth_login_limit`, and `main.py` plus `libs/security/rate_limit.py` now throttle
  `/auth/login`, `/auth/refresh` and `/auth/change-password` (they still pointed at
  the retired `/signin` and `/signup` paths).
- `SecurityConfig` / `ObservabilityConfig` / `ApplicationConfig` moved to
  `model_config = SettingsConfigDict(...)`; the dead `app_name` / `app_description` /
  `app_version` fields went away (FastAPI metadata is hardcoded in `main.py`).
- `env.template` (354 → 133 lines) — rewritten around the variables the code reads.
  The Strix/CommerceBot/WhatsApp/Railway blocks and the hardcoded Supabase
  password, service-role JWT and Mailtrap SMTP credentials are gone.
- `venv/` (22 MB) and the duplicate declarative base `libs/db/base.py` moved here.
- `libs/security/csrf.py` — `PUBLIC_ENDPOINTS` no longer lists the retired
  `/auth/signin`, `/auth/signup` or the Shopify/WhatsApp/Facebook/chat webhooks;
  only `/auth/login`, `/auth/refresh` and the docs/health paths stay public.
- `api_gateway/src/main.py` — the trusted-host helper is now
  `_trusted_hosts_with_railway_probe` (Railway probes/domains only); the
  `WHATSAPP_WEBHOOK_URL` / `FACEBOOK_LEADS_WEBHOOK_URL` host injection and the
  Gupshup/ngrok wording are gone. `services/users/src/main.py` describes staff
  account management instead of the Hajj & Umrah platform.

## What was kept (and why)

| Kept | Reason |
|---|---|
| `api_gateway/src/main.py`, `routes/{health,auth,users}.py` | Public API surface; only these routers are mounted |
| `api_gateway/src/services/auth_service.py` | Login / refresh / profile / change-password; owns the transaction |
| `services/users/` | Admin user management (ADMIN/EDITOR/VIEWER, admin-set passwords) |
| `libs/{auth,security,events,governance,observability}` | Reused infrastructure, now tenant-free |
| `libs/common/{config,exceptions,logging,phone_formatter,utils}` | Reused infrastructure; `EmailConfig` deleted |
| `libs/db/{connection,session,base,migration_graph,alembic.ini,migrations/}` | Reused DB stack; `env.py` registers `User` only |
| `libs/contracts/models/{base,user,mixins}.py`, `libs/contracts/schemas/base.py` | Current User ORM plus the shared DTO base |
| `libs/{integrations,fx,cache}/` | Placeholders kept for the new Google/Meta/GHL adapters |
| `worker_services/notification_worker` | Kept for the delivery outbox (`uvicorn backend.worker_services.notification_worker.main:app --port 8001`) |
| `scripts/test_db_connection.py` | Stdlib-only DB reachability probe (`--minimal`) used before `alembic stamp` |
| `.cursor/rules/backend.mdc` | Still-binding architecture/security rules; the legacy rules doc reference now points at its archived path |

## Known follow-ups created by this move

1. `libs/events/consumer.py`, `libs/observability/{logging_config,metrics,tracing}.py` are still 0 bytes.
2. The website domains (`cms`, `forms`, `pricing`, `analytics`, `consent`, `marketing`,
   `chatbot_context`) are not implemented yet; each one adds its models to
   `libs/db/migrations/env.py` and gets its own revision on top of `0001_baseline`.
3. `api_gateway/src/routes/health.py` is the only router besides auth/users — extend it
   with DB/Redis readiness checks once the domains land.
