from database.db import SessionLocal
from database.models import AgentRun, Approval, BuildRun, EmailOutbox, FinanceEntry, Job, JobEvent, KnowledgeArticle, MetricEntry, Milestone, Opportunity, Project, SupportTicket, Task


class ProjectService:

    @staticmethod
    def create_project(name, description, project_path: str = "", stack: str = ""):
        db = SessionLocal()
        try:
            project = Project(
                name=name,
                description=description,
                project_path=project_path or "",
                stack=stack or "",
                status="ACTIVE"
            )
            db.add(project)
            db.commit()
            db.refresh(project)
            return project
        finally:
            db.close()

    @staticmethod
    def list_projects():
        db = SessionLocal()
        try:
            return db.query(Project).order_by(Project.created_at.desc()).all()
        finally:
            db.close()

    @staticmethod
    def get_project(project_id):
        db = SessionLocal()
        try:
            return db.query(Project).filter(Project.id == project_id).first()
        finally:
            db.close()

    @staticmethod
    def update_project(project_id: int, updates: dict):
        allowed = {"name", "description", "project_path", "status"}
        clean = {key: value for key, value in updates.items() if key in allowed and value is not None}
        if "name" in clean and not str(clean["name"]).strip():
            raise ValueError("Project name cannot be empty.")

        db = SessionLocal()
        try:
            project = db.query(Project).filter(Project.id == project_id).first()
            if project is None:
                return None
            for key, value in clean.items():
                setattr(project, key, value)
            db.commit()
            db.refresh(project)
            return project
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def delete_project(project_id: int):
        db = SessionLocal()
        try:
            project = db.query(Project).filter(Project.id == project_id).first()
            if project is None:
                return None

            task_ids = [row[0] for row in db.query(Task.id).filter(Task.project_id == project_id).all()]
            job_ids = [row[0] for row in db.query(Job.id).filter(Job.project_id == project_id).all()]

            if task_ids:
                db.query(Approval).filter(Approval.task_id.in_(task_ids)).delete(synchronize_session=False)
                db.query(AgentRun).filter(AgentRun.task_id.in_(task_ids)).delete(synchronize_session=False)
                db.query(Job).filter(Job.task_id.in_(task_ids)).delete(synchronize_session=False)

            if job_ids:
                db.query(JobEvent).filter(JobEvent.job_id.in_(job_ids)).delete(synchronize_session=False)

            db.query(JobEvent).filter(JobEvent.project_id == project_id).delete(synchronize_session=False)
            db.query(BuildRun).filter(BuildRun.project_id == project_id).delete(synchronize_session=False)
            db.query(EmailOutbox).filter(EmailOutbox.project_id == project_id).delete(synchronize_session=False)
            db.query(FinanceEntry).filter(FinanceEntry.project_id == project_id).delete(synchronize_session=False)
            db.query(MetricEntry).filter(MetricEntry.project_id == project_id).delete(synchronize_session=False)
            db.query(SupportTicket).filter(SupportTicket.project_id == project_id).delete(synchronize_session=False)
            db.query(KnowledgeArticle).filter(KnowledgeArticle.project_id == project_id).delete(synchronize_session=False)
            db.query(Milestone).filter(Milestone.project_id == project_id).delete(synchronize_session=False)
            db.query(Opportunity).filter(Opportunity.created_project_id == project_id).update(
                {"created_project_id": None},
                synchronize_session=False,
            )
            db.query(Task).filter(Task.project_id == project_id).delete(synchronize_session=False)
            db.delete(project)
            db.commit()
            return {"deleted": True, "project_id": project_id, "project_path": project.project_path}
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
