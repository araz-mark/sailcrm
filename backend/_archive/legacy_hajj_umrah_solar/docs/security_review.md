# Security Review - Multi-Tenant SaaS

This document captures security findings identified in the backend codebase, grouped by severity with precise file locations.

## Critical

### 1) Real credentials committed in template env file
- **Issue:** Sensitive credentials and keys are present in a tracked template file.
- **Risk:** Immediate secret exposure and environment compromise if leaked/reused.
- **Locations:**
  - `backend/env.template` (database credentials, service key, JWT token, Shopify secrets, SMTP password, token encryption key)

### 2) ~~Service token allows full tenant/user impersonation~~ ✅ RESOLVED
- **Issue:** Internal service bypass trusts a static token and allows caller-provided `X-User-ID` / `X-Tenant-ID`, returning elevated admin context.
- **Risk:** Any actor with this token can impersonate any user/tenant with admin privileges.
- **Resolution:**
  - Bypass block removed from `backend/libs/auth/permissions.py`.
  - `DB_JWT_TOKEN` is now Supabase-only; never used for HTTP Authorization.
  - New `backend/libs/auth/service_auth.py` issues short-lived (5 min), scoped, signed JWTs via `AUTH_INTERNAL_SERVICE_SECRET` (separate from user JWT secret).
  - `whatsapp_service.py` now calls `create_service_token(caller="whatsapp", target="commercebot", scopes=["commercebot:invoke"])` per request.
  - CommerceBot `/conversations/reply` uses `get_current_user_or_service("commercebot:invoke")` — accepts user JWT or service JWT; tenant context for service calls comes from request payload, not caller headers.
  - `AUTH_INTERNAL_SERVICE_SECRET` must be added to GitHub Secrets (placeholder in `env.template`).
- **Locations (original):**
  - `backend/libs/auth/permissions.py`
  - `backend/libs/common/config.py` (`DatabaseConfig.jwt_token`)

## High

### 3) ~~Distributed environments bypass in-memory rate limits~~ ✅ RESOLVED
- **Issue:** Rate limiting state was in-memory per process.
- **Risk:** Limits were multiplied by replica count; easy to evade in multi-instance deployments.
- **Resolution:**
  - `RateLimitMiddleware` now uses a Redis-backed sliding window (Lua script) when `SECURITY_RATE_LIMIT_USE_REDIS=true` (default).
  - Same limits apply across all Cloud Run / K8s replicas that share Redis.
  - If Redis is unavailable or disabled, falls back to in-memory per instance (with throttled warnings).
  - Optional keys: `SECURITY_RATE_LIMIT_USE_REDIS`, `SECURITY_RATE_LIMIT_REDIS_KEY_PREFIX` on `SecurityConfig`.
- **Locations:**
  - `backend/libs/security/rate_limit.py`
  - `backend/libs/common/config.py` (`SecurityConfig.rate_limit_use_redis`, `rate_limit_redis_key_prefix`)

### 4) ~~Distributed environments bypass in-memory account lockout~~ ✅ RESOLVED
- **Issue:** Lockout and failed-attempt counters lived in per-process memory.
- **Risk:** With multiple replicas, each instance maintained its own counter — attackers could exceed intended limits by spreading attempts across instances.
- **Resolution:**
  - `AccountLockoutManager` uses Redis for failed-attempt sliding window + lock expiry when `SECURITY_ACCOUNT_LOCKOUT_USE_REDIS=true` (default).
  - Same lockout state applies across all gateway replicas sharing Redis.
  - Methods are **async**; `auth_service` awaits them.
  - Falls back to in-memory if Redis is unavailable (throttled warnings).
  - Config: `account_lockout_use_redis`, `account_lockout_redis_key_prefix` on `SecurityConfig`.
- **Locations:**
  - `backend/libs/security/account_lockout.py`
  - `backend/libs/common/config.py`
  - `backend/api_gateway/src/services/auth_service.py`

### 5) Spoofable client IP for throttling
- **Issue:** `X-Forwarded-For` is accepted directly for client identity.
- **Risk:** Attackers can spoof IP and evade IP-based controls unless behind trusted proxy validation.
- **Locations:**
  - `backend/libs/security/rate_limit.py`

### 6) ~~Trusted host validation effectively disabled~~ ✅ RESOLVED
- **Issue:** TrustedHost middleware allowed all hosts via wildcard.
- **Risk:** Host-header abuse and related routing/security issues.
- **Resolution:**
  - **`SECURITY_TRUSTED_HOSTS`** added on `SecurityConfig`; JSON array or comma-separated hostnames (no scheme); bare `*` is rejected at startup.
  - Defaults for empty/unset values: `localhost`, `127.0.0.1`, `[::1]` for local runs.
  - API Gateway `TrustedHostMiddleware` uses `config.security.trusted_hosts` (replacing `allowed_hosts=["*"]`).
  - **`SECURITY_CORS_ORIGINS`** remains the browser **`Origin`** allow-list (distinct from **`Host`**); documented in `backend/env.template` — production examples in `.env.production`.
- **Locations:**
  - `backend/libs/common/config.py` (`SecurityConfig.trusted_hosts`, validators)
  - `backend/api_gateway/src/main.py` (`TrustedHostMiddleware`)
  - `backend/env.template`; `.env.development`; `.env.production`

### 7) Monitoring endpoint exposed without authentication
- **Issue:** Pool statistics endpoint appears publicly accessible.
- **Risk:** Information disclosure useful for reconnaissance and abuse planning.
- **Locations:**
  - `backend/api_gateway/src/main.py` (`/api/v1/pool-stats`)

### 8) Symmetric JWT strategy across services (HS256)
- **Issue:** Shared signing secret across services.
- **Risk:** Compromise of one service can enable token forgery platform-wide.
- **Locations:**
  - `backend/libs/common/config.py` (`AuthConfig.jwt_algorithm` default HS256)
  - `backend/libs/auth/jwt_handler.py`

### 9) Token lifecycle hardening gaps
- **Issue:** No `jti` claim/revocation store; no clear refresh rotation.
- **Risk:** Stolen tokens remain valid until expiry.
- **Locations:**
  - `backend/libs/auth/jwt_handler.py`
  - `backend/api_gateway/src/services/auth_service.py` (refresh flow behavior)

### 10) Token type enforcement not centralized
- **Issue:** Decode path does not enforce access-vs-refresh token usage globally.
- **Risk:** Potential misuse if callers fail to check token type.
- **Locations:**
  - `backend/libs/auth/jwt_handler.py`

## Medium

### 11) CSRF posture inconsistent for mixed auth patterns
- **Issue:** CSRF is disabled by default; middleware also bypasses Bearer-authenticated requests.
- **Risk:** Gaps for flows that rely on cookies/session semantics or mixed clients.
- **Locations:**
  - `backend/libs/common/config.py` (`SecurityConfig.enable_csrf`)
  - `backend/libs/security/csrf.py`

### 12) CSRF token compare uses direct equality
- **Issue:** Token comparison uses `==`.
- **Risk:** Minor timing-analysis risk; better to use constant-time compare.
- **Locations:**
  - `backend/libs/security/csrf.py` (`_validate_csrf_token`)

### 13) Redis TLS verification default is weak
- **Issue:** Redis SSL cert requirements default to `"none"`.
- **Risk:** MITM risk when SSL is enabled without cert validation.
- **Locations:**
  - `backend/libs/common/config.py` (`RedisConfig.ssl_cert_reqs`)
  - `backend/libs/cache/redis_client.py` (connection usage)

### 14) Tenant event channels rely on network trust
- **Issue:** Tenant event streams are plain pub/sub channels keyed by tenant ID.
- **Risk:** If Redis boundary is weak, cross-tenant event visibility possible.
- **Locations:**
  - `backend/libs/events/producer.py`
  - `backend/libs/events/tenant_events.py`

### 15) RLS coverage appears partial by migration
- **Issue:** RLS migration shown for a subset of core tables; verify all tenant-scoped tables have enforced RLS.
- **Risk:** Missed table policy can cause cross-tenant data leakage on query mistakes.
- **Locations:**
  - `backend/libs/db/migrations/versions/c3d4e5f6a7b8_add_rls_policies.py`
  - `backend/libs/db/migrations/versions/` (verify full coverage)

### 16) SQLAlchemy session path may miss tenant DB context
- **Issue:** Tenant context via DB session variable is set in one connection path; ensure parity for all session paths.
- **Risk:** Inconsistent tenant isolation guarantees if callers use a path without tenant GUC setup.
- **Locations:**
  - `backend/libs/db/connection.py`
  - `backend/libs/db/session.py`

### 17) Service bypass defaults tenant/user when headers missing
- **Issue:** Fallbacks to default tenant/system user if service headers are absent.
- **Risk:** Silent context mistakes and potential unintended tenant access.
- **Locations:**
  - `backend/libs/auth/permissions.py`
  - `backend/libs/common/config.py` (`default_tenant_id`)

### 18) JWT passed in WebSocket query string
- **Issue:** WebSocket token passed via URL query in realtime flow.
- **Risk:** Token leakage in logs/history/proxies.
- **Locations:**
  - `backend/api_gateway/src/routes/realtime.py`
  - `backend/api_gateway/src/main.py` (realtime route comments/registration)

### 19) Template CSP is overly permissive
- **Issue:** Template includes permissive CSP values such as `unsafe-inline`/`unsafe-eval`.
- **Risk:** Reduced XSS mitigation when copied to active env files.
- **Locations:**
  - `backend/env.template`
  - `backend/libs/common/config.py` (`content_security_policy`)

### 20) Config export may include sensitive values
- **Issue:** Service config helper serializes full config objects; ensure secrets are excluded anywhere returned/logged.
- **Risk:** Credential leakage through logs or debug endpoints.
- **Locations:**
  - `backend/libs/common/config.py` (`get_service_config`)

## Low

### 21) Verbose internal error details may leak context
- **Issue:** Some exception paths include raw internal error text in auth responses.
- **Risk:** Information disclosure useful for attackers.
- **Locations:**
  - `backend/libs/auth/permissions.py`
  - `backend/api_gateway/src/main.py` (global exception handling behavior)

### 22) Public health/status detail should be minimized
- **Issue:** Operational detail exposure on unauthenticated health/status endpoints should be intentionally scoped.
- **Risk:** Minor reconnaissance signal.
- **Locations:**
  - `backend/api_gateway/src/main.py` (`/health`, `/api/v1/status`)

---

## Notes
- This review is advisory and intentionally does not implement changes.
- Prioritize remediation in this order: **Critical -> High -> Medium -> Low**.
- Re-run this review after rotating secrets and tightening service-to-service authentication.
