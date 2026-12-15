"""Staff notifications shown in the CRM bell.

A notification is a *durable* record: the bell must still list "a lead was
assigned to you" after a reload, a laptop waking up, or a browser that was
closed when the lead arrived. The live WebSocket event is only the push channel
that makes the same row appear immediately; it is never the source of truth.

One row per recipient, not one row per event, because read state is per person:
an event fanned out to three staff produces three rows and one of them may be
read while the others are not. Fan-out happens at write time in the same
transaction as the lead/booking change, so "the lead exists" and "someone was
told about it" can never disagree.

``kind`` is an open string (``lead.created``, ``lead.assigned``,
``booking.created``, ``booking.cancelled``) rather than an enum: adding a
notification is a content change, and a new kind must not need a migration.
``entity_type``/``entity_id``
point at the row the notification is about, without a foreign key — a
notification is a log entry and must survive a deleted lead.
"""

from typing import Any, Dict, Mapping

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from backend.libs.contracts.models.base import BaseModel

# Columns every API response may expose.
NOTIFICATION_PUBLIC_COLUMNS = (
    "id, recipient_id, kind, title, body, link, entity_type, entity_id, "
    "payload, read_at, created_at"
)


class NotificationKind:
    """The kinds the platform writes today (open string in the database)."""

    LEAD_CREATED = "lead.created"
    LEAD_ASSIGNED = "lead.assigned"
    LEAD_UPDATED = "lead.updated"
    BOOKING_CREATED = "booking.created"
    BOOKING_UPDATED = "booking.updated"
    BOOKING_CANCELLED = "booking.cancelled"


def serialize_notification(row: Mapping[str, Any]) -> Dict[str, Any]:
    """Map a ``notifications`` row to the API shape."""
    return {
        "id": str(row["id"]),
        "recipient_id": str(row["recipient_id"]),
        "kind": row["kind"],
        "title": row["title"],
        "body": row["body"],
        "link": row["link"],
        "entity_type": row["entity_type"],
        "entity_id": str(row["entity_id"]) if row["entity_id"] else None,
        "payload": dict(row["payload"] or {}),
        "read_at": row["read_at"],
        "created_at": row["created_at"],
    }


class Notification(BaseModel):
    """One bell entry for one staff member."""

    __tablename__ = "notifications"

    # CASCADE: deleting an account removes its bell, which describes work that
    # account no longer exists to do.
    recipient_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind = Column(
        Text,
        nullable=False,
        comment="lead.created | lead.assigned | booking.created (open string).",
    )
    title = Column(Text, nullable=False)
    body = Column(Text, nullable=True)
    # CRM route the bell opens when the entry is clicked (e.g. ``/leads``).
    link = Column(Text, nullable=True)
    # What the notification is about, kept without a foreign key so the log
    # entry survives the row being deleted.
    entity_type = Column(Text, nullable=True)
    entity_id = Column(UUID(as_uuid=True), nullable=True)
    # Small JSON copy of the facts the pop-up renders, so a client that missed
    # the live event still has the wording without re-reading the lead.
    payload = Column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    read_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("btrim(title) <> ''", name="ck_notifications_title_not_blank"),
        # Ascending composite: the bell pages newest-first, which Postgres
        # serves with a backward scan (same convention as ``leads``).
        Index(
            "ix_notifications_recipient_created_at",
            "recipient_id",
            "created_at",
            "id",
        ),
        # The unread badge counts rows this index can answer without touching
        # the table's heap.
        Index(
            "ix_notifications_recipient_unread",
            "recipient_id",
            postgresql_where=text("read_at IS NULL"),
        ),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Notification {self.id} {self.kind}>"
