from pathlib import Path

from sqlalchemy import or_

from database.db import SessionLocal
from database.models import Approval, Job, Opportunity, Project, SupportTicket, Task
from database.time_utils import utc_now
from services.file_writer import safe_project_path
from services.project_report import build_ceo_report
from services.settings_service import get_settings
from services.finance_service import finance_summary
from services.metric_service import metric_summary


def _project_health_entry(report: dict) -> dict:
    overview = report.get("overview") or {}
    readiness = overview.get("readiness") or {}
    next_action = overview.get("recommended_next_action") or {}
    operating_plan = overview.get("operating_plan") or []
    return {
        "project_id": report.get("project_id"),
        "project_name": report.get("project_name"),
        "decision": report.get("decision", "READY" if report.get("ready") else "BLOCKED"),
        "ready": bool(report.get("ready")),
        "readiness_score": int(readiness.get("score") or 0),
        "readiness_label": readiness.get("label") or "Not scored",
        "next_action": next_action,
        "operating_plan": operating_plan,
        "blocker_count": len(report.get("blockers") or []),
        "blockers": report.get("blockers") or [],
    }


def build_company_digest() -> dict:
    db = SessionLocal()
    try:
        projects = db.query(Project).order_by(Project.created_at.desc()).all()
        pending_approvals = db.query(Approval).filter(
            Approval.status == "PENDING",
            or_(Approval.assigned_reviewer == "ceo", Approval.assigned_reviewer.is_(None)),
        ).count()
        active_jobs = db.query(Job).filter(Job.status.in_(["PENDING", "RUNNING"])).count()
        open_support = db.query(SupportTicket).filter(SupportTicket.status != "CLOSED").count()
        open_tasks = db.query(Task).filter(~Task.status.in_(["DONE", "AWAITING_APPROVAL"])).count()
        open_opportunities = db.query(Opportunity).filter(Opportunity.status.in_(["IDEA", "VALIDATION", "APPROVED"])).count()
        project_ids = [project.id for project in projects]
    finally:
        db.close()

    project_reports = []
    for project_id in project_ids:
        report = build_ceo_report(project_id)
        if report:
            project_reports.append(report)
    finances = finance_summary(currency="ZAR")
    metrics = metric_summary()
    project_health = sorted(
        [_project_health_entry(report) for report in project_reports],
        key=lambda item: (item["ready"], item["readiness_score"], item["project_name"] or ""),
    )
    ready_projects = len([report for report in project_reports if report["ready"]])
    blocked_projects = len([report for report in project_reports if not report["ready"]])
    average_readiness = (
        round(sum(item["readiness_score"] for item in project_health) / len(project_health))
        if project_health else 0
    )
    portfolio_next_steps = [
        {
            "project_id": item["project_id"],
            "project_name": item["project_name"],
            **item["operating_plan"][0],
        }
        for item in project_health
        if item["operating_plan"]
    ][:5]
    summary = (
        f"{ready_projects}/{len(project_reports)} project(s) ready, "
        f"{blocked_projects} blocked, average readiness {average_readiness}%."
        if project_reports else
        "No projects yet. Create a project from the Manager view to start the company operating loop."
    )

    lines = [
        "# Wacko Inc CEO Digest",
        "",
        f"Generated: {utc_now().isoformat()} UTC",
        "",
        "## Company Snapshot",
        f"- Active projects: {len(project_reports)}",
        f"- Ready projects: {ready_projects}",
        f"- Blocked projects: {blocked_projects}",
        f"- Average readiness: {average_readiness}%",
        f"- Open tasks: {open_tasks}",
        f"- Open opportunities: {open_opportunities}",
        f"- Pending approvals: {pending_approvals}",
        f"- Active jobs: {active_jobs}",
        f"- Open support tickets: {open_support}",
        f"- Revenue: {finances['currency']} {finances['revenue']:.2f}",
        f"- Expenses: {finances['currency']} {finances['expenses']:.2f}",
        f"- Profit: {finances['currency']} {finances['profit']:.2f}",
        f"- Metric entries: {metrics['entry_count']}",
        "",
        "## Projects",
    ]

    if not project_reports:
        lines.append("- No projects yet.")
    for item in project_health:
        blockers = "; ".join(item["blockers"]) if item["blockers"] else "No blockers"
        lines.append(
            f"- {item['project_name']}: {item['decision']} / "
            f"{item['readiness_score']}% {item['readiness_label']}. {blockers}"
        )

    lines.extend(["", "## Portfolio Operating Plan"])
    if not portfolio_next_steps:
        lines.append("- No operating steps yet.")
    for step in portfolio_next_steps:
        lines.append(
            f"- {step['project_name']}: {step.get('label')} "
            f"({step.get('workflow')}) - {step.get('reason')}"
        )

    digest = "\n".join(lines) + "\n"
    return {
        "summary": summary,
        "ready_projects": ready_projects,
        "blocked_projects": blocked_projects,
        "average_readiness": average_readiness,
        "project_health": project_health,
        "portfolio_next_steps": portfolio_next_steps,
        "pending_approvals": pending_approvals,
        "active_jobs": active_jobs,
        "open_support": open_support,
        "open_tasks": open_tasks,
        "open_opportunities": open_opportunities,
        "finance": finances,
        "metrics": metrics,
        "report": digest,
    }


def save_company_digest() -> dict:
    digest = build_company_digest()
    settings = get_settings()
    root = Path(settings.get("output_base_dir") or "C:/Project").resolve()
    timestamp = utc_now().strftime("%Y%m%d_%H%M%S")
    report_path = safe_project_path(root, f"_wacko_company/reports/company_digest_{timestamp}.md")
    latest_path = safe_project_path(root, "_wacko_company/reports/latest_company_digest.md")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(digest["report"], encoding="utf-8")
    latest_path.write_text(digest["report"], encoding="utf-8")
    return {
        **digest,
        "saved_path": str(report_path),
        "latest_path": str(latest_path),
    }
