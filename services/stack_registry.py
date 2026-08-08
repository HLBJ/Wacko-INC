import json
import logging
import subprocess
from pathlib import Path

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
