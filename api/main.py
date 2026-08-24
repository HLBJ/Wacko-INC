import os
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from agents.registry import AGENT_PROFILES
from api.schemas import ApprovalCommentCreate, ApprovalDecision, BackupRestoreCreate, BranchActionCreate, BuildRunCreate, CompanyGoalCreate, EmailQueueCreate, FinanceEntryCreate, GitActionCreate, KnowledgeArticleCreate, KnowledgeArticleUpdate, MetricEntryCreate, MilestoneUpdate, OpportunityCreate, OpportunityUpdate, ProjectCreate, ProjectFileSave, ProjectUpdate, ProjectUpdateCreate, ProjectWorkflowCreate, SettingsUpdate, StackSuggestRequest, SupportTicketCreate, SupportTicketUpdate, TaskCreate
from database.db import SessionLocal
from database.models import AgentRun, Approval, BuildRun, EmailOutbox, Execution, FinanceEntry, Job, JobEvent, KnowledgeArticle, MetricEntry, Milestone, Opportunity, Project, Setting, SupportTicket, Task
from database.schema import ensure_schema, migration_status
from llm import model_preflight, ollama_health
from services.build_service import BUILD_REPAIR_ROLES, list_build_runs, run_project_build
from services.company_service import run_project_tasks, submit_company_goal, submit_project_update
from services.git_service import commit_if_changed as git_commit_if_changed
from services.git_service import commit as git_commit
from services.git_service import delete_branch as git_delete_branch
from services.git_service import init_repo as git_init_repo
from services.git_service import merge_branch as git_merge_branch
from services.git_service import revert_uncommitted as git_revert_uncommitted
from services.git_service import status as git_status
from services.ai_gateway import gateway_health
from services.agent_permissions import permission_summary
from services.approval_routing import reviewer_for_agent, reviewer_label
from services.approval_service import approval_review_package, create_comment, delete_comment, format_review_feedback, list_comments_for_approval
from services.architecture_contract import ensure_project_contract
from services.backup_service import create_backup, list_backups, restore_backup
from services.coach_service import enqueue_coach_review, list_coach_proposals
from services.company_report import build_company_digest, save_company_digest
from services.email_service import list_outbox, queue_email, send_email, send_queued
from services.finance_service import create_finance_entry, finance_summary, list_finance_entries
from services.job_service import cancel_job, create_job, get_job, job_payload, list_jobs, set_process_id
from services.job_queue import start_job_or_queue
from services.job_event_service import list_job_events
from services.knowledge_service import create_article, list_articles, search_articles, update_article
from services.metric_service import create_metric_entry, list_metric_entries, metric_summary
from services.orchestrator import run_task
from services.opportunity_service import create_opportunity, list_opportunities, mark_converted, opportunity_goal, update_opportunity
from services.project_file_service import list_project_files, read_project_file, write_project_file
from services.project_brief import build_project_brief, save_project_brief
from services.project_overview import project_overview
from services.project_quality import audit_python_project
from services.project_completeness import audit_project_completeness
from services.project_report import build_ceo_report, save_ceo_report
from services.project_security import scan_project_security
from services.project_service import ProjectService
from services.stack_registry import ToolchainUnavailableError, list_stacks, suggest_stack_for_goal
from services.roadmap_service import assign_tasks_to_milestones, ensure_project_roadmap, list_milestones, save_project_roadmap, update_milestone
from services.runtime_health import runtime_health, runtime_logs, smoke_test
from services.settings_service import get_settings, update_settings
from services.support_service import create_ticket, escalate_ticket, list_tickets, triage_ticket, update_ticket
from services.system_blueprint import ensure_project_blueprint
from services.task_service import TaskService, agent_roles_for_project_tasks, agent_roles_for_task
from services.coach_scheduler import start_scheduler_thread


APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"

ensure_schema()

# `tests/test_foundation_services.py` imports several route handlers directly from this
# module (e.g. `from api.main import list_agents`), which triggers this module's
# top-level code — including this scheduler start-up — during test collection. That
# test file points DATABASE_URL at a temporary on-disk SQLite DB shared across every
# test in the suite; a real background thread polling/writing against it during tests
# would be wasteful at best and a source of order-dependent flakiness at worst. The
# test file sets WACKO_DISABLE_SCHEDULER=1 before importing anything, so the guard
# below keeps the thread from ever starting under the test suite while still starting
# normally when the API process boots for real.
if not os.environ.get("WACKO_DISABLE_SCHEDULER"):
    start_scheduler_thread()

app = FastAPI(title="Wacko Inc OS", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def start_worker(job_id: int):
    return start_job_or_queue(job_id)


@app.get("/")
def dashboard():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "product": "Wacko Inc OS"}


@app.get("/api/runtime/health")
def runtime_health_check():
    return runtime_health()


@app.get("/api/runtime/logs")
def runtime_log_tail():
    return runtime_logs()


@app.post("/api/runtime/smoke-test")
def runtime_smoke_test():
    return smoke_test()


@app.get("/api/database/migrations")
def database_migrations():
    return migration_status()


@app.get("/api/ollama/health")
def check_ollama():
    return ollama_health()


@app.get("/api/ollama/preflight")
def check_ollama_preflight():
    return model_preflight()


@app.get("/api/ai-gateway/health")
def check_ai_gateway():
    return gateway_health()


@app.get("/api/settings")
def settings():
    return get_settings()


@app.put("/api/settings")
def update_app_settings(payload: SettingsUpdate):
    if hasattr(payload, "model_dump"):
        data = payload.model_dump(exclude_unset=True)
    else:
        data = payload.dict(exclude_unset=True)
    return update_settings(data)


@app.post("/api/admin/clear-database")
def clear_database():
    db = SessionLocal()
    try:
        for model in (Approval, AgentRun, BuildRun, JobEvent, Job, EmailOutbox, FinanceEntry, MetricEntry, SupportTicket, KnowledgeArticle, Milestone, Opportunity, Task, Project, Execution, Setting):
            db.query(model).delete()
        db.commit()
        return {"status": "cleared"}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@app.get("/api/agents")
def list_agents():
    return {
        key: {
            "name": value["name"],
            "title": value.get("title", value["name"]),
            "years_experience": value.get("years_experience", 20),
            "seniority": value.get("seniority", "20+ years of relevant senior experience."),
            "task_focus": value.get("task_focus", value["description"]),
            "description": value["description"],
            "capabilities": value["capabilities"],
            "permissions": permission_summary(key),
            "reports_to": reviewer_label(reviewer_for_agent(key)),
        }
        for key, value in AGENT_PROFILES.items()
    }


@app.get("/api/templates")
def templates():
    return list_stacks()


@app.post("/api/stacks/suggest")
def suggest_stack(payload: StackSuggestRequest):
    return {"suggested_stack": suggest_stack_for_goal(payload.goal)}


@app.post("/api/finance/entries")
def create_finance(payload: FinanceEntryCreate):
    return create_finance_entry(
        amount=payload.amount,
        entry_type=payload.entry_type,
        category=payload.category,
        description=payload.description,
        currency=payload.currency,
        project_id=payload.project_id,
    )


@app.get("/api/finance/entries")
def finance_entries(project_id: int | None = None, currency: str | None = None):
    return list_finance_entries(project_id=project_id, currency=currency)


@app.get("/api/finance/summary")
def get_finance_summary(project_id: int | None = None, currency: str = "ZAR"):
    return finance_summary(project_id=project_id, currency=currency)


@app.post("/api/metrics/entries")
def create_metric(payload: MetricEntryCreate):
    return create_metric_entry(
        metric_name=payload.metric_name,
        metric_value=payload.metric_value,
        unit=payload.unit,
        source=payload.source,
        notes=payload.notes,
        project_id=payload.project_id,
    )


@app.get("/api/metrics/entries")
def metric_entries(project_id: int | None = None, metric_name: str | None = None):
    return list_metric_entries(project_id=project_id, metric_name=metric_name)


@app.get("/api/metrics/summary")
def get_metric_summary(project_id: int | None = None):
    return metric_summary(project_id=project_id)


@app.post("/api/opportunities")
def create_startup_opportunity(payload: OpportunityCreate):
    return create_opportunity(payload.title, payload.problem, payload.target_customer, payload.proposed_solution)


@app.get("/api/opportunities")
def startup_opportunities(status: str | None = None):
    return list_opportunities(status=status)


@app.patch("/api/opportunities/{opportunity_id}")
def update_startup_opportunity(opportunity_id: int, payload: OpportunityUpdate):
    if hasattr(payload, "model_dump"):
        data = payload.model_dump(exclude_unset=True)
    else:
        data = payload.dict(exclude_unset=True)
    result = update_opportunity(opportunity_id, data)
    if result is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    return result


@app.post("/api/opportunities/{opportunity_id}/convert")
def convert_opportunity(opportunity_id: int, background_tasks: BackgroundTasks):
    db = SessionLocal()
    try:
        opportunity = db.query(Opportunity).filter(Opportunity.id == opportunity_id).first()
        if opportunity is None:
            raise HTTPException(status_code=404, detail="Opportunity not found")
        goal = opportunity_goal(opportunity)
    finally:
        db.close()

    preflight = model_preflight(["manager"])
    if not preflight["ok"]:
        raise HTTPException(status_code=503, detail=preflight)

    try:
        result = submit_company_goal(goal, auto_start=False, stack="auto")
    except ToolchainUnavailableError as exc:
        raise HTTPException(status_code=400, detail=exc.message)
    mark_converted(opportunity_id, result["project"].id)
    job = create_job(
        "agent_project_run",
        "Run project agents from opportunity",
        result["project"].id,
        input_text=goal,
        payload={
            "skip_task_ids": [result["planning_task"].id],
            "output_dir": result["project"].project_path,
        },
    )
    start_worker(job.id)
    result["auto_started"] = True
    result["job_id"] = job.id
    return result


@app.get("/api/company/digest")
def company_digest():
    return build_company_digest()


@app.post("/api/company/digest/save")
def save_digest():
    return save_company_digest()


@app.get("/api/coach/proposals")
def list_coach_proposals_endpoint():
    return list_coach_proposals()


@app.post("/api/admin/coach/review")
def trigger_coach_review(target_role: str | None = None):
    job_id = enqueue_coach_review(target_role, "manual")
    return {"job_id": job_id}


@app.post("/api/backups")
def create_database_backup():
    try:
        return create_backup()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/backups")
def backups():
    return list_backups()


@app.post("/api/backups/restore")
def restore_database_backup(payload: BackupRestoreCreate):
    if payload.confirm != "RESTORE":
        raise HTTPException(status_code=400, detail="Set confirm to RESTORE to restore a backup.")
    try:
        result = restore_backup(payload.backup_path)
        ensure_schema()
        return result
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/email/outbox")
def create_outbox_email(payload: EmailQueueCreate):
    return queue_email(
        payload.to_email,
        payload.subject,
        payload.body,
        project_id=payload.project_id,
        support_ticket_id=payload.support_ticket_id,
    )


@app.get("/api/email/outbox")
def email_outbox(status: str | None = None, project_id: int | None = None, limit: int = 200):
    return list_outbox(status=status, project_id=project_id, limit=limit)


@app.post("/api/email/outbox/{email_id}/send")
def send_outbox_email(email_id: int):
    result = send_email(email_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Email not found")
    return result


@app.post("/api/email/outbox/send-queued")
def send_queued_outbox():
    return send_queued()


@app.post("/api/knowledge-articles")
def create_knowledge_article(payload: KnowledgeArticleCreate):
    return create_article(payload.project_id, payload.title, payload.body, payload.tags)


@app.get("/api/knowledge-articles")
def knowledge_articles(project_id: int | None = None, status: str | None = "ACTIVE"):
    return list_articles(project_id=project_id, status=status)


@app.get("/api/knowledge-articles/search")
def knowledge_search(q: str, project_id: int | None = None, limit: int = 5):
    return search_articles(q, project_id=project_id, limit=limit)


@app.patch("/api/knowledge-articles/{article_id}")
def update_knowledge_article(article_id: int, payload: KnowledgeArticleUpdate):
    if hasattr(payload, "model_dump"):
        data = payload.model_dump(exclude_unset=True)
    else:
        data = payload.dict(exclude_unset=True)
    result = update_article(article_id, data)
    if result is None:
        raise HTTPException(status_code=404, detail="Knowledge article not found")
    return result


@app.get("/api/milestones")
def milestones(project_id: int | None = None):
    return list_milestones(project_id=project_id)


@app.post("/api/projects/{project_id}/roadmap")
def create_project_roadmap(project_id: int, overwrite: bool = False):
    result = ensure_project_roadmap(project_id, overwrite=overwrite)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/roadmap/assign-tasks")
def assign_project_tasks_to_roadmap(project_id: int):
    result = assign_tasks_to_milestones(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/roadmap/save")
def save_roadmap(project_id: int):
    result = save_project_roadmap(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.patch("/api/milestones/{milestone_id}")
def update_project_milestone(milestone_id: int, payload: MilestoneUpdate):
    if hasattr(payload, "model_dump"):
        data = payload.model_dump(exclude_unset=True)
    else:
        data = payload.dict(exclude_unset=True)
    result = update_milestone(milestone_id, data)
    if result is None:
        raise HTTPException(status_code=404, detail="Milestone not found")
    return result


@app.post("/api/support-tickets")
def create_support_ticket(payload: SupportTicketCreate):
    return create_ticket(payload.project_id, payload.sender_email, payload.subject, payload.body)


@app.get("/api/support-tickets")
def support_tickets(project_id: int | None = None, status: str | None = None):
    return list_tickets(project_id=project_id, status=status)


@app.post("/api/support-tickets/{ticket_id}/triage")
def triage_support_ticket(ticket_id: int):
    result = triage_ticket(ticket_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Support ticket not found")
    return result


@app.patch("/api/support-tickets/{ticket_id}")
def update_support_ticket(ticket_id: int, payload: SupportTicketUpdate):
    result = update_ticket(ticket_id, payload.status, payload.suggested_reply)
    if result is None:
        raise HTTPException(status_code=404, detail="Support ticket not found")
    return result


@app.post("/api/support-tickets/{ticket_id}/escalate")
def escalate_support_ticket(ticket_id: int):
    result = escalate_ticket(ticket_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Support ticket not found")
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@app.post("/api/projects")
def create_project(payload: ProjectCreate):
    return ProjectService.create_project(payload.name, payload.description, payload.project_path or "")


@app.get("/api/projects")
def list_projects():
    return ProjectService.list_projects()


@app.patch("/api/projects/{project_id}")
def update_project(project_id: int, payload: ProjectUpdate):
    if hasattr(payload, "model_dump"):
        data = payload.model_dump(exclude_unset=True)
    else:
        data = payload.dict(exclude_unset=True)
    try:
        result = ProjectService.update_project(project_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: int, confirm: str = ""):
    if confirm != "DELETE":
        raise HTTPException(status_code=400, detail="Set confirm to DELETE to delete a project.")
    result = ProjectService.delete_project(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.get("/api/projects/{project_id}/overview")
def get_project_overview(project_id: int):
    result = project_overview(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.get("/api/projects/{project_id}/ceo-report")
def get_project_ceo_report(project_id: int):
    result = build_ceo_report(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/ceo-report/save")
def save_project_ceo_report(project_id: int):
    result = save_ceo_report(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.get("/api/projects/{project_id}/files")
def project_files(project_id: int, include_notes: bool = True):
    result = list_project_files(project_id, include_notes)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.get("/api/projects/{project_id}/files/content")
def project_file_content(project_id: int, path: str):
    try:
        result = read_project_file(project_id, path)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="File not found")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.put("/api/projects/{project_id}/files/content")
def save_project_file_content(project_id: int, payload: ProjectFileSave):
    try:
        result = write_project_file(project_id, payload.path, payload.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.get("/api/projects/{project_id}/quality")
def project_quality(project_id: int):
    result = audit_python_project(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.get("/api/projects/{project_id}/completeness")
def project_completeness(project_id: int):
    result = audit_project_completeness(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.get("/api/projects/{project_id}/security")
def project_security(project_id: int):
    result = scan_project_security(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/architecture")
def project_architecture(project_id: int, overwrite: bool = False):
    result = ensure_project_contract(project_id, overwrite=overwrite)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/blueprint")
def project_blueprint(project_id: int, overwrite: bool = False):
    result = ensure_project_blueprint(project_id, overwrite=overwrite)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.get("/api/projects/{project_id}/brief")
def get_project_brief(project_id: int):
    result = build_project_brief(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/brief/save")
def save_project_brief_endpoint(project_id: int):
    result = save_project_brief(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/workflow")
def project_workflow(project_id: int, payload: ProjectWorkflowCreate, background_tasks: BackgroundTasks):
    project = ProjectService.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    workflow = payload.workflow.strip().lower()
    app_settings = get_settings()
    max_fix_attempts = payload.max_fix_attempts or app_settings["max_fix_attempts"]
    max_cycles = payload.max_cycles or app_settings["max_autopilot_cycles"]
    if workflow == "auto_next":
        overview = project_overview(project_id)
        if not overview:
            raise HTTPException(status_code=404, detail="Project not found")
        recommendation = overview.get("recommended_next_action") or {}
        if not recommendation.get("can_run", False):
            return {
                "status": "waiting",
                "workflow": workflow,
                "recommended": recommendation,
                "project_id": project_id,
            }
        workflow = recommendation.get("workflow", "release_check")

    if workflow == "run_agents":
        preflight = model_preflight(agent_roles_for_project_tasks(project_id))
        if not preflight["ok"]:
            raise HTTPException(status_code=503, detail=preflight)
        job = create_job("agent_project_run", "Run project agents", project_id)
        start_worker(job.id)
        return {"status": "started", "workflow": workflow, "requested_workflow": payload.workflow, "project_id": project_id, "job_id": job.id}

    if workflow == "full_cycle":
        preflight = model_preflight(agent_roles_for_project_tasks(project_id))
        if not preflight["ok"]:
            raise HTTPException(status_code=503, detail=preflight)
        job = create_job(
            "full_cycle",
            "Full agent build cycle",
            project_id,
            payload={
                "output_dir": project.project_path,
                "project_path": project.project_path,
                "auto_fix": True,
                "max_fix_attempts": max_fix_attempts,
            },
        )
        start_worker(job.id)
        return {"status": "started", "workflow": workflow, "requested_workflow": payload.workflow, "project_id": project_id, "job_id": job.id}

    if workflow == "autopilot":
        job = create_job(
            "autopilot",
            "Project autopilot",
            project_id,
            payload={
                "output_dir": project.project_path,
                "project_path": project.project_path,
                "auto_fix": True,
                "max_fix_attempts": max_fix_attempts,
                "max_cycles": max_cycles,
            },
        )
        start_worker(job.id)
        return {"status": "started", "workflow": workflow, "requested_workflow": payload.workflow, "project_id": project_id, "job_id": job.id}

    if workflow in {"build_until_pass", "fix_project"}:
        preflight = model_preflight(BUILD_REPAIR_ROLES)
        if not preflight["ok"]:
            raise HTTPException(status_code=503, detail=preflight)
        job = create_job(
            "build",
            "Build until pass",
            project_id,
            payload={
                "project_path": project.project_path,
                "auto_fix": True,
                "max_fix_attempts": max_fix_attempts,
            },
        )
        start_worker(job.id)
        return {"status": "started", "workflow": workflow, "requested_workflow": payload.workflow, "project_id": project_id, "job_id": job.id}

    if workflow == "refresh_architecture":
        result = ensure_project_contract(project_id, overwrite=payload.overwrite_architecture)
        return {"status": "completed", "workflow": workflow, "requested_workflow": payload.workflow, "result": result}

    if workflow == "refresh_blueprint":
        result = ensure_project_blueprint(project_id, overwrite=True)
        return {"status": "completed", "workflow": workflow, "requested_workflow": payload.workflow, "result": result}

    if workflow == "refresh_roadmap":
        result = ensure_project_roadmap(project_id, overwrite=False)
        assign_tasks_to_milestones(project_id)
        return {"status": "completed", "workflow": workflow, "requested_workflow": payload.workflow, "result": result}

    if workflow == "health_check":
        return {
            "status": "completed",
            "workflow": workflow,
            "requested_workflow": payload.workflow,
            "quality": audit_python_project(project_id),
            "completeness": audit_project_completeness(project_id),
            "security": scan_project_security(project_id),
        }

    if workflow == "release_check":
        report = build_ceo_report(project_id)
        if report is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return {
            "status": "completed",
            "workflow": workflow,
            "requested_workflow": payload.workflow,
            "ready": report["ready"],
            "decision": report.get("decision", "READY" if report["ready"] else "BLOCKED"),
            "blockers": report["blockers"],
            "report": report["report"],
            "overview": report.get("overview"),
        }

    raise HTTPException(status_code=400, detail=f"Unknown workflow: {payload.workflow}")


@app.post("/api/goals")
def submit_goal(payload: CompanyGoalCreate, background_tasks: BackgroundTasks):
    preflight = model_preflight(["manager"])
    if not preflight["ok"]:
        raise HTTPException(status_code=503, detail=preflight)
    try:
        result = submit_company_goal(
            payload.goal,
            auto_start=False,
            output_dir=payload.output_dir,
            stack=payload.stack,
        )
    except ToolchainUnavailableError as exc:
        raise HTTPException(status_code=400, detail=exc.message)
    if payload.auto_start:
        job = create_job(
            "agent_project_run",
            "Run project agents",
            result["project"].id,
            input_text=payload.goal,
            payload={
                "skip_task_ids": [result["planning_task"].id],
                "output_dir": payload.output_dir,
            },
        )
        start_worker(job.id)
        result["auto_started"] = True
    return result


@app.post("/api/project-updates")
def submit_update(payload: ProjectUpdateCreate, background_tasks: BackgroundTasks):
    preflight = model_preflight(["manager"])
    if not preflight["ok"]:
        raise HTTPException(status_code=503, detail=preflight)
    result = submit_project_update(
        payload.project_path,
        payload.instructions,
        auto_start=False,
    )
    if payload.auto_start:
        job = create_job(
            "agent_project_update",
            "Run project update agents",
            result["project"].id,
            input_text=payload.instructions,
            payload={
                "skip_task_ids": [result["planning_task"].id],
                "output_dir": result["project_path"],
            },
        )
        start_worker(job.id)
        result["auto_started"] = True
    return result


@app.post("/api/tasks")
def create_task(payload: TaskCreate):
    return TaskService.create_task(
        project_id=payload.project_id,
        title=payload.title,
        description=payload.description,
        assigned_agent=payload.assigned_agent,
        priority=payload.priority,
        requires_approval=payload.requires_approval,
        milestone_id=payload.milestone_id,
        acceptance_criteria=payload.acceptance_criteria,
    )


@app.get("/api/tasks")
def list_tasks(project_id: int | None = None):
    return TaskService.list_tasks(project_id)


@app.post("/api/tasks/{task_id}/run")
def run_agent_task(task_id: int):
    roles = agent_roles_for_task(task_id)
    if not roles:
        raise HTTPException(status_code=404, detail="Task not found")
    preflight = model_preflight(roles)
    if not preflight["ok"]:
        raise HTTPException(status_code=503, detail=preflight)
    job = create_job("agent_task_run", "Run single agent task", task_id=task_id)
    start_worker(job.id)
    return {"status": "started", "job_id": job.id, "task_id": task_id}


@app.post("/api/projects/{project_id}/run")
def run_project(project_id: int, background_tasks: BackgroundTasks):
    project = ProjectService.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    preflight = model_preflight(agent_roles_for_project_tasks(project_id))
    if not preflight["ok"]:
        raise HTTPException(status_code=503, detail=preflight)
    job = create_job("agent_project_run", "Run project agents", project_id)
    start_worker(job.id)
    return {"status": "started", "project_id": project_id, "job_id": job.id}


@app.post("/api/projects/{project_id}/build")
def build_project(project_id: int, payload: BuildRunCreate, background_tasks: BackgroundTasks):
    project = ProjectService.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if payload.auto_fix:
        preflight = model_preflight(BUILD_REPAIR_ROLES)
        if not preflight["ok"]:
            raise HTTPException(status_code=503, detail=preflight)
    job = create_job(
        "build",
        "Run build/test",
        project_id,
        input_text=str(payload),
        payload={
            "project_path": payload.project_path,
            "stack": payload.stack,
            "auto_fix": payload.auto_fix,
            "max_fix_attempts": payload.max_fix_attempts,
        },
    )
    start_worker(job.id)
    return {"status": "started", "project_id": project_id, "job_id": job.id}


@app.get("/api/build-runs")
def build_runs(project_id: int | None = None):
    return list_build_runs(project_id)


@app.get("/api/jobs")
def jobs(project_id: int | None = None):
    return list_jobs(project_id)


@app.get("/api/job-events")
def job_events(project_id: int | None = None, job_id: int | None = None, limit: int = 200):
    return list_job_events(project_id=project_id, job_id=job_id, limit=limit)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job_endpoint(job_id: int):
    result = cancel_job(job_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return result


@app.post("/api/jobs/{job_id}/retry")
def retry_job_endpoint(job_id: int, background_tasks: BackgroundTasks):
    original = get_job(job_id)
    if original is None:
        raise HTTPException(status_code=404, detail="Job not found")

    if original.job_type in {"agent_project_run", "agent_project_update", "full_cycle", "autopilot"}:
        roles = agent_roles_for_project_tasks(original.project_id, skip_task_ids=set(job_payload(original).get("skip_task_ids", []))) if original.project_id else []
        preflight = model_preflight(roles)
        if not preflight["ok"]:
            raise HTTPException(status_code=503, detail=preflight)
        new_job = create_job(
            original.job_type,
            f"Retry: {original.title}",
            original.project_id,
            input_text=original.input_text,
            retry_of_job_id=original.id,
            payload=job_payload(original),
        )
        start_worker(new_job.id)
        return new_job

    if original.job_type == "agent_task_run" and original.task_id:
        roles = agent_roles_for_task(original.task_id)
        if not roles:
            raise HTTPException(status_code=404, detail="Task not found")
        preflight = model_preflight(roles)
        if not preflight["ok"]:
            raise HTTPException(status_code=503, detail=preflight)
        new_job = create_job(
            original.job_type,
            f"Retry: {original.title}",
            original.project_id,
            original.task_id,
            original.input_text,
            retry_of_job_id=original.id,
            payload=job_payload(original),
        )
        start_worker(new_job.id)
        return new_job

    if original.job_type == "build":
        payload = job_payload(original)
        if payload.get("auto_fix", True):
            preflight = model_preflight(BUILD_REPAIR_ROLES)
            if not preflight["ok"]:
                raise HTTPException(status_code=503, detail=preflight)
        new_job = create_job(
            original.job_type,
            f"Retry: {original.title}",
            original.project_id,
            input_text=original.input_text,
            retry_of_job_id=original.id,
            payload=payload,
        )
        start_worker(new_job.id)
        return new_job

    raise HTTPException(status_code=400, detail=f"Job type cannot be retried: {original.job_type}")


@app.post("/api/projects/{project_id}/git/init")
def init_project_git(project_id: int, payload: GitActionCreate):
    result = git_init_repo(project_id, payload.project_path)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/git/status")
def project_git_status(project_id: int, payload: GitActionCreate):
    result = git_status(project_id, payload.project_path)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/git/commit")
def commit_project_git(project_id: int, payload: GitActionCreate):
    result = git_commit(project_id, payload.message or "Wacko Inc agent changes", payload.project_path)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/git/approve")
def approve_project_changes(project_id: int, payload: GitActionCreate):
    result = git_commit_if_changed(project_id, payload.message or "Approve Wacko Inc changes", payload.project_path)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/git/revert")
def revert_project_changes(project_id: int, payload: GitActionCreate):
    result = git_revert_uncommitted(project_id, payload.project_path)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/git/merge-branch")
def merge_project_branch(project_id: int, payload: BranchActionCreate):
    result = git_merge_branch(project_id, payload.branch_name, payload.project_path)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.post("/api/projects/{project_id}/git/delete-branch")
def delete_project_branch(project_id: int, payload: BranchActionCreate):
    result = git_delete_branch(project_id, payload.branch_name, payload.project_path)
    if result is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return result


@app.get("/api/runs")
def list_runs(task_id: int | None = None):
    return TaskService.list_runs(task_id)


@app.get("/api/approvals")
def list_approvals():
    return TaskService.list_approvals()


@app.get("/api/approvals/{approval_id}/review")
def approval_review(approval_id: int):
    result = approval_review_package(approval_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Approval not found")
    return result


@app.post("/api/approvals/{approval_id}/comments")
def add_approval_comment(approval_id: int, payload: ApprovalCommentCreate):
    comment = create_comment(approval_id, payload.file_path, payload.comment)
    if comment is None:
        raise HTTPException(status_code=404, detail="Approval not found")
    return comment


@app.delete("/api/approvals/{approval_id}/comments/{comment_id}")
def remove_approval_comment(approval_id: int, comment_id: int):
    deleted = delete_comment(approval_id, comment_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Comment not found")
    return {"deleted": True}


@app.post("/api/approvals/{approval_id}/decision")
def decide_approval(approval_id: int, payload: ApprovalDecision):
    status = payload.status.upper()
    if status not in {"APPROVED", "REJECTED"}:
        raise HTTPException(status_code=400, detail="Decision must be APPROVED or REJECTED")

    db = SessionLocal()
    try:
        approval_row = db.query(Approval).filter(Approval.id == approval_id).first()
        if approval_row is None:
            raise HTTPException(status_code=404, detail="Approval not found")
        assigned_reviewer = approval_row.assigned_reviewer or "ceo"
    finally:
        db.close()

    if assigned_reviewer != "ceo":
        raise HTTPException(
            status_code=400,
            detail=f"This approval belongs to {reviewer_label(assigned_reviewer)} and is handled by the internal company approval chain.",
        )

    if status == "APPROVED":
        review = approval_review_package(approval_id)
        quality_status = review.get("quality", {}).get("status") if review else None
        completeness_status = review.get("completeness", {}).get("status") if review else None
        security_findings = review.get("security", {}).get("findings", []) if review else []
        blocking_security = any(item.get("severity") in {"CRITICAL", "HIGH"} for item in security_findings)
        build_status = review.get("latest_build").status if review and review.get("latest_build") else None
        notes = (payload.notes or "").lower()
        if (quality_status == "FAIL" or completeness_status == "FAIL" or build_status == "FAILED" or blocking_security) and "override" not in notes:
            raise HTTPException(
                status_code=400,
                detail="Build, quality, completeness, or security is failing. Add 'override' in approval notes to approve anyway.",
            )

    approval = TaskService.decide_approval(approval_id, status, payload.notes or "")
    if approval is None:
        raise HTTPException(status_code=404, detail="Approval not found")

    if status != "APPROVED":
        comments = list_comments_for_approval(approval_id)
        feedback = format_review_feedback(comments, payload.notes or "")
        if feedback:
            TaskService.append_description(approval.task_id, feedback)

    TaskService.update_status(approval.task_id, "DONE" if status == "APPROVED" else "NEEDS_CHANGES")
    return approval
