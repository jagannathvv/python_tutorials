"""Cron-style pipeline scheduler.

Reconciles ``schedules`` table rows with APScheduler jobs. Triggers enqueue a PipelineRun (the
worker then picks it up) - the scheduler itself never runs heavy work. That separation is
important: schedule refresh is cheap and safe to co-locate with the web app, while the worker
can scale out on its own pods.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from accelerators.core.logger import get_logger
from webapp.crud import enqueue_run, list_active_schedules
from webapp.db import SessionLocal
from webapp.models import Schedule

log = get_logger("orchestration.scheduler")


class Scheduler:
    def __init__(self, reconcile_seconds: int = 30) -> None:
        self._sched = BackgroundScheduler(timezone="UTC")
        self._registered: dict[str, str] = {}  # schedule_id -> job_id
        self._reconcile_seconds = reconcile_seconds

    def start(self) -> None:
        self._sched.start()
        self._sched.add_job(self._reconcile, "interval", seconds=self._reconcile_seconds, id="_reconcile")
        self._reconcile()
        log.info("scheduler.started")

    def stop(self) -> None:
        self._sched.shutdown(wait=False)
        log.info("scheduler.stopped")

    # ---- reconciliation ----------------------------------------------------
    def _reconcile(self) -> None:
        """Compare DB schedules with live jobs; add/remove as needed."""
        db = SessionLocal()
        try:
            active = {s.id: s for s in list_active_schedules(db)}
            # Remove jobs whose schedule was disabled or deleted.
            for sched_id, job_id in list(self._registered.items()):
                if sched_id not in active:
                    try:
                        self._sched.remove_job(job_id)
                    except Exception:
                        pass
                    self._registered.pop(sched_id, None)
            # Add/replace jobs for every currently-active schedule.
            for sched_id, sched in active.items():
                self._register(sched)
        finally:
            db.close()

    def _register(self, sched: Schedule) -> None:
        try:
            trigger = CronTrigger.from_crontab(sched.cron, timezone=sched.timezone)
        except Exception as exc:
            log.warning("scheduler.bad_cron", schedule_id=sched.id, cron=sched.cron, error=str(exc))
            return
        job_id = f"schedule::{sched.id}"
        self._sched.add_job(
            _fire_schedule,
            trigger=trigger,
            id=job_id,
            replace_existing=True,
            kwargs={"schedule_id": sched.id, "pipeline_id": sched.pipeline_id},
        )
        self._registered[sched.id] = job_id


def _fire_schedule(schedule_id: str, pipeline_id: str) -> None:
    """APScheduler callback - enqueue a run and stamp ``last_fire_at``."""
    db = SessionLocal()
    try:
        run = enqueue_run(db, pipeline_id, triggered_by="schedule")
        s = db.get(Schedule, schedule_id)
        if s is not None:
            s.last_fire_at = datetime.now(timezone.utc)
            db.commit()
        log.info("scheduler.fired", schedule_id=schedule_id, run_id=run.id)
    finally:
        db.close()


def main() -> None:  # pragma: no cover - entry point
    from webapp.db import init_db
    init_db()
    sched = Scheduler()
    sched.start()
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        sched.stop()
