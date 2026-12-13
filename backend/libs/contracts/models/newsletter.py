"""Footer newsletter signups collected by the marketing site.

A signup is not an enquiry: it carries no message, nobody replies to it, and it
is never worked through the lead pipeline. It therefore gets a table of its own
rather than a ``form_submissions`` row with a lead nothing will ever action.

The address is stored already normalised (trimmed, lower-cased) so the unique
constraint is what makes a second signup an update of the interests instead of
a duplicate subscriber. ``sectors`` holds the checkboxes the visitor ticked,
using the same slugs the enquiry form stores for ``leads.sector``, so a future
send can reuse the sector vocabulary instead of inventing a second one.

``source_page`` is server-rendered by the template, exactly like intake, so the
signup is attributed to the page that hosted the form even when the visitor
arrived through a redirect.
"""

import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID

from backend.libs.contracts.models.base import Base

# Five boxes are rendered in the footer; the cap keeps a tampered request from
# writing an unbounded ``text[]``.
MAX_INTERESTS = 5


class NewsletterSubscriber(Base):
    """One footer signup, keyed by the normalised email address."""

    __tablename__ = "newsletter_subscribers"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    email = Column(String(255), nullable=False)
    sectors = Column(
        ARRAY(Text),
        nullable=False,
        server_default=text("'{}'::text[]"),
        comment="Interest slugs ticked in the footer, e.g. {medical-gp,dental}.",
    )
    source_page = Column(
        String(255),
        nullable=False,
        comment="Server-rendered page path, e.g. /insights/",
    )
    page_url = Column(Text, nullable=True)
    referrer = Column(Text, nullable=True)

    # Same bot signals as lead intake, decided server-side: a filled honeypot
    # still stores the row (so a wrong threshold is recoverable) but the address
    # is not treated as a subscriber.
    honeypot_filled = Column(Boolean, nullable=False, server_default=text("false"))
    client_ip_hash = Column(String(64), nullable=True)
    user_agent = Column(String(400), nullable=True)

    created_at = Column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    # Re-subscribing updates the interests, so the list shows the latest choice
    # rather than the first one ever made.
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        comment="Bumped when a repeat signup changes the ticked interests.",
    )

    __table_args__ = (
        UniqueConstraint("email", name="uq_newsletter_subscribers_email"),
        # Every list read is newest-first, served by a backwards scan.
        Index("ix_newsletter_subscribers_created_at_id", "created_at", "id"),
        {"extend_existing": True},
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<NewsletterSubscriber {self.email}>"
