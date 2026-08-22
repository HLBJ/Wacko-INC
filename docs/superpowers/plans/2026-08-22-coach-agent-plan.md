# Coach Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a 12th, non-code-writing "Coach Agent" role that analyzes existing `Approval`/`Task`/`Job`/`JobEvent` history for recurring per-role problems, drafts proposed prompt or model-tier fixes (including a suggested diff), and routes every proposal through the existing human-approval and Task/build pipeline before anything actually changes.

**Architecture:** A new `services/coach_service.py` aggregates evidence from existing tables (no new instrumentation beyond one addition: security-scan findings, of any severity, are now always recorded as a `JobEvent`). Three trigger paths — a new lightweight backend scheduler thread, a synchronous hook into `TaskService.decide_approval` for rejection-threshold crossing, and a synchronous hook into the new security `JobEvent` — each enqueue a `coach_review` job. That job runs Coach's LLM-driven analysis and, if warranted, creates a `CoachingProposal` row plus a routed `Approval`. Approving the proposal files a normal `Task` (carrying Coach's suggested diff) against the role that owns the target file, which goes through the exact same implement/build/review/approval cycle as any other task. `CoachingProposal.status` tracks the whole lifecycle for audit.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, SQLite, local Ollama models (existing `llm.py::run_model`/`model_for`), `unittest` (existing `tests/test_foundation_services.py`).

**Spec:** `docs/superpowers/specs/2026-08-22-coach-agent-design.md`

## Global Constraints

- Every behavior change requires two human-approval gates: the `CoachingProposal`'s own `Approval`, and the resulting `Task`'s own `Approval`. No path may skip either.
- Coach never writes to any source file — enforced via the existing `_allowed_extensions_for` permission model with zero real extensions configured for `coach` in every `stacks/*.json` (i.e., `coach` is simply omitted from every stack's `role_extensions`, matching how "no-write" roles are already expressed).
- No new external dependency (no APScheduler/Celery/cron) — the scheduler is a plain Python background thread.
- Follow the existing test convention: all new tests are added as new methods on the single `FoundationServiceTests` class in `tests/test_foundation_services.py` — do not create a new test file.
- New tables need no manual migration — `database/schema.py::ensure_schema()`'s `Base.metadata.create_all(bind=engine)` creates any missing table automatically on next process start.
- Run the full suite after every task: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests` — must stay green throughout.

---

### Task 1: Add the `CoachingProposal` model and Coach-related settings

**Files:**
- Modify: `database/models.py` (add new class at end of file)
- Modify: `services/settings_service.py:7-32` (`DEFAULT_SETTINGS`), `:42` (`_typed`'s int-coercion set)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `database.models.CoachingProposal` (SQLAlchemy model), three new `Setting` keys (`coaching_threshold`, `coaching_cooldown_days`, `coaching_review_interval_days`) readable via `services.settings_service.get_settings()`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py` (inside `class FoundationServiceTests`):

```python
    def test_coaching_proposal_model_has_expected_columns(self):
        from database.db import SessionLocal
        from database.models import CoachingProposal

        db = SessionLocal()
        try:
            proposal = CoachingProposal(
                target_role="backend",
                fix_type="prompt_addition",
                trigger_reason="threshold",
                evidence_summary="3 rejections citing hardcoded secrets.",
                proposed_diff="- old line\n+ new line\n",
            )
            db.add(proposal)
            db.commit()
            db.refresh(proposal)

            self.assertIsNotNone(proposal.id)
            self.assertEqual(proposal.status, "PENDING")
            self.assertIsNone(proposal.evidence_count_at_decision)
            self.assertIsNone(proposal.approval_id)
            self.assertIsNone(proposal.resulting_task_id)
        finally:
            db.close()

    def test_coaching_settings_have_defaults(self):
        from services.settings_service import get_settings

        settings = get_settings()
        self.assertEqual(settings["coaching_threshold"], 5)
        self.assertEqual(settings["coaching_cooldown_days"], 14)
        self.assertEqual(settings["coaching_review_interval_days"], 7)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coaching_proposal_model_has_expected_columns tests.test_foundation_services.FoundationServiceTests.test_coaching_settings_have_defaults -v`
Expected: FAIL — `ImportError: cannot import name 'CoachingProposal'`, and a `KeyError`/type mismatch for the settings keys.

- [ ] **Step 3: Add the `CoachingProposal` model**

Append to `database/models.py` (after the last class, `BuildRun`, or after `Setting` — place at the end of the file to keep with existing bottom-of-file addition style):

```python
class CoachingProposal(Base):
    __tablename__ = "coaching_proposals"

    id = Column(Integer, primary_key=True)
    target_role = Column(String, nullable=False)
    fix_type = Column(String, nullable=False)
    trigger_reason = Column(String, nullable=False)
    evidence_summary = Column(Text, default="")
    proposed_diff = Column(Text, default="")
    evidence_count_at_decision = Column(Integer, nullable=True)
    status = Column(String, default="PENDING")
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    approval_id = Column(Integer, ForeignKey("approvals.id"), nullable=True)
    resulting_task_id = Column(Integer, ForeignKey("tasks.id"), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    decided_at = Column(DateTime, nullable=True)
```

`project_id` matters because `Task.project_id` and `Approval.task_id` are both `nullable=False` in this codebase (checked directly against `database/models.py`) — Coach's proposal, task, and approval all need a real project to attach to. Since Coach's evidence always comes from real tasks that belong to real projects, the proposal borrows the project of the evidence it was drafted from (see Task 4/5 below) rather than inventing a company-wide singleton project, which would be new schema surface this feature doesn't need.

- [ ] **Step 4: Add the three Coach settings**

In `services/settings_service.py`, add to `DEFAULT_SETTINGS` (inside the existing dict literal, anywhere — e.g. right after `"max_concurrent_jobs": "1",`):

```python
    "coaching_threshold": "5",
    "coaching_cooldown_days": "14",
    "coaching_review_interval_days": "7",
```

Add these three keys to `_typed`'s existing int-coercion set (currently `{"max_fix_attempts", "max_autopilot_cycles", "max_concurrent_jobs", "smtp_port", "ollama_num_predict", "wacko_port"}`):

```python
    if key in {"max_fix_attempts", "max_autopilot_cycles", "max_concurrent_jobs", "smtp_port", "ollama_num_predict", "wacko_port", "coaching_threshold", "coaching_cooldown_days", "coaching_review_interval_days"}:
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coaching_proposal_model_has_expected_columns tests.test_foundation_services.FoundationServiceTests.test_coaching_settings_have_defaults -v`
Expected: PASS

- [ ] **Step 6: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 7: Commit**

```bash
git add database/models.py services/settings_service.py tests/test_foundation_services.py
git commit -m "feat: add CoachingProposal model and coaching settings"
```

---

### Task 2: Add the `coach` role to the roster

**Files:**
- Modify: `agents/registry.py` (import + `AGENT_PROFILES` entry)
- Create: `agents/coach/__init__.py`, `agents/coach/coach.py`
- Modify: `services/ai_gateway.py:194-235` (`role_rules` dict in `structured_file_change_prompt`)
- Modify: `services/agent_permissions.py:42-54` (`ROLE_SUMMARY`)
- Modify: `README.md:59-77` (roster bullet list + reporting-line bullet)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `agents.registry.AGENT_PROFILES` structure from the roster-dedup work (six fields: `reports_to`, `run_phase`, `delivery_stage`, `writes_code`, `model_alias`, `model_fallback`).
- Produces: `AGENT_PROFILES["coach"]`, `agents.coach.coach.coach_agent(task: str) -> str`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_coach_role_is_registered_and_reports_to_manager(self):
        from agents.registry import AGENT_PROFILES

        self.assertIn("coach", AGENT_PROFILES)
        profile = AGENT_PROFILES["coach"]
        self.assertEqual(profile["reports_to"], "manager")
        self.assertFalse(profile["writes_code"])

    def test_coach_has_zero_write_permissions_under_every_stack(self):
        from services.agent_permissions import MANAGER_EXTENSIONS, _allowed_extensions_for
        from services.stack_registry import STACK_KEYS

        for stack_key in STACK_KEYS:
            allowed = _allowed_extensions_for("coach", stack_key)
            self.assertEqual(allowed - MANAGER_EXTENSIONS, set(), f"coach has real write permissions under stack '{stack_key}', expected doc-only fallback")

    def test_coach_covered_by_existing_roster_completeness_tests(self):
        from agents.registry import AGENT_PROFILES
        from services.agent_permissions import ROLE_SUMMARY

        self.assertIn("coach", ROLE_SUMMARY)
        self.assertIn("coach", AGENT_PROFILES)
```

Note: `test_coach_covered_by_existing_roster_completeness_tests` is a light sanity check specific to this task; the pre-existing `test_role_rules_and_role_summary_cover_every_non_manager_handled_role` and `test_readme_lists_every_agent_profile_name` (from the prior roster-dedup branch) already exercise `coach` automatically once it's added to `AGENT_PROFILES` with a `manager_agent`-typed handler — no changes needed to those tests, but Step 6 below runs them as part of the full suite to confirm.

If `services.stack_registry` doesn't currently export a `STACK_KEYS` constant, check the file first (`services/stack_registry.py`) for however it exposes the list of stack keys (e.g. `list(_load_stacks().keys())` or similar) and use that expression instead — do not invent a new export purely for this test.

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coach_role_is_registered_and_reports_to_manager tests.test_foundation_services.FoundationServiceTests.test_coach_has_zero_write_permissions_under_every_stack tests.test_foundation_services.FoundationServiceTests.test_coach_covered_by_existing_roster_completeness_tests -v`
Expected: FAIL — `coach` not in `AGENT_PROFILES` yet.

- [ ] **Step 3: Create the handler module**

Create `agents/coach/__init__.py` (empty file).

Create `agents/coach/coach.py`:

```python
from agents.manager.manager import manager_agent


def coach_agent(task: str) -> str:
    return manager_agent(task)
```

`coach_agent` reuses `manager_agent`'s existing text-report generation path (the same one Marketing/Support already use via `handler: manager_agent` in their own `AGENT_PROFILES` entries) since Coach produces written analysis/proposals, not file-change JSON — check `agents/registry.py`'s existing `marketing`/`support` entries to confirm they set `handler: manager_agent` directly rather than through a per-role wrapper module; if so, skip creating `agents/coach/coach.py` entirely and set `handler: manager_agent` directly in the `AGENT_PROFILES` entry in Step 4 instead, for consistency with the existing pattern. Only keep this wrapper module if `marketing`/`support` also use their own per-role wrapper modules rather than `manager_agent` directly.

- [ ] **Step 4: Add the `AGENT_PROFILES` entry**

In `agents/registry.py`, add the import (if Step 3 concluded a wrapper module is needed; otherwise skip this import and reference `manager_agent`, already imported):

```python
from agents.coach.coach import coach_agent
```

Add to `AGENT_PROFILES` (anywhere in the dict — e.g. immediately after the `"support"` entry, before the closing `}`):

```python
    "coach": {
        "key": "coach",
        "name": "Coach Agent",
        "title": "Principal Performance Coach",
        "years_experience": 20,
        "seniority": "20 years analyzing engineering team performance, coaching improvement, and translating recurring mistakes into concrete process fixes.",
        "task_focus": "Reviews rejected approvals, build repairs, and security findings across every role, and proposes prompt or model-tier corrections.",
        "description": "Analyzes agent performance history and drafts proposed prompt/model fixes for human approval.",
        "capabilities": ["Performance pattern analysis", "Prompt-fix drafting", "Model-tier recommendations"],
        "reports_to": "manager",
        "run_phase": 25,
        "delivery_stage": "Continuous improvement",
        "writes_code": False,
        "model_alias": "manager",
        "model_fallback": "qwen2.5:3b",
        "handler": coach_agent,
    },
```

(If Step 3 concluded `manager_agent` should be used directly, replace `"handler": coach_agent,` with `"handler": manager_agent,` — `manager_agent` is already imported at the top of `agents/registry.py`.)

`run_phase: 25` places Coach between the review/harden phase (`20`, security/testing) and the integrate/accept phase (`30`, fullstack) — it analyzes after a cycle's reviews are in, before final integration. `model_alias: "manager"` and `model_fallback: "qwen2.5:3b"` match the pattern already used by `marketing`/`support` (non-code-writing roles that reuse the manager model tier).

- [ ] **Step 5: Add role_rules, ROLE_SUMMARY, and README entries**

In `services/ai_gateway.py`'s `structured_file_change_prompt` (around line 194-235), add to the `role_rules` dict:

```python
        "coach": (
            "- You are the Coach Agent. Analyze the provided evidence (rejections, build repairs, security findings) for one role.\n"
            "- Judge whether the pattern is a repeated same-kind mistake (propose a prompt_addition) or varied/complex failures suggesting a capability ceiling (propose a model_upgrade).\n"
            "- Always include a concrete suggested diff for the proposed change, not just a prose description.\n"
        ),
```

In `services/agent_permissions.py`'s `ROLE_SUMMARY` (around line 42-54), add:

```python
    "coach": "Performance analysis notes and coaching proposal drafts — no source file ownership.",
```

In `README.md`'s roster bullet list (around line 59-71), add a bullet (placement matches `reports_to: "manager"` — group it near `Senior Fullstack Engineer`/`Marketing Agent`, which also report to Manager):

```markdown
- Coach Agent
```

In `README.md`'s reporting-line prose (around line 73-77), add a bullet or extend the existing Manager-reporting line:

```markdown
- Coach Agent reports to the Manager with performance analysis and proposed prompt/model fixes.
```

- [ ] **Step 6: Run tests to verify they pass, then the full suite**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coach_role_is_registered_and_reports_to_manager tests.test_foundation_services.FoundationServiceTests.test_coach_has_zero_write_permissions_under_every_stack tests.test_foundation_services.FoundationServiceTests.test_coach_covered_by_existing_roster_completeness_tests -v`
Expected: PASS

Then run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS — including the pre-existing `test_role_rules_and_role_summary_cover_every_non_manager_handled_role` and `test_readme_lists_every_agent_profile_name`, which now automatically cover `coach`.

- [ ] **Step 7: Commit**

```bash
git add agents/registry.py agents/coach services/ai_gateway.py services/agent_permissions.py README.md tests/test_foundation_services.py
git commit -m "feat: add coach role to the agent roster"
```

---

### Task 3: Persist security-scan findings of every severity as a JobEvent

**Files:**
- Modify: `services/build_service.py:200-316` (`run_project_build`'s return dict)
- Modify: `services/job_worker.py:25-83` (`run_build_with_repairs`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `run_project_build(...)`'s returned dict gains a `"security"` key (the raw `scan_project_security` result, already computed internally — previously discarded after use). `run_build_with_repairs` records a `JobEvent` with `level="SECURITY"` whenever that result contains any findings, regardless of severity.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
    def test_run_project_build_returns_security_findings(self):
        from unittest.mock import patch

        from services import build_service

        fake_security = {"findings": [{"severity": "LOW", "message": "example finding"}]}
        with patch("services.build_service.scan_project_security", return_value=fake_security), \
             patch("services.build_service.audit_python_project", return_value=None), \
             patch("services.build_service.audit_project_completeness", return_value=None), \
             patch("services.build_service.run_command", return_value={"command": "true", "exit_code": 0, "output": "", "timed_out": False}), \
             patch("services.build_service.build_commands", return_value=[]), \
             patch("services.build_service.detect_stack", return_value="fastapi"), \
             patch("services.build_service.current_branch_for_path", return_value="main"), \
             patch("services.build_service.project_path_for", return_value="/tmp/example"):
            from database.db import SessionLocal
            from database.models import Project

            db = SessionLocal()
            try:
                project = Project(name="Coach Security Test Project")
                db.add(project)
                db.commit()
                db.refresh(project)
                project_id = project.id
            finally:
                db.close()

            with patch("services.build_service.create_build_run") as mock_create_run, \
                 patch("services.build_service.complete_build_run") as mock_complete_run:
                mock_run = type("Run", (), {"id": 1})()
                mock_create_run.return_value = mock_run
                mock_complete_run.return_value = mock_run

                result = build_service.run_project_build(project_id, project_path="/tmp/example", create_fix_task=False)

        self.assertIsNotNone(result)
        self.assertEqual(result["security"], fake_security)

    def test_run_build_with_repairs_records_security_job_event_for_any_severity(self):
        from unittest.mock import MagicMock, patch

        from services import job_worker

        job = MagicMock(id=1, project_id=1)
        fake_build_result = {
            "status": "PASSED",
            "fix_task_id": None,
            "security": {"findings": [{"severity": "LOW", "message": "example finding"}]},
        }

        with patch("services.job_worker.run_project_build", return_value=fake_build_result), \
             patch("services.job_worker.record_job_event") as mock_record_event:
            job_worker.run_build_with_repairs(job, {"max_fix_attempts": 1, "auto_fix": False})

        security_calls = [
            call for call in mock_record_event.call_args_list
            if call.kwargs.get("level") == "SECURITY" or (len(call.args) >= 4 and call.args[3] == "SECURITY")
        ]
        self.assertTrue(security_calls, "Expected a JobEvent recorded with level='SECURITY' for a LOW-severity finding")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_run_project_build_returns_security_findings tests.test_foundation_services.FoundationServiceTests.test_run_build_with_repairs_records_security_job_event_for_any_severity -v`
Expected: FAIL — `result["security"]` raises `KeyError` (not yet in the returned dict); no `SECURITY`-level call recorded yet.

- [ ] **Step 3: Return `security` from `run_project_build`**

In `services/build_service.py`, in the dict returned at the end of `run_project_build` (currently):

```python
    return {
        "id": completed.id if completed else build_run.id,
        "project_id": project_id,
        "status": status,
        "stack": detected_stack,
        "project_path": path,
        "branch_name": branch_name,
        "commands": command_results,
        "completeness": completeness,
        "fix_task_id": fix_task.id if fix_task else None,
    }
```

add one line:

```python
    return {
        "id": completed.id if completed else build_run.id,
        "project_id": project_id,
        "status": status,
        "stack": detected_stack,
        "project_path": path,
        "branch_name": branch_name,
        "commands": command_results,
        "completeness": completeness,
        "security": security,
        "fix_task_id": fix_task.id if fix_task else None,
    }
```

(`security` is already computed earlier in the function at `security = scan_project_security(project_id)` — this only adds it to the return value, no new computation.)

- [ ] **Step 4: Record the JobEvent in `run_build_with_repairs`**

In `services/job_worker.py`, after each `record_job_event(job.id, job.project_id, f"Build attempt {n} finished with ...")` call that follows a `run_project_build(...)` call (there are likely two such call sites — the initial attempt and each fix-retry attempt inside the loop; check the full function body to find both), add:

```python
    security = (build_result or {}).get("security") or {}
    security_findings = security.get("findings") or []
    if security_findings:
        record_job_event(
            job.id,
            job.project_id,
            f"Security scan found {len(security_findings)} finding(s).",
            level="SECURITY",
            data={"findings": security_findings},
        )
```

Place this immediately after each point where `build_result` is assigned from a `run_project_build(...)` call, so it fires once per build attempt (initial and any retries), not just once for the whole function.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_run_project_build_returns_security_findings tests.test_foundation_services.FoundationServiceTests.test_run_build_with_repairs_records_security_job_event_for_any_severity -v`
Expected: PASS

- [ ] **Step 6: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 7: Commit**

```bash
git add services/build_service.py services/job_worker.py tests/test_foundation_services.py
git commit -m "feat: persist security scan findings of every severity as a JobEvent"
```

---

### Task 4: Evidence aggregation and scoring (`services/coach_service.py`, part 1)

**Files:**
- Create: `services/coach_service.py`
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `services.coach_service.rejection_and_repair_points(role: str, window_days: int) -> int`, `services.coach_service.has_security_finding_since(role: str, since_task_id: int | None) -> bool` — actually simplified below to a single evidence-gathering function per the Step 3 code, since a role-to-file mapping doesn't exist yet; see Step 3's exact signatures, which are authoritative over this summary.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def _seed_task_with_rejected_approval(self, assigned_agent="backend", notes="hardcoded secret found"):
        from database.db import SessionLocal
        from database.models import Approval, Project, Task

        db = SessionLocal()
        try:
            project = Project(name="Coach Evidence Test Project")
            db.add(project)
            db.commit()
            db.refresh(project)

            task = Task(project_id=project.id, title="Example task", assigned_agent=assigned_agent)
            db.add(task)
            db.commit()
            db.refresh(task)

            approval = Approval(task_id=task.id, title="Review", status="REJECTED", decision_notes=notes)
            db.add(approval)
            db.commit()
            db.refresh(approval)
            return task.id
        finally:
            db.close()

    def test_coach_service_counts_rejection_points_for_role(self):
        from services import coach_service

        self._seed_task_with_rejected_approval(assigned_agent="backend")
        self._seed_task_with_rejected_approval(assigned_agent="backend")
        self._seed_task_with_rejected_approval(assigned_agent="frontend")

        self.assertEqual(coach_service.rejection_and_repair_points("backend", window_days=30), 2)
        self.assertEqual(coach_service.rejection_and_repair_points("frontend", window_days=30), 1)
        self.assertEqual(coach_service.rejection_and_repair_points("testing", window_days=30), 0)

    def test_coach_service_collects_rejection_evidence_text(self):
        from services import coach_service

        self._seed_task_with_rejected_approval(assigned_agent="backend", notes="hardcoded secret found")

        evidence = coach_service.collect_evidence("backend", window_days=30)
        self.assertTrue(any("hardcoded secret" in item for item in evidence["rejection_notes"]))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coach_service_counts_rejection_points_for_role tests.test_foundation_services.FoundationServiceTests.test_coach_service_collects_rejection_evidence_text -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'services.coach_service'`.

- [ ] **Step 3: Create `services/coach_service.py` with evidence aggregation**

```python
from datetime import timedelta

from database.db import SessionLocal
from database.models import Approval, Job, Task
from database.time_utils import utc_now


def rejection_and_repair_points(role: str, window_days: int) -> int:
    since = utc_now() - timedelta(days=window_days)
    db = SessionLocal()
    try:
        rejection_count = (
            db.query(Approval)
            .join(Task, Approval.task_id == Task.id)
            .filter(Task.assigned_agent == role, Approval.status == "REJECTED", Approval.decided_at >= since)
            .count()
        )
        repair_count = (
            db.query(Task)
            .filter(Task.assigned_agent == role, Task.title == "Fix failing build/test run", Task.created_at >= since)
            .count()
        )
        return rejection_count + repair_count
    finally:
        db.close()


def collect_evidence(role: str, window_days: int) -> dict:
    since = utc_now() - timedelta(days=window_days)
    db = SessionLocal()
    try:
        rejections = (
            db.query(Approval, Task)
            .join(Task, Approval.task_id == Task.id)
            .filter(Task.assigned_agent == role, Approval.status == "REJECTED", Approval.decided_at >= since)
            .order_by(Approval.decided_at.desc())
            .all()
        )
        rejection_notes = [approval.decision_notes or "" for approval, _task in rejections]

        repair_tasks = (
            db.query(Task)
            .filter(Task.assigned_agent == role, Task.title == "Fix failing build/test run", Task.created_at >= since)
            .order_by(Task.created_at.desc())
            .all()
        )
        repair_descriptions = [task.description or "" for task in repair_tasks]

        project_id = None
        if rejections:
            project_id = rejections[0][1].project_id
        elif repair_tasks:
            project_id = repair_tasks[0].project_id

        return {
            "role": role,
            "window_days": window_days,
            "project_id": project_id,
            "rejection_notes": rejection_notes,
            "repair_descriptions": repair_descriptions,
            "rejection_count": len(rejections),
            "repair_count": len(repair_tasks),
        }
    finally:
        db.close()
```

`project_id` is taken from the most recently decided rejection's task (or, absent any rejections, the most recent repair task) — this is the project most representative of the current evidence, and satisfies the schema's `NOT NULL` requirement on `Task.project_id`/`Approval.task_id` once a proposal is turned into a real task/approval in Task 9. Update the corresponding test in Step 1 above (`test_coach_service_collects_rejection_evidence_text`) to also assert `evidence["project_id"]` is not `None` when `_seed_task_with_rejected_approval` has been called, since the helper's seeded task always belongs to a real seeded project.

`rejection_and_repair_points` identifies build-repair tasks by their exact hardcoded title `"Fix failing build/test run"` (set verbatim in `services/build_service.py::run_project_build`'s `TaskService.create_task(...)` call) rather than a dedicated flag — this matches how the codebase already identifies these tasks (there is no `Task.is_repair` column), and is a deliberate, minimal way to avoid a schema change here. If `services/build_service.py`'s fix-task title text ever changes, this string must be updated to match — a follow-up test in Task 5 will guard against silent drift by asserting the string is still shared.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coach_service_counts_rejection_points_for_role tests.test_foundation_services.FoundationServiceTests.test_coach_service_collects_rejection_evidence_text -v`
Expected: PASS

- [ ] **Step 5: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 6: Commit**

```bash
git add services/coach_service.py tests/test_foundation_services.py
git commit -m "feat: add evidence aggregation to coach_service"
```

---

### Task 5: Dedup/cooldown eligibility and proposal creation (`services/coach_service.py`, part 2)

**Files:**
- Modify: `services/coach_service.py` (add functions)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `rejection_and_repair_points`, `collect_evidence` (Task 4); `database.models.CoachingProposal` (Task 1); `llm.run_model`, `llm.model_for` (existing).
- Produces: `services.coach_service.is_eligible_for_proposal(role: str, fix_type: str, cooldown_days: int) -> bool`, `services.coach_service.create_proposal(role: str, fix_type: str, trigger_reason: str, evidence: dict) -> CoachingProposal`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_coach_repair_task_title_matches_build_service_constant(self):
        from services import build_service

        self.assertIn('"Fix failing build/test run"', open(build_service.__file__, encoding="utf-8").read())

    def test_coach_service_dedup_blocks_pending_duplicate(self):
        from database.db import SessionLocal
        from database.models import CoachingProposal
        from services import coach_service

        db = SessionLocal()
        try:
            db.add(CoachingProposal(target_role="backend", fix_type="prompt_addition", trigger_reason="threshold", status="PENDING"))
            db.commit()
        finally:
            db.close()

        self.assertFalse(coach_service.is_eligible_for_proposal("backend", "prompt_addition", cooldown_days=14))

    def test_coach_service_cooldown_blocks_recent_rejection_with_unchanged_evidence(self):
        from database.db import SessionLocal
        from database.models import CoachingProposal
        from database.time_utils import utc_now
        from services import coach_service

        db = SessionLocal()
        try:
            db.add(CoachingProposal(
                target_role="backend",
                fix_type="prompt_addition",
                trigger_reason="threshold",
                status="REJECTED",
                evidence_count_at_decision=3,
                decided_at=utc_now(),
            ))
            db.commit()
        finally:
            db.close()

        self._seed_task_with_rejected_approval(assigned_agent="backend")
        self._seed_task_with_rejected_approval(assigned_agent="backend")

        self.assertFalse(coach_service.is_eligible_for_proposal("backend", "prompt_addition", cooldown_days=14))

    def test_coach_service_fresh_evidence_reenables_eligibility_before_cooldown(self):
        from database.db import SessionLocal
        from database.models import CoachingProposal
        from database.time_utils import utc_now
        from services import coach_service

        db = SessionLocal()
        try:
            db.add(CoachingProposal(
                target_role="backend",
                fix_type="prompt_addition",
                trigger_reason="threshold",
                status="REJECTED",
                evidence_count_at_decision=1,
                decided_at=utc_now(),
            ))
            db.commit()
        finally:
            db.close()

        for _ in range(3):
            self._seed_task_with_rejected_approval(assigned_agent="backend")

        self.assertTrue(coach_service.is_eligible_for_proposal("backend", "prompt_addition", cooldown_days=14))

    def test_coach_service_create_proposal_persists_row(self):
        from services import coach_service

        self._seed_task_with_rejected_approval(assigned_agent="backend", notes="hardcoded secret found")
        evidence = coach_service.collect_evidence("backend", window_days=30)

        proposal = coach_service.create_proposal("backend", "prompt_addition", "threshold", evidence)

        self.assertIsNotNone(proposal.id)
        self.assertEqual(proposal.target_role, "backend")
        self.assertEqual(proposal.status, "PENDING")
        self.assertTrue(proposal.evidence_summary)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coach_repair_task_title_matches_build_service_constant tests.test_foundation_services.FoundationServiceTests.test_coach_service_dedup_blocks_pending_duplicate tests.test_foundation_services.FoundationServiceTests.test_coach_service_cooldown_blocks_recent_rejection_with_unchanged_evidence tests.test_foundation_services.FoundationServiceTests.test_coach_service_fresh_evidence_reenables_eligibility_before_cooldown tests.test_foundation_services.FoundationServiceTests.test_coach_service_create_proposal_persists_row -v`
Expected: FAIL — `is_eligible_for_proposal`/`create_proposal` don't exist yet.

- [ ] **Step 3: Add eligibility and proposal-creation functions**

Append to `services/coach_service.py`:

```python
from database.db import SessionLocal
from database.models import CoachingProposal
from database.time_utils import utc_now
from llm import model_for, run_model


def is_eligible_for_proposal(role: str, fix_type: str, cooldown_days: int) -> bool:
    db = SessionLocal()
    try:
        pending = (
            db.query(CoachingProposal)
            .filter(CoachingProposal.target_role == role, CoachingProposal.fix_type == fix_type, CoachingProposal.status == "PENDING")
            .first()
        )
        if pending is not None:
            return False

        last_rejected = (
            db.query(CoachingProposal)
            .filter(CoachingProposal.target_role == role, CoachingProposal.fix_type == fix_type, CoachingProposal.status == "REJECTED")
            .order_by(CoachingProposal.decided_at.desc())
            .first()
        )
        if last_rejected is None:
            return True

        cooldown_elapsed = last_rejected.decided_at is not None and (utc_now() - last_rejected.decided_at).days >= cooldown_days
        if cooldown_elapsed:
            return True

        current_points = rejection_and_repair_points(role, window_days=30)
        return current_points > (last_rejected.evidence_count_at_decision or 0)
    finally:
        db.close()


def _draft_proposal_text(role: str, evidence: dict) -> tuple[str, str]:
    prompt = (
        f"You are the Coach Agent reviewing the '{role}' role's recent performance history.\n\n"
        f"Rejection notes:\n{evidence.get('rejection_notes')}\n\n"
        f"Build-repair task descriptions:\n{evidence.get('repair_descriptions')}\n\n"
        "Classify this pattern as either 'prompt_addition' (a repeated same-kind mistake, fixable with a rule addition) "
        "or 'model_upgrade' (varied/complex failures suggesting a capability ceiling). "
        "Then draft a concise evidence summary and a concrete suggested diff for the fix. "
        "Respond with exactly two sections, 'EVIDENCE SUMMARY:' and 'SUGGESTED DIFF:'."
    )
    model = model_for("coach", "qwen2.5:3b")
    response = run_model(model, prompt)
    if "SUGGESTED DIFF:" in response:
        summary, diff = response.split("SUGGESTED DIFF:", 1)
    else:
        summary, diff = response, ""
    return summary.replace("EVIDENCE SUMMARY:", "").strip(), diff.strip()


def create_proposal(role: str, fix_type: str, trigger_reason: str, evidence: dict) -> CoachingProposal:
    evidence_summary, proposed_diff = _draft_proposal_text(role, evidence)

    db = SessionLocal()
    try:
        proposal = CoachingProposal(
            target_role=role,
            fix_type=fix_type,
            trigger_reason=trigger_reason,
            evidence_summary=evidence_summary,
            proposed_diff=proposed_diff,
            project_id=evidence.get("project_id"),
            status="PENDING",
        )
        db.add(proposal)
        db.commit()
        db.refresh(proposal)
        return proposal
    finally:
        db.close()
```

Note: `evidence_count_at_decision` is written when a proposal is later rejected (Task 9's job), not at creation time — `create_proposal` leaves it `None` per the model default, matching Task 1's test expectation.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coach_repair_task_title_matches_build_service_constant tests.test_foundation_services.FoundationServiceTests.test_coach_service_dedup_blocks_pending_duplicate tests.test_foundation_services.FoundationServiceTests.test_coach_service_cooldown_blocks_recent_rejection_with_unchanged_evidence tests.test_foundation_services.FoundationServiceTests.test_coach_service_fresh_evidence_reenables_eligibility_before_cooldown tests.test_foundation_services.FoundationServiceTests.test_coach_service_create_proposal_persists_row -v`
Expected: PASS. `test_coach_service_create_proposal_persists_row` calls the real `run_model`, which requires a reachable local Ollama instance — if this fails in a sandboxed/CI environment, mock `services.coach_service.run_model` to return a fixed string like `"EVIDENCE SUMMARY:\ntest summary\nSUGGESTED DIFF:\ntest diff"` for this test instead, and note the reason in your task report.

- [ ] **Step 5: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 6: Commit**

```bash
git add services/coach_service.py tests/test_foundation_services.py
git commit -m "feat: add proposal dedup/cooldown eligibility and creation to coach_service"
```

---

### Task 6: `coach_review` job type and enqueue helper

**Files:**
- Modify: `services/job_worker.py` (dispatch + import)
- Modify: `services/coach_service.py` (add `run_coach_review`, `enqueue_coach_review`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `services.job_service.create_job`, `services.job_queue.start_job_or_queue` (existing).
- Produces: `services.coach_service.enqueue_coach_review(target_role: str | None, trigger_reason: str) -> int` (returns the created `Job.id`); `services.coach_service.run_coach_review(job, payload: dict) -> dict`; `job_worker.py` dispatches `job_type == "coach_review"` to it.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_coach_service_enqueue_creates_pending_job(self):
        from unittest.mock import patch

        from database.db import SessionLocal
        from database.models import Job
        from services import coach_service

        with patch("services.coach_service.start_job_or_queue") as mock_start:
            job_id = coach_service.enqueue_coach_review("backend", "threshold")
        mock_start.assert_called_once_with(job_id)

        db = SessionLocal()
        try:
            job = db.query(Job).filter(Job.id == job_id).first()
            self.assertIsNotNone(job)
            self.assertEqual(job.job_type, "coach_review")
            self.assertEqual(job.status, "PENDING")
            import json
            payload = json.loads(job.payload_json)
            self.assertEqual(payload["target_role"], "backend")
            self.assertEqual(payload["trigger_reason"], "threshold")
        finally:
            db.close()

    def test_run_coach_review_creates_proposal_when_eligible_and_over_threshold(self):
        from unittest.mock import MagicMock, patch

        from services import coach_service

        self._seed_task_with_rejected_approval(assigned_agent="backend", notes="hardcoded secret")
        for _ in range(5):
            self._seed_task_with_rejected_approval(assigned_agent="backend", notes="hardcoded secret again")

        job = MagicMock(id=1, project_id=None)
        with patch("services.coach_service._draft_proposal_text", return_value=("summary", "diff")):
            result = coach_service.run_coach_review(job, {"target_role": "backend", "trigger_reason": "threshold"})

        self.assertEqual(result["status"], "PROPOSAL_CREATED")

    def test_job_worker_dispatches_coach_review(self):
        from unittest.mock import MagicMock, patch

        from services import job_worker

        with patch("services.job_worker.get_job") as mock_get_job, \
             patch("services.job_worker.mark_running") as mock_mark_running, \
             patch("services.job_worker.should_cancel", return_value=False), \
             patch("services.job_worker.job_payload", return_value={"target_role": "backend", "trigger_reason": "threshold"}), \
             patch("services.job_worker.record_job_event"), \
             patch("services.job_worker.mark_completed") as mock_mark_completed, \
             patch("services.job_worker.run_coach_review", return_value={"status": "NO_ACTION"}) as mock_run_coach_review, \
             patch("services.job_worker.ensure_schema"), \
             patch("services.job_worker.set_process_id"):
            job = MagicMock(id=1, project_id=None, job_type="coach_review", title="Coach review")
            mock_get_job.return_value = job
            mock_mark_running.return_value = job

            job_worker.run_job(1)

        mock_run_coach_review.assert_called_once()
        mock_mark_completed.assert_called_once()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coach_service_enqueue_creates_pending_job tests.test_foundation_services.FoundationServiceTests.test_run_coach_review_creates_proposal_when_eligible_and_over_threshold tests.test_foundation_services.FoundationServiceTests.test_job_worker_dispatches_coach_review -v`
Expected: FAIL — `enqueue_coach_review`/`run_coach_review` don't exist; `job_worker` has no `coach_review` branch (raises `ValueError: Unsupported job type`).

- [ ] **Step 3: Add `enqueue_coach_review` and `run_coach_review` to `services/coach_service.py`**

Append:

```python
from services.job_service import create_job
from services.job_queue import start_job_or_queue
from services.settings_service import get_settings


def enqueue_coach_review(target_role: str | None, trigger_reason: str) -> int:
    title = f"Coach review: {target_role}" if target_role else "Coach review: full roster"
    job = create_job("coach_review", title, payload={"target_role": target_role, "trigger_reason": trigger_reason})
    start_job_or_queue(job.id)
    return job.id


def run_coach_review(job, payload: dict) -> dict:
    settings = get_settings()
    cooldown_days = settings["coaching_cooldown_days"]
    window_days = settings["coaching_review_interval_days"] * 4  # a wider evidence window than the review cadence itself

    target_role = payload.get("target_role")
    roles = [target_role] if target_role else list(_all_engineering_and_reviewable_roles())

    created = []
    for role in roles:
        evidence = collect_evidence(role, window_days=window_days)
        if not evidence["rejection_notes"] and not evidence["repair_descriptions"]:
            continue

        fix_type = "model_upgrade" if len(set(evidence["rejection_notes"])) > 2 else "prompt_addition"
        if not is_eligible_for_proposal(role, fix_type, cooldown_days=cooldown_days):
            continue

        proposal = create_proposal(role, fix_type, payload.get("trigger_reason", "scheduled"), evidence)
        created.append(proposal.id)

    if not created:
        return {"status": "NO_ACTION"}
    return {"status": "PROPOSAL_CREATED", "proposal_ids": created}


def _all_engineering_and_reviewable_roles() -> list[str]:
    from agents.registry import AGENT_PROFILES

    return [key for key in AGENT_PROFILES if key not in {"coach", "manager"}]
```

The `fix_type` heuristic here (`model_upgrade` when there are more than 2 *distinct* rejection-note strings, else `prompt_addition`) is a simple, testable proxy for "varied vs. same-kind mistakes" ahead of the LLM call — `_draft_proposal_text` (Task 5) still makes the nuanced judgment and can override this in its own summary text; this heuristic only decides which `fix_type` label gets stored on the row before the LLM drafts the actual content. Import `collect_evidence`, `is_eligible_for_proposal`, and `create_proposal` are already defined earlier in this same file from Tasks 4-5 — no new imports needed for those three.

- [ ] **Step 4: Wire the dispatch in `job_worker.py`**

Add to the import block at the top of `services/job_worker.py`:

```python
from services.coach_service import run_coach_review
```

Add a new branch to the `if/elif` chain in `run_job` (after the existing `elif job.job_type == "autopilot":` block, before the final `else:`):

```python
    elif job.job_type == "coach_review":
        result = run_coach_review(job, payload)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coach_service_enqueue_creates_pending_job tests.test_foundation_services.FoundationServiceTests.test_run_coach_review_creates_proposal_when_eligible_and_over_threshold tests.test_foundation_services.FoundationServiceTests.test_job_worker_dispatches_coach_review -v`
Expected: PASS

- [ ] **Step 6: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. Watch for a circular import: `services/coach_service.py` imports `agents.registry` (inside `_all_engineering_and_reviewable_roles`, already function-local/deferred) and `services/job_worker.py` imports `services.coach_service` at module level — if this produces an `ImportError`, check whether `services/coach_service.py` itself is reachable from `agents/registry.py`'s own import chain (it should not be, since nothing in `agents/registry.py`'s existing imports touches `coach_service`); if a cycle is found, apply the same deferred-import pattern used elsewhere in this codebase (e.g. `llm.py::_agent_profiles()`) rather than restructuring the dispatch.

- [ ] **Step 7: Commit**

```bash
git add services/coach_service.py services/job_worker.py tests/test_foundation_services.py
git commit -m "feat: add coach_review job type and enqueue helper"
```

---

### Task 7: Wire threshold and security-immediate triggers

**Files:**
- Modify: `services/task_service.py:198-212` (`TaskService.decide_approval`)
- Modify: `services/job_worker.py` (security JobEvent hook from Task 3)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `services.coach_service.enqueue_coach_review`, `services.coach_service.rejection_and_repair_points` (Tasks 4/6); `services.settings_service.get_settings`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_decide_approval_enqueues_coach_review_over_threshold(self):
        from unittest.mock import patch

        from services.task_service import TaskService

        task_id = self._seed_task_with_rejected_approval(assigned_agent="backend")
        for _ in range(5):
            self._seed_task_with_rejected_approval(assigned_agent="backend")

        from database.db import SessionLocal
        from database.models import Approval

        db = SessionLocal()
        try:
            approval = db.query(Approval).filter(Approval.task_id == task_id).first()
            approval_id = approval.id
        finally:
            db.close()

        with patch("services.task_service.enqueue_coach_review") as mock_enqueue:
            TaskService.decide_approval(approval_id, "REJECTED", "another rejection")

        mock_enqueue.assert_called_once()
        args, kwargs = mock_enqueue.call_args
        self.assertEqual((args + tuple(kwargs.values()))[0], "backend")

    def test_decide_approval_does_not_enqueue_under_threshold(self):
        from unittest.mock import patch

        from services.task_service import TaskService

        task_id = self._seed_task_with_rejected_approval(assigned_agent="frontend")

        from database.db import SessionLocal
        from database.models import Approval

        db = SessionLocal()
        try:
            approval = db.query(Approval).filter(Approval.task_id == task_id).first()
            approval_id = approval.id
        finally:
            db.close()

        with patch("services.task_service.enqueue_coach_review") as mock_enqueue:
            TaskService.decide_approval(approval_id, "REJECTED", "a single rejection")

        mock_enqueue.assert_not_called()

    def test_security_job_event_hook_triggers_immediate_coach_review(self):
        from unittest.mock import MagicMock, patch

        from services import job_worker

        job = MagicMock(id=1, project_id=1)
        fake_build_result = {
            "status": "PASSED",
            "fix_task_id": None,
            "security": {"findings": [{"severity": "LOW", "message": "example finding"}]},
        }

        with patch("services.job_worker.run_project_build", return_value=fake_build_result), \
             patch("services.job_worker.record_job_event"), \
             patch("services.job_worker.enqueue_coach_review") as mock_enqueue:
            job_worker.run_build_with_repairs(job, {"max_fix_attempts": 1, "auto_fix": False})

        mock_enqueue.assert_called_once()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_decide_approval_enqueues_coach_review_over_threshold tests.test_foundation_services.FoundationServiceTests.test_decide_approval_does_not_enqueue_under_threshold tests.test_foundation_services.FoundationServiceTests.test_security_job_event_hook_triggers_immediate_coach_review -v`
Expected: FAIL — `enqueue_coach_review` not imported/called in either target file yet.

- [ ] **Step 3: Hook `TaskService.decide_approval`**

In `services/task_service.py`, add the import at the top of the file:

```python
from services.coach_service import enqueue_coach_review
from services.settings_service import get_settings
```

Change `decide_approval` (currently):

```python
    @staticmethod
    def decide_approval(approval_id, status, notes=""):
        db = SessionLocal()
        try:
            approval = db.query(Approval).filter(Approval.id == approval_id).first()
            if approval is None:
                return None
            approval.status = status
            approval.decision_notes = notes
            approval.decided_at = utc_now()
            db.commit()
            db.refresh(approval)
            return approval
        finally:
            db.close()
```

to:

```python
    @staticmethod
    def decide_approval(approval_id, status, notes=""):
        db = SessionLocal()
        try:
            approval = db.query(Approval).filter(Approval.id == approval_id).first()
            if approval is None:
                return None
            approval.status = status
            approval.decision_notes = notes
            approval.decided_at = utc_now()
            db.commit()
            db.refresh(approval)
            task_id = approval.task_id
        finally:
            db.close()

        if status == "REJECTED":
            db = SessionLocal()
            try:
                task = db.query(Task).filter(Task.id == task_id).first()
                role = task.assigned_agent if task else None
            finally:
                db.close()

            if role:
                from services.coach_service import rejection_and_repair_points

                threshold = get_settings()["coaching_threshold"]
                if rejection_and_repair_points(role, window_days=30) >= threshold:
                    enqueue_coach_review(role, "threshold")

        return approval
```

Note the deferred `from services.coach_service import rejection_and_repair_points` inside the `if status == "REJECTED":` block rather than at module level — check whether `services/coach_service.py` importing `services.task_service` anywhere (it does not, per Tasks 4-6) would create a cycle with a top-level import here; if the full-suite run in Step 5 passes cleanly with a top-level import instead (alongside `enqueue_coach_review`, already imported at the top per this step), prefer the top-level import for consistency — only keep it function-local if a circular-import error appears.

- [ ] **Step 4: Hook the security JobEvent path in `job_worker.py`**

In `services/job_worker.py`, add to the imports:

```python
from services.coach_service import enqueue_coach_review
from services.settings_service import get_settings
```

Extend the security-finding block added in Task 3 Step 4:

```python
    security = (build_result or {}).get("security") or {}
    security_findings = security.get("findings") or []
    if security_findings:
        record_job_event(
            job.id,
            job.project_id,
            f"Security scan found {len(security_findings)} finding(s).",
            level="SECURITY",
            data={"findings": security_findings},
        )
        fix_task_id = (build_result or {}).get("fix_task_id")
        if fix_task_id:
            from database.db import SessionLocal
            from database.models import Task as TaskModel

            db = SessionLocal()
            try:
                task = db.query(TaskModel).filter(TaskModel.id == fix_task_id).first()
                role = task.assigned_agent if task else None
            finally:
                db.close()
        else:
            role = None

        if role:
            enqueue_coach_review(role, "security_finding")
```

This uses the build's own `fix_task_id` (set only when the build actually failed and a fix task was created) to identify which role's work the security finding is attributed to. If `fix_task_id` is `None` (the build passed despite a non-blocking LOW/MEDIUM finding — the common case this task exists to catch), there is no specific role to attribute the finding to from this build attempt alone; in that case, skip enqueuing a per-role review here (`role` stays `None`) — check whether the project has a more reliable "which role touched these files" signal (e.g. the project's most recently completed `AgentRun`) and use your judgment on whether that's worth adding, but do not block this task on it if it would require broader investigation than this task's scope; a `NEEDS_CONTEXT` report back describing the tradeoff is the right move if you're unsure.

- [ ] **Step 5: Run tests to verify they pass, then the full suite**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_decide_approval_enqueues_coach_review_over_threshold tests.test_foundation_services.FoundationServiceTests.test_decide_approval_does_not_enqueue_under_threshold tests.test_foundation_services.FoundationServiceTests.test_security_job_event_hook_triggers_immediate_coach_review -v`
Expected: PASS

Then run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 6: Commit**

```bash
git add services/task_service.py services/job_worker.py tests/test_foundation_services.py
git commit -m "feat: wire threshold and security-immediate coach review triggers"
```

---

### Task 8: Backend scheduler thread for the full roster review

**Files:**
- Create: `services/coach_scheduler.py`
- Modify: `api/main.py` (startup hook)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Produces: `services.coach_scheduler.maybe_run_scheduled_review() -> bool` (returns whether it enqueued a review), `services.coach_scheduler.start_scheduler_thread() -> None`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def test_scheduler_enqueues_when_interval_elapsed(self):
        from unittest.mock import patch

        from database.db import SessionLocal
        from database.models import Setting
        from database.time_utils import utc_now
        from services import coach_scheduler

        db = SessionLocal()
        try:
            db.add(Setting(key="coach_last_scheduled_review_at", value=(utc_now().isoformat())))
            db.commit()
        finally:
            db.close()

        with patch("services.coach_scheduler.get_settings", return_value={"coaching_review_interval_days": 0}), \
             patch("services.coach_scheduler.enqueue_coach_review") as mock_enqueue:
            result = coach_scheduler.maybe_run_scheduled_review()

        self.assertTrue(result)
        mock_enqueue.assert_called_once_with(None, "scheduled")

    def test_scheduler_skips_when_interval_not_elapsed(self):
        from unittest.mock import patch

        from database.db import SessionLocal
        from database.models import Setting
        from database.time_utils import utc_now
        from services import coach_scheduler

        db = SessionLocal()
        try:
            db.add(Setting(key="coach_last_scheduled_review_at", value=(utc_now().isoformat())))
            db.commit()
        finally:
            db.close()

        with patch("services.coach_scheduler.get_settings", return_value={"coaching_review_interval_days": 7}), \
             patch("services.coach_scheduler.enqueue_coach_review") as mock_enqueue:
            result = coach_scheduler.maybe_run_scheduled_review()

        self.assertFalse(result)
        mock_enqueue.assert_not_called()

    def test_scheduler_runs_first_time_with_no_prior_setting(self):
        from unittest.mock import patch

        from services import coach_scheduler

        with patch("services.coach_scheduler.get_settings", return_value={"coaching_review_interval_days": 7}), \
             patch("services.coach_scheduler.enqueue_coach_review") as mock_enqueue:
            result = coach_scheduler.maybe_run_scheduled_review()

        self.assertTrue(result)
        mock_enqueue.assert_called_once_with(None, "scheduled")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_scheduler_enqueues_when_interval_elapsed tests.test_foundation_services.FoundationServiceTests.test_scheduler_skips_when_interval_not_elapsed tests.test_foundation_services.FoundationServiceTests.test_scheduler_runs_first_time_with_no_prior_setting -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'services.coach_scheduler'`.

- [ ] **Step 3: Create `services/coach_scheduler.py`**

```python
import threading
import time

from database.db import SessionLocal
from database.models import Setting
from database.time_utils import utc_now
from services.coach_service import enqueue_coach_review
from services.settings_service import get_settings


SCHEDULER_SETTING_KEY = "coach_last_scheduled_review_at"
POLL_INTERVAL_SECONDS = 3600


def _last_review_at():
    db = SessionLocal()
    try:
        row = db.query(Setting).filter(Setting.key == SCHEDULER_SETTING_KEY).first()
        return row.value if row else None
    finally:
        db.close()


def _record_review_ran():
    db = SessionLocal()
    try:
        row = db.query(Setting).filter(Setting.key == SCHEDULER_SETTING_KEY).first()
        if row is None:
            row = Setting(key=SCHEDULER_SETTING_KEY, value=utc_now().isoformat())
            db.add(row)
        else:
            row.value = utc_now().isoformat()
        db.commit()
    finally:
        db.close()


def maybe_run_scheduled_review() -> bool:
    from datetime import datetime

    interval_days = get_settings()["coaching_review_interval_days"]
    last_at_raw = _last_review_at()

    if last_at_raw:
        last_at = datetime.fromisoformat(last_at_raw)
        elapsed_days = (utc_now() - last_at).total_seconds() / 86400
        if elapsed_days < interval_days:
            return False

    enqueue_coach_review(None, "scheduled")
    _record_review_ran()
    return True


def _scheduler_loop():
    while True:
        try:
            maybe_run_scheduled_review()
        except Exception:
            pass
        time.sleep(POLL_INTERVAL_SECONDS)


def start_scheduler_thread() -> None:
    thread = threading.Thread(target=_scheduler_loop, daemon=True)
    thread.start()
```

`maybe_run_scheduled_review` treats a missing `coach_last_scheduled_review_at` setting as "due now" (first run), matching `test_scheduler_runs_first_time_with_no_prior_setting`. The bare `except Exception: pass` in `_scheduler_loop` is intentional — a single failed check (e.g. a transient DB lock) must not kill the daemon thread for the rest of the process's life; this mirrors the existing tolerance-of-failure pattern in `job_worker.py::main`'s `finally` block, which also swallows errors from `start_next_queued_job()`.

- [ ] **Step 4: Start the scheduler at API startup**

In `api/main.py`, find the FastAPI app instantiation (`app = FastAPI(...)`) and the module-level `ensure_schema()` call already noted in research (`api/main.py:59`). Add, immediately after that `ensure_schema()` call:

```python
from services.coach_scheduler import start_scheduler_thread

start_scheduler_thread()
```

Place this as a plain module-level call (matching how `ensure_schema()` is already invoked at module level in this file), not inside a route handler — it must run exactly once, when the API process starts.

- [ ] **Step 5: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_scheduler_enqueues_when_interval_elapsed tests.test_foundation_services.FoundationServiceTests.test_scheduler_skips_when_interval_not_elapsed tests.test_foundation_services.FoundationServiceTests.test_scheduler_runs_first_time_with_no_prior_setting -v`
Expected: PASS

- [ ] **Step 6: Run the full suite**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS. Confirm importing `api/main.py` during test collection doesn't actually spawn a live background thread that interferes with other tests — if the test suite imports `api.main` anywhere (check `tests/test_foundation_services.py`'s import list from the research notes), the scheduler thread starting during import could run against the test's temporary SQLite DB; if this causes flakiness, guard the `start_scheduler_thread()` call behind an environment-variable check (e.g. skip when `DATABASE_URL` is already set to the test DB path, or introduce a simple `WACKO_DISABLE_SCHEDULER` env var checked before starting the thread) and document the guard clearly in a comment.

- [ ] **Step 7: Commit**

```bash
git add services/coach_scheduler.py api/main.py tests/test_foundation_services.py
git commit -m "feat: add backend scheduler thread for full roster coaching reviews"
```

---

### Task 9: Approval → self-filed Task, and CoachingProposal status lifecycle

**Files:**
- Modify: `services/coach_service.py` (add `submit_proposal_for_approval`, `apply_approved_proposal`, `mark_rejected`)
- Modify: `services/approval_routing.py` (extend `auto_decide_internal_approval`'s DONE-path / add a coaching-specific completion hook) — see Step 4 for the exact minimal touch point
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `services.approval_routing.create_routed_approval`, `services.task_service.TaskService.create_task`, `database.models.CoachingProposal` (Task 1).
- Produces: `services.coach_service.submit_proposal_for_approval(proposal_id: int) -> Approval`, `services.coach_service.apply_approved_proposal(proposal_id: int) -> Task`, `services.coach_service.mark_proposal_rejected(proposal_id: int, current_evidence_count: int) -> None`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_foundation_services.py`:

```python
    def _seed_project(self):
        from database.db import SessionLocal
        from database.models import Project

        db = SessionLocal()
        try:
            project = Project(name="Coach Lifecycle Test Project")
            db.add(project)
            db.commit()
            db.refresh(project)
            return project.id
        finally:
            db.close()

    def test_submit_proposal_for_approval_creates_ceo_approval(self):
        from database.db import SessionLocal
        from database.models import CoachingProposal
        from services import coach_service

        project_id = self._seed_project()
        db = SessionLocal()
        try:
            proposal = CoachingProposal(target_role="backend", fix_type="prompt_addition", trigger_reason="threshold", evidence_summary="3 rejections", proposed_diff="+ new rule", project_id=project_id)
            db.add(proposal)
            db.commit()
            db.refresh(proposal)
            proposal_id = proposal.id
        finally:
            db.close()

        approval = coach_service.submit_proposal_for_approval(proposal_id)

        self.assertEqual(approval.assigned_reviewer, "ceo")

        db = SessionLocal()
        try:
            refreshed = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
            self.assertEqual(refreshed.approval_id, approval.id)
        finally:
            db.close()

    def test_apply_approved_proposal_files_task_with_diff(self):
        from database.db import SessionLocal
        from database.models import CoachingProposal
        from services import coach_service

        project_id = self._seed_project()
        db = SessionLocal()
        try:
            proposal = CoachingProposal(target_role="backend", fix_type="prompt_addition", trigger_reason="threshold", evidence_summary="3 rejections", proposed_diff="+ never hardcode secrets", project_id=project_id)
            db.add(proposal)
            db.commit()
            db.refresh(proposal)
            proposal_id = proposal.id
        finally:
            db.close()

        task = coach_service.apply_approved_proposal(proposal_id)

        self.assertEqual(task.assigned_agent, "backend")
        self.assertIn("never hardcode secrets", task.description)

        db = SessionLocal()
        try:
            refreshed = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
            self.assertEqual(refreshed.resulting_task_id, task.id)
        finally:
            db.close()

    def test_mark_proposal_rejected_stores_evidence_snapshot(self):
        from database.db import SessionLocal
        from database.models import CoachingProposal
        from services import coach_service

        db = SessionLocal()
        try:
            proposal = CoachingProposal(target_role="backend", fix_type="prompt_addition", trigger_reason="threshold")
            db.add(proposal)
            db.commit()
            db.refresh(proposal)
            proposal_id = proposal.id
        finally:
            db.close()

        coach_service.mark_proposal_rejected(proposal_id, current_evidence_count=4)

        db = SessionLocal()
        try:
            refreshed = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
            self.assertEqual(refreshed.status, "REJECTED")
            self.assertEqual(refreshed.evidence_count_at_decision, 4)
            self.assertIsNotNone(refreshed.decided_at)
        finally:
            db.close()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_submit_proposal_for_approval_creates_ceo_approval tests.test_foundation_services.FoundationServiceTests.test_apply_approved_proposal_files_task_with_diff tests.test_foundation_services.FoundationServiceTests.test_mark_proposal_rejected_stores_evidence_snapshot -v`
Expected: FAIL — functions don't exist yet.

- [ ] **Step 3: Add the lifecycle functions to `services/coach_service.py`**

Append:

```python
from database.models import Approval
from services.task_service import TaskService


COACH_TARGET_FILE_OWNER = {
    "prompt_addition": "backend",
    "model_upgrade": "backend",
}


def submit_proposal_for_approval(proposal_id: int) -> Approval:
    db = SessionLocal()
    try:
        proposal = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
        target_role = proposal.target_role
        fix_type = proposal.fix_type
        evidence_summary = proposal.evidence_summary
        project_id = proposal.project_id
    finally:
        db.close()

    title = f"Coach proposal: {fix_type} for {target_role}"
    governance_task = TaskService.create_task(
        project_id,
        title,
        evidence_summary,
        assigned_agent="coach",
        priority="MEDIUM",
        requires_approval=True,
    )
    approval = TaskService.create_approval(
        governance_task.id,
        title,
        evidence_summary,
        assigned_reviewer="ceo",
    )

    db = SessionLocal()
    try:
        proposal = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
        proposal.approval_id = approval.id
        db.commit()
    finally:
        db.close()

    return approval


def apply_approved_proposal(proposal_id: int) -> "Task":
    db = SessionLocal()
    try:
        proposal = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
        target_role = proposal.target_role
        fix_type = proposal.fix_type
        proposed_diff = proposal.proposed_diff
        evidence_summary = proposal.evidence_summary
        project_id = proposal.project_id
    finally:
        db.close()

    owner_role = COACH_TARGET_FILE_OWNER.get(fix_type, "backend")
    task = TaskService.create_task(
        project_id,
        f"Coach-proposed fix for {target_role}: {fix_type}",
        (
            f"The Coach Agent proposed a {fix_type} for the '{target_role}' role based on this evidence:\n\n"
            f"{evidence_summary}\n\n"
            "Suggested diff (adapt as needed, apply the actual fix, then run the normal build/test/review cycle):\n\n"
            f"{proposed_diff}"
        ),
        assigned_agent=owner_role,
        priority="MEDIUM",
        requires_approval=True,
    )

    db = SessionLocal()
    try:
        proposal = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
        proposal.status = "APPROVED"
        proposal.resulting_task_id = task.id
        db.commit()
    finally:
        db.close()

    return task


def mark_proposal_rejected(proposal_id: int, current_evidence_count: int) -> None:
    db = SessionLocal()
    try:
        proposal = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
        proposal.status = "REJECTED"
        proposal.evidence_count_at_decision = current_evidence_count
        proposal.decided_at = utc_now()
        db.commit()
    finally:
        db.close()
```

`submit_proposal_for_approval` creates a real `governance_task` before creating the `Approval`, because `Approval.task_id` is `nullable=False` in this schema — every `Approval` in this codebase already follows this same "create a task, then approve it" shape (see `services/approval_routing.py::create_routed_approval`), so this isn't a new pattern, just Coach's own instance of it. Both the governance task and the eventual fix task use `proposal.project_id` (captured in Task 4/5 from the evidence itself), satisfying `Task.project_id`'s own `nullable=False` constraint without inventing a company-wide singleton project.

`COACH_TARGET_FILE_OWNER` is a small fixed mapping (per the spec's "a small fixed mapping" note) — both `fix_type` values currently route to `backend` since the only files a Coach proposal touches today (`services/ai_gateway.py`'s `role_rules`, `agents/registry.py`'s `model_fallback`) are both owned by `backend` per `services/agent_permissions.py::ROLE_SUMMARY`. Extend this mapping if a future proposal type targets a different file.

- [ ] **Step 4: Wire proposal completion into the approval-decision path**

The `CoachingProposal`'s own `Approval` needs to trigger `apply_approved_proposal`/`mark_proposal_rejected` when the CEO decides it — but `Approval` rows don't know they belong to a `CoachingProposal` (the relationship is one-directional: `CoachingProposal.approval_id` points at `Approval`, not the reverse). Add this check inside `TaskService.decide_approval` (the same function modified in Task 7 Step 3), immediately after the existing threshold-check block added in Task 7:

```python
        from database.models import CoachingProposal as CoachingProposalModel

        db = SessionLocal()
        try:
            proposal = db.query(CoachingProposalModel).filter(CoachingProposalModel.approval_id == approval_id).first()
            proposal_id = proposal.id if proposal else None
            proposal_role = proposal.target_role if proposal else None
        finally:
            db.close()

        if proposal_id is not None:
            from services.coach_service import apply_approved_proposal, mark_proposal_rejected, rejection_and_repair_points

            if status == "APPROVED":
                apply_approved_proposal(proposal_id)
            elif status == "REJECTED":
                current_count = rejection_and_repair_points(proposal_role, window_days=30) if proposal_role else 0
                mark_proposal_rejected(proposal_id, current_count)
```

`proposal_role` is captured alongside `proposal_id` in the same query, before the session closes — `proposal.target_role` is not accessible after `db.close()` otherwise, since SQLAlchemy detaches the object from its session at that point.

Similarly, `CoachingProposal.resulting_task_id`'s own task eventually needs its `status` to flow back to `CoachingProposal.status = "APPLIED"` once that task's approval completes — but that is a longer chain (task → its own Approval → decided → merged) already handled by the existing pipeline. Add one more check to the same block in `decide_approval`: after handling the `proposal_id is not None` branch above, separately check whether this `approval_id`'s underlying task is a `CoachingProposal.resulting_task_id` for some proposal, and if the task's approval is now `APPROVED`, set that proposal's `status = "APPLIED"`:

```python
        db = SessionLocal()
        try:
            applied_proposal = db.query(CoachingProposalModel).filter(CoachingProposalModel.resulting_task_id == task_id).first()
            applied_proposal_id = applied_proposal.id if applied_proposal else None
        finally:
            db.close()

        if applied_proposal_id is not None and status == "APPROVED":
            db = SessionLocal()
            try:
                proposal = db.query(CoachingProposalModel).filter(CoachingProposalModel.id == applied_proposal_id).first()
                proposal.status = "APPLIED"
                db.commit()
            finally:
                db.close()
```

`task_id` here refers to the same local variable captured earlier in `decide_approval` (from Task 7 Step 3's edit, `task_id = approval.task_id`) — reuse it, don't refetch.

- [ ] **Step 5: Run tests to verify they pass, then the full suite**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_submit_proposal_for_approval_creates_ceo_approval tests.test_foundation_services.FoundationServiceTests.test_apply_approved_proposal_files_task_with_diff tests.test_foundation_services.FoundationServiceTests.test_mark_proposal_rejected_stores_evidence_snapshot -v`
Expected: PASS

Then run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 6: Commit**

```bash
git add services/coach_service.py services/task_service.py tests/test_foundation_services.py
git commit -m "feat: wire coaching proposal approval lifecycle to the existing Task/Approval pipeline"
```

---

### Task 10: End-to-end integration test

**Files:**
- Test: `tests/test_foundation_services.py`

**Interfaces:** None new — this task only adds a test exercising the full chain built in Tasks 1-9.

- [ ] **Step 1: Write the integration test**

Append to `tests/test_foundation_services.py`:

```python
    def test_coach_agent_full_loop_evidence_to_applied_task(self):
        from unittest.mock import patch

        from database.db import SessionLocal
        from database.models import Approval, CoachingProposal
        from services import coach_service
        from services.task_service import TaskService

        for _ in range(6):
            self._seed_task_with_rejected_approval(assigned_agent="backend", notes="hardcoded secret found again")

        with patch("services.coach_service._draft_proposal_text", return_value=("Repeated hardcoded-secret rejections.", "+ never hardcode secrets, use env vars")):
            job = type("Job", (), {"id": 1, "project_id": None})()
            result = coach_service.run_coach_review(job, {"target_role": "backend", "trigger_reason": "threshold"})

        self.assertEqual(result["status"], "PROPOSAL_CREATED")
        proposal_id = result["proposal_ids"][0]

        approval = coach_service.submit_proposal_for_approval(proposal_id)

        with patch("services.coach_service.apply_approved_proposal") as mock_apply:
            TaskService.decide_approval(approval.id, "APPROVED", "Looks right, approved.")
        mock_apply.assert_called_once_with(proposal_id)

        db = SessionLocal()
        try:
            proposal = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
            self.assertEqual(proposal.status, "PENDING")  # mocked apply_approved_proposal never ran the real status flip
        finally:
            db.close()

        task = coach_service.apply_approved_proposal(proposal_id)
        self.assertEqual(task.assigned_agent, "backend")
        self.assertIn("never hardcode secrets", task.description)

        db = SessionLocal()
        try:
            proposal = db.query(CoachingProposal).filter(CoachingProposal.id == proposal_id).first()
            self.assertEqual(proposal.status, "APPROVED")
            self.assertEqual(proposal.resulting_task_id, task.id)
        finally:
            db.close()
```

Note: this test deliberately mocks `apply_approved_proposal` during the `decide_approval` call (to isolate "did the hook fire" from "does the hook's target function work," which is already covered by Task 9's own unit test), then calls the real `apply_approved_proposal` directly afterward to verify the end state. This avoids double-testing the same function two different ways while still proving the full chain — evidence accumulation → eligibility → proposal → approval-hook → task-filing — connects correctly end to end.

- [ ] **Step 2: Run the test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_coach_agent_full_loop_evidence_to_applied_task -v`
Expected: PASS

- [ ] **Step 3: Run the full suite one final time**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 4: Commit**

```bash
git add tests/test_foundation_services.py
git commit -m "test: add end-to-end integration test for the coach agent proposal loop"
```

---
