"""Explicit, mutually exclusive lifetime for the prompt dispatcher."""

import asyncio

from app.core.errors import RunConflict


class PromptRuntime:
    def __init__(self, worker, *, enabled=False):
        self.worker = worker
        self.enabled = enabled
        self.task = None
        self.stop = None
        self.ready = None

    async def startup(self):
        if not self.enabled:
            return
        if self.task is not None:
            raise RuntimeError('Prompt runtime already started')
        self.stop = asyncio.Event()
        self.ready = asyncio.Event()
        self.task = asyncio.create_task(self.worker.run(self.stop, ready=self.ready,
                                                        require_legacy_drained=True))
        waiter = asyncio.create_task(self.ready.wait())
        try:
            await asyncio.wait((self.task, waiter), return_when=asyncio.FIRST_COMPLETED)
            if self.task.done():
                self.task.result()
                raise RuntimeError('Prompt worker stopped during startup')
        except BaseException:
            await self.close()
            raise
        finally:
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)

    def require_running(self):
        if not (self.enabled and self.task is not None and not self.task.done()
                and self.ready.is_set() and not self.stop.is_set()):
            raise RunConflict('Движок выполнения промптов не запущен')

    async def close(self):
        if self.task is None:
            return
        self.stop.set()
        try:
            await self.task
        finally:
            self.task = None
