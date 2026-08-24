import json
from datetime import timedelta, timezone

from database.db import SessionLocal
from database.models import Approval, CoachingProposal, Job, Task
from database.time_utils import utc_now
from llm import model_for, run_model
from services.job_service import create_job
from services.job_queue import start_job_or_queue
from services.settings_service import get_settings


def list_coach_proposals(limit: int = 50):
    db = SessionLocal()
    try:
        return (
            db.query(CoachingProposal)
            .order_by(CoachingProposal.created_at.desc())
            .limit(limit)
            .all()
        )
    finally:
        db.close()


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

        decided_at = last_rejected.decided_at
        if decided_at is not None and decided_at.tzinfo is None:
            # SQLite drops tzinfo on round-trip, so a value written as UTC comes
            # back naive; treat it as UTC rather than comparing naive vs. aware.
            decided_at = decided_at.replace(tzinfo=timezone.utc)

        cooldown_elapsed = decided_at is not None and (utc_now() - decided_at).days >= cooldown_days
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


def enqueue_coach_review(target_role: str | None, trigger_reason: str) -> int:
    db = SessionLocal()
    try:
        candidates = (
            db.query(Job)
            .filter(Job.job_type == "coach_review", Job.status.in_(["PENDING", "RUNNING"]))
            .all()
        )
        for candidate in candidates:
            try:
                candidate_payload = json.loads(candidate.payload_json) if candidate.payload_json else {}
            except json.JSONDecodeError:
                candidate_payload = {}
            if candidate_payload.get("target_role") == target_role:
                return candidate.id
    finally:
        db.close()

    title = f"Coach review: {target_role}" if target_role else "Coach review: full roster"
    job = create_job("coach_review", title, payload={"target_role": target_role, "trigger_reason": trigger_reason})
    start_job_or_queue(job.id)
    return job.id


def run_coach_review(job, payload: dict) -> dict:
    target_role = payload.get("target_role")
    if target_role in {"coach", "manager"}:
        # These roles are never coaching targets (they're excluded from the
        # full-roster fan-out below too), but an explicit target_role="coach" can
        # still reach here if a coach governance-task's own approval gets
        # rejected enough times to cross the threshold. Bail out before doing
        # any evidence-gathering/proposal-creation work against them.
        return {"status": "NO_ACTION"}

    settings = get_settings()
    cooldown_days = settings["coaching_cooldown_days"]
    window_days = 30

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
        submit_proposal_for_approval(proposal.id)

    if not created:
        return {"status": "NO_ACTION"}
    return {"status": "PROPOSAL_CREATED", "proposal_ids": created}


def _all_engineering_and_reviewable_roles() -> list[str]:
    from agents.registry import AGENT_PROFILES

    return [key for key in AGENT_PROFILES if key not in {"coach", "manager"}]


COACH_TARGET_FILE_OWNER = {
    "prompt_addition": "backend",
    "model_upgrade": "backend",
}


def submit_proposal_for_approval(proposal_id: int) -> Approval:
    from services.task_service import TaskService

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
    from services.task_service import TaskService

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
        proposal.decided_at = utc_now()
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
