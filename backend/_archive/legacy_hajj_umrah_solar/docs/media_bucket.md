# GCP media bucket: upload + signed viewing (runbook)

This document captures how **Haulers Track** uses a single GCS bucket for tenant-scoped uploads (e.g. driver MVR today; loads documents such as rate confirmation, BOL, POD, receipts later). Follow this to avoid repeating production issues around **signing**, **CORS**, and **Host** validation.

## Concepts

| Topic | Rule |
| ----- | ---- |
| **Storage** | One bucket (e.g. `haulerstrack-uploads`). Objects are **private**; the app does **not** rely on `blob.public_url` being readable in the browser. |
| **Persisted value** | DB stores the canonical reference: HTTPS URL to `storage.googleapis.com` / virtual-hosted form, or `gs://…`, after upload. |
| **Browser viewing** | Use **V4 signed GET URLs** issued by the backend after auth. Never expose long-lived public ACLs for CRM documents. |
| **Multi-tenant** | Object paths **must** include `tenant_id` and should include entity id (e.g. `load_id`) so signed-URL handlers can enforce ownership. |

## Environment variables (Cloud Run / secrets)

Set on **every service** that performs GCS upload or signed-URL generation (at minimum the **api-gateway** if all traffic goes there; otherwise each microservice that handles those routes).

| Variable | Purpose |
| -------- | ------- |
| `MEDIA_STORAGE_BACKEND=gcp` | Enable GCS path in app code. |
| `MEDIA_GCP_BUCKET_NAME` | Target bucket name (also read from `MEDIA_`-prefixed config where applicable). |
| `GCP_PROJECT_ID` | Optional but recommended for explicit project binding. |
| `GCS_SIGNING_SERVICE_ACCOUNT_EMAIL` | **Optional override** when ADC does not expose `service_account_email` (must be the **Cloud Run runtime** service account email). |

**CORS / Host (API gateway and any browser-facing service):**

| Variable | Correct value | Common mistake |
| -------- | ------------- | -------------- |
| `SECURITY_CORS_ORIGINS` | **SPA origin(s)** with scheme, e.g. `https://app.haulerstrack.com` or JSON `["https://app.haulerstrack.com"]` | Putting the **API** hostname here (e.g. `crm…`) — browsers send `Origin: https://app…`, not `crm`. |
| `SECURITY_TRUSTED_HOSTS` | **API** hostname(s) only, e.g. `crm.haulerstrack.com` or `["crm.haulerstrack.com"]` | Using `https://` in trusted hosts — use **hostnames only**. |

GitHub Actions should set these as **one value per variable** (e.g. JSON array string). Avoid comma-split UI bugs that create a stray env row **name** equal to a URL.

## GCP IAM and APIs (production checklist)

1. **Runtime service account** (Cloud Run → service → Security): usually `PROJECT_NUMBER-compute@developer.gserviceaccount.com` unless custom.
2. **Sign V4 URLs (IAM SignBlob):** grant the runtime account **`roles/iam.serviceAccountTokenCreator`** **on itself** (member = same SA email). Without this, signing fails even with correct code.
3. **Enable API:** `iamcredentials.googleapis.com` (**IAM Service Account Credentials API**). Check:  
   `gcloud services list --enabled --project=PROJECT_ID --filter="config.name:iamcredentials.googleapis.com"`  
   Enable:  
   `gcloud services enable iamcredentials.googleapis.com --project=PROJECT_ID`
4. **Bucket access:** runtime SA needs object create/read on the bucket (e.g. `roles/storage.objectAdmin` or tighter custom role).
5. **No redeploy required** for pure IAM/API changes; **redeploy required** for new app code or env var changes.

## Python: V4 signed URLs on Cloud Run (`google-cloud-storage` 2.x)

Compute Engine / Cloud Run **metadata credentials have no private key**. The library only uses IAM signing when **both** are passed to `Blob.generate_signed_url`:

- `service_account_email` — runtime SA email (or `GCS_SIGNING_SERVICE_ACCOUNT_EMAIL`).
- `access_token` — OAuth token from the same credentials after `credentials.refresh(GoogleAuthRequest())`.

If only `service_account_email` is passed, the client falls back to local signing and raises:  
*`you need a private key to sign credentials... compute_engine.credentials... just contains a token`*.

**Reference implementations:**

- `backend/services/drivers/src/adapters/gcs_mvr.py` — `_sign_object_sync`, path helpers, `resolve_mvr_view_url`, upload + URL parsing for signed GET.
- `backend/libs/common/media_handler.py` — `_get_gcp_signed_url` (same signing pattern for shared media utilities).

When adding **loads** (or any new domain): prefer a **dedicated adapter module** (e.g. `gcs_load_documents.py`) mirroring `gcs_mvr.py`: path prefix, allowed MIME types, size limits, `resolve_*_stored_value` for uploads, `resolve_*_view_url` for signed GET, strict path checks `uploads/<feature>/<tenant_id>/<entity_id>/…`.

## Object key layout (convention)

Current driver MVR pattern:

```text
uploads/drivers/{tenant_id}/{driver_id}/{uuid}{ext}
```

For loads, use a parallel namespace, for example:

```text
uploads/loads/{tenant_id}/{load_id}/rate_confirmation/{uuid}.pdf
uploads/loads/{tenant_id}/{load_id}/bol/{uuid}.pdf
…
```

Signed-URL handlers **must** verify the parsed object path starts with the expected prefix for that tenant and entity before calling `generate_signed_url`.

## HTTP API pattern (auth + gateway)

- **Upload:** accept data URL or HTTPS URL in create/update DTOs; service resolves to a short stored URL/path (same as drivers).
- **View:** authenticated route, e.g. `GET /api/v1/loads/{load_id}/documents/{doc_type}/view-url?expires_seconds=3600`, returns `{ url, expires_in_seconds, content_type }`.
- Mount routes on the **service** that actually serves `https://crm…` traffic; ensure that service has **`MEDIA_*`**, **`GCP_*`**, and **security** env vars.
- If errors appear as **“Error in RLS middleware”** in logs but the stack is GCS-related, the failure is often inside `call_next` (route handler); treat as misleading log context.

## Browser client

- The previous web app (`frontend/src/api/`, `MediaViewModal`) has been removed from this repo; the contract below still applies to any client that replaces it.
- Centralize media API calls in the client's API layer.
- Resolve the signed URL first (`resolveMedia`), then show image vs PDF iframe using `content_type` or `.pdf` in path.
- Call the **view-url** endpoint with the user JWT; use the returned **signed** URL only for display (short TTL).

## Troubleshooting quick map

| Symptom | Likely cause |
| ------- | ------------- |
| Browser CORS error to CRM API | Wrong `SECURITY_CORS_ORIGINS` (must be **app** origin), or 5xx response without CORS headers — fix server error first. |
| 500 + “private key” / compute credentials | Signing without **both** `service_account_email` and `access_token`, or Token Creator / IAM Credentials API missing. |
| 403 on signed URL in new tab | Expired URL, wrong object path, or bucket IAM. |
| `public_url` Access Denied | Expected for private bucket — use signed URLs for CRM viewing. |

## Related files (drivers reference)

| Area | Path |
| ---- | ---- |
| GCS adapter (upload + sign + path parse) | `backend/services/drivers/src/adapters/gcs_mvr.py` |
| MVR view-url route | `backend/services/drivers/src/api/routers.py` (`/{driver_id}/mvr/view-url`) |
| Service wiring | `backend/services/drivers/src/services/driver_services.py` |
| Gateway mount | `backend/api_gateway/src/routes/drivers.py` (in-process router) |
| Deploy env | `.github/workflows/backend-deploy.yml` (`MEDIA_*`, `GCP_*`, `SECURITY_*`) |
| Shared signed URL helper | `backend/libs/common/media_handler.py` |

When extending to **loads**, duplicate the **adapter + view-url route + tenant-scoped path checks** pattern; keep **one bucket**, **different prefixes**, and the **same Cloud Run signing + IAM** requirements.
