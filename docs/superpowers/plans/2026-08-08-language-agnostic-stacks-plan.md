# Language-Agnostic Project Stacks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the hardcoded 4-template stack system (`project_templates.py`, `architecture_contract.py`'s if/elif chain, `agent_permissions.py`'s per-role extension allowlist) with a pluggable, file-based stack registry, so adding a new language/framework is a JSON file addition instead of a Python code change, and file-write permissions vary by the project's actual stack instead of being globally hardcoded per role.

**Architecture:** One new module `services/stack_registry.py` loads stack definitions from `stacks/*.json` (name, seed files, architecture layers/ownership, per-role file extensions, optional toolchain check). `architecture_contract.py` and `agent_permissions.py` are rewritten to source their stack-specific data from the registry instead of hardcoded Python dicts, keeping their existing public function signatures so most call sites are untouched. A project's confirmed stack is persisted on `Project.stack` at creation time (a new column) so later agent runs don't need to re-detect it from disk. Stack selection becomes a two-step flow: the backend suggests a stack via one local-LLM call (`suggest_stack_for_goal`), the CEO confirms or overrides it in the existing template dropdown before the project is created.

**Tech Stack:** FastAPI + SQLAlchemy (SQLite) backend, Vue 3 (single-file `App.vue`) frontend, local Ollama models via `llm.py`.

## Global Constraints

- No paid/cloud LLM APIs — `suggest_stack_for_goal` must use the existing local `llm.run_model`/`llm.model_for` path, same as every other agent call in this codebase.
- Preserve exact current behavior for the 4 existing stacks (`fastapi`, `vue`, `fastapi-vue`, `dotnet-api`) and the `auto` pseudo-stack — this is a lossless format migration, not a behavior change, for anything already working today.
- Toolchain checks run once, at project creation, never re-checked later (explicit decision — re-checking on every agent dispatch was ruled out as unnecessary overhead for a single local user).
- A stack's `toolchain_check` field may be a single `{command, args, install_hint}` object OR a list of such objects (needed because `fastapi-vue` requires both Python and Node) — `check_toolchain` must normalize both shapes. This generalizes the single-object example in the design spec; it does not contradict it.
- `services/project_completeness.py`'s own hardcoded per-stack file-requirement dict (used for completeness audits, a separate concern from stack selection/permissions) is explicitly **out of scope** for this plan — do not touch it.
- Avoid circular imports: `services/stack_registry.py` must NOT import `services/file_writer.py`, `services/architecture_contract.py`, or `services/system_blueprint.py` at module level (those modules — via `agent_permissions.py`/`architecture_contract.py` — end up importing `stack_registry` at module level, so the reverse direction must be a deferred import inside the function body that needs it, not a top-of-file import).
- Existing tests calling `validate_agent_file_write(role, path)` and `write_agent_output(...)` with no stack argument must keep passing unchanged — both functions default their new `stack_key` parameter to `"auto"`, whose migrated permissions are a verbatim copy of today's global `ROLE_ALLOWED_EXTENSIONS`.
- Test command for one test: `python -m unittest tests.test_foundation_services.FoundationServiceTests.<test_name> -v` (run from repo root). Full suite: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests` (this is exactly what `scripts/check.ps1` runs).
- Frontend has no automated test runner. Verification for frontend changes is `npm run build:ui` (Vite build must succeed) — already part of `scripts/check.ps1`. If `npm run build:ui` fails with a Node syntax error like `Unexpected token '||='`, the active Node version (check with `node --version`) is too old for Vite 6 (needs Node 18+) — switch with `nvm use 18.18.2` (or any installed 18+/20+/24+ version) before retrying; this is an environment issue, not a code defect.

---

### Task 1: `stack_registry` core loader

**Files:**
- Create: `services/stack_registry.py`
- Test: `tests/test_foundation_services.py` (append before the final `if __name__ == "__main__":` block)

**Interfaces:**
- Produces: `services.stack_registry.load_stacks(stacks_dir: Path | None = None) -> dict[str, dict]`, `list_stacks(stacks_dir: Path | None = None) -> dict`, `get_stack(key: str, stacks_dir: Path | None = None) -> dict | None`, `DEFAULT_STACK_KEY = "auto"`, `STACKS_DIR` (module-level `Path` constant pointing at `<repo_root>/stacks`).
- A stack definition file must have `key`, `name`, `description`, `role_extensions` (required); `seed_files`, `layers`, `ownership`, `toolchain_check` are optional and default to `{}`/`{}`/`{}`/`None` when absent.
- A malformed file (invalid JSON, or missing a required field) is logged via `logging.getLogger(__name__).warning(...)` naming the file and the problem, and skipped — it must not prevent other valid files from loading or raise out of `load_stacks`.

- [ ] **Step 1: Write the failing test**

Add this import to `tests/test_foundation_services.py`'s existing `import` block near the top (alongside the other `import json`/`import tempfile` style imports — check the file's current top-of-file imports and add near them):

```python
from services import stack_registry
```

Append this test method before the trailing `if __name__ == "__main__":` block:

```python
    def test_stack_registry_loads_valid_files_and_skips_malformed_ones(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stacks_dir = Path(temp_dir)
            (stacks_dir / "widget.json").write_text(json.dumps({
                "key": "widget",
                "name": "Widget Stack",
                "description": "A test stack.",
                "role_extensions": {"backend": [".widget"]},
            }), encoding="utf-8")
            (stacks_dir / "broken.json").write_text(json.dumps({
                "key": "broken",
                "name": "Broken Stack",
            }), encoding="utf-8")
            (stacks_dir / "not-json.json").write_text("{not valid json", encoding="utf-8")

            loaded = stack_registry.load_stacks(stacks_dir)

            self.assertEqual(set(loaded.keys()), {"widget"})
            self.assertEqual(loaded["widget"]["role_extensions"], {"backend": [".widget"]})
            self.assertEqual(loaded["widget"].get("seed_files"), {})

            listed = stack_registry.list_stacks(stacks_dir)
            self.assertEqual(listed, {"widget": {"name": "Widget Stack", "description": "A test stack."}})

            self.assertEqual(stack_registry.get_stack("widget", stacks_dir)["key"], "widget")
            self.assertIsNone(stack_registry.get_stack("missing", stacks_dir))
```

Check `tests/test_foundation_services.py`'s current imports for `json`, `tempfile`, and `Path` (from `pathlib`) — they are already used by other tests in this file (e.g. `test_agent_output_writer_skips_disallowed_files` uses `tempfile` and `Path`). If `json` is not already imported at the top, add `import json` alongside the existing top-of-file imports.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_stack_registry_loads_valid_files_and_skips_malformed_ones -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'services.stack_registry'`

- [ ] **Step 3: Implement the loader**

Create `services/stack_registry.py`:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_stack_registry_loads_valid_files_and_skips_malformed_ones -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/stack_registry.py tests/test_foundation_services.py
git commit -m "feat: add stack_registry loader for pluggable project stack definitions"
```

---

### Task 2: Built-in stack files + `detect_stack_from_path`

**Files:**
- Create: `stacks/auto.json`, `stacks/fastapi.json`, `stacks/vue.json`, `stacks/fastapi-vue.json`, `stacks/dotnet-api.json`
- Modify: `services/stack_registry.py` (add `detect_stack_from_path`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `load_stacks`, `get_stack` (Task 1).
- Produces: `services.stack_registry.detect_stack_from_path(project_dir: str) -> str` — returns a matching stack's `key`, or `"unknown"` if no loaded stack's `seed_files` fingerprint matches.

- [ ] **Step 1: Create the built-in stack files**

Create `stacks/auto.json` (preserves today's global, stack-independent permissions — this is the fallback/default stack):

```json
{
  "key": "auto",
  "name": "Auto Select",
  "description": "Let the Manager choose the best structure from the goal.",
  "seed_files": {},
  "layers": {
    "application": "Follow the existing project structure and document any new layers."
  },
  "ownership": {
    "backend": ["backend/API/service files"],
    "database": ["schema/database files"],
    "frontend": ["UI/client files"]
  },
  "role_extensions": {
    "frontend": [".css", ".html", ".js", ".json", ".jsx", ".md", ".ts", ".tsx", ".vue"],
    "backend": [".cs", ".csproj", ".json", ".md", ".py", ".toml", ".txt", ".yaml", ".yml"],
    "fullstack": [".cs", ".csproj", ".css", ".html", ".js", ".json", ".jsx", ".md", ".py", ".sql", ".toml", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml"],
    "database": [".cs", ".json", ".md", ".py", ".sql", ".txt"],
    "security": [".cs", ".css", ".html", ".js", ".json", ".jsx", ".md", ".py", ".sql", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml"],
    "testing": [".cs", ".css", ".html", ".js", ".json", ".jsx", ".md", ".py", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml"],
    "marketing": [".css", ".html", ".json", ".md", ".txt"],
    "support": [".json", ".md", ".txt"]
  },
  "toolchain_check": null
}
```

Create `stacks/fastapi.json`:

```json
{
  "key": "fastapi",
  "name": "Python FastAPI API",
  "description": "Backend API with FastAPI, SQLite-ready structure, and pytest.",
  "seed_files": {
    "README.md": "# {project_name}\n\nFastAPI backend generated by Wacko Inc OS.\n",
    "requirements.txt": "fastapi\nuvicorn\nsqlalchemy\npydantic\npython-dotenv\npytest\n",
    ".env.example": "DATABASE_URL=sqlite:///app.db\n",
    "app/main.py": "from fastapi import FastAPI\n\napp = FastAPI(title=\"{project_name}\")\n\n\n@app.get(\"/health\")\ndef health():\n    return {\"status\": \"ok\"}\n",
    "app/__init__.py": "",
    "tests/test_health.py": "from app.main import health\n\n\ndef test_health():\n    assert health() == {\"status\": \"ok\"}\n"
  },
  "layers": {
    "api": "app/main.py and app/routes.py expose HTTP endpoints.",
    "schemas": "app/schemas.py contains Pydantic request and response models.",
    "persistence": "app/models.py contains SQLAlchemy ORM models only.",
    "database": "app/database.py owns engine/session/get_db setup.",
    "services": "app/*_service.py contains business integrations such as email.",
    "tests": "tests/ contains deterministic tests that do not require external paid services."
  },
  "ownership": {
    "backend": ["app/main.py", "app/routes.py", "app/schemas.py", "app/*_service.py", "tests/**"],
    "database": ["app/database.py", "app/models.py", "migrations/**"],
    "frontend": ["static/**", "templates/**"]
  },
  "role_extensions": {
    "backend": [".py", ".txt", ".md", ".json", ".toml", ".yaml", ".yml"],
    "database": [".py", ".sql", ".md", ".txt", ".json"],
    "frontend": [".html", ".css", ".js", ".md", ".json"],
    "fullstack": [".py", ".sql", ".html", ".css", ".js", ".txt", ".md", ".json", ".toml", ".yaml", ".yml"],
    "security": [".py", ".sql", ".html", ".css", ".js", ".json", ".yaml", ".yml", ".md", ".txt"],
    "testing": [".py", ".md", ".txt", ".json"],
    "marketing": [".css", ".html", ".json", ".md", ".txt"],
    "support": [".json", ".md", ".txt"]
  },
  "toolchain_check": {
    "command": "python",
    "args": ["--version"],
    "install_hint": "Install Python 3.10+ and ensure `python` is on PATH."
  }
}
```

Create `stacks/vue.json`:

```json
{
  "key": "vue",
  "name": "Vue 3 App",
  "description": "Vue/Vite frontend skeleton ready for Vuetify or PrimeVue.",
  "seed_files": {
    "README.md": "# {project_name}\n\nVue frontend generated by Wacko Inc OS.\n",
    "package.json": "{\n  \"scripts\": {\"dev\": \"vite\", \"build\": \"vite build\", \"preview\": \"vite preview\"},\n  \"dependencies\": {\"@vitejs/plugin-vue\": \"latest\", \"vite\": \"latest\", \"vue\": \"latest\"},\n  \"devDependencies\": {}\n}\n",
    "index.html": "<div id=\"app\"></div><script type=\"module\" src=\"/src/main.js\"></script>\n",
    "src/main.js": "import { createApp } from 'vue'\nimport App from './App.vue'\nimport './styles.css'\n\ncreateApp(App).mount('#app')\n",
    "src/App.vue": "<template>\n  <main class=\"app-shell\">\n    <h1>{project_name}</h1>\n  </main>\n</template>\n",
    "src/styles.css": "body { margin: 0; font-family: Segoe UI, Arial, sans-serif; }\n"
  },
  "layers": {
    "frontend": "src contains Vue UI components, state, routes, and client services.",
    "build": "package.json and Vite config own frontend build behavior.",
    "tests": "frontend tests should cover user-visible behavior."
  },
  "ownership": {
    "frontend": ["src/**", "index.html", "package.json", "vite.config.*"],
    "backend": ["api client stubs only when required"],
    "database": ["no database ownership unless project adds a backend"]
  },
  "role_extensions": {
    "frontend": [".css", ".html", ".js", ".json", ".jsx", ".md", ".ts", ".tsx", ".vue"],
    "fullstack": [".css", ".html", ".js", ".json", ".jsx", ".md", ".ts", ".tsx", ".vue", ".txt"],
    "security": [".css", ".html", ".js", ".json", ".jsx", ".md", ".ts", ".tsx", ".vue", ".txt"],
    "testing": [".css", ".html", ".js", ".json", ".jsx", ".md", ".ts", ".tsx", ".txt"],
    "marketing": [".css", ".html", ".json", ".md", ".txt"],
    "support": [".json", ".md", ".txt"]
  },
  "toolchain_check": {
    "command": "node",
    "args": ["--version"],
    "install_hint": "Install Node.js 18+ and ensure `node` is on PATH."
  }
}
```

Create `stacks/fastapi-vue.json`:

```json
{
  "key": "fastapi-vue",
  "name": "FastAPI + Vue",
  "description": "Full-stack app with FastAPI backend and Vue frontend folders.",
  "seed_files": {
    "README.md": "# {project_name}\n\nFull-stack FastAPI + Vue project generated by Wacko Inc OS.\n",
    "backend/requirements.txt": "fastapi\nuvicorn\nsqlalchemy\npydantic\npython-dotenv\npytest\n",
    "backend/app/main.py": "from fastapi import FastAPI\nfrom fastapi.middleware.cors import CORSMiddleware\n\napp = FastAPI(title=\"{project_name} API\")\napp.add_middleware(CORSMiddleware, allow_origins=[\"*\"], allow_methods=[\"*\"], allow_headers=[\"*\"])\n\n\n@app.get(\"/health\")\ndef health():\n    return {\"status\": \"ok\"}\n",
    "backend/app/__init__.py": "",
    "backend/tests/test_health.py": "from app.main import health\n\n\ndef test_health():\n    assert health() == {\"status\": \"ok\"}\n",
    "frontend/package.json": "{\n  \"scripts\": {\"dev\": \"vite\", \"build\": \"vite build\", \"preview\": \"vite preview\"},\n  \"dependencies\": {\"@vitejs/plugin-vue\": \"latest\", \"vite\": \"latest\", \"vue\": \"latest\"},\n  \"devDependencies\": {}\n}\n",
    "frontend/index.html": "<div id=\"app\"></div><script type=\"module\" src=\"/src/main.js\"></script>\n",
    "frontend/src/main.js": "import { createApp } from 'vue'\nimport App from './App.vue'\n\ncreateApp(App).mount('#app')\n",
    "frontend/src/App.vue": "<template><main><h1>{project_name}</h1></main></template>\n"
  },
  "layers": {
    "backend_api": "backend/app/main.py and backend/app/routes.py expose HTTP endpoints.",
    "backend_schemas": "backend/app/schemas.py contains Pydantic request and response models.",
    "backend_persistence": "backend/app/models.py contains SQLAlchemy ORM models only.",
    "backend_database": "backend/app/database.py owns engine/session/get_db setup.",
    "frontend": "frontend/src contains Vue UI components and client code.",
    "tests": "backend/tests and frontend tests contain deterministic checks."
  },
  "ownership": {
    "backend": ["backend/app/main.py", "backend/app/routes.py", "backend/app/schemas.py", "backend/app/*_service.py", "backend/tests/**"],
    "database": ["backend/app/database.py", "backend/app/models.py", "backend/migrations/**"],
    "frontend": ["frontend/**"]
  },
  "role_extensions": {
    "backend": [".py", ".json", ".md", ".toml", ".txt", ".yaml", ".yml"],
    "database": [".py", ".sql", ".md", ".txt", ".json"],
    "frontend": [".css", ".html", ".js", ".json", ".jsx", ".md", ".ts", ".tsx", ".vue"],
    "fullstack": [".css", ".html", ".js", ".json", ".jsx", ".md", ".py", ".sql", ".toml", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml"],
    "security": [".css", ".html", ".js", ".json", ".jsx", ".md", ".py", ".sql", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml"],
    "testing": [".css", ".html", ".js", ".json", ".jsx", ".md", ".py", ".ts", ".tsx", ".txt", ".vue", ".yaml", ".yml"],
    "marketing": [".css", ".html", ".json", ".md", ".txt"],
    "support": [".json", ".md", ".txt"]
  },
  "toolchain_check": [
    {
      "command": "python",
      "args": ["--version"],
      "install_hint": "Install Python 3.10+ and ensure `python` is on PATH."
    },
    {
      "command": "node",
      "args": ["--version"],
      "install_hint": "Install Node.js 18+ and ensure `node` is on PATH."
    }
  ]
}
```

Create `stacks/dotnet-api.json`:

```json
{
  "key": "dotnet-api",
  "name": ".NET 8 Web API",
  "description": "ASP.NET Core style API skeleton.",
  "seed_files": {
    "README.md": "# {project_name}\n\n.NET API project generated by Wacko Inc OS.\n",
    "src/Program.cs": "var builder = WebApplication.CreateBuilder(args);\nbuilder.Services.AddEndpointsApiExplorer();\nvar app = builder.Build();\napp.MapGet(\"/health\", () => Results.Ok(new { status = \"ok\" }));\napp.Run();\n",
    "src/appsettings.json": "{\n  \"Logging\": {\"LogLevel\": {\"Default\": \"Information\"}}\n}\n"
  },
  "layers": {
    "api": "src/Program.cs and controllers/endpoints expose HTTP behavior.",
    "domain": "domain models and services own business logic.",
    "persistence": "EF Core DbContext and migrations own database behavior.",
    "tests": "test projects verify API and domain behavior."
  },
  "ownership": {
    "backend": ["src/**", "tests/**"],
    "database": ["DbContext", "migrations/**", "entity configurations"],
    "frontend": ["no frontend ownership unless project adds a UI"]
  },
  "role_extensions": {
    "backend": [".cs", ".csproj", ".json", ".md", ".toml", ".txt", ".yaml", ".yml"],
    "database": [".cs", ".sql", ".json", ".md", ".txt"],
    "fullstack": [".cs", ".csproj", ".sql", ".json", ".md", ".txt", ".yaml", ".yml"],
    "security": [".cs", ".csproj", ".sql", ".json", ".md", ".txt", ".yaml", ".yml"],
    "testing": [".cs", ".csproj", ".json", ".md", ".txt", ".yaml", ".yml"],
    "marketing": [".css", ".html", ".json", ".md", ".txt"],
    "support": [".json", ".md", ".txt"]
  },
  "toolchain_check": {
    "command": "dotnet",
    "args": ["--version"],
    "install_hint": "Install the .NET 8 SDK and ensure `dotnet` is on PATH."
  }
}
```

- [ ] **Step 2: Write the failing test for `detect_stack_from_path`**

Append to `tests/test_foundation_services.py`:

```python
    def test_detect_stack_from_path_matches_builtin_fingerprints(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)

            fastapi_dir = root / "fastapi_project"
            (fastapi_dir / "app").mkdir(parents=True)
            (fastapi_dir / "app" / "main.py").write_text("", encoding="utf-8")
            self.assertEqual(stack_registry.detect_stack_from_path(str(fastapi_dir)), "fastapi")

            vue_dir = root / "vue_project"
            vue_dir.mkdir()
            (vue_dir / "package.json").write_text("{}", encoding="utf-8")
            (vue_dir / "index.html").write_text("", encoding="utf-8")
            self.assertEqual(stack_registry.detect_stack_from_path(str(vue_dir)), "vue")

            fullstack_dir = root / "fastapi_vue_project"
            (fullstack_dir / "backend" / "app").mkdir(parents=True)
            (fullstack_dir / "backend" / "app" / "main.py").write_text("", encoding="utf-8")
            (fullstack_dir / "frontend").mkdir()
            (fullstack_dir / "frontend" / "package.json").write_text("{}", encoding="utf-8")
            self.assertEqual(stack_registry.detect_stack_from_path(str(fullstack_dir)), "fastapi-vue")

            dotnet_dir = root / "dotnet_project"
            (dotnet_dir / "src").mkdir(parents=True)
            (dotnet_dir / "src" / "Program.cs").write_text("", encoding="utf-8")
            self.assertEqual(stack_registry.detect_stack_from_path(str(dotnet_dir)), "dotnet-api")

            empty_dir = root / "unknown_project"
            empty_dir.mkdir()
            self.assertEqual(stack_registry.detect_stack_from_path(str(empty_dir)), "unknown")
```

- [ ] **Step 3: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_detect_stack_from_path_matches_builtin_fingerprints -v`
Expected: FAIL — `AttributeError: module 'services.stack_registry' has no attribute 'detect_stack_from_path'`

- [ ] **Step 4: Implement `detect_stack_from_path`**

Append to `services/stack_registry.py`:

```python
def detect_stack_from_path(project_dir: str) -> str:
    root = Path(project_dir)
    if (root / "backend" / "app" / "main.py").exists() and (root / "frontend" / "package.json").exists():
        return "fastapi-vue"
    if (root / "requirements.txt").exists() or (root / "app" / "main.py").exists():
        return "fastapi"
    if (root / "package.json").exists():
        return "vue"
    if any(root.rglob("*.csproj")) or (root / "src" / "Program.cs").exists():
        return "dotnet-api"
    return "unknown"
```

This mirrors the fingerprint order already used today (`architecture_contract.py:100-110` before this plan), checking the more specific full-stack fingerprint before the single-stack ones — it is deliberately fingerprint-based rather than iterating `load_stacks()`'s `seed_files` keys generically, since a generic "any seed file exists" match is ambiguous (e.g. both `fastapi` and `fastapi-vue` seed a `README.md`).

- [ ] **Step 5: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_detect_stack_from_path_matches_builtin_fingerprints -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add stacks/ services/stack_registry.py tests/test_foundation_services.py
git commit -m "feat: migrate built-in project stacks to pluggable stack files"
```

---

### Task 3: Toolchain check

**Files:**
- Modify: `services/stack_registry.py`
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `get_stack` (Task 1).
- Produces: `services.stack_registry.check_toolchain(stack_key: str) -> tuple[bool, str]` (`(True, "")` on success or when the stack has no `toolchain_check`; `(False, "<install hints joined by newline>")` on failure), `services.stack_registry.ToolchainUnavailableError(Exception)` with a `.message` attribute.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_check_toolchain_reports_missing_command_and_skips_when_absent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stacks_dir = Path(temp_dir)
            (stacks_dir / "no-check.json").write_text(json.dumps({
                "key": "no-check",
                "name": "No Check Stack",
                "description": "Needs no toolchain.",
                "role_extensions": {"backend": [".txt"]},
            }), encoding="utf-8")
            (stacks_dir / "missing-tool.json").write_text(json.dumps({
                "key": "missing-tool",
                "name": "Missing Tool Stack",
                "description": "Needs a tool that is not installed.",
                "role_extensions": {"backend": [".txt"]},
                "toolchain_check": {
                    "command": "definitely-not-a-real-command-xyz",
                    "args": ["--version"],
                    "install_hint": "Install the definitely-not-a-real-command-xyz CLI.",
                },
            }), encoding="utf-8")
            (stacks_dir / "installed-tool.json").write_text(json.dumps({
                "key": "installed-tool",
                "name": "Installed Tool Stack",
                "description": "Needs Python, which is installed in this test environment.",
                "role_extensions": {"backend": [".py"]},
                "toolchain_check": {"command": "python", "args": ["--version"], "install_hint": "Install Python."},
            }), encoding="utf-8")

            ok, message = stack_registry.check_toolchain("no-check", stacks_dir=stacks_dir)
            self.assertTrue(ok)
            self.assertEqual(message, "")

            ok, message = stack_registry.check_toolchain("missing-tool", stacks_dir=stacks_dir)
            self.assertFalse(ok)
            self.assertIn("definitely-not-a-real-command-xyz", message)

            ok, message = stack_registry.check_toolchain("installed-tool", stacks_dir=stacks_dir)
            self.assertTrue(ok)
            self.assertEqual(message, "")

            error = stack_registry.ToolchainUnavailableError("Install X.")
            self.assertEqual(error.message, "Install X.")
            self.assertEqual(str(error), "Install X.")
```

Note: `check_toolchain` needs an optional `stacks_dir` keyword so this test can point it at the fixture directory instead of the real `stacks/` folder — add this parameter in Step 3 below.

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_check_toolchain_reports_missing_command_and_skips_when_absent -v`
Expected: FAIL — `AttributeError: module 'services.stack_registry' has no attribute 'check_toolchain'`

- [ ] **Step 3: Implement `check_toolchain` and `ToolchainUnavailableError`**

Append to `services/stack_registry.py` (add `import subprocess` to the top of the file alongside the existing `import json`/`import logging` lines):

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_check_toolchain_reports_missing_command_and_skips_when_absent -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/stack_registry.py tests/test_foundation_services.py
git commit -m "feat: add toolchain availability check to stack_registry"
```

---

### Task 4: `suggest_stack_for_goal` + `seed_project_template` + `template_for`, remove `project_templates.py`

**Files:**
- Modify: `services/stack_registry.py`
- Delete: `services/project_templates.py`
- Modify: `services/company_service.py:11` (import), `api/main.py:47` (import), `api/main.py:172-174` (`/api/templates` endpoint)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `load_stacks`, `get_stack`, `check_toolchain`, `ToolchainUnavailableError` (Tasks 1-3); `services.architecture_contract.contract_for_stack`, `services.architecture_contract.write_contract` (deferred import — see Global Constraints); `services.file_writer.resolve_output_dir`, `services.file_writer.safe_project_path` (deferred import); `services.system_blueprint.ensure_blueprint` (deferred import); `llm.model_for`, `llm.run_model`.
- Produces: `services.stack_registry.template_for(stack: str | None) -> tuple[str, dict]`, `services.stack_registry.suggest_stack_for_goal(goal: str) -> str`, `services.stack_registry.seed_project_template(project_name: str, goal: str, stack: str | None, output_dir: str | None = None) -> dict` (same return shape as the old `project_templates.seed_project_template`: `{"stack", "template_name", "project_dir", "seed_files", "architecture", "blueprint"}`), raises `ToolchainUnavailableError` when the resolved stack's toolchain check fails.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_template_for_falls_back_to_auto_for_unknown_stack(self):
        key, template = stack_registry.template_for("not-a-real-stack")
        self.assertEqual(key, "auto")
        self.assertEqual(template["name"], "Auto Select")

        key, template = stack_registry.template_for("fastapi")
        self.assertEqual(key, "fastapi")
        self.assertEqual(template["name"], "Python FastAPI API")

    def test_suggest_stack_for_goal_returns_registered_key_or_falls_back(self):
        with patch("services.stack_registry.run_model", return_value="fastapi-vue"):
            self.assertEqual(stack_registry.suggest_stack_for_goal("Build a CRM with a UI and an API"), "fastapi-vue")

        with patch("services.stack_registry.run_model", return_value="LOCAL_MODEL_UNAVAILABLE\n\nOllama could not be reached."):
            self.assertEqual(stack_registry.suggest_stack_for_goal("Build anything"), "auto")

    def test_seed_project_template_writes_files_and_blocks_on_missing_toolchain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = stack_registry.seed_project_template("Widget Co", "Build a REST API", "fastapi", output_dir=temp_dir)

            self.assertEqual(result["stack"], "fastapi")
            self.assertTrue((Path(result["project_dir"]) / "app" / "main.py").exists())
            self.assertTrue((Path(result["project_dir"]) / "ARCHITECTURE.md").exists())

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("services.stack_registry.check_toolchain", return_value=(False, "Install a JDK.")):
                with self.assertRaises(stack_registry.ToolchainUnavailableError) as raised:
                    stack_registry.seed_project_template("Widget Co", "Build a REST API", "fastapi", output_dir=temp_dir)
                self.assertEqual(raised.exception.message, "Install a JDK.")
```

Check `tests/test_foundation_services.py`'s existing top-of-file imports for `from unittest.mock import patch` — it is already used elsewhere in this file (e.g. `test_approval_review_package_includes_comments` patches functions in `services.approval_service`). Add the import only if it is not already present.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_template_for_falls_back_to_auto_for_unknown_stack tests.test_foundation_services.FoundationServiceTests.test_suggest_stack_for_goal_returns_registered_key_or_falls_back tests.test_foundation_services.FoundationServiceTests.test_seed_project_template_writes_files_and_blocks_on_missing_toolchain -v`
Expected: FAIL — `AttributeError: module 'services.stack_registry' has no attribute 'template_for'`

- [ ] **Step 3: Implement `template_for`, `suggest_stack_for_goal`, and `seed_project_template`**

Add `from llm import model_for, run_model` to the top of `services/stack_registry.py`, alongside the existing `import json`/`import logging`/`import subprocess` lines. Then append:

```python
def template_for(stack: str | None) -> tuple[str, dict]:
    key = (stack or DEFAULT_STACK_KEY).strip().lower()
    resolved = get_stack(key)
    if resolved is None:
        key = DEFAULT_STACK_KEY
        resolved = get_stack(DEFAULT_STACK_KEY)
    return key, resolved


def suggest_stack_for_goal(goal: str) -> str:
    stacks = load_stacks()
    options = "\n".join(f"- {key}: {value['description']}" for key, value in stacks.items())
    prompt = (
        "You are choosing the best-fit project stack for a software goal.\n\n"
        f"Goal:\n{goal}\n\n"
        f"Available stacks (key: description):\n{options}\n\n"
        "Reply with ONLY the stack key from the list above that best fits this goal. "
        "No punctuation, no explanation, just the key."
    )
    model = model_for("manager", "qwen2.5:3b")
    response = run_model(model, prompt).strip().lower()
    for key in stacks:
        if key == response or key in response.split():
            return key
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
```

- [ ] **Step 4: Delete `services/project_templates.py` and update its callers**

```bash
git rm services/project_templates.py
```

In `services/company_service.py`, change line 11 from:

```python
from services.project_templates import seed_project_template, template_for
```

to:

```python
from services.stack_registry import seed_project_template, template_for
```

In `api/main.py`, change line 47 from:

```python
from services.project_templates import list_templates
```

to:

```python
from services.stack_registry import list_stacks
```

And change the `/api/templates` endpoint (currently lines 172-174) from:

```python
@app.get("/api/templates")
def templates():
    return list_templates()
```

to:

```python
@app.get("/api/templates")
def templates():
    return list_stacks()
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_template_for_falls_back_to_auto_for_unknown_stack tests.test_foundation_services.FoundationServiceTests.test_suggest_stack_for_goal_returns_registered_key_or_falls_back tests.test_foundation_services.FoundationServiceTests.test_seed_project_template_writes_files_and_blocks_on_missing_toolchain -v`
Expected: PASS

- [ ] **Step 6: Run the full suite to catch any import regression**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. (This is the check that catches any leftover `services.project_templates` import you may have missed — if it fails with `ModuleNotFoundError: No module named 'services.project_templates'`, grep the codebase for remaining references and update them the same way as Step 4.)

- [ ] **Step 7: Commit**

```bash
git add services/stack_registry.py services/company_service.py api/main.py
git commit -m "feat: replace keyword-matched stack selection with LLM-suggested stacks"
```

---

### Task 5: Rewrite `architecture_contract.py` to source stack data from the registry

**Files:**
- Modify: `services/architecture_contract.py` (whole file)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `services.stack_registry.get_stack`, `services.stack_registry.detect_stack_from_path` (re-exported for `services/company_service.py`'s existing `from services.architecture_contract import contract_for_stack, detect_stack_from_path, write_contract` import to keep working unchanged).
- Produces: `contract_for_stack(project_name, stack, goal="")`, `detect_stack_from_path(project_dir)`, `write_contract`, `ensure_contract`, `read_contract_text`, `ensure_project_contract`, `format_contract_markdown` — all identical signatures to before this task; only `contract_for_stack`'s internals change (stack-specific `layers`/`ownership` now come from `stack_registry.get_stack()` instead of an if/elif chain).

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_contract_for_stack_uses_registered_stack_layers_and_falls_back_for_unknown(self):
        from services.architecture_contract import contract_for_stack

        fastapi_contract = contract_for_stack("Widget Co", "fastapi", "Build a REST API")
        self.assertIn("api", fastapi_contract["layers"])
        self.assertIn("app/main.py", fastapi_contract["ownership"]["backend"])
        self.assertIn("Preserve working code unless a task explicitly requires replacing it.", fastapi_contract["rules"])

        unknown_contract = contract_for_stack("Widget Co", "some-future-stack", "Build something new")
        self.assertEqual(
            unknown_contract["layers"],
            {"application": "Follow the existing project structure and document any new layers."},
        )
        self.assertEqual(unknown_contract["ownership"]["frontend"], ["UI/client files"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_contract_for_stack_uses_registered_stack_layers_and_falls_back_for_unknown -v`
Expected: This may currently PASS by coincidence (the old if/elif chain produces the same `fastapi` output) — that's fine, this test's real purpose is to lock in the *same* observable behavior through the rewrite in Step 3. Run it once now to confirm it passes against the *current* (pre-rewrite) code, so you have a baseline; the meaningful check is Step 4, after the rewrite.

- [ ] **Step 3: Rewrite `services/architecture_contract.py`**

Replace the full contents of `services/architecture_contract.py` with:

```python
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
    "database": ["schema/database files"],
    "frontend": ["UI/client files"],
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
```

- [ ] **Step 4: Run test to verify it still passes after the rewrite**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_contract_for_stack_uses_registered_stack_layers_and_falls_back_for_unknown -v`
Expected: PASS

- [ ] **Step 5: Run the full suite to catch regressions**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. In particular, `services/company_service.py`'s `refresh_architecture`-style workflow (around company_service.py:258-261) calls `detect_stack_from_path` and `contract_for_stack` through this module's re-exports — if any test covering that workflow fails, check that `services/architecture_contract.py`'s `from services.stack_registry import detect_stack_from_path, get_stack` line is present and that `services/stack_registry.py` has no top-level import of `services.architecture_contract` (that would be the circular-import mistake called out in Global Constraints).

- [ ] **Step 6: Commit**

```bash
git add services/architecture_contract.py tests/test_foundation_services.py
git commit -m "refactor: source architecture contracts from the pluggable stack registry"
```

---

### Task 6: `Project.stack` column

**Files:**
- Modify: `database/models.py:8-20` (the `Project` class)
- Modify: `database/schema.py:8-36` (`MIGRATIONS` list)
- Modify: `services/project_service.py:8-22` (`ProjectService.create_project`)
- Modify: `services/company_service.py:181-193` (`submit_company_goal`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `Project.stack` column (`String`, default `""`); `ProjectService.create_project(name, description, project_path="", stack="")` gains a `stack` keyword argument, stored on the created row.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_create_project_persists_stack_and_defaults_to_empty(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = ProjectService.create_project("Stack Test", "", project_path=temp_dir, stack="fastapi")
            self.assertEqual(project.stack, "fastapi")

            default_project = ProjectService.create_project("Stack Default Test", "", project_path=temp_dir)
            self.assertEqual(default_project.stack, "")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_create_project_persists_stack_and_defaults_to_empty -v`
Expected: FAIL — `TypeError: ProjectService.create_project() got an unexpected keyword argument 'stack'`

- [ ] **Step 3: Add the column and migration**

In `database/models.py`, replace the `Project` class (lines 8-20) with:

```python
class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True)
    name = Column(String)
    description = Column(Text)
    project_path = Column(Text, default="")
    stack = Column(String, default="")
    status = Column(String, default="ACTIVE")
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    tasks = relationship("Task", back_populates="project", cascade="all, delete-orphan")
    build_runs = relationship("BuildRun", back_populates="project", cascade="all, delete-orphan")
```

In `database/schema.py`, add a new entry to the `MIGRATIONS` list (after the `0003_task_acceptance_criteria` entry, currently ending at line 35):

```python
    {
        "id": "0004_project_stack",
        "description": "Add the confirmed project stack key for pluggable stack permissions.",
        "apply": lambda connection, inspector: add_column_if_missing(
            connection,
            inspector,
            "projects",
            "stack",
            "VARCHAR DEFAULT ''",
        ),
    },
```

- [ ] **Step 4: Update `ProjectService.create_project`**

In `services/project_service.py`, replace `create_project` (lines 8-22) with:

```python
    def create_project(name, description, project_path: str = "", stack: str = ""):
        db = SessionLocal()
        try:
            project = Project(
                name=name,
                description=description,
                project_path=project_path or "",
                stack=stack or "",
                status="ACTIVE"
            )
            db.add(project)
            db.commit()
            db.refresh(project)
            return project
        finally:
            db.close()
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_create_project_persists_stack_and_defaults_to_empty -v`
Expected: PASS

- [ ] **Step 6: Wire the confirmed stack into `submit_company_goal`**

In `services/company_service.py`, `submit_company_goal` (currently lines 181-193) calls `ProjectService.create_project` with only `project_path`. Change:

```python
    project = ProjectService.create_project(
        plan["project_name"],
        plan["project_description"],
        project_path=template_result["project_dir"],
    )
```

to:

```python
    project = ProjectService.create_project(
        plan["project_name"],
        plan["project_description"],
        project_path=template_result["project_dir"],
        stack=template_result["stack"],
    )
```

- [ ] **Step 7: Write a test proving the confirmed stack flows through end-to-end**

Append to `tests/test_foundation_services.py`:

```python
    def test_submit_company_goal_persists_confirmed_stack_on_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("services.company_service.create_manager_plan", return_value={
                "project_name": "Stack Flow Test",
                "project_description": "A test project.",
                "manager_summary": "Summary.",
                "tasks": [],
            }):
                result = submit_company_goal("Build a REST API", auto_start=False, output_dir=temp_dir, stack="fastapi")

            self.assertEqual(result["project"].stack, "fastapi")
```

Check `tests/test_foundation_services.py`'s existing imports for `submit_company_goal` (it should already be imported from `services.company_service` for other tests in this file — add it to that existing import line if it is not already there).

- [ ] **Step 8: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_submit_company_goal_persists_confirmed_stack_on_project -v`
Expected: PASS

- [ ] **Step 9: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 10: Commit**

```bash
git add database/models.py database/schema.py services/project_service.py services/company_service.py tests/test_foundation_services.py
git commit -m "feat: persist the confirmed project stack on Project.stack"
```

---

### Task 7: Stack-aware file-write permissions

**Files:**
- Modify: `services/agent_permissions.py` (whole file)
- Modify: `services/file_writer.py:140-190` (`write_agent_output`)
- Modify: `services/orchestrator.py:19-115` (`run_task`), `services/orchestrator.py:197-288` (`build_agent_prompt`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `services.stack_registry.get_stack`, `DEFAULT_STACK_KEY` (Task 1).
- Produces: `validate_agent_file_write(agent_key, relative_path, stack_key="auto")`, `permission_summary(agent_key, stack_key="auto")`, `format_permission_prompt(agent_key, stack_key="auto")` — all gain an optional `stack_key` parameter defaulting to `"auto"`; `write_agent_output(..., stack_key="auto")` gains the same optional parameter and threads it through; `build_agent_prompt(..., stack_key)` gains a required parameter (it is always available at its one call site after this task).

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_agent_file_permissions_are_scoped_by_stack(self):
        self.assertEqual(validate_agent_file_write("backend", "app/main.py", "fastapi")[0], True)
        self.assertEqual(validate_agent_file_write("backend", "src/App.vue", "fastapi")[0], False)
        self.assertEqual(validate_agent_file_write("frontend", "src/App.vue", "vue")[0], True)
        self.assertEqual(validate_agent_file_write("backend", "src/Program.cs", "dotnet-api")[0], True)
        self.assertEqual(validate_agent_file_write("backend", "src/Program.cs", "fastapi")[0], False)

        allowed, reason = validate_agent_file_write("frontend", "src/App.vue", "fastapi")
        self.assertFalse(allowed)
        self.assertIn("fastapi", reason)

        # No stack_key argument still works and matches today's global permission set.
        self.assertEqual(validate_agent_file_write("frontend", "src/App.vue")[0], True)
        self.assertEqual(validate_agent_file_write("support", "app/main.py")[0], False)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_agent_file_permissions_are_scoped_by_stack -v`
Expected: FAIL — `TypeError: validate_agent_file_write() takes 2 positional arguments but 3 were given`

- [ ] **Step 3: Rewrite `services/agent_permissions.py`**

Replace the full contents of `services/agent_permissions.py` with:

```python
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
    "database": "Schemas, migrations, query files, data-access code, and database docs.",
    "security": "Security fixes, audit docs, dependency/config changes, and tests.",
    "testing": "Test files, fixtures, quality scripts, and test documentation.",
    "marketing": "Landing pages, campaign copy, keyword research, and marketing docs.",
    "support": "Knowledge base, response drafts, support docs, and ticket artifacts.",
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_agent_file_permissions_are_scoped_by_stack -v`
Expected: PASS

- [ ] **Step 5: Thread `stack_key` through `write_agent_output`**

In `services/file_writer.py`, change the `write_agent_output` signature and its call to `validate_agent_file_write` (currently lines 140-147 and 174):

```python
def write_agent_output(
    project_name: str,
    task_title: str,
    agent_name: str,
    output: str,
    output_dir: str | None = None,
    agent_key: str = "manager",
    stack_key: str = "auto",
) -> dict:
```

```python
        allowed, reason = validate_agent_file_write(agent_key, relative_path, stack_key)
```

- [ ] **Step 6: Thread `stack_key` through `orchestrator.run_task` and `build_agent_prompt`**

In `services/orchestrator.py`, add `Project` is already unused here — instead, snapshot the project's stack alongside the other snapshotted fields. In the `db.query(Task)` block (currently lines 33-47), add one line after `project_id_val = task.project_id`:

```python
        project_id_val = task.project_id
        project_stack_val = task.project.stack if task.project else ""
```

Change the import line (currently line 6) to also pull in `detect_stack_from_path`:

```python
from services.architecture_contract import detect_stack_from_path, read_contract_text
```

After `architecture_contract = read_contract_text(project_dir, project_name)` (currently line 63), add:

```python
    stack_key = project_stack_val or detect_stack_from_path(project_dir)
```

Update the `build_agent_prompt(...)` call (currently lines 64-74) to pass it through:

```python
    prompt = build_agent_prompt(
        task_title,
        task_description,
        task_acceptance_criteria,
        agent,
        project_dir,
        project_context,
        project_memory,
        recent_handoffs,
        architecture_contract,
        stack_key,
    )
```

Update the `write_agent_output(...)` call (currently lines 89-96) to pass it through:

```python
            file_result = write_agent_output(
                project_name=project_name,
                task_title=task_title,
                agent_name=agent["name"],
                output=output,
                output_dir=project_dir,
                agent_key=task_assigned_agent,
                stack_key=stack_key,
            )
```

Update `build_agent_prompt`'s signature (currently lines 197-207) to accept and use `stack_key`:

```python
def build_agent_prompt(
    task_title: str,
    task_description: str,
    task_acceptance_criteria: str,
    agent: dict,
    project_dir: str,
    project_context: str,
    project_memory: str,
    recent_handoffs: str,
    architecture_contract: str,
    stack_key: str,
) -> str:
```

And change the `format_permission_prompt(...)` call inside the returned f-string (currently line 258) from:

```python
{format_permission_prompt(agent.get("key", agent["name"].lower().split()[0]))}
```

to:

```python
{format_permission_prompt(agent.get("key", agent["name"].lower().split()[0]), stack_key)}
```

- [ ] **Step 7: Write a test proving the write path is stack-scoped end to end**

Append to `tests/test_foundation_services.py`:

```python
    def test_write_agent_output_scopes_generated_files_by_stack(self):
        output = """
{"files": [
  {"path": "app/main.py", "content": "print('hi')"},
  {"path": "src/App.vue", "content": "<template></template>"}
]}
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            result = write_agent_output(
                "Stack Scoped Test",
                "Build backend API",
                "Backend Agent",
                output,
                output_dir=temp_dir,
                agent_key="backend",
                stack_key="fastapi",
            )

            self.assertEqual(len(result["generated_files"]), 1)
            self.assertTrue((Path(temp_dir) / "app" / "main.py").exists())
            self.assertFalse((Path(temp_dir) / "src" / "App.vue").exists())
            self.assertEqual(len(result["skipped_files"]), 1)
            self.assertIn("fastapi", result["skipped_files"][0]["reason"])
```

- [ ] **Step 8: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_write_agent_output_scopes_generated_files_by_stack -v`
Expected: PASS

- [ ] **Step 9: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. If `services/runtime_health.py`'s smoke-test permission checks (around lines 145-158, which call `validate_agent_file_write` with only 2 arguments) fail, that means the `"auto"` stack's `role_extensions` in `stacks/auto.json` (Task 2) don't match today's `ROLE_ALLOWED_EXTENSIONS` values exactly — re-check that file against the original dict.

- [ ] **Step 10: Commit**

```bash
git add services/agent_permissions.py services/file_writer.py services/orchestrator.py tests/test_foundation_services.py
git commit -m "feat: scope agent file-write permissions by project stack"
```

---

### Task 8: Stack-suggestion endpoint, toolchain error surfacing, and frontend wiring

**Files:**
- Modify: `api/main.py` (imports, `/api/goals`, `/api/opportunities/{opportunity_id}/convert`, new `/api/stacks/suggest` route)
- Modify: `api/schemas.py` (new `StackSuggestRequest` schema)
- Modify: `frontend/src/App.vue` (goal form template, `submitGoal`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `POST /api/stacks/suggest` — body `{"goal": str}` → `{"suggested_stack": str}`. `POST /api/goals` and `POST /api/opportunities/{opportunity_id}/convert` return `HTTPException(400, detail=<install hint>)` when `ToolchainUnavailableError` is raised instead of an unhandled 500.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_suggest_stack_endpoint_returns_registered_key(self):
        from api.main import suggest_stack
        from api.schemas import StackSuggestRequest

        with patch("services.stack_registry.run_model", return_value="vue"):
            result = suggest_stack(StackSuggestRequest(goal="Build a marketing landing page"))

        self.assertEqual(result, {"suggested_stack": "vue"})

    def test_submit_goal_endpoint_returns_400_on_missing_toolchain(self):
        from api.main import submit_goal
        from api.schemas import CompanyGoalCreate
        from services.stack_registry import ToolchainUnavailableError
        from fastapi import BackgroundTasks, HTTPException

        with patch("api.main.model_preflight", return_value={"ok": True}), \
             patch("api.main.submit_company_goal", side_effect=ToolchainUnavailableError("Install a JDK.")):
            with self.assertRaises(HTTPException) as raised:
                submit_goal(CompanyGoalCreate(goal="Build a Java service", stack="java-spring"), BackgroundTasks())

        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(raised.exception.detail, "Install a JDK.")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_suggest_stack_endpoint_returns_registered_key tests.test_foundation_services.FoundationServiceTests.test_submit_goal_endpoint_returns_400_on_missing_toolchain -v`
Expected: FAIL — `ImportError: cannot import name 'suggest_stack' from 'api.main'`

- [ ] **Step 3: Add the `StackSuggestRequest` schema**

In `api/schemas.py`, add this class immediately after `CompanyGoalCreate` (after line 88):

```python
class StackSuggestRequest(BaseModel):
    goal: str
```

- [ ] **Step 4: Add the endpoint and toolchain error handling**

In `api/main.py`, update the import line that currently reads (from Task 4):

```python
from services.stack_registry import list_stacks
```

to:

```python
from services.stack_registry import ToolchainUnavailableError, list_stacks, suggest_stack_for_goal
```

Update the `from api.schemas import ...` line (currently line 9) from:

```python
from api.schemas import ApprovalCommentCreate, ApprovalDecision, BackupRestoreCreate, BranchActionCreate, BuildRunCreate, CompanyGoalCreate, EmailQueueCreate, FinanceEntryCreate, GitActionCreate, KnowledgeArticleCreate, KnowledgeArticleUpdate, MetricEntryCreate, MilestoneUpdate, OpportunityCreate, OpportunityUpdate, ProjectCreate, ProjectFileSave, ProjectUpdate, ProjectUpdateCreate, ProjectWorkflowCreate, SettingsUpdate, SupportTicketCreate, SupportTicketUpdate, TaskCreate
```

to (inserting `StackSuggestRequest` alphabetically, between `SettingsUpdate` and `SupportTicketCreate`):

```python
from api.schemas import ApprovalCommentCreate, ApprovalDecision, BackupRestoreCreate, BranchActionCreate, BuildRunCreate, CompanyGoalCreate, EmailQueueCreate, FinanceEntryCreate, GitActionCreate, KnowledgeArticleCreate, KnowledgeArticleUpdate, MetricEntryCreate, MilestoneUpdate, OpportunityCreate, OpportunityUpdate, ProjectCreate, ProjectFileSave, ProjectUpdate, ProjectUpdateCreate, ProjectWorkflowCreate, SettingsUpdate, StackSuggestRequest, SupportTicketCreate, SupportTicketUpdate, TaskCreate
```

Add the new endpoint immediately after the `/api/templates` route (currently ending at line 174):

```python
@app.post("/api/stacks/suggest")
def suggest_stack(payload: StackSuggestRequest):
    return {"suggested_stack": suggest_stack_for_goal(payload.goal)}
```

Update `submit_goal` (currently lines 719-743) to catch `ToolchainUnavailableError`:

```python
@app.post("/api/goals")
def submit_goal(payload: CompanyGoalCreate, background_tasks: BackgroundTasks):
    preflight = model_preflight(["manager"])
    if not preflight["ok"]:
        raise HTTPException(status_code=503, detail=preflight)
    try:
        result = submit_company_goal(
            payload.goal,
            auto_start=False,
            output_dir=payload.output_dir,
            stack=payload.stack,
        )
    except ToolchainUnavailableError as exc:
        raise HTTPException(status_code=400, detail=exc.message)
    if payload.auto_start:
        job = create_job(
            "agent_project_run",
            "Run project agents",
            result["project"].id,
            input_text=payload.goal,
            payload={
                "skip_task_ids": [result["planning_task"].id],
                "output_dir": payload.output_dir,
            },
        )
        start_worker(job.id)
        result["auto_started"] = True
    return result
```

Update `convert_opportunity` (currently lines 243-273) to catch it too — replace:

```python
    result = submit_company_goal(goal, auto_start=False, stack="auto")
```

with:

```python
    try:
        result = submit_company_goal(goal, auto_start=False, stack="auto")
    except ToolchainUnavailableError as exc:
        raise HTTPException(status_code=400, detail=exc.message)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_suggest_stack_endpoint_returns_registered_key tests.test_foundation_services.FoundationServiceTests.test_submit_goal_endpoint_returns_400_on_missing_toolchain -v`
Expected: PASS

- [ ] **Step 6: Wire the frontend "Suggest stack" button**

In `frontend/src/App.vue`, add a new action function immediately after `submitGoal` (currently lines 513-529):

```js
async function suggestStack() {
  if (!state.goal.text.trim()) return;
  const result = await api("/api/stacks/suggest", {
    method: "POST",
    body: JSON.stringify({ goal: state.goal.text }),
  });
  state.goal.stack = result.suggested_stack;
}
```

Update the goal form template (currently lines 1141-1152) — replace:

```html
          <div class="form-grid">
            <label>Output directory<input v-model="state.goal.output_dir" placeholder="C:/Project/MyProduct"></label>
            <label>Template<select v-model="state.goal.stack"><option v-for="(template, key) in state.templates" :key="key" :value="key">{{ template.name }}</option></select></label>
          </div>
```

with:

```html
          <div class="form-grid">
            <label>Output directory<input v-model="state.goal.output_dir" placeholder="C:/Project/MyProduct"></label>
            <label>Template
              <div class="stack-picker">
                <select v-model="state.goal.stack"><option v-for="(template, key) in state.templates" :key="key" :value="key">{{ template.name }}</option></select>
                <button type="button" class="secondary" @click="suggestStack">Suggest stack</button>
              </div>
            </label>
          </div>
```

Add this CSS rule to `frontend/src/styles.css`, appended at the end of the file:

```css
.stack-picker {
  display: flex;
  gap: 8px;
  align-items: center;
}
```

- [ ] **Step 7: Verify the frontend build**

Run: `npm run build:ui`
Expected: Vite build completes with no errors (exit code 0). See the Node-version troubleshooting note in Global Constraints if it fails with `Unexpected token '||='`.

- [ ] **Step 8: Run the full backend suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 9: Commit**

```bash
git add api/main.py api/schemas.py frontend/src/App.vue frontend/src/styles.css tests/test_foundation_services.py
git commit -m "feat: add stack-suggestion endpoint and surface toolchain-check failures as 400s"
```

---

### Task 9: Docs update and full verification

**Files:**
- Modify: `README.md:11` (stack description), README.md's "What works in this v1" list
- Modify: `RELEASE_NOTES.md` "Known Limitations" list

**Interfaces:** None — documentation only.

- [ ] **Step 1: Update README.md**

Replace line 11:

```markdown
- Seed new projects from stack-aware templates: Auto, FastAPI, Vue, FastAPI + Vue, or .NET API.
```

with:

```markdown
- Seed new projects from pluggable stack definitions (`stacks/*.json`) — ships with Auto, FastAPI, Vue, FastAPI + Vue, and .NET API; add a new language or framework by dropping in one more JSON file, no code changes required.
```

Add this bullet to the "What works in this v1" list, immediately after the existing line about stack-aware templates:

```markdown
- Suggest a project stack from the goal text via a local LLM call, let the CEO confirm or override it, and check the required local toolchain (Python/Node/.NET/etc.) is installed before creating the project.
```

- [ ] **Step 2: Update RELEASE_NOTES.md**

Add this bullet to the "Known Limitations" list:

```markdown
- Adding a brand-new stack still requires hand-authoring a `stacks/*.json` file (no in-app stack editor yet); toolchain checks run once at project creation and are not re-checked later.
```

- [ ] **Step 3: Run the full verification suite**

Run: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1`
Expected: `All checks passed.` (Python syntax check, JS syntax check, `npm run build:ui`, FastAPI import check, and the full `unittest discover` suite.)

- [ ] **Step 4: Commit**

```bash
git add README.md RELEASE_NOTES.md
git commit -m "docs: document pluggable language-agnostic project stacks"
```
