import os

import requests
from dotenv import load_dotenv

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
OLLAMA_URL = f"{OLLAMA_BASE_URL.rstrip('/')}/api/generate"
OLLAMA_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "99999"))
OLLAMA_NUM_PREDICT = int(os.getenv("OLLAMA_NUM_PREDICT", "1600"))

MODEL_ROLE_ALIASES = {
    "frontend": "developer",
    "backend": "developer",
    "database": "developer",
    "database_builder": "developer",
    "fullstack": "developer",
    "designer": "developer",
    "marketing": "manager",
    "support": "manager",
}

DEFAULT_PREFLIGHT_ROLES = [
    "manager",
    "developer",
    "frontend",
    "backend",
    "database",
    "database_builder",
    "fullstack",
    "designer",
    "reviewer",
    "security",
    "testing",
    "marketing",
    "support",
]


def _settings() -> dict:
    try:
        from services.settings_service import get_settings

        return get_settings()
    except Exception:
        return {}


def ollama_base_url() -> str:
    settings = _settings()
    return str(settings.get("ollama_base_url") or OLLAMA_BASE_URL).rstrip("/")


def ollama_generate_url() -> str:
    return f"{ollama_base_url()}/api/generate"


def ollama_num_predict() -> int:
    settings = _settings()
    try:
        return int(settings.get("ollama_num_predict") or OLLAMA_NUM_PREDICT)
    except (TypeError, ValueError):
        return OLLAMA_NUM_PREDICT


def model_for(role: str, fallback: str) -> str:
    settings = _settings()
    normalized_role = role.lower()
    candidate_roles = [normalized_role]
    alias = MODEL_ROLE_ALIASES.get(normalized_role)
    if alias and alias not in candidate_roles:
        candidate_roles.append(alias)

    for candidate in candidate_roles:
        setting_key = f"ollama_{candidate}_model"
        if settings.get(setting_key):
            return str(settings[setting_key])

    for candidate in candidate_roles:
        env_key = f"OLLAMA_{candidate.upper()}_MODEL"
        if os.getenv(env_key):
            return os.getenv(env_key, fallback)

    if settings.get("ollama_default_model"):
        return str(settings["ollama_default_model"])
    return os.getenv("OLLAMA_DEFAULT_MODEL", fallback)


def run_model(model: str, prompt: str) -> str:
    selected_model = model
    try:
        response = requests.post(
            ollama_generate_url(),
            json={
                "model": selected_model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.2,
                    "num_predict": ollama_num_predict()
                }
            },
            timeout=OLLAMA_TIMEOUT_SECONDS
        )
        response.raise_for_status()
    except requests.Timeout as exc:
        return (
            "LOCAL_MODEL_TIMEOUT\n\n"
            f"Ollama was reached at {ollama_base_url()}, but the model did not finish within "
            f"{OLLAMA_TIMEOUT_SECONDS} seconds.\n"
            f"Model: {selected_model}\n"
            f"Error: {exc}\n\n"
            "Use a smaller model, increase OLLAMA_TIMEOUT_SECONDS, or run the task again after "
            "Ollama finishes its current work."
        )
    except requests.RequestException as exc:
        return (
            "LOCAL_MODEL_UNAVAILABLE\n\n"
            f"Ollama could not be reached at {ollama_base_url()}.\n"
            f"Model: {selected_model}\n"
            f"Error: {exc}\n\n"
            "Start Ollama and install the configured model, then run this task again."
        )

    return response.json()["response"]


def ollama_health() -> dict:
    try:
        base_url = ollama_base_url()
        response = requests.get(f"{base_url}/api/tags", timeout=10)
        response.raise_for_status()
        data = response.json()
        return {
            "ok": True,
            "base_url": base_url,
            "models": [model["name"] for model in data.get("models", [])]
        }
    except requests.RequestException as exc:
        return {
            "ok": False,
            "base_url": ollama_base_url(),
            "error": str(exc)
        }


def model_preflight(required_roles: list[str] | None = None) -> dict:
    roles = DEFAULT_PREFLIGHT_ROLES if required_roles is None else required_roles
    fallbacks = {
        "manager": "qwen2.5:3b",
        "developer": "qwen2.5-coder:3b",
        "frontend": "qwen2.5-coder:3b",
        "backend": "qwen2.5-coder:3b",
        "database": "qwen2.5-coder:3b",
        "database_builder": "qwen2.5-coder:3b",
        "fullstack": "qwen2.5-coder:3b",
        "designer": "qwen2.5-coder:3b",
        "reviewer": "qwen2.5:3b",
        "security": "qwen2.5-coder:3b",
        "testing": "qwen2.5-coder:3b",
        "marketing": "qwen2.5:3b",
        "support": "qwen2.5:3b",
    }
    required_models = {
        role: model_for(role, fallbacks.get(role, "qwen2.5-coder:3b"))
        for role in roles
    }

    if not required_models:
        return {
            "ok": True,
            "code": "NO_MODEL_WORK",
            "message": "No model-backed agent work is required.",
            "health": {},
            "required_models": {},
            "missing_models": [],
        }

    health = ollama_health()
    if not health.get("ok"):
        return {
            "ok": False,
            "code": "LOCAL_MODEL_UNAVAILABLE",
            "message": f"Ollama could not be reached at {ollama_base_url()}.",
            "health": health,
            "required_models": required_models,
            "missing_models": sorted(set(required_models.values())),
        }

    installed = set(health.get("models", []))
    missing = sorted({model for model in required_models.values() if model not in installed})
    if missing:
        return {
            "ok": False,
            "code": "LOCAL_MODEL_MISSING",
            "message": "Ollama is running, but one or more configured models are not installed.",
            "health": health,
            "required_models": required_models,
            "missing_models": missing,
        }

    return {
        "ok": True,
        "code": "LOCAL_MODEL_READY",
        "message": "Ollama is reachable and required models are installed.",
        "health": health,
        "required_models": required_models,
        "missing_models": [],
    }
