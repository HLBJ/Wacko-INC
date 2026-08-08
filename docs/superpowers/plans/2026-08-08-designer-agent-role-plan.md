# Designer Agent Role Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `designer` specialist role that produces a written design spec plus browser-openable HTML/CSS mockups before Frontend implements the real UI, wired into every mechanism that already differentiates the 8 existing roles.

**Architecture:** `designer` reuses the existing `developer_agent` handler (same as frontend/backend/database/fullstack) and is differentiated purely by role-rule prompt text and file-extension/ownership permissions — no new code path. Its output convention (`design/spec.md`, `design/mockups/*.html`+`.css`) is identical across every stack, so its `role_extensions`/`ownership` entries are the same literal values copied into all 5 `stacks/*.json` files.

**Tech Stack:** FastAPI + SQLAlchemy (SQLite) backend, Vue 3 (single-file `App.vue`) frontend, local Ollama models via `llm.py`.

## Global Constraints

- No paid/cloud LLM APIs or design-tool integrations — `designer` uses the same local Ollama model tier as frontend/backend/database (`qwen2.5-coder:3b` by default via the `"developer"` model alias).
- Design output is stack-independent: `design/**` ownership and `.md`/`.html`/`.css` extensions are identical across `auto`, `fastapi`, `vue`, `fastapi-vue`, and `dotnet-api` — no per-stack customization.
- `designer` reports to the Senior Fullstack Engineer (`reviewer_for_agent("designer") == "fullstack"`), the same lane as frontend/backend/database/security/testing/support.
- `designer`'s run phase must be earlier than frontend/backend/database's phase (currently `10`), so its output exists on disk before those tasks run.
- Test command for one test: `python -m unittest tests.test_foundation_services.FoundationServiceTests.<test_name> -v` (run from repo root). Full suite: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`.
- Frontend has no automated test runner. Verification for frontend changes is `npm run build:ui` (Vite build must succeed). If it fails with a Node syntax error like `Unexpected token '||='`, the active Node version is too old for Vite 6 — check `node --version` and switch with `nvm use 18.18.2` (or any installed 18+/20+/24+ version) before retrying; this is an environment issue, not a code defect.
- After any change to frontend source, run `npm run build:ui` and `git add` the resulting `api/static/` output alongside the source change in the same commit — `api/static/` is tracked (not gitignored) and is what the running app actually serves; a prior feature shipped a broken frontend because the rebuilt bundle was never committed.

---

### Task 1: Registry entry, role detection, and prompt rules

**Files:**
- Modify: `agents/registry.py` (add `designer` to `AGENT_PROFILES`, after the `support` entry)
- Modify: `agents/developer/developer.py:role_from_prompt` (add a `designer` check)
- Modify: `services/ai_gateway.py` (add a `designer` entry to the `role_rules` dict inside `structured_file_change_prompt`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `AGENT_PROFILES["designer"]` with `"handler": developer_agent`; `role_from_prompt(prompt)` returns `"designer"` for a prompt whose identity line contains "you are the designer agent"; `structured_file_change_prompt("designer", task)` includes designer-specific role-rule text.

- [ ] **Step 1: Write the failing tests**

Extend the existing `test_fullstack_generation_uses_integration_role_rules` test (find it in `tests/test_foundation_services.py` — it currently asserts `role_from_prompt` for backend/database/frontend prompts). Add this line immediately after the existing `self.assertEqual(role_from_prompt("You are the Frontend Agent in Wacko Inc."), "frontend")` line:

```python
        self.assertEqual(role_from_prompt("You are the Designer Agent in Wacko Inc."), "designer")
```

Append this new test method after `test_fullstack_generation_uses_integration_role_rules`:

```python
    def test_designer_agent_is_registered_with_developer_handler_and_role_rules(self):
        from agents.developer.developer import developer_agent
        from agents.registry import AGENT_PROFILES
        from services.ai_gateway import structured_file_change_prompt

        self.assertIn("designer", AGENT_PROFILES)
        self.assertEqual(AGENT_PROFILES["designer"]["handler"], developer_agent)
        self.assertIn("capabilities", AGENT_PROFILES["designer"])

        prompt = structured_file_change_prompt("designer", "Design the login screen.")
        self.assertIn("design/spec.md", prompt)
        self.assertIn("design/mockups", prompt)
        self.assertIn("Do not write frontend/, backend/, or src/ files directly", prompt)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_fullstack_generation_uses_integration_role_rules tests.test_foundation_services.FoundationServiceTests.test_designer_agent_is_registered_with_developer_handler_and_role_rules -v`
Expected: FAIL — `AssertionError: 'developer' != 'designer'` (role_from_prompt falls through to the generic `"developer"` role) and `AssertionError: False is not true` (designer not in `AGENT_PROFILES`).

- [ ] **Step 3: Add the `designer` profile to `agents/registry.py`**

In `agents/registry.py`, insert this entry into the `AGENT_PROFILES` dict, immediately after the `"support"` entry's closing `},` and before the dict's final closing `}`:

```python
    "designer": {
        "key": "designer",
        "name": "Designer Agent",
        "title": "Principal Product Designer",
        "years_experience": 22,
        "seniority": "22 years designing user experiences, information architecture, and interaction patterns across web and desktop products.",
        "task_focus": "Owns the UX vision, layout and interaction decisions, and hands off approved mockups for engineering to implement.",
        "description": "Creates UX mockups and design specs before implementation begins.",
        "capabilities": ["UX design", "Layout & typography", "Interaction design", "Design systems"],
        "handler": developer_agent
    },
```

- [ ] **Step 4: Add role detection in `agents/developer/developer.py`**

In `agents/developer/developer.py`, update `role_from_prompt` — add a check before the final `return "developer"` line:

```python
    if "you are the designer agent" in identity_text:
        return "designer"
    return "developer"
```

(This replaces the existing bare `return "developer"` line at the end of the function — add the new `if` block immediately before it.)

- [ ] **Step 5: Add role-rule prompt text in `services/ai_gateway.py`**

In `services/ai_gateway.py`, inside `structured_file_change_prompt`'s `role_rules` dict, add a `"designer"` entry (place it after the existing `"database"` entry, before `"fullstack"`):

```python
        "designer": (
            "- You are the Designer Agent. Own design/spec.md and design/mockups/**.\n"
            "- Produce mockups a non-technical CEO can open in a browser and judge — real HTML/CSS, not descriptions of what a mockup would contain.\n"
            "- Do not write frontend/, backend/, or src/ files directly; Frontend implements the real UI from your spec once it is approved.\n"
        ),
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_fullstack_generation_uses_integration_role_rules tests.test_foundation_services.FoundationServiceTests.test_designer_agent_is_registered_with_developer_handler_and_role_rules -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add agents/registry.py agents/developer/developer.py services/ai_gateway.py tests/test_foundation_services.py
git commit -m "feat: register the Designer agent with role detection and prompt rules"
```

---

### Task 2: Stack-independent permissions

**Files:**
- Modify: `stacks/auto.json`, `stacks/fastapi.json`, `stacks/vue.json`, `stacks/fastapi-vue.json`, `stacks/dotnet-api.json` (add `designer` to `role_extensions` and `ownership` in each)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `services.agent_permissions.validate_agent_file_write` (unchanged — it already reads `role_extensions` generically per role; no code change needed in this file).
- Produces: `validate_agent_file_write("designer", "design/mockups/login.html", <any stack>)` returns `(True, ...)`; `validate_agent_file_write("designer", "frontend/App.vue", <any stack>)` and `validate_agent_file_write("designer", "app/main.py", <any stack>)` return `(False, ...)`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_designer_permissions_are_stack_independent(self):
        for stack_key in ("fastapi", "vue", "fastapi-vue", "dotnet-api", "auto"):
            self.assertEqual(
                validate_agent_file_write("designer", "design/spec.md", stack_key)[0],
                True,
                f"designer should be able to write design/spec.md under {stack_key}",
            )
            self.assertEqual(
                validate_agent_file_write("designer", "design/mockups/login.html", stack_key)[0],
                True,
                f"designer should be able to write design/mockups/*.html under {stack_key}",
            )
            self.assertEqual(
                validate_agent_file_write("designer", "src/App.vue", stack_key)[0],
                False,
                f"designer should not be able to write .vue files under {stack_key}",
            )
            self.assertEqual(
                validate_agent_file_write("designer", "app/main.py", stack_key)[0],
                False,
                f"designer should not be able to write .py files under {stack_key}",
            )
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_designer_permissions_are_stack_independent -v`
Expected: FAIL — the `.html`/`.md` assertions fail because no stack file has a `designer` key yet, so `_allowed_extensions_for` falls back to `MANAGER_EXTENSIONS` (`.md`/`.txt`/`.json`), which does not include `.html`.

- [ ] **Step 3: Add the `designer` entries to all 5 stack files**

In each of `stacks/auto.json`, `stacks/fastapi.json`, `stacks/vue.json`, `stacks/fastapi-vue.json`, `stacks/dotnet-api.json`, add the same two entries. In the `"role_extensions"` object, add (as the last key, or anywhere — key order doesn't matter in JSON):

```json
    "designer": [".md", ".html", ".css"]
```

In the `"ownership"` object, add:

```json
    "designer": ["design/**"]
```

(Remember to add a comma after the preceding key in each object if it was previously the last one.)

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_designer_permissions_are_stack_independent -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add stacks/auto.json stacks/fastapi.json stacks/vue.json stacks/fastapi-vue.json stacks/dotnet-api.json tests/test_foundation_services.py
git commit -m "feat: grant the Designer role stack-independent write permissions for design/**"
```

---

### Task 3: Reporting hierarchy

**Files:**
- Modify: `services/approval_routing.py:7` (`ENGINEERING_AGENTS` set)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `reviewer_for_agent("designer") == "fullstack"`.

- [ ] **Step 1: Write the failing assertion**

In `tests/test_foundation_services.py`, find `test_approval_routing_matches_company_hierarchy` and add this line immediately after `self.assertEqual(reviewer_for_agent("support"), "fullstack")`:

```python
        self.assertEqual(reviewer_for_agent("designer"), "fullstack")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_routing_matches_company_hierarchy -v`
Expected: FAIL — `AssertionError: 'manager' != 'fullstack'` (unrecognized keys fall through to `"manager"`).

- [ ] **Step 3: Add `designer` to `ENGINEERING_AGENTS`**

In `services/approval_routing.py`, change line 7 from:

```python
ENGINEERING_AGENTS = {"frontend", "backend", "database", "security", "testing", "support"}
```

to:

```python
ENGINEERING_AGENTS = {"frontend", "backend", "database", "security", "testing", "support", "designer"}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_routing_matches_company_hierarchy -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/approval_routing.py tests/test_foundation_services.py
git commit -m "feat: route Designer approvals through the Senior Fullstack Engineer"
```

---

### Task 4: Run-phase ordering, fallback tasks, and acceptance criteria

**Files:**
- Modify: `services/company_service.py:600-610` (`AGENT_RUN_PHASE`), `services/company_service.py:17-60` (`DEFAULT_TASKS`), `services/company_service.py:161-178` (`default_acceptance_criteria`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `AGENT_RUN_PHASE["designer"] == 5` (less than `AGENT_RUN_PHASE["frontend"] == 10`); `order_runnable_tasks` places a `designer` task before a `frontend` task from the same project; `DEFAULT_TASKS` includes a `designer` entry before the (retitled) frontend entry; `default_acceptance_criteria` for a `designer` task includes a mockup-specific bullet.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_designer_run_phase_precedes_frontend(self):
        from services.company_service import AGENT_RUN_PHASE, order_runnable_tasks

        self.assertLess(AGENT_RUN_PHASE["designer"], AGENT_RUN_PHASE["frontend"])

        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Designer Phase Order", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                project_id = project.id
                for title, agent in [("Build the login screen", "frontend"), ("Create UX mockups", "designer")]:
                    db.add(Task(
                        project_id=project_id,
                        title=title,
                        description="",
                        assigned_agent=agent,
                        priority="HIGH",
                        status="BACKLOG",
                    ))
                db.commit()
                tasks = db.query(Task).filter(Task.project_id == project_id).all()
            finally:
                db.close()

            ordered = order_runnable_tasks(tasks)
            self.assertEqual([task.assigned_agent for task in ordered], ["designer", "frontend"])

    def test_default_tasks_include_designer_before_frontend(self):
        from services.company_service import DEFAULT_TASKS

        agents_in_order = [task["assigned_agent"] for task in DEFAULT_TASKS]
        self.assertIn("designer", agents_in_order)
        self.assertLess(agents_in_order.index("designer"), agents_in_order.index("frontend"))

    def test_default_acceptance_criteria_covers_designer_mockups(self):
        from services.company_service import default_acceptance_criteria

        criteria = default_acceptance_criteria({
            "assigned_agent": "designer",
            "title": "Create UX mockups",
            "description": "",
        })
        self.assertIn("design/mockups/", criteria)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_designer_run_phase_precedes_frontend tests.test_foundation_services.FoundationServiceTests.test_default_tasks_include_designer_before_frontend tests.test_foundation_services.FoundationServiceTests.test_default_acceptance_criteria_covers_designer_mockups -v`
Expected: FAIL — `KeyError: 'designer'` (not in `AGENT_RUN_PHASE`), `ValueError: 'designer' is not in list` (not in `DEFAULT_TASKS`), and the acceptance-criteria assertion fails (no mockup bullet).

- [ ] **Step 3: Add `designer` to `AGENT_RUN_PHASE`**

In `services/company_service.py`, change `AGENT_RUN_PHASE` (currently lines 600-610) from:

```python
AGENT_RUN_PHASE = {
    "manager": 0,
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

- [ ] **Step 4: Update `DEFAULT_TASKS`**

In `services/company_service.py`, replace the `"Design frontend user experience"` entry (currently lines 24-29) and insert a new `designer` entry immediately before it. Change:

```python
    {
        "title": "Design frontend user experience",
        "description": "Create the main screens, user flows, layout requirements, and component plan. Own only frontend/client deliverables.",
        "assigned_agent": "frontend",
        "priority": "HIGH",
    },
```

to:

```python
    {
        "title": "Create UX mockups and design spec",
        "description": "Define the primary screens, layout, spacing, color, and typography decisions as a written spec and browser-openable HTML/CSS mockups. Own only design/ deliverables.",
        "assigned_agent": "designer",
        "priority": "HIGH",
    },
    {
        "title": "Build frontend user experience",
        "description": "Build the primary screens per the approved design spec, including user flows, layout, and component wiring. Own only frontend/client deliverables.",
        "assigned_agent": "frontend",
        "priority": "HIGH",
    },
```

- [ ] **Step 5: Update `default_acceptance_criteria`**

In `services/company_service.py`, in `default_acceptance_criteria` (currently lines 161-178), add a `designer` branch immediately after the existing `if agent in {"frontend", "backend", "database", "fullstack"}:` block:

```python
    if agent == "designer":
        criteria.append("Mockups are real, openable HTML/CSS files under design/mockups/, not placeholder text or descriptions of what a mockup would contain.")
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_designer_run_phase_precedes_frontend tests.test_foundation_services.FoundationServiceTests.test_default_tasks_include_designer_before_frontend tests.test_foundation_services.FoundationServiceTests.test_default_acceptance_criteria_covers_designer_mockups -v`
Expected: PASS

- [ ] **Step 7: Run the full suite to catch any regression**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. In particular, check that no existing test asserts the exact old text `"Design frontend user experience"` or the old frontend task description — if one does, update it to match the retitled task the same way this task did.

- [ ] **Step 8: Commit**

```bash
git add services/company_service.py tests/test_foundation_services.py
git commit -m "feat: run Designer before Frontend and give it a fallback task and acceptance criteria"
```

---

### Task 5: Model selection

**Files:**
- Modify: `llm.py:13-20` (`MODEL_ROLE_ALIASES`), `llm.py:22-34` (`DEFAULT_PREFLIGHT_ROLES`), `llm.py:146-158` (`model_preflight`'s `fallbacks` dict)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `model_for("designer", "qwen2.5-coder:3b")` resolves through the same settings/env lookup chain as `"frontend"`/`"backend"`/`"database"` (via the `"developer"` alias); `model_preflight()`'s default role set includes `"designer"`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_designer_model_resolves_through_developer_alias(self):
        from llm import DEFAULT_PREFLIGHT_ROLES, model_for

        with patch("llm._settings", return_value={"ollama_developer_model": "qwen2.5-coder:3b"}):
            self.assertEqual(model_for("designer", "fallback-model"), "qwen2.5-coder:3b")

        self.assertIn("designer", DEFAULT_PREFLIGHT_ROLES)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_designer_model_resolves_through_developer_alias -v`
Expected: FAIL — `model_for` returns `"fallback-model"` (no alias configured for `"designer"`, and no `ollama_designer_model`/`OLLAMA_DESIGNER_MODEL` setting exists), and `"designer" not in DEFAULT_PREFLIGHT_ROLES`.

- [ ] **Step 3: Add the alias, preflight role, and fallback model**

In `llm.py`, change `MODEL_ROLE_ALIASES` (currently lines 13-20) from:

```python
MODEL_ROLE_ALIASES = {
    "frontend": "developer",
    "backend": "developer",
    "database": "developer",
    "fullstack": "developer",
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
    "fullstack": "developer",
    "designer": "developer",
    "marketing": "manager",
    "support": "manager",
}
```

Change `DEFAULT_PREFLIGHT_ROLES` (currently lines 22-34) from:

```python
DEFAULT_PREFLIGHT_ROLES = [
    "manager",
    "developer",
    "frontend",
    "backend",
    "database",
    "fullstack",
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
    "fullstack",
    "designer",
    "reviewer",
    "security",
    "testing",
    "marketing",
    "support",
]
```

In `model_preflight` (currently lines 144-158), change the `fallbacks` dict from:

```python
    fallbacks = {
        "manager": "qwen2.5:3b",
        "developer": "qwen2.5-coder:3b",
        "frontend": "qwen2.5-coder:3b",
        "backend": "qwen2.5-coder:3b",
        "database": "qwen2.5-coder:3b",
        "fullstack": "qwen2.5-coder:3b",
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

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_designer_model_resolves_through_developer_alias -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add llm.py tests/test_foundation_services.py
git commit -m "feat: resolve the Designer role's local model through the developer alias"
```

---

### Task 6: Consistency updates, docs, and full verification

**Files:**
- Modify: `services/orchestrator.py:274` (reporting-line prompt text)
- Modify: `frontend/src/App.vue:231-241` (`fallbackAgentProfiles`), `frontend/src/App.vue:253-257` (org-chart `agents` array)
- Modify: `README.md:73` (org-chart bullet)
- Test: `tests/test_foundation_services.py`

**Interfaces:** None new — this task keeps three hand-maintained duplicates of the role roster in sync with the registry/hierarchy changes from Tasks 1-3.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_agent_prompt_reporting_line_names_designer(self):
        from agents.registry import get_agent
        from services.orchestrator import build_agent_prompt

        prompt = build_agent_prompt(
            "Build the login screen mockup",
            "Design the layout and produce an HTML mockup.",
            "- Mockup is a real HTML file.",
            get_agent("designer"),
            "C:/Project/Example",
            "No context.",
            "No memory.",
            "No handoffs.",
            "Use FastAPI.",
            "fastapi",
        )

        self.assertIn("designer", prompt.lower().split("reporting line:")[1].split(".")[0])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_agent_prompt_reporting_line_names_designer -v`
Expected: FAIL — the reporting-line sentence does not yet mention `designer`.

- [ ] **Step 3: Update the reporting-line prompt text**

In `services/orchestrator.py`, change line 274 from:

```python
- Reporting line: frontend, backend, database, security, testing, and support report to the Senior Fullstack Engineer. Senior Fullstack Engineer and Marketing report to the Manager. Manager reports strategy and plans to the CEO.
```

to:

```python
- Reporting line: frontend, backend, database, security, testing, support, and designer report to the Senior Fullstack Engineer. Senior Fullstack Engineer and Marketing report to the Manager. Manager reports strategy and plans to the CEO.
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_agent_prompt_reporting_line_names_designer -v`
Expected: PASS

- [ ] **Step 5: Update the frontend org-chart display data**

In `frontend/src/App.vue`, add a `designer` entry to `fallbackAgentProfiles` (currently lines 231-241) — insert it after the `support` entry:

```js
  designer: { name: "Designer Agent", title: "Principal Product Designer", years_experience: 22 },
```

Then update the org-chart `agents` array under the Fullstack node (currently lines 253-257) from:

```js
  {
    label: agentRoleLabel("fullstack"),
    description: "Approves specialist engineering work before it reaches Manager review.",
    agents: ["frontend", "backend", "database", "security", "testing", "support"].map(agentRoleLabel),
  },
```

to:

```js
  {
    label: agentRoleLabel("fullstack"),
    description: "Approves specialist engineering work before it reaches Manager review.",
    agents: ["frontend", "backend", "database", "security", "testing", "support", "designer"].map(agentRoleLabel),
  },
```

- [ ] **Step 6: Rebuild and commit the frontend bundle**

Run: `npm run build:ui`
Expected: Vite build completes with no errors (exit code 0). See the Node-version troubleshooting note in Global Constraints if it fails with `Unexpected token '||='`.

- [ ] **Step 7: Update README.md**

In `README.md`, change line 73 from:

```markdown
- Frontend, Backend, Database, Security, Testing, and Support report to the Senior Fullstack Engineer for internal technical approval.
```

to:

```markdown
- Frontend, Backend, Database, Security, Testing, Support, and Designer report to the Senior Fullstack Engineer for internal technical approval.
```

- [ ] **Step 8: Run the full verification suite**

Run: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1`
Expected: `All checks passed.` (Python syntax check, JS syntax check, `npm run build:ui`, FastAPI import check, and the full test suite in one pass.)

- [ ] **Step 9: Commit**

```bash
git add services/orchestrator.py frontend/src/App.vue api/static README.md tests/test_foundation_services.py
git commit -m "feat: sync reporting-line text, org chart, and docs with the Designer role"
```
