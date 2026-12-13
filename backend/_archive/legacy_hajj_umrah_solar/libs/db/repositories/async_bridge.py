"""Bridge synchronous repository APIs to the async psycopg connection layer."""

from __future__ import annotations

import asyncio
import concurrent.futures
from collections.abc import Coroutine
from typing import TypeVar

T = TypeVar("T")


def run_async_task(coro: Coroutine[object, object, T]) -> T:
    """
    Run async database work from synchronous Module 10 repository methods.

    Uses ``asyncio.run`` when no event loop is active. When a loop is already
    running, executes the coroutine in a one-worker thread pool with a fresh
    loop so synchronous domain services can keep their existing contracts.
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()
