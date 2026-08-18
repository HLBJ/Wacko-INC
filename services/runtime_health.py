import os
import sys
from pathlib import Path

from sqlalchemy import text

from agents.registry import AGENT_PROFILES
from database.db import DATABASE_URL, SessionLocal
from database.schema import migration_status
from llm import model_preflight, ollama_health
from services.ai_gateway import gateway_health
from services.agent_permissions import validate_agent_file_write
from services.approval_routing import ENGINEERING_AGENTS, reviewer_for_agent
from services.job_queue import active_worker_count, max_concurrent_jobs
from services.settings_service import get_settings


EXPECTED_ENGINEERING_AGENTS = {"frontend", "backend", "database", "database_builder", "security", "testing", "support", "designer"}


def _status(ok: bool) -> str:
    return "PASS" if ok else "FAIL"


def _startup_log_path() -> str:
    appdata = os.getenv("APPDATA")
    if appdata:
        return str(Path(appdata) / "wacko-inc-os" / "logs" / "startup.log")
    return ""


def _read_tail(path: Path, max_bytes: int = 80_000) -> str:
    if not path.exists() or not path.is_file():
        return ""
    size = path.stat().st_size
    with path.open("rb") as handle:
        if size > max_bytes:
            handle.seek(size - max_bytes)
        data = handle.read(max_bytes)
    return data.decode("utf-8", errors="replace")


def runtime_logs() -> dict:
    startup_log = _startup_log_path()
    path = Path(startup_log) if startup_log else None
    content = _read_tail(path) if path else ""
    return {
        "startup_log": startup_log,
        "exists": bool(path and path.exists()),
        "content": content,
        "truncated": bool(path and path.exists() and path.stat().st_size > 80_000),
    }


def _database_check() -> dict:
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1")).scalar()
        migrations = migration_status()
        ok = len(migrations.get("pending", [])) == 0
        return {
            "ok": ok,
            "status": _status(ok),
            "database_url": DATABASE_URL,
            "migrations": migrations,
            "message": "Database is reachable." if ok else "Database has pending migrations.",
        }
    except Exception as exc:
        return {
            "ok": False,
            "status": "FAIL",
            "database_url": DATABASE_URL,
            "message": str(exc),
        }
    finally:
        db.close()


def runtime_health() -> dict:
    settings = get_settings()
    database = _database_check()
    ollama = ollama_health()
    preflight = model_preflight()
    gateway = gateway_health()
    queue = {
        "active_workers": active_worker_count(),
        "max_concurrent_jobs": max_concurrent_jobs(),
    }
    package = {
        "desktop_mode": os.getenv("WACKO_DESKTOP_MODE", "false").lower() == "true",
        "app_root": os.getenv("WACKO_APP_ROOT", str(Path.cwd())),
        "data_dir": os.getenv("WACKO_DATA_DIR", ""),
        "python": sys.executable,
        "ollama_models": os.getenv("OLLAMA_MODELS", ""),
        "startup_log": _startup_log_path(),
    }

    checks = {
        "api": True,
        "database": bool(database.get("ok")),
        "ollama": bool(ollama.get("ok")),
        "models": bool(preflight.get("ok")),
        "ai_gateway": bool(gateway.get("ok")),
    }

    return {
        "ok": all(checks.values()),
        "checks": checks,
        "api": {
            "ok": True,
            "status": "PASS",
            "product": "Wacko Inc OS",
        },
        "database": database,
        "ollama": ollama,
        "model_preflight": preflight,
        "ai_gateway": gateway,
        "queue": queue,
        "settings": {
            "output_base_dir": settings.get("output_base_dir"),
            "local_only": settings.get("local_only"),
            "email_dry_run": settings.get("email_dry_run"),
            "ollama_base_url": settings.get("ollama_base_url"),
            "ollama_default_model": settings.get("ollama_default_model"),
            "ollama_manager_model": settings.get("ollama_manager_model"),
            "ollama_developer_model": settings.get("ollama_developer_model"),
            "ollama_reviewer_model": settings.get("ollama_reviewer_model"),
            "ollama_security_model": settings.get("ollama_security_model"),
            "ollama_testing_model": settings.get("ollama_testing_model"),
            "ollama_num_predict": settings.get("ollama_num_predict"),
            "wacko_port": settings.get("wacko_port"),
            "wacko_start_ollama": settings.get("wacko_start_ollama"),
            "wacko_keep_services_running": settings.get("wacko_keep_services_running"),
        },
        "package": package,
    }


def smoke_test() -> dict:
    health = runtime_health()
    roster_gaps = [
        key for key, profile in AGENT_PROFILES.items()
        if int(profile.get("years_experience", 0) or 0) <= 20
        or not profile.get("title")
        or not profile.get("task_focus")
        or not profile.get("seniority")
    ]
    permission_checks = [
        {
            "name": "frontend may write Vue source",
            "ok": validate_agent_file_write("frontend", "src/App.vue")[0],
        },
        {
            "name": "support cannot write backend code",
            "ok": not validate_agent_file_write("support", "app/main.py")[0],
        },
        {
            "name": "agents cannot write .env",
            "ok": not validate_agent_file_write("backend", ".env")[0],
        },
    ]
    hierarchy_checks = [
        {
            "name": "all agents are senior specialists with more than 20 years of experience",
            "ok": not roster_gaps,
            "detail": "complete" if not roster_gaps else ", ".join(roster_gaps),
        },
        {
            "name": "engineering reports to Senior Fullstack Engineer",
            "ok": ENGINEERING_AGENTS == EXPECTED_ENGINEERING_AGENTS and all(reviewer_for_agent(agent) == "fullstack" for agent in ENGINEERING_AGENTS),
            "detail": ", ".join(sorted(ENGINEERING_AGENTS)),
        },
        {
            "name": "Fullstack and Marketing report to Manager",
            "ok": reviewer_for_agent("fullstack") == "manager" and reviewer_for_agent("marketing") == "manager",
            "detail": "fullstack, marketing",
        },
        {
            "name": "Manager reports CEO approvals",
            "ok": reviewer_for_agent("manager") == "ceo",
            "detail": "strategy, scope, and release decisions",
        },
    ]

    checks = [
        {
            "name": "API responds",
            "ok": health["api"]["ok"],
            "detail": health["api"].get("product", ""),
        },
        {
            "name": "Database reachable and migrated",
            "ok": health["database"]["ok"],
            "detail": health["database"].get("message", ""),
        },
        {
            "name": "Ollama reachable",
            "ok": health["ollama"].get("ok", False),
            "detail": health["ollama"].get("base_url", ""),
        },
        {
            "name": "Required models installed",
            "ok": health["model_preflight"].get("ok", False),
            "detail": ", ".join(health["model_preflight"].get("missing_models", [])) or health["model_preflight"].get("message", ""),
        },
        {
            "name": "AI gateway ready",
            "ok": health["ai_gateway"].get("ok", False),
            "detail": health["ai_gateway"].get("provider", ""),
        },
        {
            "name": "Job queue capacity valid",
            "ok": health["queue"]["max_concurrent_jobs"] >= 1,
            "detail": f"{health['queue']['active_workers']}/{health['queue']['max_concurrent_jobs']} active",
        },
        *permission_checks,
        *hierarchy_checks,
    ]

    return {
        "ok": all(item["ok"] for item in checks),
        "checks": [
            {
                **item,
                "status": _status(bool(item["ok"])),
            }
            for item in checks
        ],
        "health": health,
    }
