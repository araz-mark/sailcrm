from __future__ import annotations

import json
import os
import re
import uuid
from typing import Any, Dict, FrozenSet, Optional

from psycopg import errors as pg_errors

from backend.libs.common.config import get_config
from backend.libs.common.logging import get_logger
from backend.libs.contracts.models.whatsAppChat import WhatsAppConfig
from backend.libs.db.connection import get_db_connection

logger = get_logger(__name__)

# Only these columns may be written from API payloads (prevents SQL injection via key names).
_ALLOWED_CONFIG_KEYS: FrozenSet[str] = frozenset(
    {
        "app_id",
        "api_key",
        "phone_number",
        "waba_id",
        "webhook_url",
        "is_chatbot_enabled",
        "settings",
    }
)


def default_webhook_callback_url() -> str:
    """Public URL tenants register in Gupshup (served by API gateway)."""
    # Highest precedence: explicit full callback URL override (useful for ngrok/local testing).
    override = os.getenv("WHATSAPP_WEBHOOK_URL", "").strip()
    if override:
        return override

    cfg = get_config()
    base = (
        (cfg.microservice.public_gateway_base_url or "").strip()
        or (cfg.microservice.api_gateway_url or "").strip()
    )
    return f"{base.rstrip('/')}/api/v1/whatsapp/webhook"


def _normalize_settings_value(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, dict):
        return json.dumps(v)
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            parsed = json.loads(s)
            return json.dumps(parsed) if isinstance(parsed, (dict, list)) else s
        except json.JSONDecodeError:
            return s
    return v


def _normalize_phone_number(value: Any) -> Any:
    """Keep digits only: Gupshup's ``destAddr`` carries no separators."""
    if value is None:
        return None
    digits = re.sub(r"\D", "", str(value))
    return digits or None


def _filter_and_prepare_row(data: Dict[str, Any]) -> Dict[str, Any]:
    """Keep allowed keys only; normalize settings JSON for Postgres."""
    out: Dict[str, Any] = {}
    for k, v in data.items():
        if k not in _ALLOWED_CONFIG_KEYS:
            continue
        if k == "settings":
            norm = _normalize_settings_value(v)
            if norm is not None:
                out[k] = norm
            continue
        if k == "phone_number":
            out[k] = _normalize_phone_number(v)
            continue
        if isinstance(v, str):
            v = v.strip()
        out[k] = v
    return out


def _unique_violation_error(exc: pg_errors.UniqueViolation) -> ValueError:
    """Translate a constraint clash into a message the form can show."""
    constraint = getattr(getattr(exc, "diag", None), "constraint_name", "") or ""
    if "phone_number" in constraint:
        return ValueError(
            "This WhatsApp number is already connected to another workspace"
        )
    if "tenant_id" in constraint:
        return ValueError("WhatsApp is already configured for this workspace")
    return ValueError("This WhatsApp configuration conflicts with an existing one")


class WhatsAppConfigService:
    """Service for managing WhatsApp configuration (WABA/Gupshup settings)."""

    async def get_config(self, tenant_id: str) -> Optional[WhatsAppConfig]:
        """Fetch Gupshup config for a tenant."""
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id, tenant_id, app_id, api_key, phone_number, waba_id,
                           webhook_url, is_chatbot_enabled, settings, created_at, updated_at
                    FROM whatsapp_configs
                    WHERE tenant_id = %s
                    LIMIT 1
                    """,
                    (tenant_id,),
                )
                row = await cur.fetchone()
                if row:
                    return WhatsAppConfig(**dict(row))
                return None

    async def save_config(self, tenant_id: str, data: Dict[str, Any]) -> WhatsAppConfig:
        """Create or update Gupshup config for ``tenant_id``.

        Uses tenant-scoped DB connections so RLS (``app.current_tenant_id``) applies.
        Empty ``api_key`` on update leaves the previous secret unchanged.
        """
        try:
            return await self._save_config(tenant_id, data)
        except pg_errors.UniqueViolation as exc:
            # Closing the connection rolls the aborted transaction back.
            raise _unique_violation_error(exc) from exc

    async def _save_config(self, tenant_id: str, data: Dict[str, Any]) -> WhatsAppConfig:
        async with get_db_connection(tenant_id) as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id FROM whatsapp_configs WHERE tenant_id = %s LIMIT 1",
                    (tenant_id,),
                )
                existing = await cur.fetchone()

                processed = _filter_and_prepare_row(data)

                # Default webhook URL for Gupshup console (overridable if client sends webhook_url).
                if not (processed.get("webhook_url") and str(processed["webhook_url"]).strip()):
                    processed["webhook_url"] = default_webhook_callback_url()

                if existing:
                    if "api_key" in processed and (
                        processed["api_key"] is None or str(processed["api_key"]).strip() == ""
                    ):
                        processed.pop("api_key", None)
                    if "phone_number" in processed and (
                        processed["phone_number"] is None or str(processed["phone_number"]).strip() == ""
                    ):
                        processed.pop("phone_number", None)

                    if not processed:
                        await cur.execute(
                            """
                            SELECT id, tenant_id, app_id, api_key, phone_number, waba_id,
                                   webhook_url, is_chatbot_enabled, settings, created_at, updated_at
                            FROM whatsapp_configs
                            WHERE tenant_id = %s
                            LIMIT 1
                            """,
                            (tenant_id,),
                        )
                        row_noop = await cur.fetchone()
                        if not row_noop:
                            raise ValueError("WhatsApp configuration not found")
                        return WhatsAppConfig(**dict(row_noop))

                    set_clauses: list[str] = []
                    values: list[Any] = []
                    for key in sorted(processed.keys()):
                        set_clauses.append(f"{key} = %s")
                        values.append(processed[key])

                    values.append(tenant_id)
                    query = (
                        f"UPDATE whatsapp_configs SET {', '.join(set_clauses)}, "
                        "updated_at = NOW() WHERE tenant_id = %s RETURNING *"
                    )
                    await cur.execute(query, tuple(values))
                    updated_row = await cur.fetchone()
                    await conn.commit()
                    if not updated_row:
                        raise ValueError("Failed to update WhatsApp configuration")
                    return WhatsAppConfig(**dict(updated_row))

                api_key = processed.get("api_key")
                phone_number = processed.get("phone_number")
                if api_key is None or str(api_key).strip() == "":
                    raise ValueError("api_key is required when saving WhatsApp configuration for the first time")
                if phone_number is None or str(phone_number).strip() == "":
                    raise ValueError(
                        "phone_number is required when saving WhatsApp configuration for the first time"
                    )

                new_id = uuid.uuid4()
                columns = ["id", "tenant_id"] + sorted(processed.keys()) + ["created_at", "updated_at"]
                value_placeholders = ["%s"] * (2 + len(processed)) + ["NOW()", "NOW()"]
                values_ins = [new_id, tenant_id] + [processed[k] for k in sorted(processed.keys())]

                query = f"""
                    INSERT INTO whatsapp_configs ({", ".join(columns)})
                    VALUES ({", ".join(value_placeholders)})
                    RETURNING *
                """
                await cur.execute(query, tuple(values_ins))
                new_row = await cur.fetchone()
                await conn.commit()
                if not new_row:
                    raise ValueError("Failed to create WhatsApp configuration")
                return WhatsAppConfig(**dict(new_row))

# Singleton instance
_whatsapp_config_service: Optional[WhatsAppConfigService] = None

def get_whatsapp_config_service() -> WhatsAppConfigService:
    """Get WhatsApp config service singleton instance."""
    global _whatsapp_config_service
    if _whatsapp_config_service is None:
        _whatsapp_config_service = WhatsAppConfigService()
    return _whatsapp_config_service
