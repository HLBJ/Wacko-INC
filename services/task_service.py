import json

from agents.registry import AGENT_PROFILES
from database.db import SessionLocal
from database.models import AgentRun, Approval, Task
from database.time_utils import utc_now
from services.coach_service import enqueue_coach_review, rejection_and_repair_points
from services.settings_service import get_settings


def normalize_assigned_agent(agent_key: str | None) -> str:
    normalized = str(agent_key or "manager").strip().lower()
    return normalized if normalized in AGENT_PROFILES else "manager"


def agent_roles_for_task(task_id: int) -> list[str]:
    db = SessionLocal()
    try:
        task = db.query(Task).filter(Task.id == task_id).first()
        if task is None:
            return []
        return [normalize_assigned_agent(task.assigned_agent)]
    finally:
        db.close()


def agent_roles_for_project_tasks(
    project_id: int,
    skip_task_ids: set | None = None,
    runnable_statuses: set | None = None,
) -> list[str]:
    skip_task_ids = skip_task_ids or set()
    runnable_statuses = runnable_statuses or {"BACKLOG", "NEEDS_CHANGES"}
    db = SessionLocal()
    try:
        tasks = db.query(Task).filter(Task.project_id == project_id).all()
        roles = {
            normalize_assigned_agent(task.assigned_agent)
            for task in tasks
            if task.id not in skip_task_ids and task.status in runnable_statuses
        }
        return [key for key in AGENT_PROFILES.keys() if key in roles]
    finally:
        db.close()


class TaskService:

    @staticmethod
    def create_task(
        project_id,
        title,
        description,
        assigned_agent="manager",
        priority="MEDIUM",
        requires_approval=True,
        milestone_id=None,
        acceptance_criteria="",
    ):
        normalized_agent = normalize_assigned_agent(assigned_agent)
        db = SessionLocal()
        try:
            task = Task(
                project_id=project_id,
                title=title,
                description=description,
                assigned_agent=normalized_agent,
                priority=priority,
                requires_approval=1 if requires_approval else 0,
                milestone_id=milestone_id,
                acceptance_criteria=acceptance_criteria,
            )
            db.add(task)
            db.commit()
            db.refresh(task)
            return task
        finally:
            db.close()

    @staticmethod
    def list_tasks(project_id=None):
        db = SessionLocal()
        try:
            query = db.query(Task)
            if project_id is not None:
                query = query.filter(Task.project_id == project_id)
            return query.order_by(Task.created_at.desc()).all()
        finally:
            db.close()

    @staticmethod
    def update_status(task_id, status):
        db = SessionLocal()
        try:
            task = db.query(Task).filter(Task.id == task_id).first()
            if task is None:
                return None
            task.status = status
            db.commit()
            db.refresh(task)
            return task
        finally:
            db.close()

    @staticmethod
    def append_description(task_id, text):
        db = SessionLocal()
        try:
            task = db.query(Task).filter(Task.id == task_id).first()
            if task is None:
                return None
            existing = task.description or ""
            task.description = f"{existing}\n\n{text}" if existing else text
            db.commit()
            db.refresh(task)
            return task
        finally:
            db.close()

    @staticmethod
    def create_run(task_id, agent_name, input_text, branch_name=""):
        db = SessionLocal()
        try:
            run = AgentRun(
                task_id=task_id,
                agent_name=agent_name,
                status="RUNNING",
                input_text=input_text,
                branch_name=branch_name
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            return run
        finally:
            db.close()

    @staticmethod
    def update_branch(task_id, branch_name):
        db = SessionLocal()
        try:
            task = db.query(Task).filter(Task.id == task_id).first()
            if task is None:
                return None
            task.branch_name = branch_name
            db.commit()
            db.refresh(task)
            return task
        finally:
            db.close()

    @staticmethod
    def complete_run(run_id, output_text, status="COMPLETED", output_file=None, output_files=None):
        db = SessionLocal()
        try:
            run = db.query(AgentRun).filter(AgentRun.id == run_id).first()
            if run is None:
                return None
            run.status = status
            run.output_text = output_text
            if output_file is not None:
                run.output_file = output_file
            if output_files is not None:
                run.output_files = json.dumps(output_files)
            run.completed_at = utc_now()
            db.commit()
            db.refresh(run)
            return run
        finally:
            db.close()

    @staticmethod
    def list_runs(task_id=None):
        db = SessionLocal()
        try:
            query = db.query(AgentRun)
            if task_id is not None:
                query = query.filter(AgentRun.task_id == task_id)
            return query.order_by(AgentRun.created_at.desc()).all()
        finally:
            db.close()

    @staticmethod
    def create_approval(task_id, title, reason, assigned_reviewer="ceo"):
        db = SessionLocal()
        try:
            approval = Approval(
                task_id=task_id,
                title=title,
                reason=reason,
                assigned_reviewer=assigned_reviewer,
            )
            db.add(approval)
            db.commit()
            db.refresh(approval)
            return approval
        finally:
            db.close()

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
                threshold = get_settings()["coaching_threshold"]
                if rejection_and_repair_points(role, window_days=30) >= threshold:
                    enqueue_coach_review(role, "threshold")

        from database.models import CoachingProposal as CoachingProposalModel

        db = SessionLocal()
        try:
            proposal = db.query(CoachingProposalModel).filter(CoachingProposalModel.approval_id == approval_id).first()
            proposal_id = proposal.id if proposal else None
            proposal_role = proposal.target_role if proposal else None
        finally:
            db.close()

        if proposal_id is not None:
            from services.coach_service import apply_approved_proposal, mark_proposal_rejected

            if status == "APPROVED":
                apply_approved_proposal(proposal_id)
            elif status == "REJECTED":
                current_count = rejection_and_repair_points(proposal_role, window_days=30) if proposal_role else 0
                mark_proposal_rejected(proposal_id, current_count)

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

        return approval

    @staticmethod
    def list_approvals():
        db = SessionLocal()
        try:
            return db.query(Approval).order_by(Approval.created_at.desc()).all()
        finally:
            db.close()
