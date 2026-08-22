import os

from database.db import SessionLocal
from database.models import Setting


DEFAULT_SETTINGS = {
    "output_base_dir": os.getenv("OUTPUT_BASE_DIR", "C:/Project"),
    "max_fix_attempts": "3",
    "max_autopilot_cycles": "8",
    "max_concurrent_jobs": "1",
    "local_only": "true",
    "auto_save_ceo_reports": "true",
    "email_dry_run": "true",
    "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
    "ollama_default_model": os.getenv("OLLAMA_DEFAULT_MODEL", "qwen2.5:3b"),
    "ollama_manager_model": os.getenv("OLLAMA_MANAGER_MODEL", "qwen2.5:3b"),
    "ollama_developer_model": os.getenv("OLLAMA_DEVELOPER_MODEL", "qwen2.5-coder:3b"),
    "ollama_reviewer_model": os.getenv("OLLAMA_REVIEWER_MODEL", "qwen2.5:3b"),
    "ollama_security_model": os.getenv("OLLAMA_SECURITY_MODEL", "qwen2.5-coder:3b"),
    "ollama_testing_model": os.getenv("OLLAMA_TESTING_MODEL", "qwen2.5-coder:3b"),
    "ollama_num_predict": os.getenv("OLLAMA_NUM_PREDICT", "1600"),
    "wacko_port": os.getenv("WACKO_PORT", "8199"),
    "wacko_start_ollama": os.getenv("WACKO_START_OLLAMA", "true"),
    "wacko_keep_services_running": os.getenv("WACKO_KEEP_SERVICES_RUNNING", "false"),
    "admin_email": os.getenv("ADMIN_EMAIL", ""),
    "smtp_host": os.getenv("SMTP_HOST", ""),
    "smtp_port": os.getenv("SMTP_PORT", "587"),
    "smtp_username": os.getenv("SMTP_USERNAME", ""),
    "smtp_password": os.getenv("SMTP_PASSWORD", ""),
    "smtp_from_email": os.getenv("SMTP_FROM_EMAIL", ""),
    "coaching_threshold": "5",
    "coaching_cooldown_days": "14",
    "coaching_review_interval_days": "7",
}


def _serialize(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _typed(key: str, value: str):
    if key in {"max_fix_attempts", "max_autopilot_cycles", "max_concurrent_jobs", "smtp_port", "ollama_num_predict", "wacko_port", "coaching_threshold", "coaching_cooldown_days", "coaching_review_interval_days"}:
        try:
            return int(value)
        except (TypeError, ValueError):
            return int(DEFAULT_SETTINGS[key])
    if key in {"local_only", "auto_save_ceo_reports", "email_dry_run", "wacko_start_ollama", "wacko_keep_services_running"}:
        return str(value).strip().lower() in {"1", "true", "yes", "on"}
    return value


def get_settings() -> dict:
    db = SessionLocal()
    try:
        rows = db.query(Setting).all()
        values = dict(DEFAULT_SETTINGS)
        values.update({row.key: row.value for row in rows})
        return {key: _typed(key, value) for key, value in values.items()}
    finally:
        db.close()


def update_settings(payload: dict) -> dict:
    allowed = set(DEFAULT_SETTINGS)
    db = SessionLocal()
    try:
        for key, value in payload.items():
            if key not in allowed or value is None:
                continue
            row = db.query(Setting).filter(Setting.key == key).first()
            if row is None:
                row = Setting(key=key, value=_serialize(value))
                db.add(row)
            else:
                row.value = _serialize(value)
        db.commit()
    finally:
        db.close()
    return get_settings()
