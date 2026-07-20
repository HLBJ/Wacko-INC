from pathlib import Path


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

ROLE_ALLOWED_EXTENSIONS = {
    "manager": {".md", ".txt", ".json"},
    "frontend": {".css", ".html", ".js", ".json", ".jsx", ".md", ".ts", ".tsx", ".vue"},
    "backend": {".cs", ".csproj", ".json", ".md", ".py", ".toml", ".txt", ".yaml", ".yml"},
    "fullstack": {".cs", ".csproj", ".css", ".html", ".js", ".json", ".jsx", ".md", ".py", ".sql", ".toml", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml"},
    "database": {".cs", ".json", ".md", ".py", ".sql", ".txt"},
    "security": {".cs", ".css", ".html", ".js", ".json", ".jsx", ".md", ".py", ".sql", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml"},
    "testing": {".cs", ".css", ".html", ".js", ".json", ".jsx", ".md", ".py", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml"},
    "marketing": {".css", ".html", ".json", ".md", ".txt"},
    "support": {".json", ".md", ".txt"},
}

ROLE_SUMMARY = {
    "manager": "Planning, requirements, roadmaps, and documentation.",
    "frontend": "Frontend source, UI assets, client package files, and UI docs.",
    "backend": "Backend source, API configuration, server package files, and backend docs.",
    "fullstack": "Cross-stack engineering review, integration fixes, frontend/backend/database source, tests, and technical docs.",
    "database": "Schemas, migrations, query files, data-access code, and database docs.",
    "security": "Security fixes, audit docs, dependency/config changes, and tests.",
    "testing": "Test files, fixtures, quality scripts, and test documentation.",
    "marketing": "Landing pages, campaign copy, keyword research, and marketing docs.",
    "support": "Knowledge base, response drafts, support docs, and ticket artifacts.",
}


def normalized_relative_path(relative_path: str) -> Path:
    clean = relative_path.strip().strip("\"'").replace("\\", "/")
    return Path(clean)


def validate_agent_file_write(agent_key: str, relative_path: str) -> tuple[bool, str]:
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

    allowed_extensions = ROLE_ALLOWED_EXTENSIONS.get(agent_key, ROLE_ALLOWED_EXTENSIONS["manager"])
    suffix = path.suffix.lower()
    if suffix and suffix not in allowed_extensions:
        return False, f"{agent_key} agent is not allowed to write {suffix or 'extensionless'} files."
    if not suffix and agent_key in {"manager", "marketing", "support"}:
        return False, f"{agent_key} agent may only write documentation or structured text artifacts."

    if agent_key in {"manager", "support"} and suffix in CODE_EXTENSIONS:
        return False, f"{agent_key} agent may not write application code directly."

    return True, "Allowed."


def permission_summary(agent_key: str) -> dict:
    return {
        "scope": ROLE_SUMMARY.get(agent_key, ROLE_SUMMARY["manager"]),
        "allowed_extensions": sorted(ROLE_ALLOWED_EXTENSIONS.get(agent_key, ROLE_ALLOWED_EXTENSIONS["manager"])),
        "protected_paths": sorted(DANGEROUS_PARTS),
        "protected_files": sorted(DANGEROUS_NAMES),
    }


def format_permission_prompt(agent_key: str) -> str:
    summary = permission_summary(agent_key)
    return (
        f"Write scope: {summary['scope']}\n"
        f"Allowed file extensions: {', '.join(summary['allowed_extensions'])}\n"
        f"Protected folders: {', '.join(summary['protected_paths'])}\n"
        f"Protected files: {', '.join(summary['protected_files'])}"
    )
