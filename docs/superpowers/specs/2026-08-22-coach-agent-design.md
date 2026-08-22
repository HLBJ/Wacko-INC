# Coach Agent: Self-Improvement Mechanism — Design

Status: Draft (pending user review)
Date: 2026-08-22

## Context

Wacko-INC's stated vision is a self-maintained, self-improving AI software company. Today, every agent's prompt (`role_rules` in `services/ai_gateway.py`) and model tier (`model_alias`/`model_fallback` in `agents/registry.py::AGENT_PROFILES`) is static — set once by hand and never revisited based on how the agent actually performs. There is no mechanism that observes an agent's failures over time and proposes a correction, despite the app already recording most of the signal that would be needed: `Approval` decisions (with `decision_notes`), `ApprovalComment`s, `AgentRun` status, `BuildRun`/`Job`/`JobEvent` records for build-repair cycles, and quality/security scan output attached to those jobs via `task_id`.

This spec adds a **Coach Agent**: a 12th, non-code-writing role whose sole job is to analyze this existing history, detect patterns worth acting on, and draft proposed fixes — which then go through the exact same human-approval and build/review pipeline every other piece of work in this app already goes through. Coach never edits a file itself.

## Goals

1. Detect recurring problems per role from signal the app already records — no new instrumentation needed to *capture* data, only new aggregation to *read* it.
2. Judge, per detected pattern, whether the right fix is a prompt correction (repeated same mistake) or a model-tier upgrade (varied/complex failures suggesting a capability ceiling), and let the Coach Agent (an LLM call) make that judgment rather than a fixed rule table.
3. Every proposed change requires explicit human approval before it takes effect — twice, in fact: once for the proposal itself, once for the resulting code change's own task approval.
4. Reuse the existing `Task`/`Approval`/build pipeline to apply changes — no new "hot patch" or runtime-override mechanism, keeping `AGENT_PROFILES`/`role_rules` as the only source of truth for prompts and model tiers (consistent with the just-completed roster-dedup work).
5. Don't nag: a rejected proposal enters a cooldown and isn't re-surfaced on unchanged evidence.

## Non-goals

- Fully automatic, unreviewed prompt/model changes. Every change requires two approval gates (proposal, then resulting task).
- A generic "agent performance dashboard" UI — this spec covers the detection/proposal/application pipeline; a dashboard is a separate, later feature if wanted.
- Cross-role learning (e.g. "frontend's fix should also apply to backend") — each proposal targets exactly one role.

**Revised during plan-writing research** (2026-08-22): the codebase has no backend scheduler and no persisted security-finding record independent of a build's pass/fail outcome. Two decisions were made to close these gaps rather than route around them — see "Backend scheduler" and "Security-finding instrumentation" under Architecture below. The original non-goal "no new telemetry/instrumentation" no longer holds in full: one new instrumentation point (a `JobEvent` per security scan, regardless of severity) is now explicitly in scope.

## Architecture

### New role: `coach`

Added to `agents/registry.py::AGENT_PROFILES` like any other role: `writes_code: False`, `reports_to: "manager"` (its findings feed Manager's existing reporting cycle the same way Marketing/Support already do), `model_alias`/`model_fallback` following the existing non-code-writing-role pattern. `coach` gets no file-write permissions under any stack's `role_extensions` — enforced the same way `_allowed_extensions_for` already gates every other role, just with an empty allowlist.

### Signal aggregation (`services/coach_service.py`)

For each role, over a rolling window (configurable via `Setting`, default 30 days or last N tasks, whichever is smaller), Coach queries:

- **Rejected approvals**: `Approval` rows with a rejected status, joined to `Task.assigned_agent`, reading `decision_notes` and any `ApprovalComment.comment` rows for the *why*.
- **Build-repair cycles**: `Job`/`JobEvent` rows for build-repair jobs (the `choose_fix_agent` path), joined via `task_id` back to `Task.assigned_agent` — a repair job's existence means that agent's first attempt needed correction.
- **Security findings**: `JobEvent.data_json`/`Job.output_text` from security-scan jobs, same join path.

**Scoring**: rejections and build-repairs each contribute 1 point toward a per-role rolling total. **Security findings do not accumulate — a single security finding fires an independent, immediate proposal on its own**, bypassing the point threshold entirely, since a security issue is not something to wait on.

**Categorization** (prompt-fix vs. model-upgrade): this judgment is made by the Coach Agent itself via an LLM call, not a fixed rule. Coach is given the aggregated evidence (the actual rejection/repair/finding text, not just counts) and asked to classify: if the evidence shows the *same kind* of mistake recurring with similar wording, it's a prompt-fix candidate; if failures are varied, complex, or repair required multiple escalating rounds already, it's a model-upgrade candidate. The prompt explicitly asks Coach to draft the actual proposed diff as part of its output, not just a prose description.

### Trigger mechanism

Research during plan-writing found this codebase has no backend scheduler at all — the closest thing ("Manager's periodic report") is actually the frontend polling `/api/company/digest` every 5 seconds; there is no server-side cadence to piggyback on, and no persisted security-finding record independent of a build's blocking pass/fail outcome. Both gaps are closed directly rather than narrowing the feature to fit around them:

- **Scheduled (new backend scheduler)**: a lightweight background thread, started once at API process startup, wakes on a fixed interval (e.g. every hour) and checks a `Setting`-tracked "last full roster review" timestamp. When the configured review interval (default 7 days, tunable via `Setting`) has elapsed, it enqueues a `coach_review` job (see Job integration below) covering all 11 roles. This is the first scheduler in the codebase — self-contained, no external dependency (no APScheduler/Celery), matching the project's "no limits on tokens, pure local, no added services" constraint.
- **Threshold-triggered**: checked synchronously, in-process, immediately after `TaskService.decide_approval` records a rejection (the single choke point both the internal-reviewer and CEO-decision paths already funnel through). If the affected role's rolling point total crosses the configured threshold (default 5, tunable via `Setting`), a `coach_review` job is enqueued immediately for that role.
- **Security-immediate**: checked synchronously immediately after the new security-scan `JobEvent` is recorded (see Security-finding instrumentation below). Any finding at all — not just build-blocking severities — fires a `coach_review` job immediately for the role that owns the affected file(s).

### Job integration

Coach's analysis (an LLM call, potentially slow) runs as a new `job_type == "coach_review"`, handled by `services/job_worker.py`'s existing dispatch (`elif job.job_type == "coach_review": result = run_coach_review(job, payload)`), created via the existing `services.job_service.create_job(...)` + `services.job_queue.start_job_or_queue(job.id)` pair every other async unit of work already uses. `payload` carries `{"target_role": ..., "trigger_reason": ...}` for threshold/security triggers, or `{"full_review": true}` for the scheduled path. This reuses the existing subprocess-per-job execution model rather than running LLM calls inline on a request thread or inside the new scheduler thread itself.

### Security-finding instrumentation

`services/build_service.py`'s existing call to `scan_project_security(project_id)` (inside `run_project_build`) is extended: regardless of whether the result is severe enough to block the build, a `JobEvent` is now always recorded for the scan (`record_job_event(job.id, job.project_id, "Security scan completed.", level="SECURITY", data={"findings": security.get("findings", [])})`) when any findings exist. The existing blocking-only behavior (synthesizing a failed `"wacko security review"` command in `command_results` for CRITICAL/HIGH findings) is unchanged — this only adds a persisted, queryable record for findings of *any* severity, which previously vanished entirely once a MEDIUM/LOW-only scan didn't block the build.

### Data model additions

```python
class CoachingProposal(Base):
    __tablename__ = "coaching_proposals"

    id = Column(Integer, primary_key=True)
    target_role = Column(String, nullable=False)
    fix_type = Column(String, nullable=False)               # "prompt_addition" | "model_upgrade"
    trigger_reason = Column(String, nullable=False)         # "security_finding" | "threshold" | "scheduled"
    evidence_summary = Column(Text, default="")             # Coach's written rationale, with example excerpts
    proposed_diff = Column(Text, default="")                # the actual suggested patch text
    evidence_count_at_decision = Column(Integer, nullable=True)
    status = Column(String, default="PENDING")              # PENDING -> APPROVED/REJECTED -> APPLIED
    approval_id = Column(Integer, ForeignKey("approvals.id"), nullable=True)
    resulting_task_id = Column(Integer, ForeignKey("tasks.id"), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    decided_at = Column(DateTime, nullable=True)
```

No other new tables — all evidence is read from existing tables (`Task`, `Approval`, `ApprovalComment`, `AgentRun`, `BuildRun`, `Job`, `JobEvent`).

### Dedup and cooldown

Before creating a new proposal, Coach checks for an existing `PENDING` proposal for the same `(target_role, fix_type)` pair — if found, no new proposal is created (avoids filing duplicates from a burst of similar failures).

For a `REJECTED` proposal, `evidence_count_at_decision` records how much evidence it was based on at rejection time. The same `(target_role, fix_type)` pair becomes eligible again when **either** a configurable cooldown period (default 14 days, tunable via `Setting`) has elapsed, **or** fresh evidence accumulates beyond the stored snapshot — whichever comes first. This means a rejection isn't a permanent veto, but unchanged evidence won't resurface and nag before the cooldown passes.

### Proposal → Approval → self-filed Task

1. Coach detects a trigger, drafts a `CoachingProposal` including the actual suggested diff text.
2. An `Approval` is created (reusing the existing model), `assigned_reviewer = "ceo"`, `reason` = the evidence summary — appears in the normal approval queue alongside task approvals. `CoachingProposal.approval_id` is set.
3. **On approval**: a `Task` is filed, `assigned_agent` = whichever role owns the target file (a small fixed mapping — e.g. `backend` owns `services/ai_gateway.py` and `agents/registry.py` edits, since backend already owns `services/`), with a description containing the proposed diff as a suggested starting point. `requires_approval = 1` — this task goes through the exact same implement → build/test → review → approval cycle as any human-requested task. `CoachingProposal.resulting_task_id` is set.
4. **On rejection**: `CoachingProposal.status = "REJECTED"`, `evidence_count_at_decision` snapshot stored, cooldown starts.
5. When the resulting task's own approval completes and merges, `CoachingProposal.status = "APPLIED"` — giving a full audit trail from evidence → proposal → code change.

## Testing

- Unit tests for the point-scoring/threshold logic (rejections/repairs accumulate, security findings bypass the threshold and fire immediately).
- Unit tests for the dedup/cooldown eligibility check (pending proposal blocks a duplicate; rejected proposal ineligible until cooldown OR fresh evidence; fresh evidence beyond the snapshot re-enables eligibility before cooldown elapses).
- Unit tests for the evidence-aggregation queries against fixture rows in `Task`/`Approval`/`ApprovalComment`/`Job`/`JobEvent`.
- An integration test exercising the full loop: seed rejected approvals for one role → run Coach's scheduled check → assert a `CoachingProposal` is created with the expected `fix_type` and a non-empty `proposed_diff`.
- Permission test: `coach` has zero allowed extensions under every stack, consistent with other non-code-writing roles.

## Known limitations (found during the final whole-branch review, 2026-08-22)

- **Security-finding evidence is not yet incorporated into `collect_evidence`.** The security-immediate trigger (a `JobEvent` recorded at `level="SECURITY"`) fires correctly, but `collect_evidence` only reads rejection notes and repair-task descriptions — it never queries the SECURITY `JobEvent` rows, so the actual finding text never reaches the LLM's evidence context. In practice this degrades rather than breaks: a build-blocking CRITICAL/HIGH finding already creates a repair task, which does surface as evidence through the existing path. A future iteration should extend `collect_evidence` to also query `JobEvent` rows at `level="SECURITY"` for the target role's recent jobs.
- **A coach-filed fix task lands in the evidence's own (generated) project, not the Wacko-INC repo itself.** `apply_approved_proposal` uses `proposal.project_id` — the project the triggering evidence came from — so the filed task instructs an agent to edit files like `services/ai_gateway.py` inside a generated project's directory, where that file doesn't exist. This means the resulting fix task is effectively a human-applied change request today, not a fully automated edit to Wacko-INC's own source. This is arguably a safety feature, not just a gap (nothing in this feature can currently auto-edit the Wacko-INC repo itself), but it means the pipeline's "same implement → build/test → review cycle as any other task" claim doesn't complete unattended. A future iteration could route coach fix tasks to a dedicated self-maintenance project whose `project_path` points at the Wacko-INC repo itself.

## Rollout safety

This is entirely additive: a new role, one new table, a new service, and hooks into existing trigger points (approval decisions, build-repair completion, security scans, Manager's reporting cadence). It produces only proposals gated behind two human-approval points (the proposal itself, then the resulting task's own approval) — there is no path for this mechanism to change agent behavior without explicit sign-off at both steps.
