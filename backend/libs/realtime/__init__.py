"""Realtime fan-out for the staff CRM.

Design in one paragraph: a write (lead captured, lead reassigned, call booked)
publishes one JSON *event* to a single Redis channel. Every API process keeps one
subscriber on that channel and hands the event to its own in-memory connection
hub, which forwards it to the sockets whose user id or role is targeted. The
durable copy of the same event is a ``notifications`` row, so a client that was
offline still sees it after reconnecting — the socket is a latency optimisation,
never the record.

Why Redis pub/sub and not Supabase Realtime (Postgres Changes): the staff
tables run RLS deny-by-default with no policy for ``anon``/``authenticated``, and
staff identities live in our own ``users`` table with our own HS256 JWT — not in
``auth.users``. Postgres Changes authorises each subscriber through those
policies, so it would answer nothing until the tables were opened to the
publishable key, and it would still deliver row diffs that the CRM has to map
back into its drawer payload. Redis is already deployed and already used for
rate limiting and the dashboard cache, so one pub/sub channel adds no new
service, no new credential and no second authorisation model.
"""

from backend.libs.realtime.events import (  # noqa: F401 — public surface
    STAFF_EVENTS_CHANNEL,
    build_event,
)
from backend.libs.realtime.publisher import (  # noqa: F401 — public surface
    close_publisher,
    publish_staff_event,
)
from backend.libs.realtime.subscriber import (  # noqa: F401 — public surface
    start_subscriber,
    stop_subscriber,
)

__all__ = [
    "STAFF_EVENTS_CHANNEL",
    "build_event",
    "close_publisher",
    "publish_staff_event",
    "start_subscriber",
    "stop_subscriber",
]
