# Final Whole-Branch Review — Fix Report

Branch: `worktree-language-agnostic-stacks`
Date: 2026-08-08

This report covers the four fixes applied in response to the final whole-branch
code review of the language-agnostic stacks plan
(`docs/superpowers/plans/2026-08-08-language-agnostic-stacks-plan.md`).

## Fix 1 (Critical): `stacks/**` missing from Electron packaging manifest

**Problem:** `package.json`'s `build.files` array did not include the new
`stacks/` directory, which `services/stack_registry.py` reads at runtime to
resolve project stacks. In a packaged Electron build, the directory would be
missing entirely, causing `list_stacks()` to return `{}` and
`seed_project_template` to crash with an `AttributeError`.

**Fix:** Added `"stacks/**"` to `package.json`'s `build.files` array,
immediately after `"services/**"`.

```diff
       "services/**",
+      "stacks/**",
       "llm.py",
```

## Fix 2 (Critical): committed frontend bundle never rebuilt after "Suggest stack" button was added

**Problem:** `api/static/` is a tracked, committed directory containing the
pre-built Vite output served by `api/main.py`. Task 8 of the plan added a
"Suggest stack" button to `frontend/src/App.vue` but never rebuilt and
committed the compiled output, so the running app still served the old
bundle with no Suggest Stack button.

**Commands run:**

```
node --version
# v20.19.4 (sufficiently new for Vite 6; no nvm switch needed)

npm run build:ui
```

**Build output:**

```
> wacko-inc-os@0.1.0 build:ui
> vite build --config frontend/vite.config.js

vite v6.4.3 building for production...
transforming...
✓ 1770 modules transformed.
rendering chunks...
computing gzip size...
../api/static/index.html                   0.54 kB │ gzip:  0.32 kB
../api/static/assets/index-DpSebilW.css   13.99 kB │ gzip:  3.29 kB
../api/static/assets/index-CDTLkzqf.js   163.65 kB │ gzip: 50.78 kB
✓ built in 2.27s
```

Staged with `git add -A api/static/`, which correctly picked up:
- new file `api/static/assets/index-CDTLkzqf.js`
- rename `api/static/assets/index-CvEakDjZ.css` → `index-DpSebilW.css`
- deletion of the stale `api/static/assets/index-Dv1WHEsp.js`
- modified `api/static/index.html`

**Verification command and output:**

```
$ grep -c "stacks/suggest" api/static/assets/index-CDTLkzqf.js
1
```

Non-zero — confirms the new bundle contains the "Suggest stack" button's
API call, unlike the previously-committed bundle (which had a count of 0).

## Fix 3 (Important): `suggest_stack_for_goal` could suggest the "auto" pseudo-stack itself

**Problem:** `suggest_stack_for_goal` built its LLM candidate list from
`load_stacks()`, which includes the `auto.json` pseudo-stack, and its
no-match fallback was also `DEFAULT_STACK_KEY` ("auto"). This meant the LLM
could be offered "auto" as a choice and the function could resolve to
"auto", which has an empty `seed_files`, producing a project with zero
scaffolding. The old deleted `choose_template_from_goal` never returned
"auto" — it always fell back to `"fastapi-vue"`.

**Fix in `services/stack_registry.py`:**
- Built the LLM-facing `options` string from `candidates = {k: v for k, v in stacks.items() if k != DEFAULT_STACK_KEY}`.
- Changed the matching loop to iterate over `candidates` instead of `stacks`, so a reply of "auto" cannot match.
- Changed the final fallback to `"fastapi-vue"` if registered, else `DEFAULT_STACK_KEY` defensively.

**Test updates in `tests/test_foundation_services.py`
(`test_suggest_stack_for_goal_returns_registered_key_or_falls_back`):**
- Changed the unavailable-LLM-response fallback assertion from `"auto"` to `"fastapi-vue"`.
- Added a new assertion mocking `run_model` to return literally `"auto"`, confirming it still falls back to `"fastapi-vue"` rather than being accepted as a match.

## Fix 4 (Important): unguarded `None` crash in `seed_project_template`

**Problem:** `template = get_stack(selected_stack) or get_stack(DEFAULT_STACK_KEY)`
could evaluate to `None` if the stack registry were empty (e.g. missing
`stacks/` directory, the exact failure mode Fix 1 addresses for packaged
builds), causing an opaque `AttributeError` on the next line.

**Fix:** Added an explicit `None` check immediately after that line, raising
a clear `RuntimeError` naming both the requested stack and the fallback key,
and pointing at the `stacks/` directory as the likely cause.

## Verification

**Targeted tests:**

```
$ python -m unittest tests.test_foundation_services.FoundationServiceTests.test_suggest_stack_for_goal_returns_registered_key_or_falls_back tests.test_foundation_services.FoundationServiceTests.test_seed_project_template_writes_files_and_blocks_on_missing_toolchain -v

test_suggest_stack_for_goal_returns_registered_key_or_falls_back ... ok
test_seed_project_template_writes_files_and_blocks_on_missing_toolchain ... ok

Ran 2 tests in 0.140s

OK
```

**Full suite:**

```
$ python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests

Ran 66 tests in 1.426s

OK
```

No failures; the known intermittent `test_database_backup_restore_rolls_back_local_state` flake did not occur on this run.

## Commit

All four fixes (plus the frontend rebuild and test update) were committed
together with message:

```
fix: ship stacks/ in packaging, rebuild frontend bundle, and correct auto-stack fallback behavior
```

---

# Final Whole-Branch Review — Designer Agent Role Fix Report

Branch: `worktree-designer-agent-role`
Date: 2026-08-08

This section covers the seven fixes applied in response to the final
whole-branch code review of the Designer agent role plan
(`docs/superpowers/plans/2026-08-08-designer-agent-role-plan.md`).

## Fix 1 (Critical): `fallback_tasks_for_goal` broke on an index-coupled slice

**Problem:** `DEFAULT_TASKS[3:]` was written back when `DEFAULT_TASKS` was
`[manager, frontend, backend, database, fullstack, security, testing]`.
A prior task in this plan inserted `designer` at index 1, shifting
`DEFAULT_TASKS` to `[manager, designer, frontend, backend, database,
fullstack, security, testing]`. `DEFAULT_TASKS[3:]` now starts at `backend`
instead of `database`, so for any domain-matched goal (whose head list
already includes a `backend` task with a different title) the fallback plan
ended up with two backend tasks and zero designer tasks — the title-based
dedup did not catch the duplicate because the titles differ.

**Reproduction before the fix:**

```
$ python -c "
from services.company_service import fallback_tasks_for_goal
for t in fallback_tasks_for_goal('Build a CRM for local service businesses'):
    print(t['assigned_agent'], '-', t['title'])
"
manager - Design CRM contact and lead workflows
backend - Build CRM backend data model and API
frontend - Design CRM user interface
backend - Design backend API and domain model
database - Design database schema
fullstack - Integrate architecture and specialist handoffs
security - Review security and privacy risks
testing - Create test strategy
```

(`backend` appears twice, `designer` is entirely absent.)

**Fix:** Replaced the fixed-slice logic in `services/company_service.py`
with agent-based selection: when a domain match exists, the tail is built
from `DEFAULT_TASKS` filtered to exclude any agent already covered by the
domain-specific head; when there's no domain match, behavior is unchanged
(`DEFAULT_TASKS[:3]` + `DEFAULT_TASKS[3:]`).

**Reproduction after the fix:**

```
$ python -c "
from services.company_service import fallback_tasks_for_goal
for t in fallback_tasks_for_goal('Build a CRM for local service businesses'):
    print(t['assigned_agent'], '-', t['title'])
"
manager - Design CRM contact and lead workflows
backend - Build CRM backend data model and API
frontend - Design CRM user interface
designer - Create UX mockups and design spec
database - Design database schema
fullstack - Integrate architecture and specialist handoffs
security - Review security and privacy risks
testing - Create test strategy
```

`designer` is now present and every `assigned_agent` value is unique.

**Regression test added:** `test_fallback_tasks_for_goal_includes_designer_and_no_duplicate_agents`
in `tests/test_foundation_services.py`, covering both the domain-matched
("Build a CRM for local service businesses") and non-domain-matched
("Build a generic internal tool") cases.

## Fix 2 (Important): `services/project_overview.py` had its own un-synced `AGENT_RUN_PHASE`/`AGENT_DELIVERY_STAGE`

These tables are separate hardcoded dicts, not shared with
`services/company_service.py`, and were missed by the original plan. Added
`"designer": 5` to `AGENT_RUN_PHASE` (right after `"manager": 0`) and
`"designer": "Design before implementation"` to `AGENT_DELIVERY_STAGE`
(right after `"manager"`), matching the ordering already used in
`company_service.py`.

## Fix 3 (Important): `services/agent_permissions.py`'s `ROLE_SUMMARY` had no `designer` entry

Without an entry, `permission_summary("designer")` fell back to the
`manager` text ("Planning, requirements, roadmaps, and documentation"),
contradicting the actual `role_rules` text the Designer agent also
receives. Added `"designer": "UX mockups, design specs, and design
documentation under design/."` after `"database"`.

## Fix 4 (Important): Manager's LLM planning prompt hardcoded the agent roster in three places, missing `designer`

The primary (non-fallback) planning path builds task lists via an LLM
prompt that enumerated valid `assigned_agent` values and reporting lines in
plain English, in three places, none of which included `designer`. Without
it, a local 3B model follows the literal enum and effectively never assigns
work to the Designer role.

Fixed all three, in `services/company_service.py`:
1. Both occurrences of
   `"manager|fullstack|frontend|backend|database|security|testing|marketing|support"`
   → `"manager|fullstack|frontend|backend|database|designer|security|testing|marketing|support"`.
2. `"Frontend, backend, database, security, testing, and support report to
   Senior Fullstack Engineer for internal approvals."` →
   `"Frontend, backend, database, security, testing, support, and designer
   report to Senior Fullstack Engineer for internal approvals."`

## Fix 5 (Important): `README.md`'s agent-roster bullet list missing "Designer Agent"

Added `- Designer Agent` to the bullet list of agent names, positioned
right after "Frontend Agent" (Designer's work precedes Frontend's).

## Fix 6 (Minor): `services/runtime_health.py`'s self-check tuple missing `designer`

The `"engineering reports to Senior Fullstack Engineer"` smoke-test check
iterated over `("frontend", "backend", "database", "security", "testing",
"support")` and reported the same list in its `"detail"` string. Added
`"designer"` to both the tuple and the detail string.

## Fix 7 (Minor): stack JSON files' `designer` extension list not alphabetically sorted

In all 5 `stacks/*.json` files, every role's extension list is
alphabetically sorted except `designer`'s, which was `[".md", ".html",
".css"]`. Changed to `[".css", ".html", ".md"]` in all 5 files:
`stacks/fastapi.json`, `stacks/auto.json`, `stacks/vue.json`,
`stacks/fastapi-vue.json`, `stacks/dotnet-api.json`.

## Verification

**New regression test:**

```
$ python -m unittest tests.test_foundation_services.FoundationServiceTests.test_fallback_tasks_for_goal_includes_designer_and_no_duplicate_agents -v

test_fallback_tasks_for_goal_includes_designer_and_no_duplicate_agents ... ok

Ran 1 test in 0.077s

OK
```

**Full suite:**

```
$ python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests

Ran 76 tests in 1.563s

OK
```

No failures; the known intermittent `test_database_backup_restore_rolls_back_local_state` flake did not occur on this run.

## Commit

All seven fixes were committed together with message:

```
fix: close Designer role roster gaps found in final review (fallback tasks, project overview, permissions, manager prompt, docs)
```

---

# Final Whole-Branch Review — Database/Database Builder Split Fix Report

Branch: `worktree-database-architect-builder-split`
Date: 2026-08-08

This section covers the six fixes applied in response to the final
whole-branch code review of the database architect/builder split plan
(`docs/superpowers/plans/2026-08-08-database-architect-builder-split-plan.md`).
This is a recurring "hidden hardcoded roster duplicate" class of bug that has
now surfaced on all three of this project's recent role-related branches
(language-agnostic stacks, designer agent role, and now this one) despite the
plan explicitly trying to catch every instance up front.

## Fix 1 (Critical): build-repair loop assigned real code fixes to the design-only `database` role

**Problem:** `services/build_service.py`'s `choose_fix_agent` returned
`"database"` when a build failure's output/command/quality/security text
contained tokens like `"database.py"`, `"models.py"`, `"migration"`,
`"sqlalchemy"`, `"dbcontext"`, `"schema"`, `"jsonb"`, or `"get_db"`. Whatever
this function returns is assigned a real repair task requiring `.py`/`.cs`
file edits. Since `database`'s file-write permissions are `.md`-only in every
stack (from an earlier task in this same plan), any build failure touching
schema/ORM code was assigned to an agent permission-blocked from fixing
it — dead-ending the entire schema/ORM build-repair path.

**Fix:** Changed the `return "database"` in that branch to
`return "database_builder"`.

Also updated the two `BUILD_REPAIR_PREFLIGHT_ROLES` lists that preflight-check
models for whichever agents `choose_fix_agent` can return, adding
`"database_builder"` right after `"database"`:
- `api/main.py` line 56
- `services/autopilot_service.py` line 12

## Fix 2 (Important): `services/project_overview.py`'s "has real implementation" check still used `database`

`implementation_present = bool(set(assigned_agents) & {"frontend", "backend", "database"})`
was the same class of bug already fixed elsewhere in this plan for
`services/company_service.py`'s `implementation_agents` — a plan whose only
assigned agent is the design-only `database` role incorrectly read as having
real implementation coverage, while a plan with `database_builder` (and no
frontend/backend) incorrectly read as NOT having implementation coverage.

**Fix:** Changed the set to `{"frontend", "backend", "database_builder"}`.

## Fix 3 (Important): `services/project_completeness.py`'s `IMPLEMENTATION_AGENTS` still used `database`

`IMPLEMENTATION_AGENTS = {"frontend", "backend", "database", "testing", "security"}`
meant `database_builder` tasks weren't counted as implementation at all here.

**Fix:** Swapped `"database"` for `"database_builder"` in this set.

## Fix 4 (Important): `services/architecture_contract.py`'s `FALLBACK_OWNERSHIP` still told agents `database` owns implementation files

This is a fourth, independent copy of the ownership map (used for
unknown/fallback stacks) that gets written into a project's `ARCHITECTURE.md`
contract, so for any unrecognized stack, agents were told `database` owns
`"schema/database files"`, contradicting the actual permissions (`.md` only)
enforced elsewhere.

**Fix:** Changed `FALLBACK_OWNERSHIP` to match the pattern already used in
`stacks/auto.json` (the built-in fallback stack definition):

```python
FALLBACK_OWNERSHIP = {
    "backend": ["backend/API/service files"],
    "database": ["db/schema-design.md"],
    "database_builder": ["schema/database files"],
    "frontend": ["UI/client files"],
}
```

## Fix 5 (Important): the Manager's own planning prompt still told the LLM to assign implementation work to `database`

Two rule lines inside the Manager planning prompts in
`services/company_service.py` still said to assign real implementation work
to the design-only `database` role:
- "Assign backend API, email, database, authentication, and third-party
  integration work to backend or database agents, not frontend."
- "Assign implementation changes to frontend, backend, or database agents."

An earlier task in this same plan already updated this prompt's agent-enum
and its separate reporting-line sentence to include `database_builder`, but
missed these two directive lines.

**Fix:** Changed `database agents` → `database_builder agents` in both
lines, keeping `frontend`/`backend` unchanged.

## Fix 6 (Minor): redundant duplicate assertion and missing health-check entry

1. `tests/test_foundation_services.py`'s
   `test_fullstack_generation_uses_integration_role_rules` had the same
   assertion (`role_from_prompt("You are the Database Agent in Wacko Inc."),
   "database"`) duplicated. Removed the redundant second occurrence.
2. `services/ai_gateway.py`'s `gateway_health()` `models` dict listed
   `database` but not `database_builder` for display purposes (both use the
   same underlying model tier). Added a `database_builder` entry alongside
   the existing `database` entry, using the same `model_for(...,
   "qwen2.5-coder:3b")` pattern.

## Verification

**Fix 1 targeted check:**

```
$ python -c "
from services.build_service import choose_fix_agent
agent = choose_fix_agent('fastapi', {'output': 'sqlalchemy.exc.OperationalError in models.py', 'command': 'pytest'}, None, None)
print('choose_fix_agent for a models.py failure:', agent)
assert agent == 'database_builder', f'expected database_builder, got {agent}'
print('OK')
"
choose_fix_agent for a models.py failure: database_builder
OK
```

**Full suite:**

```
$ python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests

Ran 84 tests in 1.385s

OK
```

No failures; the known intermittent `test_database_backup_restore_rolls_back_local_state` flake did not occur on this run.

## Commit

All six fixes were committed together with message:

```
fix: route build-repair and implementation-coverage checks to database_builder, not the design-only database role
```
