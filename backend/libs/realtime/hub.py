"""In-process registry of open staff sockets.

Scope: one hub per API process. A user may have several tabs open, so the hub
maps *connections*, not users, and one event is copied into every matching
queue. Cross-process delivery is the subscriber's job (see ``subscriber.py``);
the hub only knows what this process owns.

Each connection gets its own bounded queue. The queue is what lets a socket be
slow or half-dead without blocking the Redis subscriber that serves every other
connection; when it fills, the event is dropped rather than the connection
stalled, and the bell's poll fallback fills the gap.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
from typing import Any, Dict, Optional, Set

from backend.libs.realtime.events import matches

logger = logging.getLogger(__name__)

# Deep enough for a burst of enquiries, small enough that one hung browser
# cannot hold a long history of payloads in memory.
QUEUE_MAXSIZE = 100


class StaffConnectionHub:
    """Fan one event out to the sockets this process owns."""

    def __init__(self) -> None:
        self._connections: Dict[int, Dict[str, Any]] = {}
        self._ids = itertools.count(1)

    def register(
        self, *, user_id: str, role: str, queue: "asyncio.Queue[Dict[str, Any]]"
    ) -> int:
        """Track a new socket and return the id used to unregister it."""
        connection_id = next(self._ids)
        self._connections[connection_id] = {
            "user_id": str(user_id),
            "role": str(role),
            "queue": queue,
        }
        logger.info(
            "Realtime: connection %s registered user=%s role=%s open=%s",
            connection_id,
            user_id,
            role,
            len(self._connections),
        )
        return connection_id

    def unregister(self, connection_id: int) -> None:
        entry = self._connections.pop(connection_id, None)
        if entry:
            logger.info(
                "Realtime: connection %s closed user=%s open=%s",
                connection_id,
                entry["user_id"],
                len(self._connections),
            )

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    def online_user_ids(self) -> Set[str]:
        return {entry["user_id"] for entry in self._connections.values()}

    def deliver(self, event: Dict[str, Any]) -> int:
        """Queue ``event`` on every matching connection; returns how many."""
        delivered = 0
        for entry in list(self._connections.values()):
            if not matches(event, user_id=entry["user_id"], role=entry["role"]):
                continue
            queue: asyncio.Queue = entry["queue"]
            try:
                queue.put_nowait(event)
                delivered += 1
            except asyncio.QueueFull:
                # A closed laptop tab with a stalled socket. Dropping is safe:
                # the notification row is durable and the bell refetches.
                logger.warning(
                    "Realtime: queue full for user=%s; dropping %s",
                    entry["user_id"],
                    event.get("type"),
                )
        return delivered


hub = StaffConnectionHub()


def get_hub() -> StaffConnectionHub:
    """The process-wide hub (one per worker)."""
    return hub
