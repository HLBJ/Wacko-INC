import json

from database.db import SessionLocal
from database.models import AgentRun, Approval, ApprovalComment, BuildRun, Task
from services.git_service import status as git_status
from services.project_completeness import audit_project_completeness
from services.project_quality import audit_python_project
from services.project_security import scan_project_security


def _parse_output_files(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return [value]
    return parsed if isinstance(parsed, list) else []


def _diff_summary(git: dict | None, max_chars: int = 12000) -> dict:
    if not git or not git.get("is_repo"):
        return {
            "available": False,
            "changed_files": [],
            "preview": "",
            "truncated": False,
            "message": "Project is not a Git repository yet.",
        }

    diff = "\n".join(
        item
        for item in [git.get("staged_diff", ""), git.get("diff", "")]
        if item
    )
    changed_files = [
        line[3:].strip()
        for line in (git.get("status") or "").splitlines()
        if len(line) > 3
    ]
    truncated = len(diff) > max_chars
    return {
        "available": True,
        "changed_files": changed_files,
        "preview": diff[:max_chars],
        "truncated": truncated,
        "message": "Diff preview is ready." if diff else "No file diff is currently available.",
    }


def list_comments_for_approval(approval_id: int) -> list[ApprovalComment]:
    db = SessionLocal()
    try:
        return (
            db.query(ApprovalComment)
            .filter(ApprovalComment.approval_id == approval_id)
            .order_by(ApprovalComment.created_at)
            .all()
        )
    finally:
        db.close()


def create_comment(approval_id: int, file_path: str, comment: str) -> ApprovalComment | None:
    db = SessionLocal()
    try:
        approval = db.query(Approval).filter(Approval.id == approval_id).first()
        if approval is None:
            return None
        row = ApprovalComment(approval_id=approval_id, file_path=file_path, comment=comment)
        db.add(row)
        db.commit()
        db.refresh(row)
        return row
    finally:
        db.close()


def delete_comment(approval_id: int, comment_id: int) -> bool:
    db = SessionLocal()
    try:
        row = (
            db.query(ApprovalComment)
            .filter(ApprovalComment.id == comment_id, ApprovalComment.approval_id == approval_id)
            .first()
        )
        if row is None:
            return False
        db.delete(row)
        db.commit()
        return True
    finally:
        db.close()


def format_review_feedback(comments: list[ApprovalComment], notes: str = "") -> str:
    sections = []
    if comments:
        lines = [f"- {item.file_path}: {item.comment}" for item in comments]
        sections.append("Reviewer feedback (per-file):\n" + "\n".join(lines))
    if notes:
        sections.append(f"Overall notes: {notes}")
    return "\n\n".join(sections)


def approval_review_package(approval_id: int) -> dict | None:
    db = SessionLocal()
    try:
        approval = db.query(Approval).filter(Approval.id == approval_id).first()
        if approval is None:
            return None

        task = db.query(Task).filter(Task.id == approval.task_id).first()
        latest_run = (
            db.query(AgentRun)
            .filter(AgentRun.task_id == approval.task_id)
            .order_by(AgentRun.created_at.desc())
            .first()
        )
        latest_build = None
        if task is not None:
            latest_build = (
                db.query(BuildRun)
                .filter(BuildRun.project_id == task.project_id)
                .order_by(BuildRun.created_at.desc())
                .first()
            )

        project_id = task.project_id if task else None
        project_path = task.project.project_path if task and task.project else ""
        branch_name = task.branch_name if task else ""
        git = git_status(project_id, project_path) if project_id else None
        quality = audit_python_project(project_id) if project_id else None
        completeness = audit_project_completeness(project_id) if project_id else None
        security = scan_project_security(project_id) if project_id else None
    finally:
        db.close()

    return {
        "approval": approval,
        "task": task,
        "latest_run": latest_run,
        "output_files": _parse_output_files(latest_run.output_files if latest_run else ""),
        "latest_build": latest_build,
        "git": git,
        "diff": _diff_summary(git),
        "quality": quality,
        "completeness": completeness,
        "security": security,
        "project_id": project_id,
        "project_path": project_path,
        "branch_name": branch_name,
        "comments": list_comments_for_approval(approval_id),
    }
