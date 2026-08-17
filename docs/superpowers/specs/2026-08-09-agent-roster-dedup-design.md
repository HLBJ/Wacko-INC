# Deduplicate the Hand-Maintained Agent Roster — Design

Status: Approved
Date: 2026-08-09

## Context

Wacko Inc OS's agent roster (`manager`, `frontend`, `backend`, `database`, `database_builder`, `fullstack`, `security`, `testing`, `marketing`, `support`, `designer`) is duplicated across roughly a dozen independent locations with no single source of truth. Adding a role (Designer) and later splitting one (Database → architect + builder) each required manually re-syncing every one of these copies, and each round shipped with at least one missed copy caught only by a final whole-branch review — most seriously, `services/build_service.py::choose_fix_agent` kept routing build-repair work to a role that had just been made permission-blocked from doing it, dead-ending the entire schema/ORM repair path.

The duplicate locations, as of the most recent branch:
- `services/approval_routing.py`: `ENGINEERING_AGENTS`, `MANAGER_REVIEW_AGENTS`, `CEO_REVIEW_AGENTS` sets.
- `services/company_service.py`: `AGENT_RUN_PHASE`, `implementation_agents`, `is_software_delivery`'s agent set, two hardcoded Manager-prompt agent enums, a reporting-line prompt sentence, two Manager-prompt directive lines.
- `services/project_overview.py`: its own separate `AGENT_RUN_PHASE`, `AGENT_DELIVERY_STAGE`, `implementation_present`'s agent set, `software_agents`.
- `services/project_completeness.py`: `IMPLEMENTATION_AGENTS`.
- `services/architecture_contract.py`: `FALLBACK_OWNERSHIP`.
- `services/build_service.py`: `choose_fix_agent`'s return values (judgment logic, not enumeration, but must return a role that can actually do the work).
- `services/agent_permissions.py`: `ROLE_SUMMARY`.
- `services/ai_gateway.py`: `role_rules` dict, plus a health-check `models` dict.
- `services/orchestrator.py`: a reporting-line prompt sentence.
- `services/runtime_health.py`: an engineering-reports-to-Fullstack self-check.
- `llm.py`: `MODEL_ROLE_ALIASES`, `DEFAULT_PREFLIGHT_ROLES`, `model_preflight`'s `fallbacks` dict.
- `frontend/src/App.vue`: `fallbackAgentProfiles`, a hardcoded org-chart hierarchy array.
- `stacks/*.json` (5 files): `role_extensions`/`ownership` per role (legitimately stack-specific, but typo-prone).
- `README.md`: an agent-roster bullet list and a reporting-line bullet.

## Goals

1. Collapse every duplicate that is genuinely the *same fact* (which role reports to whom, which phase it runs in, whether it writes code, which model tier it uses) into one place: `agents/registry.py::AGENT_PROFILES`.
2. For duplication that can't be collapsed because the data at each location is genuinely different in kind (long prose, stack-specific file globs, judgment-based routing), add a test or runtime check that fails loudly when it drifts from `AGENT_PROFILES`, instead of shipping a silent gap.
3. Make the frontend org chart derive its hierarchy from already-fetched API data instead of a separately hand-maintained array.
4. Directly prevent a recurrence of the exact bug class that has now shipped three times: a role that can't write code being routed real implementation work.

## Non-goals

- Consolidating `services/ai_gateway.py::role_rules` (long LLM prompt guidance) or `services/agent_permissions.py::ROLE_SUMMARY` (short scope text) into `AGENT_PROFILES` itself — see Architecture below for why these get a completeness test instead of physical merging.
- Changing anything about how roles are *added* going forward beyond "add one `AGENT_PROFILES` entry plus, where unavoidable, one more text block" — this is a dedup of existing duplication, not a new role-authoring workflow or admin UI.
- Touching `RELEASE_NOTES.md` (it has no agent roster to duplicate) or `DOMAIN_TASKS` (goal-specific task templates, a different kind of data, out of scope).
- Any change to the actual reporting hierarchy, run-phase ordering, or role capabilities — this is a structural refactor preserving current behavior exactly, not a behavior change.

## Architecture

### `AGENT_PROFILES` becomes the source of truth for six facts per role

Each entry in `agents/registry.py::AGENT_PROFILES` gains six new fields:

- `reports_to: str` — one of `"fullstack"`, `"manager"`, `"ceo"`. Replaces `services/approval_routing.py`'s three sets (`ENGINEERING_AGENTS`, `MANAGER_REVIEW_AGENTS`, `CEO_REVIEW_AGENTS`), which become derived: `{key for key, profile in AGENT_PROFILES.items() if profile["reports_to"] == "fullstack"}`, etc. `reviewer_for_agent` becomes a direct dict lookup with a `"manager"` default for unknown keys (preserving current behavior for e.g. `"wizard"` or blank input).
- `run_phase: int` — replaces the two separately-hardcoded `AGENT_RUN_PHASE` dicts in `services/company_service.py` and `services/project_overview.py`, both becoming `{key: profile["run_phase"] for key, profile in AGENT_PROFILES.items()}`. Exact same numeric values as today (manager=0, designer=5, database=7, database_builder=9, frontend/backend=10, support=15, security/testing=20, fullstack=30, marketing=40) — this is a lossless move, not a renumbering.
- `delivery_stage: str` — replaces `services/project_overview.py::AGENT_DELIVERY_STAGE`.
- `writes_code: bool` — replaces four separate flags asking the same question: `services/project_completeness.py::IMPLEMENTATION_AGENTS`, `services/company_service.py::implementation_agents` and `is_software_delivery`'s agent-set term, and `services/project_overview.py::implementation_present`'s set and `software_agents`. All become `{key for key, profile in AGENT_PROFILES.items() if profile["writes_code"]}` (or a direct `profile["writes_code"]` check where only one role is being tested).
- `model_alias: str | None` — replaces `llm.py::MODEL_ROLE_ALIASES`. `None` means "no alias, resolve under your own key" (matches today's behavior for roles like `security`/`testing`/`manager` that aren't in that dict today).
- `model_fallback: str` — replaces the `fallbacks` dict inside `llm.py::model_preflight`.

`llm.py::DEFAULT_PREFLIGHT_ROLES` becomes `list(AGENT_PROFILES.keys()) + ["developer", "reviewer"]` — the two extras are non-profile model tiers (`developer` is the shared alias target itself; `reviewer` is unwired dead-code infrastructure that still gets preflighted) and stay as an explicit, documented addition rather than hidden in the derived list.

Every prompt-text sentence that lists the engineering-lane roles (`services/orchestrator.py`'s reporting line, `services/company_service.py`'s own reporting-line sentence, `services/runtime_health.py`'s self-check) is generated at runtime from the derived `reports_to == "fullstack"` set instead of a hardcoded string — e.g. `", ".join(sorted(engineering_agents))` interpolated into the sentence template. This means the *wording* is still a template (unavoidable — it's English prose), but the *role list* inside it can never drift from `AGENT_PROFILES` again.

`services/company_service.py`'s two Manager-planning-prompt agent enums (`"manager|fullstack|frontend|...`) and its two directive lines ("Assign backend API... to backend or database_builder agents") are likewise generated from `AGENT_PROFILES.keys()` / the `writes_code` set rather than hand-typed.

### What stays separate, and why

`services/ai_gateway.py::role_rules` (multi-line LLM guidance prose per role, some entries 3+ lines) and `services/agent_permissions.py::ROLE_SUMMARY` (one-line scope descriptions) are **not** moved into `AGENT_PROFILES`. Two reasons: (1) `agents/registry.py` is a data table today — every existing field is a short string, number, or list; embedding paragraph-length prompt text would make it a different kind of file, fighting the "each file has one clear responsibility" principle; (2) `role_rules` text is specifically about *how the LLM should behave when writing code*, a concern that belongs with `ai_gateway.py`'s prompt-construction logic, not with the registry's structural facts about the role.

Instead, both get a **completeness test**: for every `AGENT_PROFILES` key where `writes_code` is `True`, assert `role_rules` has a non-empty entry, and assert `ROLE_SUMMARY` has an entry. This test fails (naming the missing key) the moment a new code-writing role is added without its prompt text — turning the exact "we forgot one" failure mode into an immediate, specific test failure instead of a later behavioral bug.

### Judgment-based routing gets a runtime safety net

`services/build_service.py::choose_fix_agent` — the function responsible for the Critical bug that already shipped — maps build-failure text patterns to an agent key via content matching, not roster enumeration. It can't be "derived," but its output can be validated: immediately after computing the return value, assert `AGENT_PROFILES[chosen_agent]["writes_code"]` is `True` before returning. If any future edit to this function's pattern-matching logic ever routes a repair to a non-code-writing role, this raises immediately (loudly, at the point of the bug) instead of silently permission-blocking the repair job later.

### Stack files get one-directional validation

`stacks/*.json`'s `role_extensions`/`ownership` keys are legitimately stack-specific — not every role applies to every stack (e.g. `vue.json` has no `database`/`database_builder` entries by design). The useful check is one-directional: every key *present* must be a real `AGENT_PROFILES` key (catches typos or a role renamed elsewhere but not in the JSON), not "every profile key must be present" (since intentional absence is valid). `services/stack_registry.py::load_stacks()` gains a validation pass that logs a warning (using the same `logger.warning` pattern already used for malformed files) for any `role_extensions`/`ownership` key that isn't in `AGENT_PROFILES`.

### README gets a presence check, not full derivation

`README.md`'s agent-roster bullet list and reporting-line bullet are prose and stay hand-written — but a test reads `README.md`'s content and asserts every `AGENT_PROFILES` role's `name` value (e.g. `"Database Builder Agent"`) appears somewhere in the file. This won't catch a role listed in the wrong section or with the wrong wording, but it directly catches the "forgot to add the bullet at all" failure mode, which is the one that's actually happened.

### Frontend org chart derives from the API

`/api/agents` (`api/main.py::list_agents`) already returns a `reports_to` field per agent (a human-readable label like `"Senior Fullstack Engineer"`, computed via `reviewer_label(reviewer_for_agent(key))`) — today the frontend fetches this but never uses it for grouping; the org-chart display is a separately hand-maintained array. This changes to: a Vue computed property groups the already-fetched `state.agents` entries by their `reports_to` label value, building the hierarchy dynamically. `frontend/src/App.vue::fallbackAgentProfiles` (a hardcoded object used only before the API responds) is deleted entirely; the org-chart section shows a simple loading state instead until `state.agents` is populated. No backend API shape change is needed — `reports_to` is already there.

## Testing

- `agents/registry.py`: every `AGENT_PROFILES` entry has all six new fields with valid values (`reports_to` in the known set, `run_phase` an int, `writes_code` a bool, etc.) — a structural completeness test that fails with the specific missing field/key if a future role entry is incomplete.
- `services/approval_routing.py`: `reviewer_for_agent` results for every current role match today's values exactly (regression test locking in current behavior through the refactor).
- `services/company_service.py` / `services/project_overview.py`: both derived `AGENT_RUN_PHASE` dicts are identical to each other and match today's values; the reporting-line prompt sentences and Manager-prompt enums contain every `writes_code` role.
- `services/build_service.py`: `choose_fix_agent` raises (or otherwise fails loudly) if manually forced (via monkeypatch in a test) to return a non-code-writing role, proving the safety net actually triggers.
- `services/stack_registry.py`: a stack file with a role key not in `AGENT_PROFILES` logs a warning and loads the rest of the file normally (same pattern as the existing malformed-file test).
- `services/ai_gateway.py` / `services/agent_permissions.py`: completeness test — every `writes_code` role has non-empty `role_rules` and `ROLE_SUMMARY` entries.
- `README.md`: every `AGENT_PROFILES` role's display name appears in the file content.
- Frontend: manual verification in the browser (no automated test runner) — the org chart renders the same grouping as today for the current 11-role roster, and the loading state displays correctly before `/api/agents` resolves.
- Full existing suite re-run to confirm zero behavior change — every derived value must equal today's hardcoded value exactly; this is a refactor, not a redesign.
