"""Background worker loop.

Pops work items from the DB queue (``webapp.models.WorkItem``), runs the pipeline, records
results, and publishes live events. Horizontally scalable: spin up N workers, each one claims
rows atomically via ``SELECT ... FOR UPDATE SKIP LOCKED``.
"""
from __future__ import annotations

import os
import signal
import socket
import threading
import time
from typing import Callable

from accelerators.core.logger import get_logger
from webapp.config import get_settings
from webapp.crud import claim_work, complete_work
from webapp.db import SessionLocal
from webapp.models import PipelineRun

log = get_logger("orchestration.worker")


class Worker:
    def __init__(
        self,
        worker_id: str | None = None,
        poll_seconds: int | None = None,
        runner_factory: Callable | None = None,
    ) -> None:
        s = get_settings()
        self.worker_id = worker_id or f"{socket.gethostname()}-{os.getpid()}"
        self.poll_seconds = poll_seconds or s.worker_poll_seconds
        self._stop = threading.Event()
        if runner_factory is None:
            from orchestration.runner import DBPipelineRunner
            runner_factory = DBPipelineRunner
        self._runner_factory = runner_factory

    def stop(self) -> None:
        self._stop.set()

    def run_forever(self) -> None:
        log.info("worker.start", worker_id=self.worker_id, poll_seconds=self.poll_seconds)
        self._install_signals()
        while not self._stop.is_set():
            self._tick()
            self._stop.wait(timeout=self.poll_seconds)
        log.info("worker.stop", worker_id=self.worker_id)

    def _tick(self) -> None:
        db = SessionLocal()
        try:
            item = claim_work(db, self.worker_id)
            if item is None:
                return
            run = db.get(PipelineRun, item.run_id)
            if run is None:
                complete_work(db, item, success=False, error="Run was deleted")
                return
            log.info("worker.claimed", worker_id=self.worker_id, run_id=run.id)
            try:
                self._runner_factory(db).execute(run)
                complete_work(db, item, success=True)
            except Exception as exc:
                log.exception("worker.run_failed", run_id=run.id, error=str(exc))
                complete_work(db, item, success=False, error=str(exc))
        finally:
            db.close()

    def _install_signals(self) -> None:
        if threading.current_thread() is not threading.main_thread():
            return
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, lambda *_: self.stop())
            except (ValueError, OSError):
                pass


def main() -> None:  # pragma: no cover - entry point
    from webapp.db import init_db
    init_db()
    Worker().run_forever()


if __name__ == "__main__":  # pragma: no cover
    main()
