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


def reviewer_label(reviewer: str) -> str:
    return {
        "ceo": "CEO",
        "manager": "Manager Agent",
        "fullstack": "Senior Fullstack Engineer",
    }.get(reviewer, reviewer)


def create_routed_approval(task_id: int, agent_key: str, agent_name: str) -> Approval:
    reviewer = reviewer_for_agent(agent_key)
    approval = TaskService.create_approval(
        task_id,
        f"{reviewer_label(reviewer)} review: {agent_name}",
        f"{reviewer_label(reviewer)} must review the output from {agent_name} before it moves up the company approval chain.",
        assigned_reviewer=reviewer,
    )
    if reviewer != "ceo":
        auto_decide_internal_approval(approval.id)
    return approval


def auto_decide_internal_approval(approval_id: int) -> dict | None:
    db = SessionLocal()
    try:
        approval = db.query(Approval).filter(Approval.id == approval_id).first()
        if approval is None or approval.assigned_reviewer == "ceo" or approval.status != "PENDING":
            return None
        reviewer = approval.assigned_reviewer or "manager"
        task = db.query(Task).filter(Task.id == approval.task_id).first()
        task_id = task.id if task else None
        agent_key = task.assigned_agent if task else ""
    finally:
        db.close()

    review = approval_review_package(approval_id)
    decision = _internal_decision(reviewer, review)
    status = "APPROVED" if decision["ok"] else "REJECTED"
    notes = f"{reviewer_label(reviewer)} internal review: {decision['message']}"
    decided = TaskService.decide_approval(approval_id, status, notes)
    if decided is None or task_id is None:
        return None

    if status == "REJECTED":
        TaskService.update_status(task_id, "NEEDS_CHANGES")
        return {"approval_id": approval_id, "status": status, "message": decision["message"]}

    if reviewer == "fullstack" and agent_key in ENGINEERING_AGENTS:
        manager_approval = TaskService.create_approval(
            task_id,
            "Manager review: engineering work accepted by Senior Fullstack Engineer",
            "Senior Fullstack Engineer accepted this specialist output. Manager should review readiness and business alignment.",
            assigned_reviewer="manager",
        )
        auto_decide_internal_approval(manager_approval.id)
    else:
        TaskService.update_status(task_id, "DONE")

    return {"approval_id": approval_id, "status": status, "message": decision["message"]}


def _internal_decision(reviewer: str, review: dict | None) -> dict:
    if not review:
        return {"ok": False, "message": "Review package could not be loaded."}

    latest_run = review.get("latest_run")
    run_status = getattr(latest_run, "status", None)
    if run_status not in {"COMPLETED", "PASS", "PASSED"}:
        return {"ok": False, "message": f"Latest run is not complete ({run_status or 'unknown'})."}

    build_status = getattr(review.get("latest_build"), "status", None)
    if build_status == "FAILED":
        return {"ok": False, "message": "Latest build failed."}

    quality_status = (review.get("quality") or {}).get("status")
    completeness_status = (review.get("completeness") or {}).get("status")
    security_findings = (review.get("security") or {}).get("findings", [])
    blocking_security = any(item.get("severity") in {"CRITICAL", "HIGH"} for item in security_findings)

    if reviewer == "fullstack":
        if quality_status == "FAIL":
            return {"ok": False, "message": "Quality review is failing."}
        if completeness_status == "FAIL":
            return {"ok": False, "message": "Completeness review is failing."}
        if blocking_security:
            return {"ok": False, "message": "High-risk security findings remain."}
        return {"ok": True, "message": "Engineering output passed internal technical review."}

    return {"ok": True, "message": "Output accepted for the next company approval step."}
