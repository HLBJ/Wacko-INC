# Deduplicate the Hand-Maintained Agent Roster Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Collapse the ~12 hand-maintained copies of the agent roster (reporting hierarchy, run-phase ordering, implementation-coverage detection, model selection) into `agents/registry.py::AGENT_PROFILES`, and add safety nets for the handful of duplicates that can't be collapsed, so the exact bug class that has shipped three times (a role gets added/changed and one duplicate copy is missed) can't recur silently.

**Architecture:** Six new fields are added to every `AGENT_PROFILES` entry (`reports_to`, `run_phase`, `delivery_stage`, `writes_code`, `model_alias`, `model_fallback`). Every module that today hardcodes its own copy of one of these facts instead derives it from `AGENT_PROFILES` at import time. What can't be derived (prose text, stack-specific file globs, judgment-based routing) gets a completeness test or runtime assertion instead. This is a pure refactor — every derived value must equal today's hardcoded value exactly; no behavior changes except three previously-known residual gaps that get fixed as a natural side effect of centralizing (see Global Constraints).

**Tech Stack:** FastAPI + SQLAlchemy (SQLite) backend, Vue 3 (single-file `App.vue`) frontend, local Ollama models via `llm.py`.

**Spec:** `docs/superpowers/specs/2026-08-09-agent-roster-dedup-design.md`

## Global Constraints

- This is a refactor, not a redesign — every derived collection must equal today's hardcoded value for the 11 current roles (`manager`, `frontend`, `backend`, `database`, `database_builder`, `fullstack`, `security`, `testing`, `marketing`, `support`, `designer`), with three specific, deliberate exceptions this plan fixes as a side effect of centralizing:
  1. `services/company_service.py::is_software_delivery`'s agent-intersection set still said `"database"` where it should say `"database_builder"` (a residual gap from a prior branch).
  2. `services/project_overview.py::software_agents` still said `"database"` where it should say `"database_builder"` (same residual gap, different file).
  3. `services/ai_gateway.py::gateway_health()`'s `"models"` dict is missing `marketing`, `support`, and `designer` entirely (a previously-undiscovered fourth instance of this bug class, found while writing this plan).
- `services/ai_gateway.py::role_rules` (multi-line LLM prompt guidance) and `services/agent_permissions.py::ROLE_SUMMARY` (short scope text) are explicitly **not** moved into `AGENT_PROFILES` — they get a completeness test instead. Do not relocate this prose into the registry.
- `writes_code` is `True` for exactly `frontend`, `backend`, `database_builder` — the narrowest "hands-on implementer" definition. The broader per-call-site questions (`is_software_delivery`'s check also includes `fullstack`; `project_completeness.py`'s `IMPLEMENTATION_AGENTS` also includes `testing`/`security`; `project_overview.py::software_agents` also includes `fullstack`/`security`/`testing`) are each built by unioning the derived `writes_code` set with that call site's own known extra roles — do NOT try to encode these differences as more per-role boolean fields; they are call-site-specific questions, not role attributes.
- `stacks/*.json` files are legitimately stack-specific (not every role applies to every stack) — the validation added in this plan is one-directional: every role key *present* in a stack file must be a real `AGENT_PROFILES` key; it is NOT an error for a stack file to omit a role.
- Test command for one test: `python -m unittest tests.test_foundation_services.FoundationServiceTests.<test_name> -v` (run from repo root). Full suite: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`.
- Frontend has no automated test runner. Verification for frontend changes is `npm run build:ui`. If it fails with a Node syntax error like `Unexpected token '||='`, the active Node version is too old for Vite 6 — check `node --version` and switch with `nvm use 18.18.2` (or any installed 18+/20+/24+ version) before retrying; this is an environment issue, not a code defect.
- After any frontend source change, run `npm run build:ui` and `git add -A api/static/` (the `-A` captures deletions of stale hashed asset files) alongside the source change in the same commit — `api/static/` is tracked (not gitignored) and is what the running app actually serves; a prior branch shipped broken because this was missed once.

---

### Task 1: Extend `AGENT_PROFILES` with six new fields

**Files:**
- Modify: `agents/registry.py` (all 11 entries in `AGENT_PROFILES`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: every `AGENT_PROFILES[key]` dict gains `reports_to: str` (one of `"fullstack"`, `"manager"`, `"ceo"`), `run_phase: int`, `delivery_stage: str`, `writes_code: bool`, `model_alias: str | None`, `model_fallback: str`. These six fields are what every later task derives from.

Exact field values per role (derived from what's hardcoded today across `services/approval_routing.py`, `services/company_service.py`, `services/project_overview.py`, and `llm.py` — verified identical to current behavior):

| key | reports_to | run_phase | delivery_stage | writes_code | model_alias | model_fallback |
|---|---|---|---|---|---|---|
| manager | ceo | 0 | Plan and scope | False | None | qwen2.5:3b |
| designer | fullstack | 5 | Design before implementation | False | developer | qwen2.5-coder:3b |
| database | fullstack | 7 | Design before implementation | False | developer | qwen2.5-coder:3b |
| database_builder | fullstack | 9 | Implement specialist lane | True | developer | qwen2.5-coder:3b |
| frontend | fullstack | 10 | Implement specialist lane | True | developer | qwen2.5-coder:3b |
| backend | fullstack | 10 | Implement specialist lane | True | developer | qwen2.5-coder:3b |
| support | fullstack | 15 | Customer support lane | False | manager | qwen2.5:3b |
| security | fullstack | 20 | Review and harden | False | None | qwen2.5-coder:3b |
| testing | fullstack | 20 | Validate and regress | False | None | qwen2.5-coder:3b |
| fullstack | manager | 30 | Integrate and accept | False | developer | qwen2.5-coder:3b |
| marketing | manager | 40 | Go-to-market lane | False | manager | qwen2.5:3b |

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_agent_profiles_have_complete_roster_fields(self):
        from agents.registry import AGENT_PROFILES

        required_fields = {"reports_to", "run_phase", "delivery_stage", "writes_code", "model_fallback"}
        valid_reports_to = {"fullstack", "manager", "ceo"}

        for key, profile in AGENT_PROFILES.items():
            missing = required_fields - profile.keys()
            self.assertFalse(missing, f"{key} is missing fields: {missing}")
            self.assertIn(profile["reports_to"], valid_reports_to, f"{key} has invalid reports_to: {profile['reports_to']}")
            self.assertIsInstance(profile["run_phase"], int, f"{key}'s run_phase must be an int")
            self.assertIsInstance(profile["writes_code"], bool, f"{key}'s writes_code must be a bool")
            self.assertIn("model_alias", profile, f"{key} is missing model_alias (use None if no alias)")

        self.assertEqual(
            {key for key, p in AGENT_PROFILES.items() if p["writes_code"]},
            {"frontend", "backend", "database_builder"},
        )
        self.assertEqual(AGENT_PROFILES["database"]["run_phase"], 7)
        self.assertEqual(AGENT_PROFILES["database_builder"]["run_phase"], 9)
        self.assertEqual(AGENT_PROFILES["manager"]["reports_to"], "ceo")
        self.assertEqual(AGENT_PROFILES["fullstack"]["reports_to"], "manager")
        self.assertEqual(AGENT_PROFILES["frontend"]["reports_to"], "fullstack")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_agent_profiles_have_complete_roster_fields -v`
Expected: FAIL — `AssertionError: {'reports_to', 'run_phase', ...} is not false` (the fields don't exist yet).

- [ ] **Step 3: Add the six fields to every `AGENT_PROFILES` entry**

In `agents/registry.py`, add these six key-value pairs to each of the 11 dicts (insert them after the existing `"capabilities": [...]` line and before `"handler": ...` in each entry, using the exact values from the table above). For example, the `"manager"` entry (currently lines 9-24) becomes:

```python
    "manager": {
        "key": "manager",
        "name": "Manager Agent",
        "title": "Executive Program Director",
        "years_experience": 24,
        "seniority": "24 years leading software delivery, product strategy, stakeholder alignment, and execution governance.",
        "task_focus": "Turns CEO goals into sequenced work, assigns each lane to the right specialist, and keeps strategic decisions visible.",
        "description": "Plans work, delegates tasks, tracks progress, and prepares CEO reports.",
        "capabilities": [
            "Market research",
            "Feature planning",
            "Sprint planning",
            "Progress review"
        ],
        "reports_to": "ceo",
        "run_phase": 0,
        "delivery_stage": "Plan and scope",
        "writes_code": False,
        "model_alias": None,
        "model_fallback": "qwen2.5:3b",
        "handler": manager_agent
    },
```

Repeat this pattern for the remaining 10 entries, using the corresponding row from the table above for each role's six values. Do not change any existing field (`key`, `name`, `title`, `years_experience`, `seniority`, `task_focus`, `description`, `capabilities`, `handler`) — only insert the six new fields.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_agent_profiles_have_complete_roster_fields -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add agents/registry.py tests/test_foundation_services.py
git commit -m "feat: add reports_to, run_phase, delivery_stage, writes_code, model_alias, and model_fallback to AGENT_PROFILES"
```

---

### Task 2: Derive the reporting hierarchy

**Files:**
- Modify: `services/approval_routing.py` (whole file)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `AGENT_PROFILES[key]["reports_to"]` (Task 1).
- Produces: `reviewer_for_agent(agent_key: str) -> str` — identical signature and behavior to today (case-insensitive, whitespace-trimmed, unknown keys default to `"manager"`); `ENGINEERING_AGENTS`/`MANAGER_REVIEW_AGENTS`/`CEO_REVIEW_AGENTS` remain importable module-level sets with identical membership to today, now derived instead of hardcoded.

- [ ] **Step 1: Write the failing test**

The existing test `test_approval_routing_matches_company_hierarchy` (in `tests/test_foundation_services.py`, currently around line 887) already asserts the exact behavior this task must preserve — no new test is needed, but you must NOT weaken or remove any of its assertions. Read it now to see the full set of expected values (every current role's expected reviewer, plus the `" Backend "`/`"MARKETING"`/`"wizard"` edge cases for whitespace, case-insensitivity, and unknown keys).

- [ ] **Step 2: Run the existing test to confirm current behavior (baseline)**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_routing_matches_company_hierarchy -v`
Expected: PASS (this is your baseline — it must still pass after your change, unchanged).

- [ ] **Step 3: Rewrite `services/approval_routing.py`'s roster section**

Replace the top of the file (currently):

```python
from database.db import SessionLocal
from database.models import Approval, Task
from services.approval_service import approval_review_package
from services.task_service import TaskService


ENGINEERING_AGENTS = {"frontend", "backend", "database", "database_builder", "security", "testing", "support", "designer"}
MANAGER_REVIEW_AGENTS = {"fullstack", "marketing"}
CEO_REVIEW_AGENTS = {"manager"}


def reviewer_for_agent(agent_key: str) -> str:
    agent_key = str(agent_key or "").strip().lower()
    if agent_key in ENGINEERING_AGENTS:
        return "fullstack"
    if agent_key in MANAGER_REVIEW_AGENTS:
        return "manager"
    if agent_key in CEO_REVIEW_AGENTS:
        return "ceo"
    return "manager"
```

with:

```python
from agents.registry import AGENT_PROFILES
from database.db import SessionLocal
from database.models import Approval, Task
from services.approval_service import approval_review_package
from services.task_service import TaskService


ENGINEERING_AGENTS = {key for key, profile in AGENT_PROFILES.items() if profile["reports_to"] == "fullstack"}
MANAGER_REVIEW_AGENTS = {key for key, profile in AGENT_PROFILES.items() if profile["reports_to"] == "manager"}
CEO_REVIEW_AGENTS = {key for key, profile in AGENT_PROFILES.items() if profile["reports_to"] == "ceo"}


def reviewer_for_agent(agent_key: str) -> str:
    agent_key = str(agent_key or "").strip().lower()
    profile = AGENT_PROFILES.get(agent_key)
    if profile is not None:
        return profile["reports_to"]
    return "manager"
```

Leave the rest of the file (`reviewer_label`, `create_routed_approval`, and everything below) unchanged — do not modify anything past this section.

- [ ] **Step 4: Run test to verify it still passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_routing_matches_company_hierarchy -v`
Expected: PASS

- [ ] **Step 5: Run the full suite to catch any regression**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 6: Commit**

```bash
git add services/approval_routing.py
git commit -m "refactor: derive the reporting hierarchy from AGENT_PROFILES instead of hardcoded sets"
```

---

### Task 3: Derive run-phase ordering and delivery-stage labels

**Files:**
- Modify: `services/company_service.py:623-635` (`AGENT_RUN_PHASE`)
- Modify: `services/project_overview.py:16-42` (`AGENT_DELIVERY_STAGE`, `AGENT_RUN_PHASE`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `AGENT_PROFILES[key]["run_phase"]`, `AGENT_PROFILES[key]["delivery_stage"]` (Task 1).
- Produces: `AGENT_RUN_PHASE` (both files) and `AGENT_DELIVERY_STAGE` remain importable module-level dicts with identical values to today, now derived.

- [ ] **Step 1: Confirm the existing tests are your baseline**

`test_database_builder_run_phase_between_architect_and_frontend` (in `tests/test_foundation_services.py`, currently around line 2177) already asserts `AGENT_RUN_PHASE["database"] < AGENT_RUN_PHASE["database_builder"] < AGENT_RUN_PHASE["frontend"]` in both `company_service.py` and `project_overview.py`, and that `AGENT_DELIVERY_STAGE` contains `"database_builder"`. Run it now as a baseline:

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_database_builder_run_phase_between_architect_and_frontend -v`
Expected: PASS (baseline — must still pass after your change).

Also add this new test, which locks in exact-value equality (not just relative ordering) between the two files and against `AGENT_PROFILES`:

```python
    def test_run_phase_tables_are_identical_and_derived_from_registry(self):
        from agents.registry import AGENT_PROFILES
        from services.company_service import AGENT_RUN_PHASE as COMPANY_PHASE
        from services.project_overview import AGENT_DELIVERY_STAGE, AGENT_RUN_PHASE as OVERVIEW_PHASE

        self.assertEqual(COMPANY_PHASE, OVERVIEW_PHASE)
        for key, profile in AGENT_PROFILES.items():
            self.assertEqual(COMPANY_PHASE[key], profile["run_phase"])
            self.assertEqual(AGENT_DELIVERY_STAGE[key], profile["delivery_stage"])
```

- [ ] **Step 2: Run the new test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_run_phase_tables_are_identical_and_derived_from_registry -v`
Expected: FAIL — `AssertionError: 0 != 0` will actually pass by coincidence on values, but the dicts aren't literally the derived form yet; more likely it passes trivially since values already match. That's fine — this test's real purpose is proving the *derivation* stays correct through Step 3's rewrite, not proving today's hardcoded values are wrong. Proceed to Step 3 regardless.

- [ ] **Step 3: Derive `AGENT_RUN_PHASE` in `services/company_service.py`**

Replace (currently lines 623-635):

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

with:

```python
AGENT_RUN_PHASE = {key: profile["run_phase"] for key, profile in AGENT_PROFILES.items()}
```

Add `from agents.registry import AGENT_PROFILES` to the top of `services/company_service.py`'s imports if it is not already imported there (check the existing `from agents.registry import AGENT_PROFILES` line — this file likely already imports it for `format_agent_roster`; if so, no new import line is needed).

- [ ] **Step 4: Derive `AGENT_DELIVERY_STAGE` and `AGENT_RUN_PHASE` in `services/project_overview.py`**

Replace (currently lines 16-42):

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

with:

```python
AGENT_DELIVERY_STAGE = {key: profile["delivery_stage"] for key, profile in AGENT_PROFILES.items()}

AGENT_RUN_PHASE = {key: profile["run_phase"] for key, profile in AGENT_PROFILES.items()}
```

Add `from agents.registry import AGENT_PROFILES` to `services/project_overview.py`'s imports if not already present — check the top of the file for an existing import from `agents.registry` first.

- [ ] **Step 5: Run both tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_database_builder_run_phase_between_architect_and_frontend tests.test_foundation_services.FoundationServiceTests.test_run_phase_tables_are_identical_and_derived_from_registry -v`
Expected: PASS

- [ ] **Step 6: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 7: Commit**

```bash
git add services/company_service.py services/project_overview.py tests/test_foundation_services.py
git commit -m "refactor: derive run-phase and delivery-stage tables from AGENT_PROFILES"
```

---

### Task 4: Derive implementation-coverage detection (and fix two residual gaps)

**Files:**
- Modify: `services/company_service.py:582-598` (`is_software_delivery`'s set, `implementation_agents`)
- Modify: `services/project_overview.py:480,486` (`software_agents`, `implementation_present`)
- Modify: `services/project_completeness.py:49` (`IMPLEMENTATION_AGENTS`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `AGENT_PROFILES[key]["writes_code"]` (Task 1).
- Produces: a derived base set (computed inline at each call site — see Global Constraints on why this isn't a single shared constant) `{key for key, p in AGENT_PROFILES.items() if p["writes_code"]}` equal to `{"frontend", "backend", "database_builder"}`, unioned with each call site's own extra roles.

**Note on the two fixed gaps:** before this task, `services/company_service.py`'s `is_software_delivery` check and `services/project_overview.py`'s `software_agents` both still said `"database"` where they should say `"database_builder"` (found during this plan's research — a residual gap left over from a prior branch's split of the database role). This task fixes both as a direct consequence of deriving from `writes_code`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_implementation_coverage_checks_use_database_builder_not_database(self):
        from services.company_service import fallback_tasks_for_goal
        from services.project_completeness import IMPLEMENTATION_AGENTS

        # is_software_delivery / implementation_agents: a plan naming only "database" (the
        # design-only architect) must not be treated as having real implementation coverage,
        # while a plan naming "database_builder" must be.
        self.assertIn("database_builder", IMPLEMENTATION_AGENTS)
        self.assertNotIn("database", IMPLEMENTATION_AGENTS)

        # fallback_tasks_for_goal already exercises is_software_delivery + implementation_agents
        # end-to-end; confirm a database-only goal still gets frontend/backend fallback coverage.
        tasks = fallback_tasks_for_goal("Build a generic internal tool")
        agents = {task["assigned_agent"] for task in tasks}
        self.assertIn("database_builder", agents)

    def test_project_overview_software_agents_includes_database_builder(self):
        import services.project_overview as project_overview

        self.assertIn("database_builder", project_overview.software_agents_for_test())
        self.assertNotIn("database", project_overview.software_agents_for_test())
```

Note: `project_overview.py`'s `software_agents` is currently a local variable inside a function, not a module-level name — Step 3 below extracts it to a small testable helper function `software_agents_for_test()` so this test can check it directly without needing to call the whole enclosing function with fabricated project data.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_implementation_coverage_checks_use_database_builder_not_database tests.test_foundation_services.FoundationServiceTests.test_project_overview_software_agents_includes_database_builder -v`
Expected: FAIL — `IMPLEMENTATION_AGENTS` still contains `"database"` in `project_completeness.py`, and `project_overview` has no `software_agents_for_test` function yet.

- [ ] **Step 3: Update `services/company_service.py`**

Change (currently around line 582):

```python
    is_software_delivery = bool(assigned.intersection({"frontend", "backend", "database", "fullstack"})) or any(
        keyword in text for keyword in software_keywords
    )
```

to:

```python
    writes_code_agents = {key for key, profile in AGENT_PROFILES.items() if profile["writes_code"]}
    is_software_delivery = bool(assigned.intersection(writes_code_agents | {"fullstack"})) or any(
        keyword in text for keyword in software_keywords
    )
```

Change (currently around line 597):

```python
    implementation_agents = {"frontend", "backend", "database_builder"}
    if not assigned.intersection(implementation_agents):
```

to:

```python
    if not assigned.intersection(writes_code_agents):
```

(The `writes_code_agents` set computed above is now reused here instead of a second hardcoded set — it has the exact same value `{"frontend", "backend", "database_builder"}` today.)

- [ ] **Step 4: Update `services/project_overview.py`**

Extract a small helper and use it in both the module-level function and the new test. Change (currently around line 480):

```python
    software_agents = {"frontend", "backend", "database", "fullstack", "security", "testing"}
    present_software_agents = sorted(set(assigned_agents) & software_agents)
```

to:

```python
    present_software_agents = sorted(set(assigned_agents) & software_agents_for_test())
```

Change (currently around line 486):

```python
    implementation_present = bool(set(assigned_agents) & {"frontend", "backend", "database_builder"})
```

to:

```python
    implementation_present = bool(set(assigned_agents) & writes_code_agents_for_test())
```

Add these two module-level helper functions near the top of `services/project_overview.py`, immediately after the `AGENT_RUN_PHASE`/`AGENT_DELIVERY_STAGE` definitions from Task 3:

```python
def writes_code_agents_for_test() -> set[str]:
    return {key for key, profile in AGENT_PROFILES.items() if profile["writes_code"]}


def software_agents_for_test() -> set[str]:
    return writes_code_agents_for_test() | {"fullstack", "security", "testing"}
```

(These are named `_for_test` because their only callers are the module's own internal logic and the test suite — there's no other consumer. This keeps the derivation testable without inlining the set-comprehension twice in the same function body.)

- [ ] **Step 5: Update `services/project_completeness.py`**

Add the import if not already present, then change (currently line 49):

```python
IMPLEMENTATION_AGENTS = {"frontend", "backend", "database_builder", "testing", "security"}
```

to:

```python
IMPLEMENTATION_AGENTS = {key for key, profile in AGENT_PROFILES.items() if profile["writes_code"]} | {"testing", "security"}
```

Add `from agents.registry import AGENT_PROFILES` to the top of `services/project_completeness.py` if it isn't already imported there.

- [ ] **Step 6: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_implementation_coverage_checks_use_database_builder_not_database tests.test_foundation_services.FoundationServiceTests.test_project_overview_software_agents_includes_database_builder -v`
Expected: PASS

- [ ] **Step 7: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. Pay attention to any test asserting the OLD (buggy) behavior of `is_software_delivery` or `software_agents` still containing `"database"` instead of `"database_builder"` — if one exists, it was asserting the bug; update it to the corrected expectation rather than reverting your fix.

- [ ] **Step 8: Commit**

```bash
git add services/company_service.py services/project_overview.py services/project_completeness.py tests/test_foundation_services.py
git commit -m "fix: derive implementation-coverage checks from AGENT_PROFILES, fixing two residual database/database_builder gaps"
```

---

### Task 5: Derive model selection

**Files:**
- Modify: `llm.py:13-35` (`MODEL_ROLE_ALIASES`, `DEFAULT_PREFLIGHT_ROLES`), `llm.py:146-159` (`model_preflight`'s `fallbacks` dict)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `AGENT_PROFILES[key]["model_alias"]`, `AGENT_PROFILES[key]["model_fallback"]` (Task 1).
- Produces: `MODEL_ROLE_ALIASES`, `DEFAULT_PREFLIGHT_ROLES` remain importable with identical values to today; `model_preflight`'s internal `fallbacks` dict likewise.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_model_selection_tables_derive_from_registry(self):
        from agents.registry import AGENT_PROFILES
        from llm import DEFAULT_PREFLIGHT_ROLES, MODEL_ROLE_ALIASES, model_for

        for key, profile in AGENT_PROFILES.items():
            self.assertIn(key, DEFAULT_PREFLIGHT_ROLES)
            if profile["model_alias"] is not None:
                self.assertEqual(MODEL_ROLE_ALIASES.get(key), profile["model_alias"])
            else:
                self.assertNotIn(key, MODEL_ROLE_ALIASES)

        self.assertIn("developer", DEFAULT_PREFLIGHT_ROLES)
        self.assertIn("reviewer", DEFAULT_PREFLIGHT_ROLES)

        with patch("llm._settings", return_value={"ollama_developer_model": "qwen2.5-coder:3b"}):
            self.assertEqual(model_for("database_builder", "fallback-model"), "qwen2.5-coder:3b")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_model_selection_tables_derive_from_registry -v`
Expected: This may partly PASS today by coincidence (values already match) — its real purpose, like Task 3's Step 2, is to lock in the *derivation* through the rewrite in Step 3. Proceed regardless.

- [ ] **Step 3: Derive `MODEL_ROLE_ALIASES` and `DEFAULT_PREFLIGHT_ROLES` in `llm.py`**

`llm.py` cannot import `agents.registry` at module level — `agents/registry.py` imports from `agents/developer/developer.py`, which imports from `services/ai_gateway.py`, which imports from `llm.py`, creating a circular import. Use a deferred (function-local) import instead, computing these as functions rather than module-level constants — but since existing tests and code do `from llm import MODEL_ROLE_ALIASES` / `from llm import DEFAULT_PREFLIGHT_ROLES` as plain module attributes, keep them as module-level names by computing them lazily on first access.

Replace (currently lines 13-35):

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

with:

```python
def _agent_profiles():
    from agents.registry import AGENT_PROFILES
    return AGENT_PROFILES


def _build_model_role_aliases() -> dict:
    return {
        key: profile["model_alias"]
        for key, profile in _agent_profiles().items()
        if profile["model_alias"] is not None
    }


def _build_default_preflight_roles() -> list:
    return list(_agent_profiles().keys()) + ["developer", "reviewer"]


MODEL_ROLE_ALIASES = _build_model_role_aliases()

DEFAULT_PREFLIGHT_ROLES = _build_default_preflight_roles()
```

This still creates `MODEL_ROLE_ALIASES`/`DEFAULT_PREFLIGHT_ROLES` as plain module-level dict/list objects (not functions) — the deferred import only happens once, at the moment `llm.py` finishes loading (by which point `agents.registry` has already fully loaded, since nothing in `agents/registry.py`'s own import chain reaches back into `llm.py` until `services/ai_gateway.py` is imported, which happens after `agents.registry` — this mirrors the same deferred-import technique already used elsewhere in this codebase, e.g. `services/stack_registry.py::seed_project_template`, to break a real circular import without changing the public shape callers rely on).

- [ ] **Step 4: Derive the `fallbacks` dict in `model_preflight`**

Change (currently lines 146-159, inside `model_preflight`):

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

to:

```python
    fallbacks = {key: profile["model_fallback"] for key, profile in _agent_profiles().items()}
    fallbacks["developer"] = "qwen2.5-coder:3b"
    fallbacks["reviewer"] = "qwen2.5:3b"
```

- [ ] **Step 5: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_model_selection_tables_derive_from_registry -v`
Expected: PASS

- [ ] **Step 6: Run the full suite to confirm the circular-import fix works and nothing regressed**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. If you see an `ImportError`/`ModuleNotFoundError` circular-import failure at collection time, re-check that `_agent_profiles()` is the ONLY place `agents.registry` is imported in `llm.py`, and that it stays a function-local import (never move it to the top of the file).

- [ ] **Step 7: Commit**

```bash
git add llm.py tests/test_foundation_services.py
git commit -m "refactor: derive model-selection tables from AGENT_PROFILES via a deferred import"
```

---

### Task 6: Generate prompt-text roster mentions at runtime

**Files:**
- Modify: `services/orchestrator.py:274` (reporting-line prompt sentence)
- Modify: `services/company_service.py:363,377,389,422,438` (Manager-prompt agent enums, reporting-line sentence, two directive lines)
- Modify: `services/runtime_health.py:166-171` (engineering self-check)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `ENGINEERING_AGENTS` (Task 2), `AGENT_PROFILES.keys()` (Task 1).
- Produces: every prompt sentence/enum that lists engineering-lane or all-role agents is built from the derived set at runtime; the exact wording template is unchanged, only the role list inside it is no longer hand-typed.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_prompt_text_roster_mentions_stay_in_sync_with_registry(self):
        from agents.registry import get_agent
        from services.approval_routing import ENGINEERING_AGENTS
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
        for agent_key in ENGINEERING_AGENTS:
            self.assertIn(agent_key.replace("_", " "), reporting_clause)
```

- [ ] **Step 2: Run test to verify it fails or passes coincidentally**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_prompt_text_roster_mentions_stay_in_sync_with_registry -v`
Expected: May PASS today since the hardcoded sentence happens to list every current role — this test's purpose is to prove the sentence is *generated*, not hand-typed, so it can never drift again. Proceed to Step 3 regardless.

- [ ] **Step 3: Generate the reporting-line sentence in `services/orchestrator.py`**

This file already has `from services.approval_routing import create_routed_approval` (currently line 8) — extend it to also import `ENGINEERING_AGENTS`:

```python
from services.approval_routing import ENGINEERING_AGENTS, create_routed_approval
```

Change the hardcoded sentence (currently line 274, inside `build_agent_prompt`'s returned f-string):

```python
- Reporting line: frontend, backend, database, database builder, security, testing, support, and designer report to the Senior Fullstack Engineer. Senior Fullstack Engineer and Marketing report to the Manager. Manager reports strategy and plans to the CEO.
```

to a computed value. Add this line inside `build_agent_prompt`, before the `return f"""..."""` statement:

```python
    engineering_roster = ", ".join(sorted(agent.replace("_", " ") for agent in ENGINEERING_AGENTS))
```

Then change the f-string line to:

```python
- Reporting line: {engineering_roster} report to the Senior Fullstack Engineer. Senior Fullstack Engineer and Marketing report to the Manager. Manager reports strategy and plans to the CEO.
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_prompt_text_roster_mentions_stay_in_sync_with_registry -v`
Expected: PASS

- [ ] **Step 5: Generate the equivalent text in `services/company_service.py`**

This file needs the same `ENGINEERING_AGENTS` import and `AGENT_PROFILES` (likely already imported for Task 3/4 — check before adding a duplicate import line):

```python
from services.approval_routing import ENGINEERING_AGENTS
```

Replace both occurrences (currently lines 363 and 422) of:

```python
      "assigned_agent": "manager|fullstack|frontend|backend|database|database_builder|designer|security|testing|marketing|support",
```

with a computed value. Near the top of `create_manager_plan` (before its first f-string prompt, currently before line ~355) and near the top of `create_update_plan` (before its f-string, currently before line ~415), add:

```python
    agent_enum = "|".join(AGENT_PROFILES.keys())
```

Then change both occurrences of the hardcoded enum line to:

```python
      "assigned_agent": "{agent_enum}",
```

Replace the reporting-line sentence (currently line 377):

```python
- Frontend, backend, database, database builder, security, testing, support, and designer report to Senior Fullstack Engineer for internal approvals.
```

with (reusing the same `engineering_roster`-style computation as Step 3, added near the top of `create_manager_plan` alongside `agent_enum`):

```python
    engineering_roster = ", ".join(sorted(agent.replace("_", " ") for agent in ENGINEERING_AGENTS))
```

and the f-string line becomes:

```python
- {engineering_roster} report to Senior Fullstack Engineer for internal approvals.
```

Replace both directive lines (currently lines 389 and 438):

```python
- Assign backend API, email, database, authentication, and third-party integration work to backend or database_builder agents, not frontend.
```

and

```python
- Assign implementation changes to frontend, backend, or database_builder agents.
```

These name specific roles by design intent (not "every engineering role," just the ones that write real implementation code) — leave them as literal text; they already correctly say `database_builder`. Do not change these two lines; they are already correct (verify this while you're in the file — if either still says bare `database` instead of `database_builder`, that would be a bug from an earlier branch, but the current codebase has this correct already).

- [ ] **Step 6: Generate the self-check in `services/runtime_health.py`**

This file already has `from services.approval_routing import reviewer_for_agent` (currently line 13) — extend it to also import `ENGINEERING_AGENTS`:

```python
from services.approval_routing import ENGINEERING_AGENTS, reviewer_for_agent
```

Then replace (currently lines 166-171):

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

with:

```python
        {
            "name": "engineering reports to Senior Fullstack Engineer",
            "ok": all(reviewer_for_agent(agent) == "fullstack" for agent in ENGINEERING_AGENTS),
            "detail": ", ".join(sorted(ENGINEERING_AGENTS)),
        },
```

- [ ] **Step 7: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. If a test asserts the exact old hardcoded `"detail"` string order (e.g. `"frontend, backend, database, ..."` in that specific order), it will now see an alphabetically-sorted string instead — update the assertion to check membership (`self.assertIn(...)`) or match the new sorted order, rather than reverting to a hardcoded string.

- [ ] **Step 8: Commit**

```bash
git add services/orchestrator.py services/company_service.py services/runtime_health.py tests/test_foundation_services.py
git commit -m "refactor: generate prompt-text and health-check roster mentions from ENGINEERING_AGENTS at runtime"
```

---

### Task 7: Safety net for judgment-based routing, and prompt-text completeness tests

**Files:**
- Modify: `services/build_service.py:65-89` (`choose_fix_agent`)
- Modify: `services/ai_gateway.py:38-48` (`gateway_health`'s `"models"` dict)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `AGENT_PROFILES[key]["writes_code"]` (Task 1).
- Produces: `choose_fix_agent` raises `AssertionError` immediately if its own logic ever computes a non-code-writing role, instead of silently returning it; `gateway_health()`'s `"models"` dict includes all 11 roles (fixing the `marketing`/`support`/`designer` gap found during this plan's research) plus `developer`/`reviewer`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_choose_fix_agent_rejects_a_role_with_no_write_permissions(self):
        from services.build_service import choose_fix_agent

        with patch("services.build_service._allowed_extensions_for", return_value=set()):
            with self.assertRaises(AssertionError):
                choose_fix_agent("fastapi", {"output": "generic failure", "command": "pytest"}, None, None)

    def test_choose_fix_agent_still_returns_database_builder_for_schema_failures(self):
        from services.build_service import choose_fix_agent

        agent = choose_fix_agent("fastapi", {"output": "sqlalchemy.exc.OperationalError in models.py", "command": "pytest"}, None, None)
        self.assertEqual(agent, "database_builder")

    def test_gateway_health_lists_every_agent_profile_model(self):
        from agents.registry import AGENT_PROFILES
        from services.ai_gateway import gateway_health

        with patch("services.ai_gateway.ollama_health", return_value={"ok": False}):
            health = gateway_health()

        for key in AGENT_PROFILES:
            self.assertIn(key, health["models"], f"{key} is missing from gateway_health()'s models dict")
```

Note: `test_choose_fix_agent_rejects_a_role_with_no_write_permissions` monkeypatches `services.build_service._allowed_extensions_for` (imported into `build_service.py` in Step 3 below) to always return an empty set, simulating a role with zero write permissions under any stack — this proves the safety net actually fires without needing a real broken stack file.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_choose_fix_agent_rejects_a_role_with_no_write_permissions tests.test_foundation_services.FoundationServiceTests.test_choose_fix_agent_still_returns_database_builder_for_schema_failures tests.test_foundation_services.FoundationServiceTests.test_gateway_health_lists_every_agent_profile_model -v`
Expected: The first FAILS with `ImportError`/`AttributeError` (`services.build_service._allowed_extensions_for` doesn't exist yet to patch — that's expected, Step 3 adds the import); the second may PASS already (current behavior); the third FAILS (`marketing`/`support`/`designer` missing from the dict).

- [ ] **Step 3: Add the safety net to `services/build_service.py`**

The safety net must check "can this role actually write a fix file," not the narrower `writes_code` flag from Task 1 — `writes_code` specifically means "primary application coder" (`frontend`/`backend`/`database_builder` only) and deliberately excludes `security`/`testing`, both of which `choose_fix_agent` can legitimately return today and which genuinely can write real fix files (config changes, test files) under every stack's `role_extensions`. The real question is answered by `services.agent_permissions._allowed_extensions_for(agent_key, stack_key)` — a non-empty result means the role has at least one writable extension under that stack.

Add this import near the top of `services/build_service.py`:

```python
from services.agent_permissions import _allowed_extensions_for
```

Change `choose_fix_agent` (currently lines 65-89) from:

```python
def choose_fix_agent(
    stack: str,
    failed_result: dict | None,
    quality: dict | None,
    security: dict | None = None,
) -> str:
    output = ""
    command = ""
    if failed_result:
        output = str(failed_result.get("output", "")).lower()
        command = str(failed_result.get("command", "")).lower()

    quality_text = json.dumps((quality or {}).get("findings", [])).lower()
    security_text = json.dumps((security or {}).get("findings", [])).lower()
    combined = f"{command}\n{output}\n{quality_text}\n{security_text}"

    if "wacko security review" in command or any(token in combined for token in ["hardcoded", "secret", "credential", "cors", "private key"]):
        return "security"
    if stack in {"vue"} or "npm" in command or "vite" in combined or "frontend/" in combined or ".vue" in combined:
        return "frontend"
    if any(token in combined for token in ["database.py", "models.py", "migration", "sqlalchemy", "dbcontext", "schema", "jsonb", "get_db"]):
        return "database_builder"
    if "pytest" in command and not any(token in combined for token in ["importerror", "modulenotfounderror", "attributeerror", "app/", "backend/app/"]):
        return "testing"
    if any(token in combined for token in ["test_", "assert ", "fixture"]):
        return "testing"
    return "backend"
```

to:

```python
def choose_fix_agent(
    stack: str,
    failed_result: dict | None,
    quality: dict | None,
    security: dict | None = None,
) -> str:
    output = ""
    command = ""
    if failed_result:
        output = str(failed_result.get("output", "")).lower()
        command = str(failed_result.get("command", "")).lower()

    quality_text = json.dumps((quality or {}).get("findings", [])).lower()
    security_text = json.dumps((security or {}).get("findings", [])).lower()
    combined = f"{command}\n{output}\n{quality_text}\n{security_text}"

    if "wacko security review" in command or any(token in combined for token in ["hardcoded", "secret", "credential", "cors", "private key"]):
        chosen = "security"
    elif stack in {"vue"} or "npm" in command or "vite" in combined or "frontend/" in combined or ".vue" in combined:
        chosen = "frontend"
    elif any(token in combined for token in ["database.py", "models.py", "migration", "sqlalchemy", "dbcontext", "schema", "jsonb", "get_db"]):
        chosen = "database_builder"
    elif "pytest" in command and not any(token in combined for token in ["importerror", "modulenotfounderror", "attributeerror", "app/", "backend/app/"]):
        chosen = "testing"
    elif any(token in combined for token in ["test_", "assert ", "fixture"]):
        chosen = "testing"
    else:
        chosen = "backend"

    allowed = _allowed_extensions_for(chosen, stack)
    assert allowed, (
        f"choose_fix_agent computed '{chosen}', which has no write permissions at all under stack '{stack}'. "
        "A build-repair task must always be assigned to a role that can actually write the fix."
    )
    return chosen
```

- [ ] **Step 4: Fix `gateway_health()`'s `"models"` dict in `services/ai_gateway.py`**

Replace (currently lines 38-48):

```python
        "models": {
            "manager": model_for("manager", "qwen2.5:3b"),
            "developer": model_for("developer", "qwen2.5-coder:3b"),
            "frontend": model_for("frontend", "qwen2.5-coder:3b"),
            "backend": model_for("backend", "qwen2.5-coder:3b"),
            "database": model_for("database", "qwen2.5-coder:3b"),
            "database_builder": model_for("database_builder", "qwen2.5-coder:3b"),
            "fullstack": model_for("fullstack", "qwen2.5-coder:3b"),
            "reviewer": model_for("reviewer", "qwen2.5:3b"),
            "security": model_for("security", "qwen2.5-coder:3b"),
            "testing": model_for("testing", "qwen2.5-coder:3b"),
        },
```

with:

```python
        "models": {
            **{
                key: model_for(key, profile["model_fallback"])
                for key, profile in _agent_profiles().items()
            },
            "developer": model_for("developer", "qwen2.5-coder:3b"),
            "reviewer": model_for("reviewer", "qwen2.5:3b"),
        },
```

`services/ai_gateway.py` cannot import `agents.registry` at module level: `agents/registry.py` imports `agents/developer/developer.py`, which imports `services/ai_gateway.py` — so `ai_gateway.py` always finishes loading *while `agents/registry.py` is still mid-initialization*, and a top-level `from agents.registry import AGENT_PROFILES` in `ai_gateway.py` would always raise `ImportError: cannot import name 'AGENT_PROFILES' from partially initialized module 'agents.registry' (most likely due to a circular import)`. Use the same deferred-import pattern as Task 5's `llm.py::_agent_profiles()` helper — add this function near the top of `services/ai_gateway.py`:

```python
def _agent_profiles():
    from agents.registry import AGENT_PROFILES
    return AGENT_PROFILES
```

and call `_agent_profiles()` (not a module-level `AGENT_PROFILES` import) inside `gateway_health()`, as shown in the dict comprehension above.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_choose_fix_agent_rejects_a_role_with_no_write_permissions tests.test_foundation_services.FoundationServiceTests.test_choose_fix_agent_still_returns_database_builder_for_schema_failures tests.test_foundation_services.FoundationServiceTests.test_gateway_health_lists_every_agent_profile_model -v`
Expected: PASS

- [ ] **Step 6: Add completeness tests for `role_rules` and `ROLE_SUMMARY`**

Append to `tests/test_foundation_services.py`:

```python
    def test_role_rules_and_role_summary_cover_every_non_manager_handled_role(self):
        from agents.manager.manager import manager_agent
        from agents.registry import AGENT_PROFILES
        from services.agent_permissions import ROLE_SUMMARY
        from services.ai_gateway import structured_file_change_prompt

        for key, profile in AGENT_PROFILES.items():
            self.assertIn(key, ROLE_SUMMARY, f"{key} is missing a ROLE_SUMMARY entry")
            if profile["handler"] is not manager_agent:
                prompt = structured_file_change_prompt(key, "placeholder task")
                generic_fallback = "- Preserve the existing architecture and update only files required for the task.\n"
                self.assertNotIn(
                    generic_fallback, prompt,
                    f"{key} has no specific role_rules entry in ai_gateway.py (fell back to the generic default)",
                )
```

- [ ] **Step 7: Run the completeness test**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_role_rules_and_role_summary_cover_every_non_manager_handled_role -v`
Expected: PASS (every role already has both entries today — this test exists to catch the NEXT role addition that forgets one, not to fix anything now).

- [ ] **Step 8: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 9: Commit**

```bash
git add services/build_service.py services/ai_gateway.py tests/test_foundation_services.py
git commit -m "feat: add a write-permission safety net to choose_fix_agent, fix gateway_health's missing agents, add role-text completeness tests"
```

---

### Task 8: Validate stack files against the real role roster

**Files:**
- Modify: `services/stack_registry.py:16-35` (`load_stacks`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `AGENT_PROFILES.keys()` (Task 1).
- Produces: `load_stacks` logs a warning (does not fail, does not skip the file) for any `role_extensions`/`ownership` key in a stack file that isn't a real `AGENT_PROFILES` key.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_load_stacks_warns_on_unknown_role_key(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stacks_dir = Path(temp_dir)
            (stacks_dir / "typo-stack.json").write_text(json.dumps({
                "key": "typo-stack",
                "name": "Typo Stack",
                "description": "Has a typo'd role key.",
                "role_extensions": {"backend": [".py"], "fronetnd": [".js"]},
                "ownership": {"backend": ["app/**"]},
            }), encoding="utf-8")

            with self.assertLogs("services.stack_registry", level="WARNING") as captured:
                loaded = stack_registry.load_stacks(stacks_dir)

            self.assertIn("typo-stack", loaded)
            self.assertTrue(any("fronetnd" in message for message in captured.output))
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_load_stacks_warns_on_unknown_role_key -v`
Expected: FAIL — no warning is logged for the unknown `"fronetnd"` key today.

- [ ] **Step 3: Add the validation to `services/stack_registry.py`**

`services/stack_registry.py` cannot import `agents.registry` at module level without risking a circular import (verify: `agents/registry.py` → `agents/developer/developer.py` → `services/ai_gateway.py` → does that reach `services/stack_registry.py`? Check by running the full suite after adding a top-level import; if it fails, use the same deferred-import pattern as Task 5). Add this near the top of `load_stacks`, after the existing required-fields check (currently around line 30):

```python
        missing = [field for field in REQUIRED_FIELDS if field not in data]
        if missing:
            logger.warning("Skipping malformed stack file %s: missing field(s) %s", path, ", ".join(missing))
            continue

        from agents.registry import AGENT_PROFILES

        unknown_roles = (set(data.get("role_extensions", {})) | set(data.get("ownership", {}))) - set(AGENT_PROFILES.keys())
        if unknown_roles:
            logger.warning("Stack file %s references unknown role key(s): %s", path, ", ".join(sorted(unknown_roles)))
```

This logs a warning but does NOT `continue`/skip the file — an unknown role key means one role's permissions/ownership entry is wrong, not that the whole stack definition is invalid; the rest of the stack (seed files, other roles, toolchain check) still works.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_load_stacks_warns_on_unknown_role_key -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. In particular, run the existing `test_stack_registry_loads_valid_files_and_skips_malformed_ones` test to confirm the new deferred import doesn't break that test's fixture-based loading (it doesn't reference real `AGENT_PROFILES` roles, so no warnings should fire for it).

- [ ] **Step 6: Commit**

```bash
git add services/stack_registry.py tests/test_foundation_services.py
git commit -m "feat: warn when a stack file references a role key that isn't in AGENT_PROFILES"
```

---

### Task 9: README presence test

**Files:**
- Test: `tests/test_foundation_services.py`

**Interfaces:** None new — read-only verification against `README.md`'s existing content.

- [ ] **Step 1: Write the test**

Append to `tests/test_foundation_services.py`:

```python
    def test_readme_lists_every_agent_profile_name(self):
        from pathlib import Path as PathAlias

        from agents.registry import AGENT_PROFILES

        readme_path = PathAlias(__file__).resolve().parent.parent / "README.md"
        content = readme_path.read_text(encoding="utf-8")

        for key, profile in AGENT_PROFILES.items():
            self.assertIn(profile["name"], content, f"{key}'s display name '{profile['name']}' is missing from README.md")
```

Note: this test imports `Path` under the alias `PathAlias` to avoid colliding with the `Path` already imported at the top of `tests/test_foundation_services.py` (check first — if `Path` is already imported at module level there, as it should be, just use `Path` directly and skip the alias/local import entirely).

- [ ] **Step 2: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_readme_lists_every_agent_profile_name -v`
Expected: PASS (every current role's display name is already in `README.md` — this test exists to catch the NEXT role addition that forgets the README bullet, not to fix anything now).

- [ ] **Step 3: Commit**

```bash
git add tests/test_foundation_services.py
git commit -m "test: assert README.md lists every AGENT_PROFILES role's display name"
```

---

### Task 10: Frontend org chart derives from the API, docs, and full verification

**Files:**
- Modify: `frontend/src/App.vue:231-260` (`fallbackAgentProfiles`, `agentHierarchy`, `agentProfile`)
- Modify: `RELEASE_NOTES.md` (if it has a relevant "what works" or "known limitations" section to update — check first)

**Interfaces:** None new — this task removes hardcoded frontend data and replaces it with a computed property over the already-fetched `state.agents` (from `GET /api/agents`, which already includes each agent's `reports_to` label — no backend change needed).

- [ ] **Step 1: Delete `fallbackAgentProfiles` and simplify `agentProfile`'s fallback**

In `frontend/src/App.vue`, delete the `fallbackAgentProfiles` object entirely (currently lines 231-242):

```js
const fallbackAgentProfiles = {
  manager: { name: "Manager Agent", title: "Executive Program Director", years_experience: 24 },
  fullstack: { name: "Senior Fullstack Engineer", title: "Principal Fullstack Integrator", years_experience: 25 },
  frontend: { name: "Frontend Agent", title: "Principal Frontend Architect", years_experience: 22 },
  backend: { name: "Backend Agent", title: "Principal Backend Architect", years_experience: 23 },
  database: { name: "Database Agent", title: "Principal Data Architect", years_experience: 23 },
  database_builder: { name: "Database Builder Agent", title: "Principal Database Engineer", years_experience: 22 },
  security: { name: "Security Agent", title: "Principal Security Engineer", years_experience: 24 },
  testing: { name: "Testing Agent", title: "Principal QA Architect", years_experience: 22 },
  marketing: { name: "Marketing Agent", title: "Principal Growth Strategist", years_experience: 21 },
  support: { name: "Support Agent", title: "Principal Customer Support Lead", years_experience: 21 },
  designer: { name: "Designer Agent", title: "Principal Product Designer", years_experience: 22 },
};
```

Find `agentProfile` (search for `function agentProfile(key)`) and change:

```js
function agentProfile(key) {
  return state.agents?.[key] || fallbackAgentProfiles[key] || { name: key || "Agent", title: key || "Agent", years_experience: 21 };
}
```

to:

```js
function agentProfile(key) {
  return state.agents?.[key] || { name: key || "Agent", title: key || "Agent", years_experience: 21 };
}
```

- [ ] **Step 2: Replace the hardcoded `agentHierarchy` with a computed grouping**

Replace the `agentHierarchy` computed property (currently immediately after where `fallbackAgentProfiles` used to be):

```js
const agentHierarchy = computed(() => [
  {
    label: "CEO",
    description: "Approves strategy, plans, major scope, release, and business decisions.",
    agents: [agentRoleLabel("manager")],
  },
  {
    label: agentRoleLabel("manager"),
    description: "Owns market direction, sprint planning, delegation, readiness, and company reporting.",
    agents: [agentRoleLabel("fullstack"), agentRoleLabel("marketing")],
  },
  {
    label: agentRoleLabel("fullstack"),
    description: "Approves specialist engineering work before it reaches Manager review.",
    agents: ["frontend", "backend", "database", "database_builder", "security", "testing", "support", "designer"].map(agentRoleLabel),
  },
]);
```

with:

```js
const ORG_LEVEL_DESCRIPTIONS = {
  CEO: "Approves strategy, plans, major scope, release, and business decisions.",
  "Manager Agent": "Owns market direction, sprint planning, delegation, readiness, and company reporting.",
  "Senior Fullstack Engineer": "Approves specialist engineering work before it reaches Manager review.",
};
const ORG_LEVEL_ORDER = ["CEO", "Manager Agent", "Senior Fullstack Engineer"];
const agentHierarchy = computed(() => {
  const groups = {};
  for (const agent of Object.values(state.agents || {})) {
    const reportsTo = agent.reports_to;
    if (!groups[reportsTo]) groups[reportsTo] = [];
    groups[reportsTo].push(`${agent.title || agent.name}, ${agentYears(agent)}+ years`);
  }
  return ORG_LEVEL_ORDER
    .filter((label) => groups[label])
    .map((label) => ({
      label,
      description: ORG_LEVEL_DESCRIPTIONS[label] || "",
      agents: groups[label],
    }));
});
```

This groups the already-fetched `state.agents` entries by each agent's own `reports_to` field (a label like `"Senior Fullstack Engineer"`, already returned by `GET /api/agents` today) instead of a hardcoded role-key array — adding a 12th role to `AGENT_PROFILES` requires no change here at all, as long as its `reports_to` resolves to one of the three known reviewer labels (which it always will, since `reviewer_for_agent` only ever returns `"fullstack"`, `"manager"`, or `"ceo"`, and `reviewer_label` only ever maps those three to `"Senior Fullstack Engineer"`, `"Manager Agent"`, or `"CEO"`).

- [ ] **Step 3: Add a loading state for the org chart**

Find the template section that renders `agentHierarchy` (search for `v-for="level in agentHierarchy"`, currently around line 1944). Add a loading message immediately before the `<div class="org-flow">` wrapper:

```html
            <p v-if="!agentHierarchy.length" class="muted">Loading organization chart…</p>
            <div v-else class="org-flow">
              <article v-for="level in agentHierarchy" :key="level.label" class="org-level">
                <h4>{{ level.label }}</h4>
                <p>{{ level.description }}</p>
                <div class="tag-row"><span v-for="agent in level.agents" :key="agent">{{ agent }}</span></div>
              </article>
            </div>
```

(This wraps the existing `<div class="org-flow">...</div>` block with a `v-else` and adds the loading message as its sibling — the inner `<article v-for>` content is unchanged from what's already there.)

- [ ] **Step 4: Build and manually verify**

Run: `npm run build:ui`
Expected: Vite build completes with no errors. See the Node-version troubleshooting note in Global Constraints if it fails with `Unexpected token '||='`.

Then start the app (however this project's dev/preview flow normally runs — check `README.md`'s "First Run" section if unsure) and navigate to the Overview/org-chart page. Confirm:
- The three org levels (CEO, Manager Agent, Senior Fullstack Engineer) render with the same three groupings and the same 11 agents distributed the same way as before this change.
- Each agent's displayed string matches the `"{title}, {years}+ years"` format used today.

- [ ] **Step 5: Check `RELEASE_NOTES.md` for any relevant section**

Run: `grep -n "roster\|agent hierarchy\|org chart" RELEASE_NOTES.md` — if nothing relevant is found (likely, since this is an internal refactor with no user-facing behavior change), skip this step. Do not add a "Known Limitations" or "What works" entry for a pure refactor with no behavior change.

- [ ] **Step 6: Run the full verification suite**

Run: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1`
Expected: `All checks passed.` If `test_database_backup_restore_rolls_back_local_state` fails, that is a well-established pre-existing intermittent flake unrelated to this branch — re-run just the test suite once more to confirm it's isolated to that one test.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/App.vue api/static
git commit -m "refactor: derive the frontend org chart from the already-fetched agent API data instead of a hardcoded array"
```
