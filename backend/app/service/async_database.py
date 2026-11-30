"""Run complete synchronous repository operations outside the event loop.

Connections and transactions stay owned by the repository thread. Cancellation
must not let shutdown close the pool while an operation is still using it.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")
log = logging.getLogger(__name__)


async def run_db(
    operation: Callable[..., T],
    *args: object,
    on_cancel: Callable[[T], Awaitable[None]] | None = None,
) -> T:
    """Drain an in-flight call before propagating cancellation.

    An optional cleanup handles a successful write whose result cannot be
    delivered to the caller (for example creation of a new measurement).
    """
    task = asyncio.create_task(asyncio.to_thread(operation, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled():
            try:
                result = task.result()
            except Exception:
                log.warning("Database operation failed during cancellation")
            else:
                if on_cancel is not None:
                    cleanup = asyncio.create_task(_cleanup(on_cancel, result))
                    while not cleanup.done():
                        try:
                            await asyncio.shield(cleanup)
                        except asyncio.CancelledError:
                            continue
        raise


async def _cleanup(callback: Callable[[T], Awaitable[None]], result: T) -> None:
    try:
        await callback(result)
    except Exception:
        log.warning("Database cancellation cleanup failed")
