import json
from pathlib import Path

from database.db import SessionLocal
from database.models import Project
from services.file_writer import resolve_output_dir, safe_project_path
from services.stack_registry import detect_stack_from_path, get_stack


CONTRACT_JSON = ".wacko/architecture.json"
CONTRACT_MD = "ARCHITECTURE.md"

FALLBACK_LAYERS = {
    "application": "Follow the existing project structure and document any new layers.",
}
FALLBACK_OWNERSHIP = {
    "backend": ["backend/API/service files"],
    "database": ["db/schema-design.md"],
    "database_builder": ["schema/database files"],
    "frontend": ["UI/client files"],
    "designer": ["design/**"],
}


def contract_for_stack(project_name: str, stack: str, goal: str = "") -> dict:
    common = {
        "project_name": project_name,
        "stack": stack,
        "goal": goal,
        "rules": [
            "Preserve working code unless a task explicitly requires replacing it.",
            "Keep implementation changes small, reviewable, and tied to the task.",
            "When changing a shared file, update all dependent imports and tests in the same response.",
            "Agents must read project memory and recent handoffs before editing files.",
        ],
        "ownership": {
            "manager": ["ARCHITECTURE.md", ".wacko/project_memory.md", "README.md"],
            "security": ["security notes", "configuration review", "dependency and secrets findings"],
            "testing": ["tests/**", "test configuration", "test fixtures"],
            "fullstack": ["cross-cutting integration review", "release readiness sign-off"],
            "marketing": ["marketing/**", "campaign drafts and launch messaging"],
            "support": ["support/**", "customer-facing ticket responses and escalations"],
            "coach": ["performance analysis notes", "coaching proposal drafts"],
        },
        "forbidden_patterns": [
            "Do not use one class as both persistence model and API request/response schema when the framework expects separate layers.",
            "Do not hard-code production secrets or credentials.",
            "Do not add fake dependencies to silence errors without verifying the root cause.",
        ],
    }

    stack_def = get_stack(stack)
    if stack_def and stack_def.get("layers"):
        common["layers"] = stack_def["layers"]
        common["ownership"].update(stack_def.get("ownership", {}))
    else:
        common["layers"] = dict(FALLBACK_LAYERS)
        common["ownership"].update(FALLBACK_OWNERSHIP)

    return common


def contract_paths(project_dir: str) -> tuple[Path, Path]:
    root = Path(project_dir).resolve()
    return safe_project_path(root, CONTRACT_JSON), safe_project_path(root, CONTRACT_MD)


def write_contract(project_dir: str, contract: dict, overwrite: bool = False) -> dict:
    json_path, md_path = contract_paths(project_dir)
    json_path.parent.mkdir(parents=True, exist_ok=True)

    if overwrite or not json_path.exists():
        json_path.write_text(json.dumps(contract, indent=2), encoding="utf-8")

    if overwrite or not md_path.exists():
        md_path.write_text(format_contract_markdown(contract), encoding="utf-8")

    return {
        "architecture_json": str(json_path),
        "architecture_markdown": str(md_path),
    }


def ensure_contract(project_dir: str, project_name: str, stack: str = "unknown", goal: str = "") -> dict:
    json_path, _ = contract_paths(project_dir)
    if json_path.exists():
        try:
            return json.loads(json_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass

    contract = contract_for_stack(project_name, stack, goal)
    write_contract(project_dir, contract)
    return contract


def read_contract_text(project_dir: str, project_name: str, stack: str = "unknown") -> str:
    contract = ensure_contract(project_dir, project_name, stack)
    return json.dumps(contract, indent=2)


def ensure_project_contract(project_id: int, overwrite: bool = False) -> dict | None:
    db = SessionLocal()
    try:
        project = db.query(Project).filter(Project.id == project_id).first()
        if project is None:
            return None
        project_dir = project.project_path or str(resolve_output_dir(project.name))
        project_name = project.name
        goal = project.description or ""
    finally:
        db.close()

    stack = detect_stack_from_path(project_dir)
    contract = contract_for_stack(project_name, stack, goal)
    paths = write_contract(project_dir, contract, overwrite=overwrite)
    return {
        "project_id": project_id,
        "project_path": project_dir,
        "stack": stack,
        "contract": contract,
        "paths": paths,
    }


def format_contract_markdown(contract: dict) -> str:
    lines = [
        f"# {contract.get('project_name', 'Project')} Architecture",
        "",
        f"Stack: {contract.get('stack', 'unknown')}",
        "",
        "## Layers",
    ]
    for name, description in contract.get("layers", {}).items():
        lines.append(f"- **{name}:** {description}")

    lines.extend(["", "## Ownership"])
    for role, paths in contract.get("ownership", {}).items():
        lines.append(f"- **{role}:** {', '.join(paths)}")

    lines.extend(["", "## Rules"])
    for rule in contract.get("rules", []):
        lines.append(f"- {rule}")

    lines.extend(["", "## Forbidden Patterns"])
    for pattern in contract.get("forbidden_patterns", []):
        lines.append(f"- {pattern}")

    return "\n".join(lines) + "\n"
