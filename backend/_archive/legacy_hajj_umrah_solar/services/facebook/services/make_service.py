"""Process Facebook Lead Ads payloads forwarded by Make.com."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import urlencode

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

_NAME_KEYS = frozenset(
    {
        "name",
        "full_name",
        "fullname",
        "full name",
        "first_name",
        "firstname",
        "last_name",
        "lastname",
    }
)
_EMAIL_KEYS = frozenset({"email", "email_address", "e-mail", "e_mail", "mail"})
_PHONE_KEYS = frozenset(
    {
        "phone",
        "phone_number",
        "phonenumber",
        "mobile",
        "mobile_number",
        "cell",
        "contact_number",
        "whatsapp",
    }
)
_FORM_NAME_KEYS = frozenset(
    {
        "form_name",
        "formname",
        "form",
        "lead_form",
        "form_title",
        "campaign_name",
        "ad_name",
        "adset_name",
    }
)
_CITY_KEYS = frozenset(
    {
        "city",
        "town",
        "location",
        "city_name",
        "your_city",
        "residence_city",
    }
)
_TRAVEL_TYPE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bumrah\b", re.I), "umrah"),
    (re.compile(r"\bhajj\b", re.I), "hajj"),
)


def build_tenant_webhook_url(tenant_id: str) -> str:
    """Public callback URL for Make.com scoped to a tenant."""
    override = os.getenv("FACEBOOK_LEADS_WEBHOOK_URL", "").strip()
    if override:
        separator = "&" if "?" in override else "?"
        return f"{override}{separator}{urlencode({'tenant_id': tenant_id})}"

    cfg = get_config()
    base = (
        (cfg.microservice.public_gateway_base_url or "").strip()
        or (cfg.microservice.api_gateway_url or "").strip()
    ).rstrip("/")
    query = urlencode({"tenant_id": tenant_id})
    return f"{base}/api/v1/facebook-leads/webhook?{query}"


def _normalize_key(key: str) -> str:
    return re.sub(r"[\s\-]+", "_", key.strip().lower())


def _coerce_scalar(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, list):
        parts = [_coerce_scalar(item) for item in value]
        joined = ", ".join(part for part in parts if part)
        return joined or None
    if isinstance(value, dict):
        for nested_key in ("value", "values", "text", "title", "name"):
            nested = _coerce_scalar(value.get(nested_key))
            if nested:
                return nested
        try:
            return json.dumps(value, ensure_ascii=False, sort_keys=True)
        except TypeError:
            return str(value)
    return str(value).strip() or None


def _flatten_payload(payload: Mapping[str, Any]) -> Dict[str, str]:
    """Flatten common Make.com / Meta lead payload shapes into key/value strings."""
    flat: Dict[str, str] = {}

    def put(key: str, value: Any) -> None:
        scalar = _coerce_scalar(value)
        if not scalar:
            return
        norm = _normalize_key(key)
        if norm not in flat:
            flat[norm] = scalar

    for key, value in payload.items():
        norm = _normalize_key(str(key))
        if norm == "field_data" and isinstance(value, list):
            for item in value:
                if not isinstance(item, dict):
                    continue
                field_name = item.get("name") or item.get("key") or item.get("field")
                if not field_name:
                    continue
                field_value = item.get("values") or item.get("value") or item.get("values_list")
                put(str(field_name), field_value)
            continue
        if isinstance(value, dict):
            for nested_key, nested_value in value.items():
                put(f"{key}.{nested_key}", nested_value)
            continue
        put(str(key), value)

    first = _coerce_scalar(payload.get("first_name"))
    last = _coerce_scalar(payload.get("last_name"))
    if first or last:
        put("full_name", " ".join(part for part in (first, last) if part))

    return flat


def _pick_value(flat: Mapping[str, str], keys: frozenset[str]) -> Optional[str]:
    for key in keys:
        if key in flat and flat[key]:
            return flat[key]
    for flat_key, flat_value in flat.items():
        for key in keys:
            if key in flat_key and flat_value:
                return flat_value
    return None


def _resolve_travel_type(form_name: Optional[str]) -> Optional[str]:
    """Best-effort Umrah/Hajj hint from the Facebook form title."""
    if not form_name:
        return None
    for pattern, travel_type in _TRAVEL_TYPE_PATTERNS:
        if pattern.search(form_name):
            return travel_type
    return None


def _build_notes(
    *,
    form_name: Optional[str],
    flat: Mapping[str, str],
    used_keys: frozenset[str],
    raw_payload: Mapping[str, Any],
) -> str:
    lines: list[str] = []
    if form_name:
        lines.append(f"Facebook Lead Form: {form_name}")

    extras = [
        (key, value)
        for key, value in sorted(flat.items())
        if key not in used_keys and value
    ]
    if extras:
        lines.append("")
        lines.append("Additional fields:")
        for key, value in extras:
            lines.append(f"- {key}: {value}")

    lines.append("")
    lines.append("Raw payload:")
    lines.append(json.dumps(raw_payload, ensure_ascii=False, indent=2, default=str))
    return "\n".join(lines)


def parse_make_facebook_lead(payload: Mapping[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Best-effort extraction of CRM lead fields from a Make.com / Meta payload.

    Returns ``(lead_payload, debug_meta)``.
    """
    flat = _flatten_payload(payload)
    name = _pick_value(flat, _NAME_KEYS)
    email = _pick_value(flat, _EMAIL_KEYS)
    phone = _pick_value(flat, _PHONE_KEYS)
    city = _pick_value(flat, _CITY_KEYS)
    form_name = _pick_value(flat, _FORM_NAME_KEYS)
    travel_type = _resolve_travel_type(form_name)

    used_keys = set(_NAME_KEYS) | set(_EMAIL_KEYS) | set(_PHONE_KEYS) | set(_FORM_NAME_KEYS) | set(_CITY_KEYS)
    notes = _build_notes(
        form_name=form_name,
        flat=flat,
        used_keys=frozenset(used_keys),
        raw_payload=payload,
    )

    lead_payload = {
        "customer_name": name,
        "name": name,
        "email": email,
        "phone": phone,
        "city": city,
        "source": "facebook",
        "notes": notes,
        "travel_type": travel_type,
    }
    debug_meta = {
        "flat_keys": sorted(flat.keys()),
        "form_name": form_name,
        "travel_type": travel_type,
    }
    return lead_payload, debug_meta


class MakeFacebookLeadService:
    """Handle inbound Make.com webhooks for Facebook Lead Ads."""

    def __init__(self, lead_service: Any | None = None) -> None:
        self._lead_service = lead_service

    def get_webhook_url(self, tenant_id: str) -> str:
        """Return the tenant-specific webhook URL shown in CRM settings."""
        return build_tenant_webhook_url(tenant_id)

    async def handle_webhook(
        self,
        tenant_id: str,
        payload: Mapping[str, Any],
    ) -> Dict[str, Any]:
        """Log payload and extract fields; lead creation awaits the solar CRM."""
        logger.info(
            "facebook_leads.webhook.received tenant_id=%s top_level_keys=%s payload=%s",
            tenant_id,
            sorted(payload.keys()),
            json.dumps(payload, ensure_ascii=False, default=str),
        )

        lead_payload, debug_meta = parse_make_facebook_lead(payload)
        logger.info(
            "facebook_leads.webhook.parsed tenant_id=%s meta=%s lead_fields=%s",
            tenant_id,
            debug_meta,
            {
                "customer_name": lead_payload.get("customer_name")
                or lead_payload.get("name"),
                "email": lead_payload.get("email"),
                "phone": lead_payload.get("phone"),
                "travel_type": lead_payload.get("travel_type"),
            },
        )

        email = lead_payload.get("email")
        phone = lead_payload.get("phone")
        if not email and not phone:
            logger.warning(
                "facebook_leads.webhook.missing_contact tenant_id=%s flat_keys=%s",
                tenant_id,
                debug_meta.get("flat_keys"),
            )
            return {
                "status": "ok",
                "lead_created": False,
                "note": "Payload logged; email or phone required to create a lead.",
            }

        if self._lead_service is None:
            # The Umrah leads service was removed; wire a solar lead creator
            # into MakeFacebookLeadService(lead_service=...) when ready.
            logger.info(
                "facebook_leads.webhook.payload_logged tenant_id=%s — lead service not configured",
                tenant_id,
            )
            return {
                "status": "ok",
                "lead_created": False,
                "note": "Payload logged; lead service not configured for this project yet.",
            }

        try:
            # Map legacy Make.com fields (name/product) onto the future lead contract.
            mapped = {
                **lead_payload,
                "customer_name": lead_payload.get("name") or lead_payload.get("customer_name"),
                "source": lead_payload.get("source") or "facebook",
            }
            lead = await self._lead_service(
                tenant_id,
                mapped,
                created_by=None,
            )
        except ValueError as exc:
            logger.warning(
                "facebook_leads.webhook.create_failed tenant_id=%s error=%s",
                tenant_id,
                exc,
            )
            return {
                "status": "ok",
                "lead_created": False,
                "note": str(exc),
            }

        logger.info(
            "facebook_leads.webhook.lead_created tenant_id=%s lead_id=%s",
            tenant_id,
            lead.id,
        )
        return {
            "status": "ok",
            "lead_created": True,
            "lead_id": str(lead.id),
        }


_make_service: MakeFacebookLeadService | None = None


def get_make_facebook_lead_service() -> MakeFacebookLeadService:
    """Singleton accessor for MakeFacebookLeadService."""
    global _make_service
    if _make_service is None:
        _make_service = MakeFacebookLeadService()
    return _make_service
