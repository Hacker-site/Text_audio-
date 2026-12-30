"""Background job queue: in-process asyncio workers, state persisted in the database.

Jobs that were queued or running when the process stopped are resumed at startup.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

from database.repo import Repo
from services.storage.tempfiles import JobStorage
from utils.errors import BotError

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


class JobQueue:
    def __init__(self, repo: Repo, storage: JobStorage, processor: Callable[[dict], Awaitable[None]],
                 notify_error: Callable[[dict, str], Awaitable[None]], workers: int, max_size: int,
                 per_user: int, job_timeout: int):
        self.repo, self.storage, self.processor, self.notify_error = repo, storage, processor, notify_error
        self.workers, self.max_size, self.per_user, self.job_timeout = workers, max_size, per_user, job_timeout
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._tasks: list[asyncio.Task] = []
        self._running: dict[str, asyncio.Task] = {}
        self._submit_lock = asyncio.Lock()

    async def start(self) -> None:
        for job_id in await self.repo.unfinished_jobs():
            self._queue.put_nowait(job_id)
        self._tasks = [asyncio.create_task(self._worker()) for _ in range(self.workers)]

    async def stop(self) -> None:
        """Shutdown keeps running jobs resumable."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []

    async def join(self) -> None:
        await self._queue.join()

    async def submit(self, user_id: int, chat_id: int, kind: str, payload: dict,
                     job_id: str | None = None) -> str:
        async with self._submit_lock:
            if await self.repo.active_job_count() >= self.max_size:
                raise BotError("queue_full")
            if await self.repo.active_job_count(user_id) >= self.per_user:
                raise BotError("too_many_jobs")
            job_id = await self.repo.create_job(user_id, chat_id, kind, payload, job_id)
        self._queue.put_nowait(job_id)
        return job_id

    async def cancel(self, job_id: str, user_id: int, is_admin: bool = False) -> bool:
        job = await self.repo.get_job(job_id)
        if not job or job["status"] not in ("queued", "running") or (job["user_id"] != user_id and not is_admin):
            return False
        await self.repo.set_job(job_id, "cancelled")
        if job_id in self._running:
            self._running[job_id].cancel()
        else:
            self.storage.remove(job_id)
        return True

    async def _worker(self) -> None:
        while True:
            job_id = await self._queue.get()
            try:
                await self._handle(job_id)
            except asyncio.CancelledError:
                raise
            except Exception:   # a worker must survive database or network failures
                log.exception("job %s crashed the handler", job_id)
            finally:
                self._queue.task_done()

    async def _handle(self, job_id: str) -> None:
        job = await self.repo.get_job(job_id)
        if not job or job["status"] not in ("queued", "running"):
            return
        if await self.repo.start_job(job_id) > MAX_ATTEMPTS:
            await self._fail(job, BotError("interrupted"))
            return
        task = asyncio.create_task(self.processor(job))
        self._running[job_id] = task
        try:
            done, _ = await asyncio.wait({task}, timeout=self.job_timeout)
            if not done:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
                await self._fail(job, BotError("job_timeout"))
            elif task.cancelled():
                self.storage.remove(job_id)
            elif task.exception() is not None:
                await self._fail(job, task.exception())
            else:
                await self.repo.set_job(job_id, "done")
                self.storage.remove(job_id)
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise
        finally:
            self._running.pop(job_id, None)

    async def _fail(self, job: dict, exc: BaseException) -> None:
        if isinstance(exc, BotError):
            message = exc.user_message
            log.warning("job %s failed: %s %s", job["id"], exc.code, exc)
        else:
            message = BotError("unknown").user_message
            log.error("job %s failed", job["id"], exc_info=exc)
        await self.repo.set_job(job["id"], "failed", str(exc)[:500])
        self.storage.remove(job["id"])
        await self.notify_error(job, message)
