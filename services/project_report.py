from pathlib import Path

from database.time_utils import utc_now
from services.file_writer import safe_project_path
from services.project_overview import project_overview


def _line_items(items: list[str]) -> list[str]:
    return [f"- {item}" for item in items] if items else ["- None"]


def build_ceo_report(project_id: int) -> dict | None:
    overview = project_overview(project_id)
    if overview is None:
        return None

    project = overview["project"]
    quality = overview.get("quality") or {}
    completeness = overview.get("completeness") or {}
    security = overview.get("security") or {}
    latest_build = overview.get("latest_build") or {}
    next_action = overview.get("recommended_next_action") or {}
    specialist_split = overview.get("specialist_split") or {}
    readiness = overview.get("readiness") or {}
    operating_steps = overview.get("operating_plan") or []
    agent_labels = {
        agent.get("agent"): agent.get("title") or agent.get("name") or agent.get("agent")
        for agent in overview.get("agent_workload", [])
    }

    blockers = []
    if not overview.get("project_exists"):
        blockers.append("Project path does not exist.")
    if not overview.get("architecture_ready"):
        blockers.append("Architecture contract is missing.")
    if not overview.get("blueprint_ready"):
        blockers.append("System blueprint is missing.")
    if not overview.get("milestone_total"):
        blockers.append("Project roadmap is missing.")
    if latest_build.get("status") != "PASSED":
        blockers.append("Latest build/test run has not passed.")
    if quality.get("status") != "PASS":
        blockers.append("Quality review is not passing.")
    if completeness.get("status") == "FAIL":
        blockers.append("Project completeness review is failing.")
    high_security = [
        item for item in security.get("findings", [])
        if item.get("severity") in {"CRITICAL", "HIGH"}
    ]
    if high_security:
        blockers.append(f"{len(high_security)} high-risk security finding(s) remain.")
    if overview.get("pending_approvals"):
        blockers.append(f"{overview['pending_approvals']} approval(s) are pending.")
    open_support = sum(
        count for status, count in (overview.get("support_counts") or {}).items()
        if status not in {"CLOSED"}
    )
    if open_support:
        blockers.append(f"{open_support} support ticket(s) are still open.")
    phase_blockers = specialist_split.get("phase_blockers") or []
    if phase_blockers:
        blockers.append(f"{len(phase_blockers)} phase gate blocker(s) prevent later specialist lanes.")

    decision = "READY" if not blockers else "BLOCKED"
    blocked_agents = [
        agent_labels.get(agent, agent)
        for agent in specialist_split.get("blocked_agents", [])
    ]
    phase_blocker_lines = [
        f"{agent_labels.get(item.get('agent'), item.get('agent'))}: {item.get('status')} - {item.get('title')}"
        for item in phase_blockers
    ]
    acceptance_lines = []
    for agent in overview.get("agent_workload", []):
        latest_task = agent.get("latest_task") or {}
        criteria = str(latest_task.get("acceptance_criteria") or "").strip()
        if criteria:
            acceptance_lines.append(
                f"{agent.get('title') or agent.get('name')}: {latest_task.get('title')} -> "
                f"{criteria.replace(chr(10), '; ')[:500]}"
            )

    lines = [
        f"# CEO Project Report: {project['name']}",
        "",
        f"Generated: {utc_now().isoformat()} UTC",
        f"Project path: {project.get('project_path') or ''}",
        f"Stack: {overview.get('stack') or 'unknown'}",
        "",
        "## Release Decision",
        f"- Decision: {decision}",
        f"- CEO action: {'Approve release or launch readiness.' if decision == 'READY' else 'Do not approve release until blockers are cleared.'}",
        "",
        "## Readiness",
        f"- Project exists: {'Yes' if overview.get('project_exists') else 'No'}",
        f"- Architecture contract: {'Ready' if overview.get('architecture_ready') else 'Missing'}",
        f"- System blueprint: {'Ready' if overview.get('blueprint_ready') else 'Missing'}",
        f"- Roadmap milestones: {overview.get('milestone_total', 0)}",
        f"- Readiness score: {readiness.get('score', 'n/a')} ({readiness.get('label', 'unknown')})",
        f"- Latest build: {latest_build.get('status') or 'NONE'}",
        f"- Quality: {quality.get('status') or 'UNKNOWN'} ({len(quality.get('findings', []))} finding(s))",
        f"- Completeness: {completeness.get('status') or 'UNKNOWN'} ({len(completeness.get('findings', []))} finding(s))",
        f"- Security: {security.get('status') or 'UNKNOWN'} ({len(security.get('findings', []))} finding(s))",
        f"- Pending approvals: {overview.get('pending_approvals', 0)}",
        f"- Open support tickets: {open_support}",
        "",
        "## Recommended Next Step",
        f"- {next_action.get('label', 'No recommendation')}: {next_action.get('reason', '')}",
        "",
        "## Operating Plan",
        *_line_items([
            f"{step.get('step')}. {step.get('label')} ({step.get('workflow')}): {step.get('reason')}"
            for step in operating_steps
        ]),
        "",
        "## Blockers",
        *_line_items(blockers),
        "",
        "## Phase Gate",
        f"- Blocked specialist lanes: {', '.join(blocked_agents) if blocked_agents else 'None'}",
        *_line_items(phase_blocker_lines),
        "",
        "## Task Summary",
    ]

    task_counts = overview.get("task_counts") or {}
    lines.extend(_line_items([f"{status}: {count}" for status, count in sorted(task_counts.items())]))

    lines.extend(["", "## Roadmap Summary"])
    milestone_counts = overview.get("milestone_counts") or {}
    lines.extend(_line_items([f"{status}: {count}" for status, count in sorted(milestone_counts.items())]))

    lines.extend(["", "## Support Summary"])
    support_counts = overview.get("support_counts") or {}
    lines.extend(_line_items([f"{status}: {count}" for status, count in sorted(support_counts.items())]))

    lines.extend(["", "## Acceptance Criteria Snapshot"])
    lines.extend(_line_items(acceptance_lines))

    lines.extend(["", "## Agent Workload"])
    for agent in overview.get("agent_workload", []):
        latest_task = agent.get("latest_task") or {}
        task_text = f"{latest_task.get('status')}: {latest_task.get('title')}" if latest_task else "No current task"
        lines.append(f"- {agent['name']}: {agent.get('task_total', 0)} task(s). Latest: {task_text}")

    lines.extend(["", "## Quality Findings"])
    lines.extend(_line_items([
        f"{item.get('severity')} | {item.get('file')}: {item.get('message')}"
        for item in quality.get("findings", [])
    ]))

    lines.extend(["", "## Security Findings"])
    lines.extend(_line_items([
        f"{item.get('severity')} | {item.get('file')}: {item.get('message')}"
        for item in security.get("findings", [])
    ]))

    lines.extend(["", "## Completeness Findings"])
    lines.extend(_line_items([
        f"{item.get('severity')} | {item.get('file')}: {item.get('message')}"
        for item in completeness.get("findings", [])
    ]))

    report = "\n".join(lines) + "\n"
    return {
        "project_id": project_id,
        "project_name": project["name"],
        "ready": not blockers,
        "decision": decision,
        "blockers": blockers,
        "report": report,
        "project_path": project.get("project_path") or "",
        "overview": overview,
    }


def save_ceo_report(project_id: int) -> dict | None:
    report = build_ceo_report(project_id)
    if report is None:
        return None

    root = Path(report["project_path"]).resolve()
    timestamp = utc_now().strftime("%Y%m%d_%H%M%S")
    report_path = safe_project_path(root, f".wacko/reports/ceo_report_{timestamp}.md")
    latest_path = safe_project_path(root, ".wacko/reports/latest_ceo_report.md")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report["report"], encoding="utf-8")
    latest_path.write_text(report["report"], encoding="utf-8")

    return {
        **report,
        "saved_path": str(report_path),
        "latest_path": str(latest_path),
    }
