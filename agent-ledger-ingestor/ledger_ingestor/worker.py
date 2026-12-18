"""Async front door: accept fast, extract in a bounded pool, report by job id.

The HTTP handler calls submit() and returns 202 with the job id. Model latency
(p50 seconds, p99 tens of seconds) never sits on the request thread, and a
full queue becomes a 429/503 instead of a pile of hung connections.
"""

import asyncio
import functools
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .engine import IngestionEngine, IngestionResult, RetryableExtractionError
from .schemas import IngestionRequest


class QueueFull(Exception):
    pass


@dataclass
class JobStatus:
    job_id: str
    state: str = "queued"  # queued | running | retrying | done | timed_out | error
    result: IngestionResult | None = None
    error: str | None = None
    attempts: int = 0
    finished_late: bool = False  # timed out, then the abandoned run committed anyway


class IngestionWorkerPool:
    def __init__(
        self,
        engine: IngestionEngine,
        concurrency: int = 4,
        max_queue: int = 100,
        job_timeout_s: float = 120.0,  # from the job's first slot: all attempts and backoff included
        max_attempts: int = 3,  # for provider outages; the last one commits a review task instead
        retry_backoff_s: float = 2.0,
    ):
        self._engine = engine
        self._queue: asyncio.Queue[tuple[str, IngestionRequest]] = asyncio.Queue(maxsize=max_queue)
        self._concurrency = concurrency
        self._timeout = job_timeout_s
        self._max_attempts = max_attempts
        self._backoff = retry_backoff_s
        # One thread per slot. Runs wait for a slot outside the executor, so a run never
        # sits in the executor's queue while its deadline is ticking.
        self._executor = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="ingest")
        self._slots: asyncio.Semaphore | None = None
        self._inflight: set[asyncio.Future] = set()
        self._tasks: list[asyncio.Task] = []
        self.jobs: dict[str, JobStatus] = {}

    async def start(self) -> None:
        self._slots = asyncio.Semaphore(self._concurrency)
        self._tasks = [asyncio.create_task(self._run()) for _ in range(self._concurrency)]

    async def stop(self, drain_timeout_s: float | None = None) -> None:
        """Finish queued jobs and wait for in-flight runs, for at most drain_timeout_s.

        Runs still going after that are abandoned, not killed (threads can't be).
        Their leases expire, and the fencing token refuses their commits if another
        worker has taken the key over by then.
        """
        try:
            await asyncio.wait_for(self._drain(), drain_timeout_s)
        except TimeoutError:
            pass
        finally:
            for t in self._tasks:
                t.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            self._executor.shutdown(wait=False, cancel_futures=True)

    async def _drain(self) -> None:
        await self._queue.join()
        await asyncio.gather(*self._inflight, return_exceptions=True)

    def submit(self, req: IngestionRequest) -> str:
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        try:
            self._queue.put_nowait((job_id, req))
        except asyncio.QueueFull:
            raise QueueFull("ingestion backlog full; retry with backoff") from None
        self.jobs[job_id] = JobStatus(job_id)
        return job_id

    async def _run(self) -> None:
        while True:
            job_id, req = await self._queue.get()
            try:
                await self._process(self.jobs[job_id], req)
            finally:
                self._queue.task_done()

    async def _process(self, status: JobStatus, req: IngestionRequest) -> None:
        loop = asyncio.get_running_loop()
        deadline_at: float | None = None
        for attempt in range(1, self._max_attempts + 1):
            # A slot is held until the engine thread returns, not until we stop waiting
            # for it. Otherwise every timeout adds one more concurrent model call.
            await self._slots.acquire()
            if deadline_at is None:  # waiting for capacity is the pool's problem, not the job's
                deadline_at = time.monotonic() + self._timeout
            status.state, status.attempts = "running", attempt
            ingest = functools.partial(
                self._engine.ingest, req, deadline_at=deadline_at, retry_backend_errors=attempt < self._max_attempts
            )
            run = loop.run_in_executor(self._executor, ingest)
            self._inflight.add(run)
            run.add_done_callback(lambda fut, s=status: self._finished(fut, s))
            try:
                # shield: on timeout, wait_for must not cancel `run`. A cancelled future
                # fires its callback at once and would free the slot while the thread works.
                status.result = await asyncio.wait_for(asyncio.shield(run), max(0.0, deadline_at - time.monotonic()))
                status.state = "done"
                return
            except RetryableExtractionError as exc:
                status.state, status.error = "retrying", f"attempt {attempt}: {exc}"
                pause = min(self._backoff * 2 ** (attempt - 1), deadline_at - time.monotonic())
                if pause > 0:
                    await asyncio.sleep(pause)
            except TimeoutError:
                # The thread keeps going. That is safe: if another worker takes the key
                # over after the lease expires, the fencing token refuses this run's commit.
                status.state, status.error = "timed_out", f"exceeded {self._timeout}s"
                return
            except Exception as exc:
                status.state, status.error = "error", f"{type(exc).__name__}: {exc}"
                return

    def _finished(self, run: asyncio.Future, status: JobStatus) -> None:
        self._inflight.discard(run)
        self._slots.release()
        if status.state == "timed_out" and not run.cancelled() and run.exception() is None:
            status.result, status.finished_late = run.result(), True
