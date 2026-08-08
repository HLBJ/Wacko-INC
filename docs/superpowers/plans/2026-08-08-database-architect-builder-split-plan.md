# Split Database Role into Architect + Builder Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Narrow the existing `database` role to schema design only (a written `db/schema-design.md`) and add a new `database_builder` role that implements the schema (migrations, ORM models) per that design — wired into every mechanism that already differentiates the other roles.

**Architecture:** `database` (key unchanged, zero backward-compat risk) is narrowed; `database_builder` (new key) reuses the existing `developer_agent` handler and takes over exactly what `database` owns today per stack. Both known hardcoded-roster-duplicate classes from the Designer-role rollout (a second `AGENT_RUN_PHASE`/`AGENT_DELIVERY_STAGE` table in `project_overview.py`, and three hardcoded roster mentions inside the Manager's own planning prompt in `company_service.py`) are updated proactively in this plan rather than left for a second review round.

**Tech Stack:** FastAPI + SQLAlchemy (SQLite) backend, Vue 3 (single-file `App.vue`) frontend, local Ollama models via `llm.py`.

## Global Constraints

- No paid/cloud LLM APIs — `database_builder` uses the same local Ollama model tier as frontend/backend/database/designer via the existing `"developer"` model alias.
- Zero backward-compatibility risk — the `database` key is never renamed or removed; only its scope narrows. Existing `Task.assigned_agent == "database"` rows and any code referencing that string keep working unchanged.
- `stacks/vue.json` gets **no** `database_builder` entry and its `database` entries are left untouched — this stack has no backend/database layer at all today (`ownership.database` is already the informational string `"no database ownership unless project adds a backend"`, and it has no `role_extensions.database` key), so there is nothing to split.
- `database_builder` reports to the Senior Fullstack Engineer (same lane as frontend/backend/database/security/testing/support/designer).
- `database`'s run phase must be earlier than `database_builder`'s, which must be earlier than frontend/backend's phase (currently `10`) — architecture should be decided before implementation, and implementation should exist before backend routes are written against it.
- Test command for one test: `python -m unittest tests.test_foundation_services.FoundationServiceTests.<test_name> -v` (run from repo root). Full suite: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`.
- Frontend has no automated test runner. Verification for frontend changes is `npm run build:ui`. If it fails with a Node syntax error like `Unexpected token '||='`, the active Node version is too old for Vite 6 — check `node --version` and switch with `nvm use 18.18.2` (or any installed 18+/20+/24+ version) before retrying; this is an environment issue, not a code defect.
- After any frontend source change, run `npm run build:ui` and `git add` the entire resulting `api/static/` output (`git add -A api/static/` to also capture deleted stale hashed files) alongside the source change in the same commit — `api/static/` is tracked (not gitignored) and is what the running app actually serves.

---

### Task 1: Registry entry, role detection, and prompt/scope text

**Files:**
- Modify: `agents/registry.py` (narrow `"database"`, add `"database_builder"` after it)
- Modify: `agents/developer/developer.py:role_from_prompt` (add a `database_builder` check)
- Modify: `services/ai_gateway.py` (rewrite `role_rules["database"]`, add `role_rules["database_builder"]`)
- Modify: `services/agent_permissions.py:ROLE_SUMMARY` (rewrite the `"database"` entry, add `"database_builder"`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `AGENT_PROFILES["database_builder"]` with `"handler": developer_agent`; `role_from_prompt(prompt)` returns `"database_builder"` for a prompt whose identity line contains "you are the database builder agent", and still returns `"database"` for "you are the database agent"; `structured_file_change_prompt("database", task)` and `structured_file_change_prompt("database_builder", task)` produce distinct, non-overlapping role-rule text.

- [ ] **Step 1: Write the failing tests**

Extend the existing `test_fullstack_generation_uses_integration_role_rules` test (in `tests/test_foundation_services.py`, currently around line 1135) — add this line immediately after the existing `self.assertEqual(role_from_prompt("You are the Frontend Agent in Wacko Inc."), "frontend")` line:

```python
        self.assertEqual(role_from_prompt("You are the Database Builder Agent in Wacko Inc."), "database_builder")
        self.assertEqual(role_from_prompt("You are the Database Agent in Wacko Inc."), "database")
```

Append this new test method after `test_designer_agent_is_registered_with_developer_handler_and_role_rules` (currently around line 1164):

```python
    def test_database_builder_agent_is_registered_with_developer_handler_and_role_rules(self):
        from agents.developer.developer import developer_agent
        from agents.registry import AGENT_PROFILES
        from services.ai_gateway import structured_file_change_prompt

        self.assertIn("database_builder", AGENT_PROFILES)
        self.assertEqual(AGENT_PROFILES["database_builder"]["handler"], developer_agent)

        architect_prompt = structured_file_change_prompt("database", "Design the schema for a ticketing system.")
        self.assertIn("db/schema-design.md", architect_prompt)
        self.assertIn("Do not write migration files", architect_prompt)

        builder_prompt = structured_file_change_prompt("database_builder", "Implement the ticketing schema.")
        self.assertIn("Implement exactly what db/schema-design.md specifies", builder_prompt)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_fullstack_generation_uses_integration_role_rules tests.test_foundation_services.FoundationServiceTests.test_database_builder_agent_is_registered_with_developer_handler_and_role_rules -v`
Expected: FAIL — `role_from_prompt` falls through to `"developer"` for the builder prompt, and `"database_builder" not in AGENT_PROFILES`.

- [ ] **Step 3: Narrow the `database` profile and add `database_builder` in `agents/registry.py`**

Replace the existing `"database"` entry (currently lines 58-68) with:

```python
    "database": {
        "key": "database",
        "name": "Database Agent",
        "title": "Principal Data Architect",
        "years_experience": 23,
        "seniority": "23 years designing relational schemas, indexing strategies, and durable data contracts.",
        "task_focus": "Owns schema design, data modeling, indexing strategy, and migration planning as a written design doc.",
        "description": "Designs schemas and plans migrations as a written design doc; does not implement migration or model files.",
        "capabilities": ["Schema design", "Data modeling", "Indexing strategy", "Migration planning"],
        "handler": developer_agent
    },
    "database_builder": {
        "key": "database_builder",
        "name": "Database Builder Agent",
        "title": "Principal Database Engineer",
        "years_experience": 22,
        "seniority": "22 years implementing migrations, ORM models, indexing, and production database setup.",
        "task_focus": "Implements the schema design doc as real migration files, ORM models, and seed data.",
        "description": "Implements migrations, ORM models, and database setup per the architect's design doc.",
        "capabilities": ["Migrations", "ORM implementation", "Indexing", "Seed data"],
        "handler": developer_agent
    },
```

- [ ] **Step 4: Add role detection in `agents/developer/developer.py`**

Add a `database_builder` check immediately before the existing `database` check:

```python
    if "you are the database builder agent" in identity_text:
        return "database_builder"
    if "you are the database agent" in identity_text:
        return "database"
```

(This replaces just the existing `if "you are the database agent" in identity_text: return "database"` two-line block — add the new check directly above it.)

- [ ] **Step 5: Rewrite the `database` role-rule text and add `database_builder` in `services/ai_gateway.py`**

Replace the existing `"database"` entry in the `role_rules` dict (currently lines 201-204) with:

```python
        "database": (
            "- You are the Database Agent. Own db/schema-design.md only — write the ERD, table relationships, indexing strategy, and migration plan as a design doc.\n"
            "- Do not write migration files, ORM models, or any other implementation code; the Database Builder Agent implements your design.\n"
        ),
        "database_builder": (
            "- You are the Database Builder Agent. Prefer schema, migration, repository, and database setup files.\n"
            "- Implement exactly what db/schema-design.md specifies. Do not replace Pydantic/API schema files with ORM-only models unless you also update every import and route that depends on them.\n"
        ),
```

- [ ] **Step 6: Rewrite the `database` scope summary and add `database_builder` in `services/agent_permissions.py`**

Replace the existing `"database"` entry in `ROLE_SUMMARY` (currently line 47) with:

```python
    "database": "Schema design docs, ERD notes, and migration planning under db/.",
    "database_builder": "Migrations, ORM models, seed data, and database setup files.",
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_fullstack_generation_uses_integration_role_rules tests.test_foundation_services.FoundationServiceTests.test_database_builder_agent_is_registered_with_developer_handler_and_role_rules -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add agents/registry.py agents/developer/developer.py services/ai_gateway.py services/agent_permissions.py tests/test_foundation_services.py
git commit -m "feat: register the Database Builder role and narrow Database to schema design only"
```

---

### Task 2: Split file-write permissions per stack

**Files:**
- Modify: `stacks/auto.json`, `stacks/fastapi.json`, `stacks/fastapi-vue.json`, `stacks/dotnet-api.json` (narrow `database`, add `database_builder` in both `role_extensions` and `ownership`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `services.agent_permissions.validate_agent_file_write` (unchanged — no code change needed; it already reads `role_extensions` generically per role).
- Produces: `validate_agent_file_write("database", "db/schema-design.md", <stack>)` → `True`; `validate_agent_file_write("database", "app/models.py", "fastapi")` → `False`; `validate_agent_file_write("database_builder", "app/models.py", "fastapi")` → `True`, matching exactly what `validate_agent_file_write("database", "app/models.py", "fastapi")` returned *before* this plan.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_database_architect_and_builder_permissions_are_split(self):
        self.assertEqual(validate_agent_file_write("database", "db/schema-design.md", "fastapi")[0], True)
        self.assertEqual(validate_agent_file_write("database", "app/models.py", "fastapi")[0], False)
        self.assertEqual(validate_agent_file_write("database", "db/schema-design.md", "dotnet-api")[0], True)
        self.assertEqual(validate_agent_file_write("database", "src/Program.cs", "dotnet-api")[0], False)

        self.assertEqual(validate_agent_file_write("database_builder", "app/models.py", "fastapi")[0], True)
        self.assertEqual(validate_agent_file_write("database_builder", "migrations/0001_init.sql", "fastapi")[0], True)
        self.assertEqual(validate_agent_file_write("database_builder", "src/App.vue", "fastapi-vue")[0], False)
        self.assertEqual(validate_agent_file_write("database_builder", "DbContext.cs", "dotnet-api")[0], True)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_database_architect_and_builder_permissions_are_split -v`
Expected: FAIL — `database` still allows `.py`/`.cs` (not yet narrowed to `.md`), and `database_builder` isn't recognized by any stack yet (falls back to `MANAGER_EXTENSIONS`, so `app/models.py` is rejected).

- [ ] **Step 3: Update `stacks/auto.json`**

Replace the `"ownership"` object's `"database"` line and the `"role_extensions"` object's `"database"` line. Change:

```json
    "database": ["schema/database files"],
```

(inside `"ownership"`) to:

```json
    "database": ["db/schema-design.md"],
    "database_builder": ["schema/database files"],
```

Change:

```json
    "database": [".cs", ".json", ".md", ".py", ".sql", ".txt"],
```

(inside `"role_extensions"`) to:

```json
    "database": [".md"],
    "database_builder": [".cs", ".json", ".md", ".py", ".sql", ".txt"],
```

- [ ] **Step 4: Update `stacks/fastapi.json`**

Change (inside `"ownership"`):

```json
    "database": ["app/database.py", "app/models.py", "migrations/**"],
```

to:

```json
    "database": ["db/schema-design.md"],
    "database_builder": ["app/database.py", "app/models.py", "migrations/**"],
```

Change (inside `"role_extensions"`):

```json
    "database": [".py", ".sql", ".md", ".txt", ".json"],
```

to:

```json
    "database": [".md"],
    "database_builder": [".py", ".sql", ".md", ".txt", ".json"],
```

- [ ] **Step 5: Update `stacks/fastapi-vue.json`**

Change (inside `"ownership"`):

```json
    "database": ["backend/app/database.py", "backend/app/models.py", "backend/migrations/**"],
```

to:

```json
    "database": ["db/schema-design.md"],
    "database_builder": ["backend/app/database.py", "backend/app/models.py", "backend/migrations/**"],
```

Change (inside `"role_extensions"`):

```json
    "database": [".py", ".sql", ".md", ".txt", ".json"],
```

to:

```json
    "database": [".md"],
    "database_builder": [".py", ".sql", ".md", ".txt", ".json"],
```

- [ ] **Step 6: Update `stacks/dotnet-api.json`**

Change (inside `"ownership"`):

```json
    "database": ["DbContext", "migrations/**", "entity configurations"],
```

to:

```json
    "database": ["db/schema-design.md"],
    "database_builder": ["DbContext", "migrations/**", "entity configurations"],
```

Change (inside `"role_extensions"`):

```json
    "database": [".cs", ".sql", ".json", ".md", ".txt"],
```

to:

```json
    "database": [".md"],
    "database_builder": [".cs", ".sql", ".json", ".md", ".txt"],
```

**Do not modify `stacks/vue.json`** — per Global Constraints, this stack has no database layer to split.

- [ ] **Step 7: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_database_architect_and_builder_permissions_are_split -v`
Expected: PASS

- [ ] **Step 8: Commit**

```bash
git add stacks/auto.json stacks/fastapi.json stacks/fastapi-vue.json stacks/dotnet-api.json tests/test_foundation_services.py
git commit -m "feat: split database file-write permissions into architect (design doc) and builder (implementation)"
```

---

### Task 3: Reporting hierarchy

**Files:**
- Modify: `services/approval_routing.py:7` (`ENGINEERING_AGENTS` set)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `reviewer_for_agent("database_builder") == "fullstack"`.

- [ ] **Step 1: Write the failing assertion**

In `tests/test_foundation_services.py`, find `test_approval_routing_matches_company_hierarchy` (currently around line 887) and add this line immediately after the existing `self.assertEqual(reviewer_for_agent("support"), "fullstack")` line:

```python
        self.assertEqual(reviewer_for_agent("database_builder"), "fullstack")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_routing_matches_company_hierarchy -v`
Expected: FAIL — `AssertionError: 'manager' != 'fullstack'`.

- [ ] **Step 3: Add `database_builder` to `ENGINEERING_AGENTS`**

Change line 7 from:

```python
ENGINEERING_AGENTS = {"frontend", "backend", "database", "security", "testing", "support", "designer"}
```

to:

```python
ENGINEERING_AGENTS = {"frontend", "backend", "database", "database_builder", "security", "testing", "support", "designer"}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_routing_matches_company_hierarchy -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/approval_routing.py tests/test_foundation_services.py
git commit -m "feat: route Database Builder approvals through the Senior Fullstack Engineer"
```

---

### Task 4: Run-phase ordering (both copies) and delivery-stage labels

**Files:**
- Modify: `services/company_service.py:615-626` (`AGENT_RUN_PHASE`)
- Modify: `services/project_overview.py:15-32` (`AGENT_DELIVERY_STAGE`, `AGENT_RUN_PHASE`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `AGENT_RUN_PHASE["database"] < AGENT_RUN_PHASE["database_builder"] < AGENT_RUN_PHASE["frontend"]` in **both** files.

**Why both files:** `services/project_overview.py` maintains its own, separate copy of `AGENT_RUN_PHASE`/`AGENT_DELIVERY_STAGE` (not imported from `company_service.py`) — this exact duplication was found and fixed reactively during the Designer role's final review; this task updates both copies together this time.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_database_builder_run_phase_between_architect_and_frontend(self):
        from services.company_service import AGENT_RUN_PHASE as COMPANY_PHASE
        from services.project_overview import AGENT_DELIVERY_STAGE, AGENT_RUN_PHASE as OVERVIEW_PHASE

        for phase_table in (COMPANY_PHASE, OVERVIEW_PHASE):
            self.assertLess(phase_table["database"], phase_table["database_builder"])
            self.assertLess(phase_table["database_builder"], phase_table["frontend"])

        self.assertIn("database_builder", AGENT_DELIVERY_STAGE)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_database_builder_run_phase_between_architect_and_frontend -v`
Expected: FAIL — `KeyError: 'database_builder'`.

- [ ] **Step 3: Update `services/company_service.py`'s `AGENT_RUN_PHASE`**

Change (currently lines 615-626):

```python
AGENT_RUN_PHASE = {
    "manager": 0,
    "designer": 5,
    "frontend": 10,
    "backend": 10,
    "database": 10,
    "support": 15,
    "security": 20,
    "testing": 20,
    "fullstack": 30,
    "marketing": 40,
}
```

to:

```python
AGENT_RUN_PHASE = {
    "manager": 0,
    "designer": 5,
    "database": 7,
    "database_builder": 9,
    "frontend": 10,
    "backend": 10,
    "support": 15,
    "security": 20,
    "testing": 20,
    "fullstack": 30,
    "marketing": 40,
}
```

- [ ] **Step 4: Update `services/project_overview.py`'s `AGENT_DELIVERY_STAGE` and `AGENT_RUN_PHASE`**

Change `AGENT_DELIVERY_STAGE` (currently lines 15-26) from:

```python
AGENT_DELIVERY_STAGE = {
    "manager": "Plan and scope",
    "designer": "Design before implementation",
    "frontend": "Implement specialist lane",
    "backend": "Implement specialist lane",
    "database": "Implement specialist lane",
    "support": "Customer support lane",
    "security": "Review and harden",
    "testing": "Validate and regress",
    "fullstack": "Integrate and accept",
    "marketing": "Go-to-market lane",
}
```

to:

```python
AGENT_DELIVERY_STAGE = {
    "manager": "Plan and scope",
    "designer": "Design before implementation",
    "database": "Design before implementation",
    "database_builder": "Implement specialist lane",
    "frontend": "Implement specialist lane",
    "backend": "Implement specialist lane",
    "support": "Customer support lane",
    "security": "Review and harden",
    "testing": "Validate and regress",
    "fullstack": "Integrate and accept",
    "marketing": "Go-to-market lane",
}
```

Change `AGENT_RUN_PHASE` (currently the block starting at line 28) from:

```python
AGENT_RUN_PHASE = {
    "manager": 0,
    "designer": 5,
    "frontend": 10,
    "backend": 10,
    "database": 10,
    "support": 15,
    "security": 20,
    "testing": 20,
    "fullstack": 30,
    "marketing": 40,
}
```

to the same new shape as Step 3:

```python
AGENT_RUN_PHASE = {
    "manager": 0,
    "designer": 5,
    "database": 7,
    "database_builder": 9,
    "frontend": 10,
    "backend": 10,
    "support": 15,
    "security": 20,
    "testing": 20,
    "fullstack": 30,
    "marketing": 40,
}
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_database_builder_run_phase_between_architect_and_frontend -v`
Expected: PASS

- [ ] **Step 6: Run the full suite to catch any regression**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. `database`'s phase changed from `10` to `7` — check whether any existing test asserted `AGENT_RUN_PHASE["database"] == 10` specifically (as opposed to just checking relative ordering); if so, update it to the new value.

- [ ] **Step 7: Commit**

```bash
git add services/company_service.py services/project_overview.py tests/test_foundation_services.py
git commit -m "feat: run Database Architect before Database Builder before Frontend/Backend, in both phase tables"
```

---

### Task 5: Implementation-coverage detection, fallback tasks, and acceptance criteria

**Files:**
- Modify: `services/company_service.py:17-60` (`DEFAULT_TASKS`), `services/company_service.py:174-193` (`default_acceptance_criteria`), `services/company_service.py:589` (`implementation_agents`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `DEFAULT_TASKS` includes both a `database`-assigned design task and a `database_builder`-assigned implementation task, in that order; `default_acceptance_criteria` for a `database` task no longer claims "real project files," and gets a design-doc-specific bullet instead; `implementation_agents` no longer treats a plan containing only `database` as having real implementation coverage.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_default_tasks_split_database_into_architect_and_builder(self):
        from services.company_service import DEFAULT_TASKS

        agents_in_order = [task["assigned_agent"] for task in DEFAULT_TASKS]
        self.assertIn("database", agents_in_order)
        self.assertIn("database_builder", agents_in_order)
        self.assertLess(agents_in_order.index("database"), agents_in_order.index("database_builder"))
        self.assertLess(agents_in_order.index("database_builder"), agents_in_order.index("fullstack"))

    def test_default_acceptance_criteria_distinguishes_architect_from_builder(self):
        from services.company_service import default_acceptance_criteria

        architect_criteria = default_acceptance_criteria({
            "assigned_agent": "database",
            "title": "Design database schema",
            "description": "",
        })
        self.assertIn("schema design doc names every table", architect_criteria)
        self.assertNotIn("Real project files", architect_criteria)

        builder_criteria = default_acceptance_criteria({
            "assigned_agent": "database_builder",
            "title": "Implement database schema and migrations",
            "description": "",
        })
        self.assertIn("Real project files are created or updated using relative paths.", builder_criteria)

    def test_implementation_coverage_requires_database_builder_not_architect(self):
        from services.company_service import fallback_tasks_for_goal

        tasks = fallback_tasks_for_goal("Build a generic internal tool")
        agents = {task["assigned_agent"] for task in tasks}
        self.assertIn("database_builder", agents)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_default_tasks_split_database_into_architect_and_builder tests.test_foundation_services.FoundationServiceTests.test_default_acceptance_criteria_distinguishes_architect_from_builder tests.test_foundation_services.FoundationServiceTests.test_implementation_coverage_requires_database_builder_not_architect -v`
Expected: FAIL — `database_builder` not present in `DEFAULT_TASKS`'s agents, `default_acceptance_criteria` still gives `database` the "Real project files" bullet instead of a design-doc bullet, and `implementation_coverage` test currently passes coincidentally (since `database` is still in the old `implementation_agents` set) — re-check this specific one after Step 5's change, not before.

- [ ] **Step 3: Split the "Design database schema" task in `DEFAULT_TASKS`**

Change (currently lines 42-47):

```python
    {
        "title": "Design database schema",
        "description": "Define tables, relationships, indexes, and migration strategy. Own only data model and persistence deliverables.",
        "assigned_agent": "database",
        "priority": "MEDIUM",
    },
```

to:

```python
    {
        "title": "Design database schema",
        "description": "Define the ERD, table relationships, indexing strategy, and migration plan as a written schema design doc. Own only db/schema-design.md.",
        "assigned_agent": "database",
        "priority": "MEDIUM",
    },
    {
        "title": "Implement database schema and migrations",
        "description": "Implement the approved schema design as real migration files, ORM models, and seed data. Own only data model and persistence deliverables.",
        "assigned_agent": "database_builder",
        "priority": "MEDIUM",
    },
```

- [ ] **Step 4: Update `default_acceptance_criteria`**

Change (currently lines 183-186):

```python
    if agent in {"frontend", "backend", "database", "fullstack"}:
        criteria.append("Real project files are created or updated using relative paths.")
    if agent == "designer":
        criteria.append("Mockups are real, openable HTML/CSS files under design/mockups/, not placeholder text or descriptions of what a mockup would contain.")
```

to:

```python
    if agent in {"frontend", "backend", "database_builder", "fullstack"}:
        criteria.append("Real project files are created or updated using relative paths.")
    if agent == "database":
        criteria.append("The schema design doc names every table, relationship, and index decision, with no implementation code.")
    if agent == "designer":
        criteria.append("Mockups are real, openable HTML/CSS files under design/mockups/, not placeholder text or descriptions of what a mockup would contain.")
```

- [ ] **Step 5: Fix `implementation_agents`**

Change (currently line 589):

```python
    implementation_agents = {"frontend", "backend", "database"}
```

to:

```python
    implementation_agents = {"frontend", "backend", "database_builder"}
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_default_tasks_split_database_into_architect_and_builder tests.test_foundation_services.FoundationServiceTests.test_default_acceptance_criteria_distinguishes_architect_from_builder tests.test_foundation_services.FoundationServiceTests.test_implementation_coverage_requires_database_builder_not_architect -v`
Expected: PASS

- [ ] **Step 7: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. Check specifically whether any existing test asserted the exact old "Design database schema" description text, or hardcoded `DEFAULT_TASKS`'s length/index in a way this insertion would break (the `fallback_tasks_for_goal` function itself was already fixed in a prior branch to filter by agent rather than by index, so it should tolerate this insertion — but double-check no *other* code does the same fixed-index trick against `DEFAULT_TASKS`; grep for `DEFAULT_TASKS[` across the codebase to confirm `fallback_tasks_for_goal` is the only consumer that slices it).

- [ ] **Step 8: Commit**

```bash
git add services/company_service.py tests/test_foundation_services.py
git commit -m "feat: split the database fallback task, acceptance criteria, and implementation-coverage detection"
```

---

### Task 6: Model selection

**Files:**
- Modify: `llm.py:13-21` (`MODEL_ROLE_ALIASES`), `llm.py:23-35` (`DEFAULT_PREFLIGHT_ROLES`), `llm.py:146-159` (`model_preflight`'s `fallbacks` dict)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `model_for("database_builder", "qwen2.5-coder:3b")` resolves through the same settings/env lookup chain as `"database"`/`"frontend"` (via the `"developer"` alias); `model_preflight()`'s default role set includes `"database_builder"`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_database_builder_model_resolves_through_developer_alias(self):
        from llm import DEFAULT_PREFLIGHT_ROLES, model_for

        with patch("llm._settings", return_value={"ollama_developer_model": "qwen2.5-coder:3b"}):
            self.assertEqual(model_for("database_builder", "fallback-model"), "qwen2.5-coder:3b")

        self.assertIn("database_builder", DEFAULT_PREFLIGHT_ROLES)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_database_builder_model_resolves_through_developer_alias -v`
Expected: FAIL — `model_for` returns `"fallback-model"`, and `"database_builder" not in DEFAULT_PREFLIGHT_ROLES`.

- [ ] **Step 3: Add the alias, preflight role, and fallback model**

In `llm.py`, change `MODEL_ROLE_ALIASES` (currently lines 13-21) from:

```python
MODEL_ROLE_ALIASES = {
    "frontend": "developer",
    "backend": "developer",
    "database": "developer",
    "fullstack": "developer",
    "designer": "developer",
    "marketing": "manager",
    "support": "manager",
}
```

to:

```python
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
```

Change `DEFAULT_PREFLIGHT_ROLES` (currently lines 23-35) from:

```python
DEFAULT_PREFLIGHT_ROLES = [
    "manager",
    "developer",
    "frontend",
    "backend",
    "database",
    "fullstack",
    "designer",
    "reviewer",
    "security",
    "testing",
    "marketing",
    "support",
]
```

to:

```python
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
```

In `model_preflight`, change the `fallbacks` dict (currently lines 146-159) from:

```python
    fallbacks = {
        "manager": "qwen2.5:3b",
        "developer": "qwen2.5-coder:3b",
        "frontend": "qwen2.5-coder:3b",
        "backend": "qwen2.5-coder:3b",
        "database": "qwen2.5-coder:3b",
        "fullstack": "qwen2.5-coder:3b",
        "designer": "qwen2.5-coder:3b",
        "reviewer": "qwen2.5:3b",
        "security": "qwen2.5-coder:3b",
        "testing": "qwen2.5-coder:3b",
        "marketing": "qwen2.5:3b",
        "support": "qwen2.5:3b",
    }
```

to:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_database_builder_model_resolves_through_developer_alias -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add llm.py tests/test_foundation_services.py
git commit -m "feat: resolve the Database Builder role's local model through the developer alias"
```

---

### Task 7: Remaining roster duplicates, docs, and full verification

**Files:**
- Modify: `services/orchestrator.py:274` (reporting-line prompt text)
- Modify: `services/company_service.py:363,377,422` (Manager planning-prompt agent enums, ×2, and its own reporting-line sentence)
- Modify: `services/runtime_health.py:166-171` (engineering self-check tuple/detail)
- Modify: `frontend/src/App.vue:231-241` (`fallbackAgentProfiles`), `frontend/src/App.vue:253-257` (org-chart `agents` array)
- Modify: `README.md` (agent-roster bullet list, org-chart reporting-line bullet)
- Test: `tests/test_foundation_services.py`

**Interfaces:** None new — this task keeps every hand-maintained roster duplicate in sync with Tasks 1-3 (this is the exact class of gap the Designer role's final review caught reactively; here it's addressed in the same plan pass).

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_agent_prompt_reporting_line_names_database_builder(self):
        from agents.registry import get_agent
        from services.orchestrator import build_agent_prompt

        prompt = build_agent_prompt(
            "Implement the ticketing schema",
            "Create migrations and ORM models per the schema design doc.",
            "- Migration files exist and apply cleanly.",
            get_agent("database_builder"),
            "C:/Project/Example",
            "No context.",
            "No memory.",
            "No handoffs.",
            "Use FastAPI.",
            "fastapi",
        )

        reporting_clause = prompt.lower().split("reporting line:")[1].split(".")[0]
        self.assertIn("database builder", reporting_clause)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_agent_prompt_reporting_line_names_database_builder -v`
Expected: FAIL — the reporting-line sentence does not yet mention "database builder".

- [ ] **Step 3: Update `services/orchestrator.py`'s reporting-line text**

Change line 274 from:

```python
- Reporting line: frontend, backend, database, security, testing, support, and designer report to the Senior Fullstack Engineer. Senior Fullstack Engineer and Marketing report to the Manager. Manager reports strategy and plans to the CEO.
```

to:

```python
- Reporting line: frontend, backend, database, database builder, security, testing, support, and designer report to the Senior Fullstack Engineer. Senior Fullstack Engineer and Marketing report to the Manager. Manager reports strategy and plans to the CEO.
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_agent_prompt_reporting_line_names_database_builder -v`
Expected: PASS

- [ ] **Step 5: Update `services/company_service.py`'s three hardcoded roster mentions**

Change both occurrences (currently lines 363 and 422) of:

```python
      "assigned_agent": "manager|fullstack|frontend|backend|database|designer|security|testing|marketing|support",
```

to:

```python
      "assigned_agent": "manager|fullstack|frontend|backend|database|database_builder|designer|security|testing|marketing|support",
```

Change the reporting-line sentence (currently line 377) from:

```python
- Frontend, backend, database, security, testing, support, and designer report to Senior Fullstack Engineer for internal approvals.
```

to:

```python
- Frontend, backend, database, database builder, security, testing, support, and designer report to Senior Fullstack Engineer for internal approvals.
```

- [ ] **Step 6: Update `services/runtime_health.py`'s self-check**

Change (currently lines 166-171):

```python
        {
            "name": "engineering reports to Senior Fullstack Engineer",
            "ok": all(
                reviewer_for_agent(agent) == "fullstack"
                for agent in ("frontend", "backend", "database", "security", "testing", "support", "designer")
            ),
            "detail": "frontend, backend, database, security, testing, support, designer",
        },
```

to:

```python
        {
            "name": "engineering reports to Senior Fullstack Engineer",
            "ok": all(
                reviewer_for_agent(agent) == "fullstack"
                for agent in ("frontend", "backend", "database", "database_builder", "security", "testing", "support", "designer")
            ),
            "detail": "frontend, backend, database, database_builder, security, testing, support, designer",
        },
```

- [ ] **Step 7: Update the frontend org-chart display data**

In `frontend/src/App.vue`, add a `database_builder` entry to `fallbackAgentProfiles` (currently lines 231-241) — insert it after the `database` entry:

```js
  database_builder: { name: "Database Builder Agent", title: "Principal Database Engineer", years_experience: 22 },
```

Update the org-chart `agents` array under the Fullstack node (currently lines 253-257) from:

```js
    agents: ["frontend", "backend", "database", "security", "testing", "support", "designer"].map(agentRoleLabel),
```

to:

```js
    agents: ["frontend", "backend", "database", "database_builder", "security", "testing", "support", "designer"].map(agentRoleLabel),
```

- [ ] **Step 8: Rebuild and commit the frontend bundle**

Run: `npm run build:ui`
Expected: Vite build completes with no errors. See the Node-version troubleshooting note in Global Constraints if it fails with `Unexpected token '||='`.

- [ ] **Step 9: Update `README.md`**

In the agent-roster bullet list, add `- Database Builder Agent` immediately after `- Database Agent`.

In the reporting-line bullet, change:

```markdown
- Frontend, Backend, Database, Security, Testing, Support, and Designer report to the Senior Fullstack Engineer for internal technical approval.
```

to:

```markdown
- Frontend, Backend, Database, Database Builder, Security, Testing, Support, and Designer report to the Senior Fullstack Engineer for internal technical approval.
```

- [ ] **Step 10: Run the full verification suite**

Run: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1`
Expected: `All checks passed.` If `test_database_backup_restore_rolls_back_local_state` fails, that is a well-established pre-existing intermittent flake unrelated to this branch (confirmed unrelated across multiple prior sessions) — re-run just the test suite once more to confirm it's isolated to that one test.

- [ ] **Step 11: Commit**

```bash
git add services/orchestrator.py services/company_service.py services/runtime_health.py frontend/src/App.vue api/static README.md tests/test_foundation_services.py
git commit -m "feat: sync remaining roster duplicates (prompts, health check, org chart, docs) with Database Builder"
```
