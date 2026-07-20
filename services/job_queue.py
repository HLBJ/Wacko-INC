import subprocess
import sys
from pathlib import Path

from database.db import SessionLocal
from database.models import Job
from services.job_event_service import record_job_event
from services.job_service import set_process_id
from services.settings_service import get_settings


def max_concurrent_jobs() -> int:
    try:
        value = int(get_settings().get("max_concurrent_jobs", 1) or 1)
    except (TypeError, ValueError):
        value = 1
    return max(1, min(value, 8))


def active_worker_count() -> int:
    db = SessionLocal()
    try:
        return (
            db.query(Job)
            .filter(
                (Job.status == "RUNNING")
                | ((Job.status == "PENDING") & (Job.process_id.isnot(None)))
            )
            .count()
        )
    finally:
        db.close()


def next_pending_job() -> Job | None:
    db = SessionLocal()
    try:
        return (
            db.query(Job)
            .filter(Job.status == "PENDING", Job.process_id.is_(None), Job.cancel_requested == 0)
            .order_by(Job.created_at.asc(), Job.id.asc())
            .first()
        )
    finally:
        db.close()


def start_worker_process(job_id: int) -> int:
    process = subprocess.Popen(
        [sys.executable, "-m", "services.job_worker", str(job_id)],
        cwd=str(Path.cwd()),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    set_process_id(job_id, process.pid)
    return process.pid


def start_job_or_queue(job_id: int) -> dict:
    limit = max_concurrent_jobs()
    active = active_worker_count()
    if active >= limit:
        job = _job_snapshot(job_id)
        record_job_event(job_id, job.get("project_id"), f"Job queued. Active workers: {active}/{limit}.")
        return {"status": "QUEUED", "active_workers": active, "max_concurrent_jobs": limit}

    pid = start_worker_process(job_id)
    job = _job_snapshot(job_id)
    record_job_event(job_id, job.get("project_id"), f"Worker process started with PID {pid}.")
    return {"status": "STARTED", "process_id": pid, "active_workers": active + 1, "max_concurrent_jobs": limit}


def start_next_queued_job() -> dict | None:
    if active_worker_count() >= max_concurrent_jobs():
        return None
    job = next_pending_job()
    if job is None:
        return None
    return start_job_or_queue(job.id)


def _job_snapshot(job_id: int) -> dict:
    db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if job is None:
            return {}
        return {
            "id": job.id,
            "project_id": job.project_id,
            "status": job.status,
        }
    finally:
        db.close()
