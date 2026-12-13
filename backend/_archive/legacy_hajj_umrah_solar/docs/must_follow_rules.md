# Must Follow Rules (Backend Services)

This file is the mandatory reference for implementing logic in all backend services (current and future), including leads, fleet, loads, calculator, whatsapp, commercebot, orders, users, and catalog.

## 1) Authentication and Secret Separation (MANDATORY)

- Use `AUTH_JWT_SECRET_KEY` only for user-facing JWTs (signin/access/refresh flows).
- Use `AUTH_INTERNAL_SERVICE_SECRET` only for service-to-service JWTs.
- Use `DB_JWT_TOKEN` and other DB credentials only for Supabase/database access.
- Never use `DB_JWT_TOKEN` in `Authorization` headers for internal API calls.
- Never create static token bypasses that grant admin access.

## 2) Internal Service-to-Service Auth Standard

- For internal HTTP calls, issue short-lived scoped JWTs from `backend/libs/auth/service_auth.py`.
- Default TTL must remain short (5 minutes unless explicitly required otherwise).
- Service token must include explicit scopes (least privilege).
- Enforce scopes at route level via:
  - `require_service_token(...)`, or
  - `get_current_user_or_service(...)`.
- Do not blindly trust `X-User-ID` / `X-Tenant-ID` headers.

## 3) Multi-Tenant Isolation Rules

- Every tenant-scoped operation must include `tenant_id` isolation.
- Prefer DB-level RLS and also keep application-level tenant checks.
- Never allow cross-tenant reads/writes.
- If tenant context is missing, fail closed (reject request) instead of using defaults.

## 4) API and Service Design Rules

- Keep FastAPI routes thin; business logic belongs in `services/`.
- Keep services stateless; do not store in-memory security state for distributed protections.
- Use async I/O only (`async/await`) for DB/network calls.
- Do not expose internal diagnostics without authentication/authorization.

## 5) Security Controls

- Rate limiting and lockout for production must be distributed (Redis-backed), not in-memory only.
- Keep trusted hosts restricted (no wildcard in production).
- Keep CSP and security headers enabled with production-safe values.
- Avoid leaking sensitive internals in API error responses.

## 6) Configuration and CI/CD Rules

- All secrets must come from environment variables / secret manager / GitHub Secrets.
- Required auth secrets in deploy pipeline:
  - `AUTH_JWT_SECRET_KEY`
  - `AUTH_INTERNAL_SERVICE_SECRET`
- Do not commit real credentials in template/example env files.

## 7) Implementation Checklist (Use Before Merge)

- [ ] No `DB_JWT_TOKEN` used in internal `Authorization` headers.
- [ ] Internal calls use scoped short-lived service token.
- [ ] Route-level scope validation exists for internal endpoints.
- [ ] Tenant isolation validated (`tenant_id` + RLS where applicable).
- [ ] No static admin bypass code path exists.
- [ ] Secrets are injected via env, not hardcoded.
- [ ] Security-sensitive endpoints are authenticated.
- [ ] Logs do not expose secrets/tokens.

---

Owner note: Keep this file updated whenever security architecture decisions change.
