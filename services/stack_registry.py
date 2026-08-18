import json
import logging
import subprocess
from pathlib import Path

from llm import model_for, run_model

logger = logging.getLogger(__name__)

STACKS_DIR = Path(__file__).resolve().parent.parent / "stacks"
DEFAULT_STACK_KEY = "auto"

REQUIRED_FIELDS = ("key", "name", "description", "role_extensions")


def load_stacks(stacks_dir: Path | None = None) -> dict[str, dict]:
    directory = stacks_dir or STACKS_DIR
    if not directory.exists():
        return {}

    stacks = {}
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            logger.warning("Skipping malformed stack file %s: invalid JSON (%s)", path, exc)
            continue

        missing = [field for field in REQUIRED_FIELDS if field not in data]
        if missing:
            logger.warning("Skipping malformed stack file %s: missing field(s) %s", path, ", ".join(missing))
            continue

        from agents.registry import AGENT_PROFILES

        unknown_roles = (set(data.get("role_extensions", {})) | set(data.get("ownership", {}))) - set(AGENT_PROFILES.keys())
        if unknown_roles:
            logger.warning("Stack file %s references unknown role key(s): %s", path, ", ".join(sorted(unknown_roles)))

        data.setdefault("seed_files", {})
        data.setdefault("layers", {})
        data.setdefault("ownership", {})
        data.setdefault("toolchain_check", None)
        stacks[data["key"]] = data

    return stacks


def list_stacks(stacks_dir: Path | None = None) -> dict:
    return {
        key: {"name": value["name"], "description": value["description"]}
        for key, value in load_stacks(stacks_dir).items()
    }


def get_stack(key: str, stacks_dir: Path | None = None) -> dict | None:
    return load_stacks(stacks_dir).get(key)


def detect_stack_from_path(project_dir: str) -> str:
    root = Path(project_dir)
    if (root / "backend" / "requirements.txt").exists() and (root / "frontend" / "package.json").exists():
        return "fastapi-vue"
    if (root / "requirements.txt").exists() or (root / "app" / "main.py").exists():
        return "fastapi"
    if (root / "package.json").exists():
        return "vue"
    if any(root.rglob("*.csproj")) or (root / "src" / "Program.cs").exists():
        return "dotnet-api"
    return "unknown"


def check_toolchain(stack_key: str, stacks_dir: Path | None = None) -> tuple[bool, str]:
    stack = get_stack(stack_key, stacks_dir)
    if stack is None:
        return True, ""

    checks = stack.get("toolchain_check")
    if not checks:
        return True, ""
    if isinstance(checks, dict):
        checks = [checks]

    failures = []
    for check in checks:
        command = check.get("command")
        args = check.get("args", [])
        try:
            subprocess.run([command, *args], timeout=5, capture_output=True, check=True)
        except (OSError, subprocess.SubprocessError):
            failures.append(check.get("install_hint") or f"Install {command} and ensure it is on PATH.")

    if failures:
        return False, "\n".join(failures)
    return True, ""


class ToolchainUnavailableError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def template_for(stack: str | None) -> tuple[str, dict]:
    key = (stack or DEFAULT_STACK_KEY).strip().lower()
    resolved = get_stack(key)
    if resolved is None:
        key = DEFAULT_STACK_KEY
        resolved = get_stack(DEFAULT_STACK_KEY)
    return key, resolved


def suggest_stack_for_goal(goal: str) -> str:
    stacks = load_stacks()
    candidates = {k: v for k, v in stacks.items() if k != DEFAULT_STACK_KEY}
    options = "\n".join(f"- {key}: {value['description']}" for key, value in candidates.items())
    prompt = (
        "You are choosing the best-fit project stack for a software goal.\n\n"
        f"Goal:\n{goal}\n\n"
        f"Available stacks (key: description):\n{options}\n\n"
        "Reply with ONLY the stack key from the list above that best fits this goal. "
        "No punctuation, no explanation, just the key."
    )
    model = model_for("manager", "qwen2.5:3b")
    response = run_model(model, prompt).strip().lower()
    for key in candidates:
        if key == response or key in response.split():
            return key
    if "fastapi-vue" in stacks:
        return "fastapi-vue"
    return DEFAULT_STACK_KEY


def seed_project_template(project_name: str, goal: str, stack: str | None, output_dir: str | None = None) -> dict:
    from services.architecture_contract import contract_for_stack, write_contract
    from services.file_writer import resolve_output_dir, safe_project_path
    from services.system_blueprint import ensure_blueprint

    key, _ = template_for(stack)
    selected_stack = suggest_stack_for_goal(goal) if key == DEFAULT_STACK_KEY else key

    ok, message = check_toolchain(selected_stack)
    if not ok:
        raise ToolchainUnavailableError(message)

    template = get_stack(selected_stack) or get_stack(DEFAULT_STACK_KEY)
    if template is None:
        raise RuntimeError(
            f"No stack definitions found (looked for '{selected_stack}' and fallback '{DEFAULT_STACK_KEY}'). "
            "Check that the stacks/ directory exists and contains valid stack JSON files."
        )
    project_dir = resolve_output_dir(project_name, output_dir)
    project_dir.mkdir(parents=True, exist_ok=True)

    written = []
    for relative_path, content in template.get("seed_files", {}).items():
        file_path = safe_project_path(project_dir, relative_path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        if file_path.exists():
            continue
        file_path.write_text(content.replace("{project_name}", project_name), encoding="utf-8")
        written.append(str(file_path))

    contract = contract_for_stack(project_name, selected_stack, goal)
    contract_result = write_contract(str(project_dir), contract)
    blueprint_result = ensure_blueprint(str(project_dir), project_name, goal, selected_stack)

    return {
        "stack": selected_stack,
        "template_name": template["name"],
        "project_dir": str(project_dir),
        "seed_files": written,
        "architecture": contract_result,
        "blueprint": blueprint_result,
    }
