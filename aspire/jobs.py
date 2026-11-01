"""In-memory job queue for the local API.

Processing is CPU/GPU heavy, so jobs run one at a time on a single worker thread.
The dashboard polls job status. Finished runs are saved as run folders, so nothing
is lost if the server restarts (only the job history is).
"""
from __future__ import annotations

import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime

from .pipeline import RunCancelled


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class Job:
    id: str
    label: str
    params: dict
    status: str = "queued"  # queued | running | succeeded | failed | cancelled
    created_at: str = field(default_factory=_now)
    started_at: str | None = None
    finished_at: str | None = None
    frames_done: int = 0
    frames_total: int | None = None
    run_id: str | None = None
    error: str | None = None
    cancel_requested: bool = False

    def to_dict(self) -> dict:
        data = asdict(self)
        data["progress"] = min(1.0, self.frames_done / self.frames_total) if self.frames_total else None
        return data


class JobManager:
    def __init__(self, max_history: int = 100):
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="aspire-job")
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._max_history = max_history

    def submit(self, label: str, params: dict, fn) -> Job:
        """`fn(progress, should_cancel)` does the work and returns the new run ID."""
        job = Job(id=uuid.uuid4().hex[:12], label=label, params=params)
        with self._lock:
            self._jobs[job.id] = job
            self._trim()
        self._executor.submit(self._run, job, fn)
        return job

    def _trim(self) -> None:
        finished = [j for j in self._jobs.values() if j.status in ("succeeded", "failed", "cancelled")]
        for job in finished[: max(0, len(self._jobs) - self._max_history)]:
            del self._jobs[job.id]

    def _run(self, job: Job, fn) -> None:
        with self._lock:
            if job.cancel_requested:
                job.status, job.finished_at = "cancelled", _now()
                return
            job.status, job.started_at = "running", _now()

        def progress(done: int, total: int | None) -> None:
            with self._lock:
                job.frames_done, job.frames_total = done, total

        try:
            run_id = fn(progress, lambda: job.cancel_requested)
            with self._lock:
                job.status, job.run_id = "succeeded", run_id
        except RunCancelled:
            with self._lock:
                job.status = "cancelled"
        except Exception as exc:  # reported to the dashboard, not raised
            traceback.print_exc()
            with self._lock:
                job.status, job.error = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            with self._lock:
                job.finished_at = _now()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self) -> list[dict]:
        with self._lock:
            return [job.to_dict() for job in reversed(list(self._jobs.values()))]

    def cancel(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None and job.status in ("queued", "running"):
                job.cancel_requested = True
            return job

    def shutdown(self) -> None:
        with self._lock:
            for job in self._jobs.values():
                job.cancel_requested = True
        self._executor.shutdown(wait=True)
