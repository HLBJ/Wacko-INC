import json
import logging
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
