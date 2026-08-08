import json
import re
from pathlib import Path

from agents.registry import AGENT_PROFILES
from llm import model_for, run_model
from services.architecture_contract import contract_for_stack, detect_stack_from_path, write_contract
from services.orchestrator import run_task
from services.project_service import ProjectService
from services.project_reader import format_project_context, read_project_context
from services.stack_registry import seed_project_template, template_for
from services.roadmap_service import ensure_project_roadmap
from services.system_blueprint import infer_domain
from services.task_service import TaskService


DEFAULT_TASKS = [
    {
        "title": "Create product brief and release scope",
        "description": "Define the target user, core value proposition, must-have features, out-of-scope items, and the specialist delivery lanes.",
        "assigned_agent": "manager",
        "priority": "HIGH",
    },
    {
        "title": "Create UX mockups and design spec",
        "description": "Define the primary screens, layout, spacing, color, and typography decisions as a written spec and browser-openable HTML/CSS mockups. Own only design/ deliverables.",
        "assigned_agent": "designer",
        "priority": "HIGH",
    },
    {
        "title": "Build frontend user experience",
        "description": "Build the primary screens per the approved design spec, including user flows, layout, and component wiring. Own only frontend/client deliverables.",
        "assigned_agent": "frontend",
        "priority": "HIGH",
    },
    {
        "title": "Design backend API and domain model",
        "description": "Define API endpoints, business logic, authentication needs, and service boundaries. Own only backend/API deliverables.",
        "assigned_agent": "backend",
        "priority": "HIGH",
    },
    {
        "title": "Design database schema",
        "description": "Define the ERD, table relationships, indexing strategy, and migration plan as a written schema design doc. Own only db/schema-design.md.",
        "assigned_agent": "database",
        "priority": "MEDIUM",
    },
    {
        "title": "Implement database schema and migrations",
        "description": "Implement the approved schema design as real migration files, ORM models, and seed data. Own only data model and persistence deliverables.",
        "assigned_agent": "database_builder",
        "priority": "MEDIUM",
    },
    {
        "title": "Integrate architecture and specialist handoffs",
        "description": "Review frontend, backend, database, security, and testing decisions for cross-stack fit, release readiness, and clean handoffs.",
        "assigned_agent": "fullstack",
        "priority": "HIGH",
    },
    {
        "title": "Review security and privacy risks",
        "description": "Identify authentication, authorization, secrets, dependency, and data privacy risks. Own only security and hardening deliverables.",
        "assigned_agent": "security",
        "priority": "HIGH",
    },
    {
        "title": "Create test strategy",
        "description": "Plan unit, integration, UI, regression, and performance testing for the first release. Own only test and validation deliverables.",
        "assigned_agent": "testing",
        "priority": "MEDIUM",
    },
]


DOMAIN_TASKS = {
    "crm": [
        {
            "title": "Design CRM contact and lead workflows",
            "description": "Define contacts, leads, pipeline stages, activities, follow-ups, and reporting needs.",
            "assigned_agent": "manager",
            "priority": "HIGH",
        },
        {
            "title": "Build CRM backend data model and API",
            "description": "Create the backend entities, API endpoints, validation, and service boundaries for CRM workflows.",
            "assigned_agent": "backend",
            "priority": "HIGH",
        },
        {
            "title": "Design CRM user interface",
            "description": "Create screens for contacts, leads, pipeline boards, activity history, and dashboard metrics.",
            "assigned_agent": "frontend",
            "priority": "HIGH",
        },
    ],
    "booking": [
        {
            "title": "Design booking and availability rules",
            "description": "Define calendars, time slots, availability, appointment statuses, reminders, and cancellation rules.",
            "assigned_agent": "manager",
            "priority": "HIGH",
        },
        {
            "title": "Build booking backend and API",
            "description": "Create appointment, customer, availability, and reminder endpoints with validation.",
            "assigned_agent": "backend",
            "priority": "HIGH",
        },
        {
            "title": "Design booking user experience",
            "description": "Create customer booking flow, staff calendar views, and appointment management screens.",
            "assigned_agent": "frontend",
            "priority": "HIGH",
        },
    ],
    "commerce": [
        {
            "title": "Design commerce workflows",
            "description": "Define catalog, cart, checkout, orders, payments, invoices, and fulfilment workflows.",
            "assigned_agent": "manager",
            "priority": "HIGH",
        },
        {
            "title": "Build commerce backend and data model",
            "description": "Create product, customer, order, payment status, and invoice structures and APIs.",
            "assigned_agent": "backend",
            "priority": "HIGH",
        },
        {
            "title": "Design commerce storefront and admin UI",
            "description": "Create catalog browsing, checkout, order history, and product management screens.",
            "assigned_agent": "frontend",
            "priority": "HIGH",
        },
    ],
    "support": [
        {
            "title": "Design support operations workflow",
            "description": "Define tickets, categories, assignment, reply drafts, escalation rules, and knowledge base behavior.",
            "assigned_agent": "manager",
            "priority": "HIGH",
        },
        {
            "title": "Build support backend and ticket APIs",
            "description": "Create ticket, reply, knowledge article, notification, and escalation endpoints.",
            "assigned_agent": "backend",
            "priority": "HIGH",
        },
        {
            "title": "Design support inbox UI",
            "description": "Create ticket list, ticket detail, reply draft, knowledge search, and escalation screens.",
            "assigned_agent": "frontend",
            "priority": "HIGH",
        },
    ],
}


def fallback_tasks_for_goal(goal: str) -> list[dict]:
    domain = infer_domain(goal)
    domain_tasks = DOMAIN_TASKS.get(domain)
    if domain_tasks is not None:
        head = domain_tasks
        covered_agents = {task["assigned_agent"] for task in head}
        tail = [task for task in DEFAULT_TASKS if task["assigned_agent"] not in covered_agents]
    else:
        head = DEFAULT_TASKS[:3]
        tail = DEFAULT_TASKS[3:]
    tasks = [*head, *tail]
    seen = set()
    unique = []
    for task in tasks:
        if task["title"] in seen:
            continue
        seen.add(task["title"])
        unique.append(task)
    return unique


def default_acceptance_criteria(task: dict) -> str:
    agent = str(task.get("assigned_agent") or "manager")
    title = str(task.get("title") or "Task")
    description = str(task.get("description") or "").strip()
    criteria = [
        f"{title} is completed within the {agent} ownership lane.",
        "The output addresses the task details without taking over another specialist lane.",
        "A concise handoff names files changed, assumptions, risks, and validation steps.",
    ]
    if agent in {"frontend", "backend", "database_builder", "fullstack"}:
        criteria.append("Real project files are created or updated using relative paths.")
    if agent == "database":
        criteria.append("The schema design doc names every table, relationship, and index decision, with no implementation code.")
    if agent == "designer":
        criteria.append("Mockups are real, openable HTML/CSS files under design/mockups/, not placeholder text or descriptions of what a mockup would contain.")
    if agent == "security":
        criteria.append("Blocking security risks are identified with concrete hardening recommendations or fixes.")
    if agent == "testing":
        criteria.append("Relevant validation commands or test cases are added or documented.")
    if description:
        criteria.append(f"The result satisfies: {description[:240]}")
    return "\n".join(f"- {item}" for item in criteria)


def submit_company_goal(
    goal: str,
    auto_start: bool = True,
    output_dir: str | None = None,
    stack: str = "auto",
) -> dict:
    plan = create_manager_plan(goal, stack)
    template_result = seed_project_template(plan["project_name"], goal, stack, output_dir)
    project = ProjectService.create_project(
        plan["project_name"],
        plan["project_description"],
        project_path=template_result["project_dir"],
        stack=template_result["stack"],
    )
    ensure_project_roadmap(project.id)

    planning_task = TaskService.create_task(
        project.id,
        "Manager project plan",
        f"{plan['manager_summary']}\n\nTemplate:\n{json.dumps(template_result, indent=2)}",
        assigned_agent="manager",
        priority="HIGH",
        requires_approval=True,
    )

    planning_run = TaskService.create_run(planning_task.id, "manager", goal)
    TaskService.complete_run(planning_run.id, json.dumps(plan, indent=2), "COMPLETED")
    TaskService.update_status(planning_task.id, "AWAITING_APPROVAL")
    TaskService.create_approval(
        planning_task.id,
        "Approve manager project plan",
        "Review the Manager's generated project breakdown before treating the plan as accepted.",
    )

    created_tasks = []
    for task_data in plan["tasks"]:
        description = (
            f"{task_data['description']}\n\n"
            f"Project directory:\n{template_result['project_dir']}\n\n"
            f"Selected stack/template:\n{template_result['template_name']} ({template_result['stack']})\n\n"
            "Update or create files in this project. Keep paths relative to the project root."
        )
        task = TaskService.create_task(
            project.id,
            task_data["title"],
            description,
            assigned_agent=task_data["assigned_agent"],
            priority=task_data.get("priority", "MEDIUM"),
            requires_approval=True,
            acceptance_criteria=task_data.get("acceptance_criteria", ""),
        )
        created_tasks.append(task)

    if auto_start:
        run_project_tasks(project.id, skip_task_ids={planning_task.id}, output_dir=output_dir)

    return {
        "project": project,
        "planning_task": planning_task,
        "tasks": created_tasks,
        "template": template_result,
        "auto_started": auto_start,
    }


def submit_project_update(
    project_path: str,
    instructions: str,
    auto_start: bool = True,
) -> dict:
    context = read_project_context(project_path)
    plan = create_update_plan(instructions, context)

    project = ProjectService.create_project(
        plan["project_name"],
        f"Update existing project at {context['root']}. {plan['project_description']}",
        project_path=context["root"],
    )
    detected_stack = detect_stack_from_path(context["root"])
    write_contract(
        context["root"],
        contract_for_stack(plan["project_name"], detected_stack, instructions),
    )

    planning_task = TaskService.create_task(
        project.id,
        "Manager update plan",
        plan["manager_summary"],
        assigned_agent="manager",
        priority="HIGH",
        requires_approval=True,
    )

    planning_run = TaskService.create_run(planning_task.id, "manager", instructions)
    TaskService.complete_run(planning_run.id, json.dumps(plan, indent=2), "COMPLETED")
    TaskService.update_status(planning_task.id, "AWAITING_APPROVAL")
    TaskService.create_approval(
        planning_task.id,
        "Approve manager update plan",
        "Review the Manager's generated update plan before treating the plan as accepted.",
    )

    created_tasks = []
    project_context = format_project_context(context)
    for task_data in plan["tasks"]:
        description = (
            f"{task_data['description']}\n\n"
            f"CEO update request:\n{instructions}\n\n"
            "Existing project context:\n"
            f"{project_context}\n\n"
            "Write updated project files. Only include files that should be created or changed."
        )
        task = TaskService.create_task(
            project.id,
            task_data["title"],
            description,
            assigned_agent=task_data["assigned_agent"],
            priority=task_data.get("priority", "MEDIUM"),
            requires_approval=True,
            acceptance_criteria=task_data.get("acceptance_criteria", ""),
        )
        created_tasks.append(task)

    if auto_start:
        run_project_tasks(project.id, skip_task_ids={planning_task.id}, output_dir=context["root"])

    return {
        "project": project,
        "planning_task": planning_task,
        "tasks": created_tasks,
        "project_path": context["root"],
        "auto_started": auto_start,
    }


def create_manager_plan(goal: str, stack: str = "auto") -> dict:
    template_key, template = template_for(stack)
    roster = format_agent_roster()
    prompt = f"""
You are the Manager Agent for Wacko Inc, a local AI software development company.

The CEO gives you one goal. Your job is to create the project and delegate work to specialist agents.

CEO goal:
{goal}

Requested stack/template:
{template["name"]} ({template_key})

Template description:
{template["description"]}

Available specialist roster:
{roster}

Return only valid JSON. Do not include markdown fences or commentary.

Schema:
{{
  "project_name": "short project name",
  "project_description": "one paragraph",
  "manager_summary": "what you understood and how the company will execute",
  "tasks": [
    {{
      "title": "task title",
      "description": "clear task details",
      "acceptance_criteria": "bullet-style definition of done for this specialist lane",
      "assigned_agent": "manager|fullstack|frontend|backend|database|database_builder|designer|security|testing|marketing|support",
      "priority": "HIGH|MEDIUM|LOW"
    }}
  ]
}}

Rules:
- Create enough tasks for a small team to execute the goal end to end.
- Assign each task to the best specialist agent.
- Split work across distinct specialists instead of giving broad implementation ownership to one agent.
- Every agent on the roster has more than 20 years of experience; write tasks that use senior judgment rather than junior checklist work.
- Include security and testing tasks for software projects.
- Include marketing/support tasks only when relevant.
- Use Senior Fullstack Engineer for architecture integration, cross-stack review, release readiness, and coordination between frontend, backend, database, security, and testing.
- Frontend, backend, database, database builder, security, testing, support, and designer report to Senior Fullstack Engineer for internal approvals.
- Senior Fullstack Engineer and Marketing report to Manager for internal approvals.
- Manager should only ask the CEO to approve plans, strategy, major scope decisions, and release/business decisions.
- Implementation tasks must update the seeded project structure instead of inventing unrelated folders.
- Assign backend API, email, database, authentication, and third-party integration work to backend or database_builder agents, not frontend.
- Assign frontend only when the task creates or changes actual UI/client files.
- Avoid multiple agents rewriting the same shared file unless the task says how their changes should fit together.
- Do not ask the CEO to manually create tasks.
"""

    output = run_model(model_for("manager", "qwen2.5:3b"), prompt)
    parsed = parse_json_plan(output)
    if parsed is None:
        return fallback_plan(goal, output)
    return normalize_plan(goal, parsed)


def create_update_plan(instructions: str, context: dict) -> dict:
    roster = format_agent_roster()
    prompt = f"""
You are the Manager Agent for Wacko Inc.

The CEO wants the agents to study and update an existing project.

CEO update request:
{instructions}

Existing project:
{format_project_context(context)}

Available specialist roster:
{roster}

Return only valid JSON. Do not include markdown fences or commentary.

Schema:
{{
  "project_name": "{Path(context['root']).name}",
  "project_description": "one paragraph",
  "manager_summary": "what you understood and how the agents will update the project",
  "tasks": [
    {{
      "title": "task title",
      "description": "clear update task details",
      "acceptance_criteria": "bullet-style definition of done for this specialist lane",
      "assigned_agent": "manager|fullstack|frontend|backend|database|database_builder|designer|security|testing|marketing|support",
      "priority": "HIGH|MEDIUM|LOW"
    }}
  ]
}}

Rules:
- Prefer update tasks over greenfield creation tasks.
- Assign implementation changes to frontend, backend, or database_builder agents.
- Split requested work across the smallest useful set of distinct specialists.
- Every agent on the roster has more than 20 years of experience; assign senior-level ownership, not generic helper chores.
- Include testing and security review tasks when code changes are requested.
- Use Senior Fullstack Engineer for architecture integration, cross-stack technical review, and release readiness.
- Specialist implementation agents report to Senior Fullstack Engineer for internal approvals.
- Senior Fullstack Engineer and Marketing report to Manager for internal approvals.
- Manager should only ask CEO approval for plan, strategy, scope, or release decisions.
- Each implementation task must tell the agent to write changed files with relative paths.
- Do not ask the CEO to manually create tasks.
"""

    output = run_model(model_for("manager", "qwen2.5:3b"), prompt)
    parsed = parse_json_plan(output)
    if parsed is None:
        return normalize_plan(
            instructions,
            {
                "project_name": Path(context["root"]).name,
                "project_description": f"Update existing project at {context['root']}.",
                "manager_summary": "Created a fallback update plan because the Manager did not return structured JSON.",
                "tasks": [
                    {
                        "title": "Study existing project and implement requested changes",
                        "description": "Review the provided project context, then update the files needed for the CEO request.",
                        "assigned_agent": "backend",
                        "priority": "HIGH",
                    },
                    {
                        "title": "Review updated project quality and security",
                        "description": "Review the planned changes for correctness, security, and missing tests.",
                        "assigned_agent": "security",
                        "priority": "HIGH",
                    },
                    {
                        "title": "Create or update tests",
                        "description": "Create or update tests for the requested project changes.",
                        "assigned_agent": "testing",
                        "priority": "MEDIUM",
                    },
                ],
            },
        )
    return normalize_plan(instructions, parsed)


def format_agent_roster() -> str:
    rows = []
    for key, profile in AGENT_PROFILES.items():
        rows.append(
            f"- {key}: {profile.get('title', profile['name'])}, "
            f"{profile.get('years_experience', 20)}+ years. "
            f"Owns: {profile.get('task_focus', profile['description'])}"
        )
    return "\n".join(rows)


def parse_json_plan(output: str) -> dict | None:
    if output.startswith("LOCAL_MODEL_"):
        return None

    candidates = [output]
    fenced = re.findall(r"```(?:json)?\s*(.*?)```", output, flags=re.DOTALL | re.IGNORECASE)
    candidates.extend(fenced)

    object_match = re.search(r"\{.*\}", output, flags=re.DOTALL)
    if object_match:
        candidates.append(object_match.group(0))

    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    return None


def normalize_plan(goal: str, plan: dict) -> dict:
    tasks = plan.get("tasks") or []
    normalized_tasks = []
    valid_agents = set(AGENT_PROFILES.keys())
    valid_priorities = {"HIGH", "MEDIUM", "LOW"}

    for task in tasks:
        title = str(task.get("title") or "Untitled task").strip()
        description = str(task.get("description") or "").strip()
        acceptance_criteria = str(task.get("acceptance_criteria") or "").strip()
        assigned_agent = str(task.get("assigned_agent") or "manager").strip().lower()
        priority = str(task.get("priority") or "MEDIUM").strip().upper()

        if assigned_agent not in valid_agents:
            assigned_agent = "manager"
        if priority not in valid_priorities:
            priority = "MEDIUM"

        normalized_tasks.append({
            "title": title,
            "description": description,
            "acceptance_criteria": acceptance_criteria,
            "assigned_agent": assigned_agent,
            "priority": priority,
        })

    if not normalized_tasks:
        normalized_tasks = DEFAULT_TASKS

    normalized_tasks = ensure_specialist_split(goal, normalized_tasks)
    for task in normalized_tasks:
        if not task.get("acceptance_criteria"):
            task["acceptance_criteria"] = default_acceptance_criteria(task)

    return {
        "project_name": str(plan.get("project_name") or "AI Company Project").strip(),
        "project_description": str(plan.get("project_description") or goal).strip(),
        "manager_summary": str(plan.get("manager_summary") or "Manager generated an execution plan.").strip(),
        "tasks": normalized_tasks,
    }


def ensure_specialist_split(goal: str, tasks: list[dict]) -> list[dict]:
    """Keep manager output from collapsing software delivery into one agent."""
    text = " ".join(
        [goal, *[task["title"] for task in tasks], *[task["description"] for task in tasks]]
    ).lower()
    assigned = {task["assigned_agent"] for task in tasks}
    software_keywords = {
        "api",
        "app",
        "application",
        "auth",
        "backend",
        "build",
        "code",
        "dashboard",
        "database",
        "frontend",
        "integration",
        "portal",
        "release",
        "software",
        "system",
        "ui",
        "workflow",
    }
    is_software_delivery = bool(assigned.intersection({"frontend", "backend", "database", "fullstack"})) or any(
        keyword in text for keyword in software_keywords
    )
    if not is_software_delivery:
        return tasks

    required = ["fullstack", "security", "testing"]
    enriched = [*tasks]

    for fallback in DEFAULT_TASKS:
        agent = fallback["assigned_agent"]
        if agent in required and agent not in assigned:
            enriched.append(fallback)
            assigned.add(agent)

    implementation_agents = {"frontend", "backend", "database_builder"}
    if not assigned.intersection(implementation_agents):
        for fallback in DEFAULT_TASKS:
            if fallback["assigned_agent"] in {"frontend", "backend"}:
                enriched.append(fallback)
                assigned.add(fallback["assigned_agent"])

    return enriched


def fallback_plan(goal: str, manager_output: str) -> dict:
    summary = (
        "The Manager could not return a structured plan from the local model, "
        "so Wacko Inc created a standard software delivery workflow."
    )
    if manager_output:
        summary = f"{summary}\n\nManager output:\n{manager_output}"

    return {
        "project_name": goal.strip()[:80] or "AI Company Project",
        "project_description": goal,
        "manager_summary": summary,
        "tasks": fallback_tasks_for_goal(goal),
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

BLOCKING_RUN_STATUSES = {"FAILED", "NEEDS_CHANGES"}


def order_runnable_tasks(tasks: list) -> list:
    priority_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    status_order = {"NEEDS_CHANGES": 0, "BACKLOG": 1}

    return sorted(
        tasks,
        key=lambda task: (
            AGENT_RUN_PHASE.get(task.assigned_agent, 50),
            status_order.get(task.status, 2),
            priority_order.get(task.priority, 1),
            task.created_at,
            task.id,
        ),
    )


def _blocked_phase_result(task, reason: str) -> dict:
    return {
        "task_id": task.id,
        "task_title": task.title,
        "agent_name": task.assigned_agent,
        "status": "BLOCKED",
        "message": reason,
    }


def run_project_tasks(
    project_id: int,
    skip_task_ids: set | None = None,
    output_dir: str | None = None,
    emit_event=None,
) -> list[dict]:
    emit_event = emit_event or (lambda message, level="INFO", data=None: None)
    skip_task_ids = skip_task_ids or set()
    tasks = TaskService.list_tasks(project_id)
    runnable = [
        task for task in tasks
        if task.id not in skip_task_ids and task.status in {"BACKLOG", "NEEDS_CHANGES"}
    ]
    runnable = order_runnable_tasks(runnable)
    if not runnable:
        emit_event(
            "No runnable specialist tasks found.",
            data={"project_id": project_id},
        )
        return []

    results = []
    phases = sorted({AGENT_RUN_PHASE.get(task.assigned_agent, 50) for task in runnable})
    for phase in phases:
        phase_tasks = [
            task for task in runnable
            if AGENT_RUN_PHASE.get(task.assigned_agent, 50) == phase
        ]
        emit_event(
            f"Starting specialist phase {phase}.",
            data={
                "phase": phase,
                "tasks": [
                    {"id": task.id, "title": task.title, "agent": task.assigned_agent}
                    for task in phase_tasks
                ],
            },
        )
        phase_results = []
        for task in phase_tasks:
            emit_event(
                f"Running {task.assigned_agent} task #{task.id}: {task.title}.",
                data={
                    "phase": phase,
                    "task_id": task.id,
                    "task_title": task.title,
                    "agent": task.assigned_agent,
                },
            )
            result = run_task(task.id, output_dir=output_dir)
            if result is not None:
                phase_results.append(result)
                results.append(result)
                emit_event(
                    f"{task.assigned_agent} task #{task.id} finished with {result.get('status', 'UNKNOWN')}.",
                    data={
                        "phase": phase,
                        "task_id": task.id,
                        "agent": task.assigned_agent,
                        "status": result.get("status"),
                        "result": result,
                    },
                )

        blocking = [
            result for result in phase_results
            if result.get("status") in BLOCKING_RUN_STATUSES
        ]
        if blocking:
            blocker_labels = ", ".join(
                f"{result.get('agent_name', 'agent')} task #{result.get('task_id')}"
                for result in blocking
            )
            reason = (
                "Later specialist phases are blocked until this phase is corrected: "
                f"{blocker_labels}."
            )
            blocked_tasks = [
                {"id": task.id, "title": task.title, "agent": task.assigned_agent}
                for task in runnable
                if AGENT_RUN_PHASE.get(task.assigned_agent, 50) > phase
            ]
            emit_event(
                reason,
                level="WARN",
                data={
                    "phase": phase,
                    "blockers": blocking,
                    "blocked_tasks": blocked_tasks,
                },
            )
            for task in runnable:
                if AGENT_RUN_PHASE.get(task.assigned_agent, 50) > phase:
                    results.append(_blocked_phase_result(task, reason))
            break
    return results
