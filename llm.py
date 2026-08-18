import os

import requests
from dotenv import load_dotenv

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
OLLAMA_URL = f"{OLLAMA_BASE_URL.rstrip('/')}/api/generate"
OLLAMA_TIMEOUT_SECONDS = int(os.getenv("OLLAMA_TIMEOUT_SECONDS", "99999"))
OLLAMA_NUM_PREDICT = int(os.getenv("OLLAMA_NUM_PREDICT", "1600"))

def _agent_profiles():
    from agents.registry import AGENT_PROFILES
    return AGENT_PROFILES


def _build_model_role_aliases() -> dict:
    return {
        key: profile["model_alias"]
        for key, profile in _agent_profiles().items()
        if profile["model_alias"] is not None
    }


def _build_default_preflight_roles() -> list:
    return list(_agent_profiles().keys()) + ["developer", "reviewer"]


def __getattr__(name):
    # PEP 562 module-level lazy attribute: defers the agents.registry import until the
    # first real access of MODEL_ROLE_ALIASES/DEFAULT_PREFLIGHT_ROLES, rather than at
    # llm.py's own import time. agents.registry -> agents.developer.developer ->
    # services.ai_gateway -> "from llm import ..." (and other modules further up that
    # chain, e.g. services.agent_permissions / services.file_writer) can all be
    # mid-initialization while llm.py itself is first loading, so computing these
    # eagerly at module scope -- no matter where in the file -- can re-enter llm.py (or
    # a module in the same chain) before it has finished executing. Lazy attribute access
    # sidesteps this entirely because by the time anything actually reads
    # llm.MODEL_ROLE_ALIASES / llm.DEFAULT_PREFLIGHT_ROLES, every module in the cycle has
    # finished importing. Do not replace this with an eager module-level assignment, and
    # do not move the agents.registry import out of _agent_profiles().
    if name == "MODEL_ROLE_ALIASES":
        return _build_model_role_aliases()
    if name == "DEFAULT_PREFLIGHT_ROLES":
        return _build_default_preflight_roles()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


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
    alias = _build_model_role_aliases().get(normalized_role)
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
    roles = _build_default_preflight_roles() if required_roles is None else required_roles
    fallbacks = {key: profile["model_fallback"] for key, profile in _agent_profiles().items()}
    fallbacks["developer"] = "qwen2.5-coder:3b"
    fallbacks["reviewer"] = "qwen2.5:3b"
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
