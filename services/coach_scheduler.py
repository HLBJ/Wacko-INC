import threading
import time
from datetime import timezone

from database.db import SessionLocal
from database.models import Setting
from database.time_utils import utc_now
from services.coach_service import enqueue_coach_review
from services.settings_service import get_settings


SCHEDULER_SETTING_KEY = "coach_last_scheduled_review_at"
POLL_INTERVAL_SECONDS = 3600


def _last_review_at():
    db = SessionLocal()
    try:
        row = db.query(Setting).filter(Setting.key == SCHEDULER_SETTING_KEY).first()
        return row.value if row else None
    finally:
        db.close()


def _record_review_ran():
    db = SessionLocal()
    try:
        row = db.query(Setting).filter(Setting.key == SCHEDULER_SETTING_KEY).first()
        if row is None:
            row = Setting(key=SCHEDULER_SETTING_KEY, value=utc_now().isoformat())
            db.add(row)
        else:
            row.value = utc_now().isoformat()
        db.commit()
    finally:
        db.close()


def maybe_run_scheduled_review() -> bool:
    from datetime import datetime

    interval_days = get_settings()["coaching_review_interval_days"]
    last_at_raw = _last_review_at()

    if last_at_raw:
        last_at = datetime.fromisoformat(last_at_raw)
        if last_at.tzinfo is None:
            # _record_review_ran normally writes utc_now().isoformat(), which
            # round-trips through Setting.value's Text column with its "+00:00"
            # suffix intact (verified empirically) and so parses back tz-aware.
            # But Setting is a generic key/value store, so this key could in
            # principle be set manually (e.g. via a settings API) with a naive
            # ISO string. Guard against that the same way
            # coach_service.is_eligible_for_proposal does, since an unguarded
            # naive-vs-aware subtraction below would raise a TypeError that
            # _scheduler_loop's bare "except Exception: pass" would silently
            # swallow forever, permanently (and invisibly) disabling the
            # scheduler.
            last_at = last_at.replace(tzinfo=timezone.utc)
        elapsed_days = (utc_now() - last_at).total_seconds() / 86400
        if elapsed_days < interval_days:
            return False

    enqueue_coach_review(None, "scheduled")
    _record_review_ran()
    return True


def _scheduler_loop():
    while True:
        try:
            maybe_run_scheduled_review()
        except Exception:
            pass
        time.sleep(POLL_INTERVAL_SECONDS)


def start_scheduler_thread() -> None:
    thread = threading.Thread(target=_scheduler_loop, daemon=True)
    thread.start()
