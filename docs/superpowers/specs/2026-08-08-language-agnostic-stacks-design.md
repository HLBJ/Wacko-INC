# Language-Agnostic Project Stacks — Design

Status: Approved
Date: 2026-08-08

## Context

Wacko Inc OS's long-term goal is a fully automated, self-sustained "software company" running on a local PC: the CEO (Hennie) describes what he wants, and a roster of specialist agents (designer, frontend, backend, database architect, database builder, security, manager, marketing, support) builds it as domain experts would, in whatever modern language/framework the task calls for — explicitly including C#, Java, Python, .NET, Vue, Angular, Three.js, and others.

Today, project stack selection is hardcoded across three files:

- `services/project_templates.py::PROJECT_TEMPLATES` — exactly 4 stacks (`fastapi`, `vue`, `fastapi-vue`, `dotnet-api`) plus an `"auto"` pseudo-stack. `choose_template_from_goal` picks one via keyword matching on the goal text (e.g. `"vue" in goal` → `vue` stack).
- `services/architecture_contract.py::contract_for_stack` — an if/elif chain producing per-stack "layers"/"ownership" text, one branch per stack key, with a generic fallback for anything else.
- `services/agent_permissions.py::ROLE_ALLOWED_EXTENSIONS` — a **per-role**, not per-stack, hardcoded extension allowlist (e.g. `backend`: `.cs .csproj .json .md .py .toml .txt .yaml .yml`). Because this list is role-only and was authored around the 4 existing stacks, any language outside them — Java, Kotlin, Swift, Angular-specific files, Three.js — is **structurally rejected** for every role, not just unsupported by convention.

Adding a new stack today means editing all three files. This design replaces that with a pluggable, file-based stack registry so adding a new language/framework is a config addition, not a code change.

**Constraints carried over from the project's north-star vision** (see project memory `project-vision`): this runs on a local PC (24GB RAM / GTX 1650), uses only local Ollama models, and must stay a pure local, open-source system — no paid/cloud LLM APIs, no token-cost concerns to design around. Nothing in this design introduces an external API dependency.

## Goals

1. Let new stacks (languages/frameworks) be added by dropping in a data file, not editing Python.
2. Let file-write permissions vary by stack, so a Java project can write `.java` files while a Vue project still cannot.
3. Pick a stack per project through an LLM suggestion the human confirms or overrides — never silently auto-selected.
4. Verify the required local toolchain (JDK, .NET SDK, Node, etc.) is installed before a project is created in that stack, and tell the user exactly what to install if it's missing.
5. Preserve all four existing stacks and every project already built with them, with no behavior change.

## Non-goals

- Remote/mobile access to Wacko Inc OS (a separate, already-tracked vision item — not addressed here).
- Self-improving agents / skill-tracking across agent runs (separate vision item).
- A UI for authoring stack definitions — v1 is hand-edited JSON files, matching how the CEO already directly edits project code today.
- Re-checking toolchain availability after project creation (out of scope per the "check once, at creation" decision — a project created successfully is assumed to keep its toolchain available).
- Splitting the `database` role into separate "architect" and "builder" agents, adding a Designer role, or fixing the Marketing/Support stub agents — those are separate gaps from the earlier audit and get their own design passes.

## Architecture

### Stack definition files

Each stack is one JSON file under a new `stacks/` folder at the repo root (e.g. `stacks/fastapi.json`, `stacks/java-spring.json`). Schema:

```jsonc
{
  "key": "java-spring",                 // unique id, matches filename stem
  "name": "Java Spring Boot API",       // human-readable label
  "description": "Backend API with Spring Boot, Maven, and JUnit.",
  "seed_files": {                       // relative_path -> template content ({project_name} substituted)
    "pom.xml": "...",
    "src/main/java/.../Application.java": "..."
  },
  "layers": {                           // free-text architecture description, shown in ARCHITECTURE.md
    "api": "controllers/ expose HTTP endpoints.",
    "persistence": "repositories/ own JPA entities."
  },
  "ownership": {                        // role -> list of path globs/descriptions this role owns
    "backend": ["src/main/java/**", "pom.xml"],
    "database": ["src/main/resources/db/**"],
    "frontend": ["no frontend ownership unless project adds a UI"]
  },
  "role_extensions": {                  // role -> file extensions this stack permits that role to write
    "backend": [".java", ".xml", ".properties", ".yml"],
    "database": [".sql", ".xml"]
  },
  "toolchain_check": {                  // optional; omitted entirely for stacks needing no local toolchain
    "command": "java",
    "args": ["-version"],
    "install_hint": "Install a JDK (21+ recommended) and ensure `java` is on PATH."
  }
}
```

Required fields: `key`, `name`, `description`, `role_extensions`. `seed_files`, `layers`, `ownership`, `toolchain_check` may be empty/omitted (an "auto" style stack with no fixed seed template is valid).

### `services/stack_registry.py` (new)

Replaces the responsibilities currently split across `project_templates.py` and the stack-specific parts of `architecture_contract.py`:

- `load_stacks() -> dict[str, dict]` — reads every `stacks/*.json` at process start, validates required fields per file. A malformed file is logged (which file, which field) and skipped; it does not prevent the other stacks from loading or crash startup.
- `list_stacks() -> dict` — `{key: {name, description}}` for every loaded stack, for the project-creation UI dropdown.
- `get_stack(key) -> dict | None` — full stack definition.
- `detect_stack_from_path(project_dir) -> str` — iterates loaded stacks' `seed_files` keys as fingerprints (e.g. a stack whose seed files include `pom.xml` matches a directory containing `pom.xml`) to resolve an existing on-disk project back to a stack key, replacing the hardcoded if/elif in `architecture_contract.py:100-110`.
- `suggest_stack_for_goal(goal: str) -> str` — one local-LLM call (same model/pattern already used elsewhere, e.g. `llm.py:model_for`) that reads the goal text and the loaded stacks' `name`/`description` fields, returning the best-fit key. Replaces the keyword-matching in `choose_template_from_goal`.

`services/project_templates.py` and the stack-specific branches of `architecture_contract.py::contract_for_stack` are removed; callers (`services/project_templates.py::seed_project_template` equivalent logic, `services/orchestrator.py`) move to `stack_registry.get_stack()` for seed files/layers/ownership.

### Stack selection flow

1. CEO enters a project goal (existing flow, e.g. via the frontend's project-creation form).
2. Backend calls `suggest_stack_for_goal(goal)`, returns a suggested key.
3. Frontend shows the suggestion pre-selected in a dropdown built from `list_stacks()`; CEO confirms or picks a different stack.
4. Confirmed stack key is sent back with the create-project request. No project is created without this explicit, human-confirmed key — the LLM suggestion never silently creates a project on its own.

### Toolchain check

Runs once, synchronously, after stack confirmation and before any project files are written:

- If `toolchain_check` is present on the stack definition, run `subprocess.run([command] + args, timeout=5, capture_output=True)` (5 seconds — a version-check command should return near-instantly; a hang past that is treated as "not usable").
- Exit code 0 (or process found/ran without `FileNotFoundError`) → proceed to create the project.
- `FileNotFoundError` or non-zero exit → block project creation; return the stack's `install_hint` text verbatim to the CEO. No project row, no seed files, no architecture contract are written.
- Stacks without a `toolchain_check` key skip this step entirely (e.g. a stack that's just static HTML/CSS needs no compiler).
- This check does not re-run later — a project that was created successfully is assumed to keep its toolchain in place; re-checking on every agent dispatch was explicitly deferred as unnecessary overhead for this PC's usage pattern (single local user, not a shared CI-like environment).

### Permission model (role × stack)

`services/agent_permissions.py::validate_agent_file_write(agent_key, relative_path)` gains a required `stack_key` parameter (threaded through from the project the task belongs to, which every call site already has access to via the task's `project_id`). The extension check changes from:

```python
allowed_extensions = ROLE_ALLOWED_EXTENSIONS.get(agent_key, ROLE_ALLOWED_EXTENSIONS["manager"])
```

to:

```python
stack = stack_registry.get_stack(stack_key)
allowed_extensions = stack["role_extensions"].get(agent_key, set())
```

All other checks in `validate_agent_file_write` (dangerous names, protected folders, "manager/support may not write application code" rule) are unchanged — only the source of the extension allowlist moves from a static role-only dict to the active project's stack definition. A rejection message names the stack for clarity: `"java-spring does not permit the backend role to write .vue files"` instead of the current role-only phrasing.

The built-in `manager` role's extensions (`.md .txt .json`) are treated as stack-independent — every stack implicitly grants them, since planning/documentation artifacts aren't language-specific. This keeps the Manager agent working unchanged across every stack without needing every stack file to repeat that same triplet.

### Migration of existing stacks

`stacks/fastapi.json`, `stacks/vue.json`, `stacks/fastapi-vue.json`, `stacks/dotnet-api.json`, and `stacks/auto.json` are authored as the initial built-ins, carrying over the exact `seed_files`, `layers`, and `ownership` values currently in `project_templates.py`/`architecture_contract.py` verbatim — this is a lossless format move, not a behavior or output change. `role_extensions` per stack are derived from the current `ROLE_ALLOWED_EXTENSIONS` values, intersected with what actually makes sense per stack (e.g. the `fastapi` stack's `frontend` role keeps `.html/.css/.js` for templates but drops `.vue`, since the plain-FastAPI stack never had Vue files; the `fastapi-vue` and `vue` stacks keep `.vue`).

Projects already on disk from before this change continue to resolve via `detect_stack_from_path`, which will match them against the migrated built-in stacks' `seed_files` fingerprints — no re-creation or manual migration needed for existing projects.

## Error Handling

| Failure point | Behavior |
|---|---|
| Malformed `stacks/*.json` at load time (missing required field, invalid JSON) | Log the filename and the specific problem; skip that one file; all other valid stack files still load and are usable. |
| Toolchain check fails (missing/`FileNotFoundError`) or times out | Block project creation entirely; surface the stack's `install_hint` text to the CEO unchanged. |
| Agent write rejected — extension not in the active stack's `role_extensions` for that role | Same rejection path/shape `validate_agent_file_write` already returns (`(False, message)`); message names the stack explicitly. |
| `suggest_stack_for_goal` LLM call fails or returns an unrecognized key | Fall back to the current `"auto"` stack as the suggestion (never crash the create-project flow on an LLM hiccup); CEO can still override via the dropdown. |

## Testing

- `stack_registry.load_stacks()`: valid file loads and appears in `list_stacks()`; a file missing a required field is skipped with a logged reason, and other valid stacks still load (proves one bad file doesn't take down the registry).
- `suggest_stack_for_goal`: returns a key present in the registry for a clearly-worded goal; falls back to `"auto"` on an unrecognized/empty LLM response.
- Selection flow: confirms that whatever key the CEO picks (not necessarily the suggestion) is what gets persisted as the project's stack.
- `validate_agent_file_write(agent_key, stack_key, path)`: table-driven tests across multiple (role, stack, extension) combinations — same role permitted an extension under one stack and rejected under another. This is the regression test proving `.java` is now writable under a Java stack while remaining rejected under, e.g., the `vue` stack.
- Toolchain check: mocked subprocess — success proceeds; failure blocks with `install_hint` intact; a stack with no `toolchain_check` key skips the check without error.
- Migration: `detect_stack_from_path` against fixture directories shaped like each of the four pre-existing hardcoded stacks still resolves to the same stack key as before the change.
- Full regression: existing tests referencing `project_templates.PROJECT_TEMPLATES` or `architecture_contract.contract_for_stack` are updated to go through `stack_registry` instead, with unchanged assertions (same inputs, same expected stack/contract shape) — proves no behavior change for the 4 existing stacks.
