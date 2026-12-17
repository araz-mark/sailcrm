"""Fire-and-forget helpers for post-commit side effects.

Notifications, cache invalidation and similar best-effort work run after the
database commit, but the HTTP response must not wait for them: each helper
opens its own DB connections and can call a third-party mail API, which turns
a fast form submission into a 10-second wait when the mail API is slow.

A spawned task is kept strongly referenced until it finishes (asyncio only
holds a weak reference) so it is never garbage-collected mid-flight, and any
exception is logged rather than left unretrieved.
"""

from __future__ import annotations

import asyncio
from typing import Any, Coroutine, Set

from backend.libs.common.logging import get_logger

logger = get_logger(__name__)

_PENDING: Set[asyncio.Task] = set()


def spawn(coro: Coroutine[Any, Any, Any], *, name: str) -> None:
    """Run ``coro`` on the running loop without awaiting it.

    The coroutine itself is expected to be best-effort (swallow its own
    errors); anything that still escapes is logged by the done callback.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        # No loop running (a synchronous caller or interpreter shutdown):
        # close the coroutine cleanly instead of leaking it.
        coro.close()
        logger.warning("Background task '%s' dropped: no running event loop", name)
        return

    task = loop.create_task(coro, name=name)
    _PENDING.add(task)

    def _finished(done: asyncio.Task) -> None:
        _PENDING.discard(done)
        if done.cancelled():
            return
        error = done.exception()
        if error is not None:
            logger.error("Background task '%s' failed", name, exc_info=error)

    task.add_done_callback(_finished)
