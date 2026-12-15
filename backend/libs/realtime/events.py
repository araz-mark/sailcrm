"""The wire shape of one realtime staff event.

One envelope is used for two different jobs, which is deliberate: the browser
handles both without branching on the source.

* a *notification* event (``lead.created``, ``lead.assigned``,
  ``booking.created``, ``booking.cancelled``) has already been written to
  ``notifications`` for each recipient, so the client's job is "refresh the bell
  and pop this up";
* a *refresh* event (``lead.updated``, ``booking.updated``) writes no rows and
  only says "this table changed", so an open Leads/Bookings/Dashboard table can
  refetch.

``target_user_ids`` and ``target_roles`` are matched **server-side** inside the
gateway's connection hub, before anything is written to a socket: the payload
travels over our own Redis channel, not over a client-facing broker, so a
colleague's notification is never visible to another staff member's browser.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Optional, Sequence

# One channel for every staff event. Fan-out per user happens in the gateway
# process that owns the socket, which keeps a burst of events to a single
# PUBLISH command regardless of how many staff are listening (the free tier is
# metered per command).
STAFF_EVENTS_CHANNEL = "sial:staff:events:v1"


class EventType:
    """Event names on the wire (the notification ``kind`` reuses them)."""

    LEAD_CREATED = "lead.created"
    LEAD_ASSIGNED = "lead.assigned"
    LEAD_UPDATED = "lead.updated"
    BOOKING_CREATED = "booking.created"
    BOOKING_UPDATED = "booking.updated"
    BOOKING_CANCELLED = "booking.cancelled"


def build_event(
    event_type: str,
    *,
    title: str,
    body: Optional[str] = None,
    link: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
    target_user_ids: Optional[Iterable[str]] = None,
    target_roles: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Build the JSON object published to :data:`STAFF_EVENTS_CHANNEL`."""
    return {
        "event_id": uuid.uuid4().hex,
        "type": event_type,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "title": title,
        "body": body,
        "link": link,
        "entity": {"type": entity_type, "id": entity_id},
        "payload": payload or {},
        "target_user_ids": [
            str(user_id) for user_id in (target_user_ids or []) if user_id
        ],
        "target_roles": [str(role) for role in (target_roles or []) if role],
    }


def matches(event: Dict[str, Any], *, user_id: str, role: str) -> bool:
    """Whether one connected staff member should receive ``event``.

    An event with no targets at all is dropped by :func:`matches` returning
    ``False`` for everyone, which is the fail-closed behaviour we want: a
    malformed event must not be broadcast to the whole company.
    """
    targets = event.get("target_user_ids") or []
    roles = event.get("target_roles") or []
    return user_id in targets or role in roles
