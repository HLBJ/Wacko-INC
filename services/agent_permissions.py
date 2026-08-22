from pathlib import Path

from services.stack_registry import DEFAULT_STACK_KEY, get_stack


DANGEROUS_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    "id_rsa",
    "id_ed25519",
}

DANGEROUS_PARTS = {
    ".git",
    ".wacko",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    "bin",
    "obj",
}

CODE_EXTENSIONS = {
    ".cs",
    ".css",
    ".html",
    ".js",
    ".jsx",
    ".py",
    ".sql",
    ".ts",
    ".tsx",
    ".vue",
}

MANAGER_EXTENSIONS = {".md", ".txt", ".json"}

ROLE_SUMMARY = {
    "manager": "Planning, requirements, roadmaps, and documentation.",
    "frontend": "Frontend source, UI assets, client package files, and UI docs.",
    "backend": "Backend source, API configuration, server package files, and backend docs.",
    "fullstack": "Cross-stack engineering review, integration fixes, frontend/backend/database source, tests, and technical docs.",
    "database": "Schema design docs, ERD notes, and migration planning under db/.",
    "database_builder": "Migrations, ORM models, seed data, and database setup files.",
    "designer": "UX mockups, design specs, and design documentation under design/.",
    "security": "Security fixes, audit docs, dependency/config changes, and tests.",
    "testing": "Test files, fixtures, quality scripts, and test documentation.",
    "marketing": "Landing pages, campaign copy, keyword research, and marketing docs.",
    "support": "Knowledge base, response drafts, support docs, and ticket artifacts.",
    "coach": "Performance analysis notes and coaching proposal drafts — no source file ownership.",
}


def normalized_relative_path(relative_path: str) -> Path:
    clean = relative_path.strip().strip("\"'").replace("\\", "/")
    return Path(clean)


def _allowed_extensions_for(agent_key: str, stack_key: str) -> set[str]:
    if agent_key == "manager":
        return MANAGER_EXTENSIONS
    stack = get_stack(stack_key) or get_stack(DEFAULT_STACK_KEY) or {}
    extensions = stack.get("role_extensions", {}).get(agent_key)
    return set(extensions) if extensions else set(MANAGER_EXTENSIONS)


def validate_agent_file_write(agent_key: str, relative_path: str, stack_key: str = DEFAULT_STACK_KEY) -> tuple[bool, str]:
    path = normalized_relative_path(relative_path)
    if not str(path).strip() or str(path) == ".":
        return False, "File path is empty."
    if path.is_absolute() or ".." in path.parts:
        return False, "File path must stay inside the project and be relative."

    lower_parts = {part.lower() for part in path.parts}
    lower_name = path.name.lower()
    if lower_name in DANGEROUS_NAMES:
        return False, "Agents may not write secret or environment files."
    blocked_parts = lower_parts & DANGEROUS_PARTS
    if blocked_parts:
        return False, f"Agents may not write into protected folders: {', '.join(sorted(blocked_parts))}."

    allowed_extensions = _allowed_extensions_for(agent_key, stack_key)
    suffix = path.suffix.lower()
    if suffix and suffix not in allowed_extensions:
        return False, f"{agent_key} agent is not allowed to write {suffix or 'extensionless'} files under the {stack_key} stack."
    if not suffix and agent_key in {"manager", "marketing", "support"}:
        return False, f"{agent_key} agent may only write documentation or structured text artifacts."

    if agent_key in {"manager", "support"} and suffix in CODE_EXTENSIONS:
        return False, f"{agent_key} agent may not write application code directly."

    return True, "Allowed."


def permission_summary(agent_key: str, stack_key: str = DEFAULT_STACK_KEY) -> dict:
    return {
        "scope": ROLE_SUMMARY.get(agent_key, ROLE_SUMMARY["manager"]),
        "allowed_extensions": sorted(_allowed_extensions_for(agent_key, stack_key)),
        "protected_paths": sorted(DANGEROUS_PARTS),
        "protected_files": sorted(DANGEROUS_NAMES),
    }


def format_permission_prompt(agent_key: str, stack_key: str = DEFAULT_STACK_KEY) -> str:
    summary = permission_summary(agent_key, stack_key)
    return (
        f"Write scope: {summary['scope']}\n"
        f"Allowed file extensions: {', '.join(summary['allowed_extensions'])}\n"
        f"Protected folders: {', '.join(summary['protected_paths'])}\n"
        f"Protected files: {', '.join(summary['protected_files'])}"
    )
