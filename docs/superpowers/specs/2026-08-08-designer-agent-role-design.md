# Designer Agent Role — Design

Status: Approved
Date: 2026-08-08

## Context

Wacko Inc OS's roster of specialist agents (`agents/registry.py::AGENT_PROFILES`) currently has no UI/UX design capability anywhere — "UX" appears only as a capability keyword under the `frontend` profile, with no dedicated prompt, deliverable, or file type. This was flagged in an earlier audit comparing the system against the CEO's target org chart (designer, backend, frontend, database architect, database builder, security, manager, marketing, support), which found Designer fully missing.

This system's agents are all local-LLM text generators (`services/ai_gateway.py::generate_file_change_response`, backed by Ollama via `llm.py`) — there is no image-generation model, no Figma/Sketch API integration, and per the project's north-star constraints (see project memory `project-vision`), nothing here should introduce a paid/cloud API dependency. So "Designer" cannot mean "produces polished visual assets" in the way a human designer with Figma would — it means producing reviewable, textual design artifacts: written specs and browser-openable HTML/CSS mockups.

## Goals

1. Add a `designer` role that produces a written design spec plus static HTML/CSS mockups the CEO can open in a browser and judge before Frontend implements the real thing.
2. Slot this role into every existing mechanism that already differentiates roles today (registry, permissions, prompt rules, reporting hierarchy, run-phase ordering) — no new mechanism needed, since the pattern for "add a specialist" already exists and is exercised by 8 other roles.
3. Keep the convention stack-independent: design output looks the same (`design/spec.md`, `design/mockups/*.html`+`.css`) regardless of whether the project is FastAPI, Vue, FastAPI+Vue, or .NET.

## Non-goals

- Image/graphic generation, Figma/Sketch integration, or any paid/cloud design-tool API.
- Per-line design review or a "Designer approves this pixel" workflow — Designer produces a spec/mockup once per design task, same granularity as every other specialist's file-output task.
- Changing how the Manager's LLM-driven planning decides *when* to include a design task — that's already dynamic based on the roster description injected into its planning prompt (`services/company_service.py::create_manager_plan`); this design only ensures the roster entry exists and is accurately described. The one exception is the `DEFAULT_TASKS` fallback list (used when the Manager's own plan generation fails), which is explicitly updated as part of this work for consistency.
- Retrofitting design tasks onto already-completed projects.

## Architecture

### Output shape and location

Every project gains a `design/` folder at its root:
- `design/spec.md` — layout rationale, spacing/color/typography decisions, component breakdown, written as a design brief.
- `design/mockups/*.html` (with sibling or inline `.css`) — static, standalone mockups openable directly in a browser, no build step.

This convention is identical across every stack (FastAPI, Vue, FastAPI+Vue, .NET) — design output never touches a stack's actual implementation layer. Because of this, the stack-specific customization that other roles need (e.g. `frontend`'s ownership differs meaningfully between the `vue` stack and the `fastapi` stack) doesn't apply to `designer`: its `role_extensions` and `ownership` entries are the same literal values copied into all 5 `stacks/*.json` files.

### Registry and prompt wiring

- `agents/registry.py::AGENT_PROFILES` gains a `"designer"` entry: `"name": "Designer Agent"`, `"handler": developer_agent` (reusing the same handler as frontend/backend/database/fullstack — the same "generate structured file changes via local LLM" mechanism, differentiated only by role rules), with `title`/`years_experience`/`seniority`/`task_focus`/`description`/`capabilities` following the existing pattern of the other 8 profiles.
- `agents/developer/developer.py::role_from_prompt` gains a check: `if "you are the designer agent" in identity_text: return "designer"`, mirroring the existing frontend/backend/database/fullstack checks. Without this, the shared `developer_agent` handler would fall through to the generic `"developer"` role and lose role-specific prompt rules.
- `services/ai_gateway.py`'s `role_rules` dict (inside `structured_file_change_prompt`) gains a `"designer"` entry:
  ```
  "designer": (
      "- You are the Designer Agent. Own design/spec.md and design/mockups/**.\n"
      "- Produce mockups a non-technical CEO can open in a browser and judge — real HTML/CSS, not descriptions of what a mockup would contain.\n"
      "- Do not write frontend/, backend/, or src/ files directly; Frontend implements the real UI from your spec once it is approved.\n"
  ),
  ```

### Permissions

All 5 `stacks/*.json` files (`auto`, `fastapi`, `vue`, `fastapi-vue`, `dotnet-api`) gain the same two entries:
```json
"role_extensions": {
  ...,
  "designer": [".md", ".html", ".css"]
},
"ownership": {
  ...,
  "designer": ["design/**"]
}
```

`services/agent_permissions.py` needs no code change — its `_allowed_extensions_for` already reads `role_extensions` generically per role, so adding the `designer` key to each stack file is sufficient for `validate_agent_file_write("designer", "design/mockups/login.html", <any stack>)` to resolve correctly.

### Reporting hierarchy

`services/approval_routing.py::ENGINEERING_AGENTS` gains `"designer"`, so `reviewer_for_agent("designer") == "fullstack"` — Designer reports to the Senior Fullstack Engineer for internal technical approval, the same lane as Frontend/Backend/Database/Security/Testing/Support. This fits the existing pattern: Fullstack's capabilities already include "Frontend review," and judging whether Frontend's implementation matches the Designer's spec is a natural extension of that.

### Run-phase ordering

`services/company_service.py::AGENT_RUN_PHASE` gains `"designer": 5`, placed between `"manager": 0` and `"frontend"/"backend"/"database": 10`. `run_project_tasks` already groups and runs tasks phase-by-phase in ascending order (`order_runnable_tasks`, `run_project_tasks`), so when a project has both a design task and a frontend task, the mockup/spec is produced and committed to disk before Frontend's task starts — meaning Frontend's task can read `design/spec.md` as project context (`services/project_reader.py::read_relevant_project_context` already surfaces recently-changed project files to every agent's prompt, so this requires no new plumbing).

### Model selection

`llm.py::MODEL_ROLE_ALIASES` gains `"designer": "developer"`, reusing the same small local coder-model tier already used for frontend/backend/database/fullstack (`qwen2.5-coder:3b` by default) — no new model requirement, consistent with the hardware-constrained, local-only vision.

### Fallback default tasks

`services/company_service.py::DEFAULT_TASKS` gains a new entry, inserted before the existing "Design frontend user experience" entry:
```python
{
    "title": "Create UX mockups and design spec",
    "description": "Define the primary screens, layout, spacing, color, and typography decisions as a written spec and browser-openable HTML/CSS mockups. Own only design/ deliverables.",
    "assigned_agent": "designer",
    "priority": "HIGH",
},
```
The existing "Design frontend user experience" entry's description is tightened from planning-and-building to implementation only: "Build the primary screens per the approved design spec, including user flows, layout, and component wiring. Own only frontend/client deliverables." This avoids two different mental models (Frontend-owns-UX-planning vs. Designer-owns-UX-planning) coexisting in the fallback plan; the Manager's own LLM-driven planning already picks up the new roster entry organically and doesn't depend on this fallback list except when its own plan generation fails.

## Consistency updates

Three places duplicate role/hierarchy information outside the mechanisms above and must be updated by hand so they don't silently drift out of sync:

1. `services/orchestrator.py::build_agent_prompt`'s hardcoded reporting-line sentence, baked into every agent's prompt: `"Reporting line: frontend, backend, database, security, testing, and support report to the Senior Fullstack Engineer. Senior Fullstack Engineer and Marketing report to the Manager."` — gains `designer` to the first list.
2. `frontend/src/App.vue`'s static org-chart display data (the array feeding the Overview page's reporting-hierarchy visualization, currently `["frontend", "backend", "database", "security", "testing", "support"].map(agentRoleLabel)` under the Fullstack node) — gains `"designer"`. This is a hardcoded duplicate of `ENGINEERING_AGENTS`, not derived from the API, so it needs updating by hand. (The task-creation agent dropdown at a different location in the same file is already dynamic, populated from `GET /api/agents`, and needs no change.)
3. `README.md`'s org-chart bullet ("Frontend, Backend, Database, Security, Testing, and Support report to the Senior Fullstack Engineer...") gains "Designer," matching the code change.

`services/company_service.py::default_acceptance_criteria` gains a `designer`-specific bullet, alongside the existing per-role branches:
```python
if agent == "designer":
    criteria.append("Mockups are real, openable HTML/CSS files under design/mockups/, not placeholder text or descriptions of what a mockup would contain.")
```

## Testing

- `agents/registry.py`: `"designer"` is present in `AGENT_PROFILES` with `handler == developer_agent`.
- `agents/developer/developer.py`: `role_from_prompt` returns `"designer"` for a prompt whose first line is "You are the Designer Agent in Wacko Inc...".
- `services/agent_permissions.py`: table-driven tests confirming `.html`/`.css`/`.md` under `design/` are allowed for `designer` across at least two different stacks (e.g. `fastapi` and `vue`, proving the stack-independent claim), and that `.vue`/`.py` are rejected for `designer` under those same stacks.
- `services/approval_routing.py`: `reviewer_for_agent("designer") == "fullstack"`.
- `services/company_service.py`:
  - `AGENT_RUN_PHASE["designer"] < AGENT_RUN_PHASE["frontend"]`.
  - `order_runnable_tasks` places a `designer`-assigned task before a `frontend`-assigned task from the same project when both are `BACKLOG`.
  - `default_acceptance_criteria` for a `designer` task includes the mockup-specific bullet.
- Full existing suite re-run to confirm no regression across the 8 existing roles' behavior.
