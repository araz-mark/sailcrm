"""Publish CRM lead notifications to the tenant WebSocket subscribers.

The gateway streams every event published to ``tenant_events_channel`` through
``/api/v1/ws/events``, so the frontend notification bell reads the same stream
the inbox already uses. An event carries ``title`` / ``body`` / ``link`` for the
pop-up and ``target_user_id`` so only the assigned user is alerted.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from backend.libs.events.tenant_events import publish_tenant_event

if TYPE_CHECKING:
    from backend.services.contacts.src.domain.models import Contact

# The bell opens the lead list; there is no single-lead route yet.
LEAD_LIST_LINK = "/contacts"


def _notification_payload(contact: "Contact", *, previous_owner: bool) -> dict[str, Any]:
    """Build the event body: a lead notification the bell can render as-is."""
    title = "Lead reassigned to you" if previous_owner else "New lead assigned to you"
    return {
        "type": "lead.assigned",
        "title": title,
        "body": f"{contact.name} was assigned to you",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "link": LEAD_LIST_LINK,
        "target_user_id": str(contact.assigned_user_id) if contact.assigned_user_id else None,
        "data": {
            "lead_id": str(contact.id),
            "name": contact.name,
            "source": contact.source,
            "owner": contact.owner,
            "stage_id": str(contact.stage_id) if contact.stage_id else None,
        },
    }


async def publish_lead_assigned(
    tenant_id: str,
    contact: "Contact",
    *,
    previous_owner: bool = False,
) -> None:
    """Broadcast that ``contact`` now belongs to its ``assigned_user_id``.

    ``previous_owner`` only changes the wording: the same event is sent whether
    the lead was just captured (round robin) or handed over by a teammate.

    Publishing is best effort — ``publish_tenant_event`` logs and swallows a
    Redis failure, because a notification must never fail a lead write.
    """
    await publish_tenant_event(tenant_id, _notification_payload(contact, previous_owner=previous_owner))
