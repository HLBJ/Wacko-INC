from pathlib import Path

from sqlalchemy import or_

from agents.registry import AGENT_PROFILES
from database.db import SessionLocal
from database.models import AgentRun, Approval, BuildRun, Job, Milestone, Project, SupportTicket, Task
from services.architecture_contract import detect_stack_from_path
from services.approval_routing import reviewer_for_agent, reviewer_label
from services.file_writer import resolve_output_dir
from services.project_completeness import audit_project_completeness
from services.project_quality import audit_python_project
from services.project_security import scan_project_security


AGENT_DELIVERY_STAGE = {
    "manager": "Plan and scope",
    "designer": "Design before implementation",
    "database": "Design before implementation",
    "database_builder": "Implement specialist lane",
    "frontend": "Implement specialist lane",
    "backend": "Implement specialist lane",
    "support": "Customer support lane",
    "security": "Review and harden",
    "testing": "Validate and regress",
    "fullstack": "Integrate and accept",
    "marketing": "Go-to-market lane",
}

AGENT_RUN_PHASE = {
    "manager": 0,
    "designer": 5,
    "database": 7,
    "database_builder": 9,
    "frontend": 10,
    "backend": 10,
    "support": 15,
    "security": 20,
    "testing": 20,
    "fullstack": 30,
    "marketing": 40,
}


def _project_path(project: Project) -> str:
    return str(Path(project.project_path or resolve_output_dir(project.name)).resolve())


def _build_summary(build: BuildRun | None) -> dict | None:
    if build is None:
        return None
    return {
        "id": build.id,
        "status": build.status,
        "stack": build.stack,
        "project_path": build.project_path,
        "branch_name": build.branch_name,
        "command": build.command,
        "exit_code": build.exit_code,
        "created_at": build.created_at,
        "completed_at": build.completed_at,
    }


def _job_summary(job: Job | None) -> dict | None:
    if job is None:
        return None
    return {
        "id": job.id,
        "job_type": job.job_type,
        "status": job.status,
        "title": job.title,
        "process_id": job.process_id,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
    }


def recommended_next_action(overview: dict) -> dict:
    latest_job = overview.get("latest_job") or {}
    task_counts = overview.get("task_counts") or {}
    latest_build = overview.get("latest_build") or {}
    quality = overview.get("quality") or {}
    completeness = overview.get("completeness") or {}
    security = overview.get("security") or {}
    support_counts = overview.get("support_counts") or {}

    if latest_job.get("status") in {"PENDING", "RUNNING"}:
        return {
            "workflow": "wait",
            "label": "Wait for current job",
            "reason": f"{latest_job.get('title') or 'A job'} is still {latest_job.get('status')}.",
            "can_run": False,
        }

    if not overview.get("project_exists"):
        return {
            "workflow": "run_agents",
            "label": "Create project files",
            "reason": "The project folder does not exist yet, so agents should create the initial files.",
            "can_run": True,
        }

    if not overview.get("architecture_ready"):
        return {
            "workflow": "refresh_architecture",
            "label": "Create architecture contract",
            "reason": "Agents need a shared architecture contract before coordinated edits.",
            "can_run": True,
        }

    if not overview.get("blueprint_ready"):
        return {
            "workflow": "refresh_blueprint",
            "label": "Create system blueprint",
            "reason": "Agents need a system blueprint that describes the product domain and expected modules.",
            "can_run": True,
        }

    if not overview.get("milestone_total"):
        return {
            "workflow": "refresh_roadmap",
            "label": "Create project roadmap",
            "reason": "The project needs release milestones before delivery can be managed like a software company.",
            "can_run": True,
        }

    unfinished = sum(count for status, count in task_counts.items() if status in {"BACKLOG", "NEEDS_CHANGES", "FAILED"})
    if unfinished:
        return {
            "workflow": "run_agents",
            "label": "Run unfinished agent tasks",
            "reason": f"{unfinished} task(s) still need agent work.",
            "can_run": True,
        }

    if latest_build.get("status") != "PASSED":
        return {
            "workflow": "build_until_pass",
            "label": "Build and repair",
            "reason": "The latest build/test run has not passed.",
            "can_run": True,
        }

    high_security = [
        item for item in security.get("findings", [])
        if item.get("severity") in {"CRITICAL", "HIGH"}
    ]
    if quality.get("status") != "PASS" or completeness.get("status") == "FAIL" or high_security:
        return {
            "workflow": "build_until_pass",
            "label": "Repair quality/completeness/security findings",
            "reason": "Quality, completeness, or high-risk security findings remain.",
            "can_run": True,
        }

    if overview.get("pending_approvals"):
        return {
            "workflow": "release_check",
            "label": "Review pending approvals",
            "reason": f"{overview['pending_approvals']} approval(s) need CEO review.",
            "can_run": True,
        }

    open_support = sum(count for status, count in support_counts.items() if status != "CLOSED")
    if open_support:
        return {
            "workflow": "release_check",
            "label": "Review support tickets",
            "reason": f"{open_support} support ticket(s) are still open.",
            "can_run": True,
        }

    return {
        "workflow": "release_check",
        "label": "Run release readiness check",
        "reason": "No obvious blockers remain.",
        "can_run": True,
    }


def readiness_score(overview: dict) -> dict:
    latest_build = overview.get("latest_build") or {}
    task_counts = overview.get("task_counts") or {}
    specialist_split = overview.get("specialist_split") or {}
    quality = overview.get("quality") or {}
    completeness = overview.get("completeness") or {}
    security = overview.get("security") or {}
    support_counts = overview.get("support_counts") or {}

    checks = []

    def add_check(key: str, label: str, passed: bool, weight: int, detail: str = ""):
        checks.append({
            "key": key,
            "label": label,
            "status": "PASS" if passed else "WARN",
            "weight": weight,
            "deduction": 0 if passed else weight,
            "detail": detail,
        })

    add_check("project_files", "Project files exist", bool(overview.get("project_exists")), 15)
    add_check("architecture", "Architecture contract ready", bool(overview.get("architecture_ready")), 8)
    add_check("blueprint", "System blueprint ready", bool(overview.get("blueprint_ready")), 8)
    add_check("roadmap", "Roadmap exists", bool(overview.get("milestone_total")), 8)
    add_check(
        "specialist_split",
        "Specialist lanes are balanced",
        bool(specialist_split.get("software_split_ready")),
        8,
        "Core implementation, security, testing, and integration lanes are assigned.",
    )

    unfinished = sum(
        count for status, count in task_counts.items()
        if status in {"BACKLOG", "NEEDS_CHANGES", "FAILED"}
    )
    checks.append({
        "key": "tasks",
        "label": "Agent tasks complete",
        "status": "PASS" if unfinished == 0 else "WARN",
        "weight": 14,
        "deduction": min(14, unfinished * 3),
        "detail": f"{unfinished} unfinished task(s).",
    })

    phase_blockers = specialist_split.get("phase_blockers") or []
    checks.append({
        "key": "phase_gates",
        "label": "No phase gate blockers",
        "status": "PASS" if not phase_blockers else "WARN",
        "weight": 12,
        "deduction": min(12, len(phase_blockers) * 6),
        "detail": f"{len(phase_blockers)} phase blocker(s).",
    })

    add_check(
        "build",
        "Latest build passed",
        latest_build.get("status") == "PASSED",
        12,
        f"Latest build: {latest_build.get('status') or 'NONE'}.",
    )
    add_check("quality", "Quality review passed", quality.get("status") == "PASS", 6)
    add_check("completeness", "Completeness review passed", completeness.get("status") == "PASS", 6)

    high_security = [
        item for item in security.get("findings", [])
        if item.get("severity") in {"CRITICAL", "HIGH"}
    ]
    checks.append({
        "key": "security",
        "label": "No high-risk security findings",
        "status": "PASS" if not high_security and security.get("status") != "ERROR" else "WARN",
        "weight": 10,
        "deduction": min(10, len(high_security) * 5) if security.get("status") != "ERROR" else 10,
        "detail": f"{len(high_security)} high-risk finding(s).",
    })

    pending_approvals = int(overview.get("pending_approvals") or 0)
    checks.append({
        "key": "approvals",
        "label": "CEO approvals resolved",
        "status": "PASS" if pending_approvals == 0 else "WARN",
        "weight": 6,
        "deduction": min(6, pending_approvals * 3),
        "detail": f"{pending_approvals} pending approval(s).",
    })

    open_support = sum(
        count for status, count in support_counts.items()
        if status not in {"CLOSED"}
    )
    checks.append({
        "key": "support",
        "label": "Support queue clear",
        "status": "PASS" if open_support == 0 else "WARN",
        "weight": 5,
        "deduction": min(5, open_support * 2),
        "detail": f"{open_support} open support ticket(s).",
    })

    score = max(0, min(100, 100 - sum(item["deduction"] for item in checks)))
    if score >= 90:
        label = "Launch ready"
    elif score >= 75:
        label = "Nearly ready"
    elif score >= 55:
        label = "In progress"
    else:
        label = "At risk"

    top_gaps = [
        item for item in sorted(checks, key=lambda check: check["deduction"], reverse=True)
        if item["deduction"] > 0
    ][:3]
    strengths = [item for item in checks if item["deduction"] == 0][:4]

    return {
        "score": score,
        "label": label,
        "top_gaps": top_gaps,
        "strengths": strengths,
        "checks": checks,
    }


def operating_plan(overview: dict) -> list[dict]:
    latest_job = overview.get("latest_job") or {}
    if latest_job.get("status") in {"PENDING", "RUNNING"}:
        return [{
            "step": 1,
            "label": "Wait for current job",
            "workflow": "wait",
            "can_run": False,
            "reason": f"{latest_job.get('title') or 'A job'} is still {latest_job.get('status')}.",
            "source_gap": "active_job",
        }]

    readiness = overview.get("readiness") or {}
    gaps = readiness.get("top_gaps") or []
    step_map = {
        "project_files": {
            "label": "Create project files",
            "workflow": "run_agents",
            "can_run": True,
            "reason": "Run the specialist team so implementation agents create the initial project files.",
        },
        "architecture": {
            "label": "Create architecture contract",
            "workflow": "refresh_architecture",
            "can_run": True,
            "reason": "Generate the shared architecture contract before more coordinated agent edits.",
        },
        "blueprint": {
            "label": "Create system blueprint",
            "workflow": "refresh_blueprint",
            "can_run": True,
            "reason": "Generate the product system blueprint so agents share the same domain model.",
        },
        "roadmap": {
            "label": "Create roadmap",
            "workflow": "refresh_roadmap",
            "can_run": True,
            "reason": "Create milestones and assign tasks before release management.",
        },
        "specialist_split": {
            "label": "Add missing specialist lanes",
            "workflow": "manual",
            "can_run": False,
            "reason": "Add missing frontend, backend, database, security, testing, or fullstack tasks before running the team.",
        },
        "tasks": {
            "label": "Run unfinished agent tasks",
            "workflow": "run_agents",
            "can_run": True,
            "reason": "Run the senior specialist team against unfinished work.",
        },
        "phase_gates": {
            "label": "Clear phase gate blockers",
            "workflow": "run_agents",
            "can_run": True,
            "reason": "Re-run blocked or needs-changes specialist tasks before later lanes proceed.",
        },
        "build": {
            "label": "Build and repair",
            "workflow": "build_until_pass",
            "can_run": True,
            "reason": "Run the build/test repair loop until the project passes.",
        },
        "quality": {
            "label": "Repair quality findings",
            "workflow": "build_until_pass",
            "can_run": True,
            "reason": "Use the repair loop to address quality findings and rerun checks.",
        },
        "completeness": {
            "label": "Repair completeness gaps",
            "workflow": "build_until_pass",
            "can_run": True,
            "reason": "Use the repair loop to add missing project pieces and validation.",
        },
        "security": {
            "label": "Repair security findings",
            "workflow": "build_until_pass",
            "can_run": True,
            "reason": "Use the repair loop to address high-risk security findings.",
        },
        "approvals": {
            "label": "Review CEO approvals",
            "workflow": "release_check",
            "can_run": True,
            "reason": "Open the release packet so CEO-level approvals and blockers are visible.",
        },
        "support": {
            "label": "Review support queue",
            "workflow": "release_check",
            "can_run": True,
            "reason": "Check release readiness with open customer support work called out.",
        },
    }

    plan = []
    used = set()
    for gap in gaps:
        key = gap.get("key")
        template = step_map.get(key)
        if not template:
            continue
        workflow_key = (template["workflow"], template["label"])
        if workflow_key in used:
            continue
        used.add(workflow_key)
        plan.append({
            "step": len(plan) + 1,
            "label": template["label"],
            "workflow": template["workflow"],
            "can_run": template["can_run"],
            "reason": template["reason"],
            "source_gap": key,
            "deduction": gap.get("deduction", 0),
        })

    if not plan:
        plan.append({
            "step": 1,
            "label": "Run release readiness check",
            "workflow": "release_check",
            "can_run": True,
            "reason": "No readiness gaps are detected; prepare the CEO release packet.",
            "source_gap": "ready",
            "deduction": 0,
        })

    return plan[:4]


def _agent_workload(tasks: list[Task], latest_runs: dict[str, AgentRun]) -> list[dict]:
    workload = []
    for key, profile in AGENT_PROFILES.items():
        assigned = [task for task in tasks if task.assigned_agent == key]
        counts: dict[str, int] = {}
        for task in assigned:
            counts[task.status] = counts.get(task.status, 0) + 1

        latest_task = sorted(assigned, key=lambda item: item.updated_at or item.created_at, reverse=True)
        latest_run = latest_runs.get(key)
        workload.append({
            "agent": key,
            "name": profile["name"],
            "title": profile.get("title", profile["name"]),
            "years_experience": profile.get("years_experience", 20),
            "description": profile["description"],
            "task_focus": profile.get("task_focus", profile["description"]),
            "reports_to": reviewer_label(reviewer_for_agent(key)),
            "delivery_stage": AGENT_DELIVERY_STAGE.get(key, "Specialist lane"),
            "task_counts": counts,
            "task_total": len(assigned),
            "latest_task": {
                "id": latest_task[0].id,
                "title": latest_task[0].title,
                "status": latest_task[0].status,
                "priority": latest_task[0].priority,
                "acceptance_criteria": latest_task[0].acceptance_criteria,
            } if latest_task else None,
            "latest_run": {
                "id": latest_run.id,
                "status": latest_run.status,
                "created_at": latest_run.created_at,
                "completed_at": latest_run.completed_at,
            } if latest_run else None,
        })
    return workload


def _specialist_split(tasks: list[Task]) -> dict:
    assigned_agents = sorted({task.assigned_agent for task in tasks})
    software_agents = {"frontend", "backend", "database", "fullstack", "security", "testing"}
    present_software_agents = sorted(set(assigned_agents) & software_agents)
    missing_core_agents = [
        agent for agent in ("fullstack", "security", "testing")
        if agent not in assigned_agents
    ]
    implementation_present = bool(set(assigned_agents) & {"frontend", "backend", "database_builder"})
    software_split_ready = implementation_present and not missing_core_agents
    runnable_tasks = [
        task for task in tasks
        if task.status in {"BACKLOG", "NEEDS_CHANGES", "FAILED"}
    ]
    blocker_tasks = [
        task for task in runnable_tasks
        if task.status in {"NEEDS_CHANGES", "FAILED"}
    ]
    blocked_agents = set()
    blocking_phases = sorted({AGENT_RUN_PHASE.get(task.assigned_agent, 50) for task in blocker_tasks})
    if blocking_phases:
        earliest_blocking_phase = blocking_phases[0]
        blocked_agents = {
            task.assigned_agent for task in runnable_tasks
            if AGENT_RUN_PHASE.get(task.assigned_agent, 50) > earliest_blocking_phase
        }

    return {
        "assigned_agents": assigned_agents,
        "assigned_agent_count": len(assigned_agents),
        "software_agents": present_software_agents,
        "software_agent_count": len(present_software_agents),
        "implementation_present": implementation_present,
        "missing_core_agents": missing_core_agents,
        "software_split_ready": software_split_ready,
        "phase_blockers": [
            {
                "task_id": task.id,
                "title": task.title,
                "agent": task.assigned_agent,
                "status": task.status,
                "phase": AGENT_RUN_PHASE.get(task.assigned_agent, 50),
            }
            for task in blocker_tasks
        ],
        "blocked_agents": sorted(
            blocked_agents,
            key=lambda key: (AGENT_RUN_PHASE.get(key, 50), list(AGENT_PROFILES.keys()).index(key)),
        ),
    }


def project_overview(project_id: int, ignore_job_id: int | None = None) -> dict | None:
    db = SessionLocal()
    try:
        project = db.query(Project).filter(Project.id == project_id).first()
        if project is None:
            return None

        tasks = db.query(Task).filter(Task.project_id == project_id).all()
        task_counts: dict[str, int] = {}
        for task in tasks:
            task_counts[task.status] = task_counts.get(task.status, 0) + 1

        latest_run_rows = (
            db.query(AgentRun)
            .join(Task, AgentRun.task_id == Task.id)
            .filter(Task.project_id == project_id)
            .order_by(AgentRun.created_at.desc())
            .all()
        )
        latest_runs = {}
        for run in latest_run_rows:
            latest_runs.setdefault(run.agent_name, run)

        pending_approvals = (
            db.query(Approval)
            .join(Task, Approval.task_id == Task.id)
            .filter(
                Task.project_id == project_id,
                Approval.status == "PENDING",
                or_(Approval.assigned_reviewer == "ceo", Approval.assigned_reviewer.is_(None)),
            )
            .count()
        )
        latest_build = (
            db.query(BuildRun)
            .filter(BuildRun.project_id == project_id)
            .order_by(BuildRun.created_at.desc())
            .first()
        )
        latest_job_query = db.query(Job).filter(Job.project_id == project_id)
        if ignore_job_id is not None:
            latest_job_query = latest_job_query.filter(Job.id != ignore_job_id)
        latest_job = latest_job_query.order_by(Job.created_at.desc()).first()
        support_rows = db.query(SupportTicket.status).filter(SupportTicket.project_id == project_id).all()
        support_counts: dict[str, int] = {}
        for (status,) in support_rows:
            support_counts[status] = support_counts.get(status, 0) + 1
        milestone_rows = db.query(Milestone.status).filter(Milestone.project_id == project_id).all()
        milestone_counts: dict[str, int] = {}
        for (status,) in milestone_rows:
            milestone_counts[status] = milestone_counts.get(status, 0) + 1
        milestones = db.query(Milestone).filter(Milestone.project_id == project_id).order_by(Milestone.sort_order).all()
        milestone_task_counts = {}
        for task in tasks:
            if task.milestone_id:
                milestone_task_counts[task.milestone_id] = milestone_task_counts.get(task.milestone_id, 0) + 1

        root = Path(_project_path(project))
        architecture_ready = (root / ".wacko" / "architecture.json").exists() and (root / "ARCHITECTURE.md").exists()
        blueprint_ready = (root / ".wacko" / "system_blueprint.json").exists() and (root / "SYSTEM_BLUEPRINT.md").exists()
        stack = detect_stack_from_path(str(root)) if root.exists() else "unknown"

        summary = {
            "project": {
                "id": project.id,
                "name": project.name,
                "description": project.description,
                "status": project.status,
                "project_path": str(root),
                "created_at": project.created_at,
                "updated_at": project.updated_at,
            },
            "project_exists": root.exists(),
            "stack": stack,
            "architecture_ready": architecture_ready,
            "blueprint_ready": blueprint_ready,
            "task_counts": task_counts,
            "task_total": sum(task_counts.values()),
            "pending_approvals": pending_approvals,
            "latest_build": _build_summary(latest_build),
            "latest_job": _job_summary(latest_job),
            "agent_workload": _agent_workload(tasks, latest_runs),
            "specialist_split": _specialist_split(tasks),
            "support_counts": support_counts,
            "support_total": sum(support_counts.values()),
            "milestone_counts": milestone_counts,
            "milestone_total": sum(milestone_counts.values()),
            "milestones": [
                {
                    "id": milestone.id,
                    "name": milestone.name,
                    "status": milestone.status,
                    "sort_order": milestone.sort_order,
                    "task_count": milestone_task_counts.get(milestone.id, 0),
                }
                for milestone in milestones
            ],
        }
    finally:
        db.close()

    try:
        summary["quality"] = audit_python_project(project_id)
    except Exception as exc:
        summary["quality"] = {"status": "ERROR", "findings": [{"severity": "HIGH", "file": "", "message": str(exc)}]}

    try:
        summary["completeness"] = audit_project_completeness(project_id)
    except Exception as exc:
        summary["completeness"] = {"status": "ERROR", "findings": [{"severity": "HIGH", "file": "", "message": str(exc)}]}

    try:
        summary["security"] = scan_project_security(project_id)
    except Exception as exc:
        summary["security"] = {"status": "ERROR", "findings": [{"severity": "HIGH", "file": "", "message": str(exc)}]}

    summary["readiness"] = readiness_score(summary)
    summary["operating_plan"] = operating_plan(summary)
    summary["recommended_next_action"] = recommended_next_action(summary)

    return summary
