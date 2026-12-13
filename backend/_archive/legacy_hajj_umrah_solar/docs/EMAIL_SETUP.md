# Email Setup Guide (Mailtrap)

## 1. bcrypt Version Fix

Install bcrypt 4.0.x for passlib compatibility:

```powershell
cd d:\Projects\Ajcommerce\backend
.\venv\Scripts\Activate.ps1
pip install "bcrypt>=4.0.1,<4.1"
```

---

## 2. Mailtrap: Sending to Client Emails (Local + GCP)

### The Problem with Demo Domains

You're using `live.smtp.mailtrap.io` with `hello@demomailtrap.co`. Mailtrap's **demo domain** restricts delivery to **only the email you registered with Mailtrap**. That's why verification emails to client addresses fail.

### Solution: Use a Verified Domain

To send to **any recipient** from both **local machine** and **GCP**, you must add and verify your **own domain** in Mailtrap (not the demo domain).

---

### Step-by-Step: Verify Your Own Domain

#### 1. Add Your Domain in Mailtrap

- Log in to [Mailtrap](https://mailtrap.io) → **Email Sending** → **Sending Domains**
- Click **Add Domain**
- Enter your domain (e.g. `ajcommerce.com` or `yourdomain.com`)
- You must own the domain and have access to its DNS records

#### 2. Add DNS Records

Mailtrap provides DNS records to add at your domain provider. You need to add:

- **Domain verification** (CNAME)
- **DKIM** (2 CNAME records)
- **DMARC** (TXT record)

Add them via your DNS provider (Cloudflare, Namecheap, GoDaddy, **Google Cloud DNS**, etc.). Mailtrap has guides for each: [Sending Domain Setup](https://docs.mailtrap.io/email-api-smtp/setup/sending-domain).

#### 3. Compliance Check

- After DNS is verified, fill in the Compliance form (company or personal info)
- Mailtrap reviews the domain (usually a few minutes, sometimes up to 24 hours)
- Once approved, you can send to any address

#### 4. Get SMTP Credentials

- Go to **Sending Domains** → select your verified domain → **Integrations** tab → **SMTP**
- Credentials are the same for local and GCP:

| Setting | Value |
|---------|-------|
| Host | `live.smtp.mailtrap.io` |
| Port | `587` |
| Username | `api` |
| Password | Your Mailtrap API token |
| From | `noreply@yourdomain.com` (must match your verified domain) |

---

### Environment Variables (Local + GCP)

Use the same SMTP settings locally and on GCP. The main difference is `EMAIL_FRONTEND_URL` (verification links must point to the correct host).

**Local (`.env.development`):**
```
EMAIL_SMTP_HOST=live.smtp.mailtrap.io
EMAIL_SMTP_PORT=587
EMAIL_SMTP_USER=api
EMAIL_SMTP_PASSWORD=<your Mailtrap API token>
EMAIL_SMTP_FROM_EMAIL=noreply@ajcommerce.com
EMAIL_SMTP_FROM_NAME=Ajcommerce
EMAIL_SMTP_USE_TLS=true
EMAIL_FRONTEND_URL=http://localhost:5173
```

**Production (GCP):**
```
EMAIL_SMTP_HOST=live.smtp.mailtrap.io
EMAIL_SMTP_PORT=587
EMAIL_SMTP_USER=api
EMAIL_SMTP_PASSWORD=<same or separate API token>
EMAIL_SMTP_FROM_EMAIL=noreply@ajcommerce.com
EMAIL_SMTP_FROM_NAME=Ajcommerce
EMAIL_SMTP_USE_TLS=true
EMAIL_FRONTEND_URL=https://your-app-domain.com
```

**Key points:**
- Same SMTP host and credentials work from your laptop and from GCP.
- No ngrok needed – SMTP is outbound and works from any network.
- Only `EMAIL_FRONTEND_URL` changes (localhost vs production URL for verification links).

---

### Alternative: Email Sandbox for Local Testing

If you don’t want real delivery during development:

- Host: `sandbox.smtp.mailtrap.io` (different from `live.smtp.mailtrap.io`)
- Emails are captured in Mailtrap’s inbox and **never delivered**
- Any recipient works; you view them in https://mailtrap.io/inboxes
- Use sandbox locally and verified domain + live SMTP on GCP

---

## Ngrok

Ngrok is **not required** for sending emails. SMTP is outbound; ngrok is for inbound traffic (e.g. webhooks).

## No Company Email Restriction

The app does not limit recipients to company emails. Any valid address works once you use a verified domain in Mailtrap.
