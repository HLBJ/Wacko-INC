# Split Database Role into Architect + Builder — Design

Status: Approved
Date: 2026-08-08

## Context

Today, a single `database` agent role (`agents/registry.py::AGENT_PROFILES["database"]`, title "Principal Data Architect") owns both schema *design* (ERD, indexing strategy, migration planning) and schema *implementation* (actual migration files, ORM models, seed data) across all 5 project stacks. This was flagged in an earlier audit comparing the system against the CEO's target org chart, which calls for these as two distinct roles: a database architect and a database builder.

This mirrors the Designer role added earlier in this project's history (a design/spec role feeding a separate implementation role), and reuses every lesson learned from that work — in particular, the final review on that branch found several hand-maintained duplicates of the agent roster (a second `AGENT_RUN_PHASE` table in `services/project_overview.py`, the Manager's own hardcoded planning-prompt agent enum, `ROLE_SUMMARY`, README/frontend org-chart data) that the original plan missed. This design proactively enumerates every one of those known locations up front instead of waiting for a second review round to find them again.

## Goals

1. Split `database`'s current scope into two roles: an **architect** (design doc only) and a **builder** (implementation files, unchanged from what `database` owns today).
2. Zero backward-compatibility risk — existing `Task` rows, projects, and any code referencing the `database` key by string must keep working unchanged. The `database` key is *narrowed*, not renamed or removed; a new `database_builder` key is added alongside it.
3. Update every hand-maintained roster duplicate identified in this codebase's history in the same pass, rather than relying on a later review round to catch them again.
4. Fix `services/company_service.py::implementation_agents` — a plan whose only assigned agent is the (now design-only) `database` key must no longer be treated as having real implementation coverage.

## Non-goals

- Renaming the `database` key or migrating existing `Task.assigned_agent` values — explicitly ruled out in favor of the zero-risk approach (keep `database`, add `database_builder`).
- Splitting any other role (Marketing, Support, etc.) — out of scope for this pass.
- Changing how the Manager's LLM-driven planning decides *when* to include a database-builder task beyond making the role visible in its roster/enum — the dynamic planning path already works this way for every other role.
- A UI for editing the schema design doc, or any tooling beyond "a markdown file the CEO can read."

## Architecture

### Role definitions

- **`database` (Database Architect, key unchanged)** — owns `db/schema-design.md`: ERD, table/relationship rationale, indexing strategy, migration plan, written as a design doc. Does not write migration files, ORM models, or any other implementation code.
- **`database_builder` (Database Builder, new key)** — owns exactly what `database` owns *today*, per stack: e.g. `app/database.py`, `app/models.py`, `migrations/**` for `fastapi`/`fastapi-vue`; `DbContext`, `migrations/**`, entity configurations for `dotnet-api`. Implements the schema per the architect's design doc.

### Registry and prompt wiring

- `agents/registry.py::AGENT_PROFILES["database"]` is narrowed: `task_focus`/`description`/`capabilities` drop implementation language ("migrations", "persistence tradeoffs") in favor of design-only framing (schema design, data modeling, indexing strategy, migration planning as a written artifact).
- A new `AGENT_PROFILES["database_builder"]` entry is added, reusing the `developer_agent` handler (same pattern as frontend/backend/database/designer), with capabilities like migrations, ORM implementation, indexing, seed data.
- `agents/developer/developer.py::role_from_prompt` gains a check for "you are the database builder agent" returning `"database_builder"`. This does not collide with the existing "you are the database agent" check — "database builder agent" does not contain "database agent" as a contiguous substring (the word "builder" sits between them) — but the new check is still added before the existing `database` check for readability, keeping more-specific checks first.
- `services/ai_gateway.py`'s `role_rules["database"]` entry is rewritten: own `db/schema-design.md` only, do not write migration/model files directly. A new `role_rules["database_builder"]` entry: implement exactly what `db/schema-design.md` specifies; own the stack's real schema files per the architecture contract's ownership map.

### Permissions per stack

All 5 `stacks/*.json` files:
- `role_extensions.database` narrows to `[".md"]` (architect writes only the design doc).
- A new `role_extensions.database_builder` gets exactly the extension list `database` has *today* (unchanged per-stack values — e.g. `[".py", ".sql", ".md", ".txt", ".json"]` for `fastapi`).
- `ownership.database` becomes `["db/schema-design.md"]`.
- A new `ownership.database_builder` gets exactly what `ownership.database` owns *today* per stack (e.g. `["app/database.py", "app/models.py", "migrations/**"]` for `fastapi`).

`services/agent_permissions.py` needs no code change — it already reads `role_extensions` generically per role.

### Reporting hierarchy

`services/approval_routing.py::ENGINEERING_AGENTS` gains `"database_builder"` — both roles report to the Senior Fullstack Engineer (no change to the reporting *lane*, just two roles in it instead of one).

### Run-phase ordering

Both `services/company_service.py::AGENT_RUN_PHASE` **and its un-synced twin in `services/project_overview.py`** (the exact duplicate the last final review caught, being handled proactively here) change: `"database": 7` (moved from `10` — architecture should be decided before backend routes are written against it, so it now runs after Designer at `5` but before Frontend/Backend at `10`), and a new `"database_builder": 9` (after the architect, still before Frontend/Backend at `10`, since backend implementation should target the *real* schema rather than a placeholder). `AGENT_DELIVERY_STAGE` in both files gains a `database_builder` entry and updates `database`'s existing entry to reflect the narrowed, design-only scope.

### Software-delivery / implementation detection

`services/company_service.py::implementation_agents = {"frontend", "backend", "database"}` swaps `"database"` for `"database_builder"` — the architect alone no longer writes implementation files, so a plan whose only assigned agent is `database` must no longer be treated as having real implementation coverage. The `is_software_delivery` set and `software_keywords` list are left as-is (they're signal-detection heuristics for "is this goal software-related at all," not implementation-specific, and `database` still reasonably signals that).

### Model selection

`llm.py` gains `"database_builder": "developer"` in `MODEL_ROLE_ALIASES`, and `"database_builder"` in both `DEFAULT_PREFLIGHT_ROLES` and `model_preflight`'s `fallbacks` dict (`qwen2.5-coder:3b`) — same local model tier as frontend/backend/database/designer, no new/paid model dependency.

### Fallback default tasks and acceptance criteria

`services/company_service.py::DEFAULT_TASKS`'s existing "Design database schema" entry stays assigned to `database`, retitled/narrowed to design-only work (defining the ERD, relationships, indexing strategy, and migration plan as a written doc). A new entry, "Implement database schema and migrations," is inserted immediately after it, assigned to `database_builder`.

`default_acceptance_criteria`'s existing `{"frontend", "backend", "database", "fullstack"}` branch drops `"database"` (its output is a doc, not "real project files" in the sense that bullet describes) and gains `"database_builder"` instead. A new `database`-specific branch gets its own bullet about the design doc naming every table/relationship/index decision with no implementation code.

## Consistency updates

Every hand-maintained roster duplicate already known from this codebase's history gains `database_builder` (and has its `database` mention's wording checked for continued accuracy, since that role's meaning is narrowing):

1. `services/orchestrator.py`'s reporting-line prompt sentence.
2. `services/company_service.py`'s two Manager-planning-prompt agent enums, plus its own separate reporting-line sentence (three distinct hardcoded spots in that one file, per the prior Designer-role final review).
3. `services/runtime_health.py`'s engineering-reports-to-Fullstack self-check tuple and detail string.
4. `services/agent_permissions.py::ROLE_SUMMARY`.
5. `frontend/src/App.vue`'s `fallbackAgentProfiles` and org-chart display array.
6. `README.md`'s agent-roster bullet list and org-chart reporting-line bullet.

As with the Designer role, any frontend source change must be accompanied by a rebuilt-and-committed `api/static/` bundle in the same commit — `api/static/` is tracked (not gitignored) and is what the running app actually serves.

## Testing

- Registry: `database_builder` present in `AGENT_PROFILES` with `developer_agent` handler; `role_from_prompt` correctly returns `"database_builder"` for "You are the Database Builder Agent..." and `"database"` for "You are the Database Agent..." (proving no substring collision).
- Permissions: table-driven tests confirming `database` can write `db/schema-design.md` but not `.py`/`.sql` files, and `database_builder` can write the stack's real schema files but not stray `.md` docs outside its ownership, across at least 2 stacks (e.g. `fastapi` and `dotnet-api`).
- Reporting hierarchy: `reviewer_for_agent("database_builder") == "fullstack"`.
- Run-phase ordering: `AGENT_RUN_PHASE["database"] < AGENT_RUN_PHASE["database_builder"] < AGENT_RUN_PHASE["frontend"]` verified in **both** `services/company_service.py` and `services/project_overview.py`; `order_runnable_tasks` places an architect task before a builder task before a frontend task from the same project.
- `implementation_agents`: a plan whose only assigned agent is `database` is correctly treated as lacking real implementation coverage; a plan with `database_builder` is not.
- `default_acceptance_criteria`: a `database` task gets the schema-design-doc bullet (not "real project files"); a `database_builder` task gets the reverse.
- `DEFAULT_TASKS`/`fallback_tasks_for_goal`: both `database` and `database_builder` appear with no duplicate `assigned_agent` values, for both domain-matched and non-domain-matched goals — direct regression coverage for the exact index-coupled-slice bug class the prior Designer-role final review found.
- Full existing suite re-run to confirm no regression across the other 9 roles.
