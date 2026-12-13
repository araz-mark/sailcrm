# WhatsApp (Gupshup) + Vertex AI — Multi-Tenant Ecommerce Integration

This document is the **implementation reference** for connecting per-tenant Gupshup WhatsApp Business APIs to tenant catalog and orders, conversational commerce (LLM), dispatch confirmation flows, and GCP (Vertex AI). It reflects the **current codebase** under `backend/` as of the authoring date.

---

## 1. Goals

- **Inbound**: Customers message a tenant’s WhatsApp number; the platform replies with product/order information, can take orders, and respects tenant isolation.
- **Outbound**: Send order confirmation / dispatch prompts (templates or structured replies) and map replies into CRM **order lifecycle** transitions.
- **Order cycle**: When an order is placed via WhatsApp, persist it like other channels and **kick lifecycle** (same spirit as Shopify ingest → `on_order_created`).
- **LLM**: Use **Google Vertex AI** (e.g. Gemini) on GCP for interpretation and tool use—not for unconstrained SQL or pricing invention.

---

## 2. Current Codebase Anchors

### 2.1 Shopify pattern (mirror for scale and safety)

| Concern | Location |
|--------|----------|
| OAuth + token storage | `backend/api_gateway/src/routes/shopify.py` |
| Webhook ingress (verify → fast 200 → queue) | `POST /api/webhooks/shopify` in same file |
| Webhook job queue | `backend/libs/integrations/shopify/queue.py` |
| Worker processing | `backend/worker_services/shopify_worker/main.py` |
| Upsert orders + enqueue lifecycle | `backend/libs/integrations/shopify/webhook_processor.py` → `enqueue_order_lifecycle_job` |
| Order lifecycle queue | `backend/libs/integrations/order_lifecycle/queue.py` (`ORDER_OPS_QUEUE`, `enqueue_order_lifecycle_job`) |

**Takeaway**: Prefer **verify → enqueue → async worker** for Gupshup webhooks so spikes and slow LLM calls do not block Gupshup retries.

### 2.2 Orders and lifecycle

| Concern | Location |
|--------|----------|
| Order read API / service | `backend/services/orders/src/services/order_service.py` |
| Lifecycle transitions, stages, dispatch WhatsApp policy | `backend/services/orders/src/services/order_lifecycle_service.py` |
| Order source enum (includes WhatsApp) | `backend/services/orders/src/domain/models.py` — `EcOrderSource.whatsapp` |
| Confirmation enum (includes WhatsApp pending) | `EcOrderConfirmationStatus.pending_whatsapp` |
| Stages mentioning WhatsApp | e.g. `awaiting_dispatch_whatsapp`, `dispatch_whatsapp_enabled` in lifecycle policy |

**Takeaway**: Domain types already anticipate **WhatsApp-sourced orders** and **confirmation via WhatsApp**; implementation should set `source`, `confirmation_status`, and `operations_stage` consistently when creating or updating orders from chat.

### 2.3 Catalog (read-only agent tools)

| Concern | Location |
|--------|----------|
| Catalog service | `backend/services/catalog/src/services/catalog_service.py` |
| Repositories (used by orders for inventory) | `backend/libs/db/repositories/catalog_read_repository.py` |
| ATP helper for bots | `OrderLifecycleService.get_available_to_promise` in `order_lifecycle_service.py` |

**Takeaway**: Product search and stock checks should go through the **same repositories/services** as HTTP APIs so behavior stays aligned with the CRM.

### 2.4 WhatsApp + Gupshup (existing)

| Concern | Location |
|--------|----------|
| WhatsApp microservice app | `backend/services/whatsapp/src/main.py` |
| HTTP routes (config, send, webhook, history, chatbot flag) | `backend/services/whatsapp/src/api/routers.py` |
| Gupshup HTTP adapter | `backend/services/whatsapp/src/adapters/gupshup_adapter.py` |
| Business logic: send, inbound webhook, chats/messages | `backend/services/whatsapp/src/services/whatsapp_service.py` |
| Per-tenant Gupshup settings | `backend/services/whatsapp/src/services/whatsapp_config_service.py` → table `whatsapp_configs` |
| Pydantic schemas | `backend/services/whatsapp/src/api/schemas.py` |
| Gateway proxy to WhatsApp service | `backend/api_gateway/src/routes/whatsapp.py` — `/api/v1/whatsapp/{path:path}` |

**Per-tenant config** (`whatsapp_configs`): includes `tenant_id`, `api_key`, `phone_number`, `app_id`, optional `webhook_url`, `waba_id`, `is_chatbot_enabled`, `settings` (JSON).

**Tenant resolution on inbound**: `_process_inbound_message` looks up `tenant_id` by **destination** business number: `SELECT tenant_id FROM whatsapp_configs WHERE phone_number = %s` (see `whatsapp_service.py`).

**Chats/messages**: `whatsapp_chats`, `whatsapp_messages` (created via raw SQL in `WhatsAppService`).

---

## 3. Target Architecture (High Level)

```
Gupshup → HTTPS webhook → API Gateway → WhatsApp service (/webhook)
                              ↓
                    [Optional] Redis/Pub-Sub queue
                              ↓
              Inbound worker: persist message → if chatbot on → agent job
                              ↓
              Vertex AI (tools) → catalog/orders writes → Gupshup send API
```

- **Single webhook URL** per environment; each Gupshup app sends events to that URL. **Tenant** is derived from `phone_number` (destination), not from path segments.
- **LLM** runs in a **worker** or small **agent service**, not in the webhook request thread (recommended).

---

## 4. Implementation Phases

### Phase 1 — Webhook URL, secrets, and ingress

1. **Canonical callback URL** (document in CRM for each tenant), e.g.  
   `https://<public-gateway-host>/api/v1/whatsapp/webhook`  
   (proxied to the WhatsApp microservice). Store the same string in `webhook_url` for UI/docs if desired.
2. **Secrets**: Treat `api_key` like Shopify tokens—**encrypt at rest** (reuse patterns under `backend/libs/integrations/shopify/token_crypto.py` and env `SHOPIFY_TOKEN_ENCRYPTION_KEY` for workers that decrypt stored tokens).
3. **Webhook verification**: If Gupshup supports signing or shared secret for your integration type, implement checks analogous to `verify_webhook_hmac` in `shopify/webhook_hmac.py`. Otherwise: rate limits, monitoring, and optionally IP constraints.
4. **Async queue**: Add enqueue step after minimal validation (mirror `enqueue_webhook_job`); add `worker_services` consumer (or extend an existing worker) to call `handle_webhook` / a slimmer `process_inbound_event` handler.

### Phase 2 — Store binding and customer correlation

**Problem**: Catalog and orders are **store-scoped** (`store_id`). A tenant may have multiple stores (e.g. multiple Shopify connections).

**Options** (pick one, document in ADR):

- `default_store_id` on `whatsapp_configs`, or  
- `store_id` on `whatsapp_chats` (default from config; allow override via first-time menu or CRM).

**Customer link**: Normalize phone with `backend/libs/common/phone_formatter.py` (`format_phone_number`); match or create `customers` rows so WhatsApp orders join the same CRM customer graph as other channels.

### Phase 3 — Vertex AI agent layer (GCP)

1. **Placement**: New microservice (e.g. `backend/services/whatsapp_agent`) **or** a dedicated worker package invoked from the inbound queue—**not** blocking `POST /webhook`.
2. **Vertex**: Use a GCP service account (e.g. Cloud Run identity) with Vertex AI permissions; configure region/project via env (Secret Manager for JSON key if not using Workload Identity).
3. **Design**:
   - **System prompt** per tenant (from `whatsapp_configs.settings` or a future `tenant_ai_profiles` table): languages, policies, “never invent prices or stock.”
   - **Tool calling** only: the model requests **structured tools**; Python code executes DB/repos.
4. **Suggested tools** (internal, map to existing services/repos):

   | Tool | Behavior |
   |------|----------|
   | `search_products` | NL/criteria → `CatalogService` / `catalog_read_repository` with `store_id` |
   | `get_product_or_variant` | Disambiguate SKU / title |
   | `check_stock` | `get_available_to_promise(tenant_id, variant_id)` |
   | `get_orders_for_customer` | By phone / external id |
   | `get_order_detail` | `OrderService.get_order` |
   | `create_whatsapp_order` | New write path (Phase 4) |
   | `record_dispatch_confirmation` | Maps YES/NO to `OrderLifecycleService.apply_transition` with **idempotency_key** |

5. **Conversation state**: Short JSON state on `whatsapp_chats` or Redis: `store_id`, `pending_draft_order_id`, `last_order_id`, `locale`, `active_flow` (e.g. `ordering`, `support`). Reduces hallucination and supports multi-turn checkout.

6. **Trigger**: After inbound message is committed, if `whatsapp_chats.is_chatbot_active` and config `is_chatbot_enabled`, enqueue **agent job** `(tenant_id, chat_id, message_id)`.

### Phase 4 — Order creation from WhatsApp + lifecycle

1. **Write path**: Implement repository/service to insert `orders` + `order_items` with:
   - `source = whatsapp` (`EcOrderSource`)
   - Appropriate `financial_status` / `fulfillment_status` / `confirmation_status` / `operations_stage` per business rules.
2. **Inventory policy**: Align with existing comments in `order_lifecycle_service.py` (Shopify webhooks vs CRM stock). Decide explicitly for WhatsApp-created orders: when to debit/restock; document in this file or `docs/adr/` when decided.
3. **Post-create hooks** (mirror Shopify success path):
   - `publish_tenant_event` (`backend/libs/events/tenant_events.py` pattern used elsewhere)
   - `enqueue_order_lifecycle_job("on_order_created", tenant_id=..., order_id=...)`  
   If WhatsApp orders need a **different** first transition than Shopify ingest, add a new job type (e.g. `on_whatsapp_order_created`) and handler instead of overloading `on_order_created`.

### Phase 5 — Dispatch / order confirmation over WhatsApp

1. **Outbound**: Use `GupshupAdapter.send_template_message` (or text + interactive lists already in `WhatsAppService`) for approved templates when outside the 24h customer-care window if required by Meta/Gupshup policy.
2. **Lifecycle integration**: When policy has `dispatch_whatsapp_enabled` and stage is appropriate (see `_allowed_targets` / stages in `order_lifecycle_service.py`), a worker or CRM action sends the confirmation message.
3. **Inbound mapping**: Parse quick replies / `list_reply` / `button_reply` (already partially normalized in `handle_webhook` / Cloud API path) into:
   - Confirm → e.g. `waiting_for_dispatch_confirmation` or `waiting_for_courier` (per your `_EDGE_MAP` rules)
   - Decline → `not_confirmed` / `cancelled_voided` as allowed  
   Always use **`idempotency_key`** on `apply_transition` for the same customer message id / external_id.

### Phase 6 — CRM, security, observability

- Settings UI: show callback URL, masked API key, test send, template IDs (store in `settings` JSON if needed).
- Structured logging; never log full `api_key`.
- Metrics: webhook latency, queue depth, Vertex failures, Gupshup `message-event` outcomes (status updates already touch `whatsapp_messages`).

---

## 5. GCP Deployment Notes

- **Cloud Run**: API gateway, WhatsApp service, new agent/worker services.
- **Vertex AI**: Same region as Run where possible; minimize cross-region latency.
- **Redis**: Already used for Shopify webhooks and `order_ops` — reuse for inbound WhatsApp queue and ephemeral conversation cache.
- **Secret Manager**: Platform Vertex credentials, encryption keys, optional Gupshup master keys—not tenant secrets mixed into env for all tenants.
- **Pub/Sub** (optional): Alternative fan-out if Redis list consumers become a bottleneck.

---

## 6. Risks and Product Constraints

| Risk | Mitigation |
|------|------------|
| Wrong tenant if `phone_number` duplicates across tenants | Enforce **unique** `whatsapp_configs.phone_number` at DB level; fail closed if ambiguous. |
| Multi-store catalog bleed | Always resolve **`store_id`** before catalog/order tools. |
| Stock drift | Single source of truth for ATP; same rules as Shopify for reservations/restock. |
| Template / session window | Design flows with Meta-approved **utility/marketing** templates where the session window is exceeded. |
| LLM invents prices | Prices and totals **only** from DB; model proposes line items as SKUs/variant_ids validated server-side. |

---

## 7. Suggested Implementation Order

1. Webhook **queue + worker**; keep handler idempotent (message `external_id` dedup already exists).
2. **Store binding** + customer phone matching.
3. Vertex agent **read-only** tools (catalog + order status).
4. **Order write** + lifecycle enqueue + tenant events.
5. **Dispatch confirmation** templates + inbound → `OrderLifecycleService`.
6. **Encrypt** Gupshup API keys at rest; Secret Manager for platform secrets.

---

## 8. Quick File Checklist for Implementers

- [ ] `backend/services/whatsapp/src/api/routers.py` — webhook enqueue vs inline processing
- [ ] New queue module (e.g. under `backend/libs/integrations/whatsapp/` or `backend/services/whatsapp/`)
- [ ] New worker under `backend/worker_services/`
- [ ] `whatsapp_configs` / `whatsapp_chats` migrations for `default_store_id` or `store_id` + conversation state
- [ ] New order write repository (tenant-scoped) + tests
- [ ] Agent service: Vertex client + tool registry calling `CatalogService` / `OrderService` / `OrderLifecycleService`
- [ ] `backend/libs/common/config.py` — Vertex / GCP env blocks if needed
- [ ] Infra: Cloud Run + Redis + IAM docs in `infra/` when you add them

---

## 9. Related Documents

- Add ADRs under `docs/adr/` for: store binding choice, WhatsApp order inventory policy, template IDs per tenant.

---

*This file is intended for long-running implementation work across multiple chats. Update sections when decisions (store binding, inventory, template IDs) are finalized.*
