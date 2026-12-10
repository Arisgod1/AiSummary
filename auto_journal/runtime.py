"""进程内运行态：采集器状态、隐私态、后台任务队列。"""
from __future__ import annotations

import queue
import threading
import time
import traceback
import uuid
from typing import Any, Callable

from .utils import get_logger, now_ts

logger = get_logger("runtime")


class StatusRegistry:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._data: dict[str, dict[str, Any]] = {}

    def set(self, key: str, state: str, **extra: Any) -> None:
        with self._lock:
            current = self._data.get(key, {})
            current.update(extra)
            current["state"] = state
            current["updated_ts"] = now_ts()
            self._data[key] = current

    def get(self, key: str, default: Any = None) -> dict[str, Any] | None:
        with self._lock:
            value = self._data.get(key)
            return dict(value) if value else default

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._data.items()}


class Job:
    def __init__(self, kind: str, manager: "JobManager"):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.state = "pending"
        self.message = "排队中"
        self.result: Any = None
        self.error = ""
        self.created_ts = now_ts()
        self.updated_ts = self.created_ts
        self._manager = manager

    def set_message(self, message: str) -> None:
        self._manager.update_job(self.id, message=message)

    def as_dict(self, include_result: bool = True) -> dict[str, Any]:
        data = {
            "id": self.id,
            "kind": self.kind,
            "state": self.state,
            "message": self.message,
            "error": self.error,
            "created_ts": self.created_ts,
            "updated_ts": self.updated_ts,
        }
        if include_result:
            data["result"] = self.result
        return data


class JobManager:
    """单线程后台任务队列，避免生成任务阻塞 Web 请求。"""

    def __init__(self, max_history: int = 50):
        self._queue: queue.Queue[tuple[Job, Callable, tuple, dict]] = queue.Queue()
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._lock = threading.RLock()
        self._max_history = max_history
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._worker, name="job-worker", daemon=True)
        self._thread.start()

    def submit(self, kind: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> str:
        job = Job(kind, self)
        with self._lock:
            self._jobs[job.id] = job
            self._order.append(job.id)
            self._prune_locked()
        self._queue.put((job, fn, args, kwargs))
        return job.id

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.as_dict() if job else None

    def list(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            ids = self._order[-limit:][::-1]
            return [self._jobs[i].as_dict() for i in ids if i in self._jobs]

    def update_job(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            for key, value in fields.items():
                setattr(job, key, value)
            job.updated_ts = now_ts()

    def _prune_locked(self) -> None:
        while len(self._order) > self._max_history:
            old_id = self._order.pop(0)
            old = self._jobs.get(old_id)
            if old and old.state in ("pending", "running"):
                self._order.append(old_id)
                break
            self._jobs.pop(old_id, None)

    def _worker(self) -> None:
        while not self._stop.is_set():
            try:
                job, fn, args, kwargs = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            self.update_job(
                job.id, state="running", message="正在生成…", updated_ts=now_ts()
            )
            try:
                result = fn(job, *args, **kwargs)
                self.update_job(
                    job.id,
                    state="done",
                    message="完成",
                    result=result,
                    updated_ts=now_ts(),
                )
            except Exception as exc:
                logger.error("任务 %s 失败: %s\n%s", job.kind, exc, traceback.format_exc(limit=4))
                self.update_job(
                    job.id,
                    state="error",
                    message="生成失败",
                    error=str(exc)[:500],
                    updated_ts=now_ts(),
                )
            finally:
                self._queue.task_done()
            with self._lock:
                self._prune_locked()

    def stop(self) -> None:
        self._stop.set()


class RuntimeState:
    def __init__(self) -> None:
        self.started_ts = now_ts()
        self.status = StatusRegistry()
        self.jobs = JobManager()
        self.stop_event = threading.Event()
        self.process_started_at = time.time()
        self.journal_lock = threading.Lock()
        self.report_lock = threading.Lock()

    def stop(self) -> None:
        self.stop_event.set()
        self.jobs.stop()
