import os
import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
import warnings
from types import SimpleNamespace
from unittest.mock import patch


warnings.filterwarnings(
    "ignore",
    message="The default datetime adapter is deprecated.*",
    category=DeprecationWarning,
)

test_db = Path(__file__).with_name("test_aicompany.db")
if test_db.exists():
    test_db.unlink()
os.environ["DATABASE_URL"] = f"sqlite:///{test_db.as_posix()}"

from database.schema import ensure_schema
from database.db import SessionLocal, engine
from database.models import AgentRun, Approval, ApprovalComment, BuildRun, Milestone, Project, SupportTicket, Task
from services.agent_permissions import validate_agent_file_write
from services.backup_service import create_backup, restore_backup
from services.file_writer import extract_generated_files, write_agent_output
from services.company_service import submit_company_goal
from services.opportunity_service import create_opportunity, list_opportunities, score_opportunity
from services.project_completeness import audit_project_completeness, validate_task_file_output
from services.project_file_service import read_project_file, write_project_file
from services.project_service import ProjectService
from services.settings_service import get_settings, update_settings
from services.task_service import TaskService
from services import stack_registry


class FoundationServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ensure_schema()

    @classmethod
    def tearDownClass(cls):
        engine.dispose()

    def test_settings_round_trip(self):
        settings = update_settings({
            "output_base_dir": "C:/Project",
            "max_fix_attempts": 5,
            "max_concurrent_jobs": 2,
            "email_dry_run": False,
            "ollama_base_url": "http://127.0.0.1:11434",
            "ollama_manager_model": "qwen2.5:3b",
            "ollama_num_predict": 2048,
            "unsupported_key": "ignored",
        })

        self.assertEqual(settings["max_fix_attempts"], 5)
        self.assertEqual(settings["max_concurrent_jobs"], 2)
        self.assertFalse(settings["email_dry_run"])
        self.assertEqual(settings["ollama_manager_model"], "qwen2.5:3b")
        self.assertEqual(settings["ollama_num_predict"], 2048)
        self.assertNotIn("unsupported_key", settings)
        self.assertEqual(get_settings()["output_base_dir"], "C:/Project")

    def test_model_for_reads_saved_settings(self):
        update_settings({
            "ollama_default_model": "qwen2.5:3b",
            "ollama_developer_model": "qwen2.5-coder:3b",
        })

        from llm import model_for

        self.assertEqual(model_for("developer", "fallback-model"), "qwen2.5-coder:3b")
        self.assertEqual(model_for("frontend", "fallback-model"), "qwen2.5-coder:3b")
        self.assertEqual(model_for("backend", "fallback-model"), "qwen2.5-coder:3b")
        self.assertEqual(model_for("database", "fallback-model"), "qwen2.5-coder:3b")
        self.assertEqual(model_for("fullstack", "fallback-model"), "qwen2.5-coder:3b")
        self.assertEqual(model_for("unknown", "fallback-model"), "qwen2.5:3b")

    def test_ai_gateway_health_exposes_specialist_models(self):
        update_settings({
            "ollama_default_model": "qwen2.5:3b",
            "ollama_developer_model": "qwen2.5-coder:3b",
            "ollama_security_model": "qwen2.5-coder:3b",
            "ollama_testing_model": "qwen2.5-coder:3b",
        })

        with patch("services.ai_gateway.ollama_health", return_value={"ok": True, "models": []}):
            from services.ai_gateway import gateway_health

            health = gateway_health()

        self.assertEqual(health["models"]["fullstack"], "qwen2.5-coder:3b")
        self.assertEqual(health["models"]["frontend"], "qwen2.5-coder:3b")
        self.assertEqual(health["models"]["backend"], "qwen2.5-coder:3b")
        self.assertEqual(health["models"]["database"], "qwen2.5-coder:3b")
        self.assertEqual(health["models"]["security"], "qwen2.5-coder:3b")
        self.assertEqual(health["models"]["testing"], "qwen2.5-coder:3b")

    def test_model_preflight_reports_full_specialist_roster_with_deduped_models(self):
        update_settings({
            "ollama_default_model": "qwen2.5:3b",
            "ollama_manager_model": "qwen2.5:3b",
            "ollama_developer_model": "qwen2.5-coder:3b",
            "ollama_reviewer_model": "qwen2.5:3b",
            "ollama_security_model": "qwen2.5-coder:3b",
            "ollama_testing_model": "qwen2.5-coder:3b",
        })

        with patch("llm.ollama_health", return_value={"ok": True, "models": ["qwen2.5:3b", "qwen2.5-coder:3b"]}):
            from llm import model_preflight

            preflight = model_preflight()

        self.assertTrue(preflight["ok"])
        for role in ("frontend", "backend", "database", "fullstack", "marketing", "support"):
            self.assertIn(role, preflight["required_models"])
        self.assertEqual(preflight["required_models"]["fullstack"], "qwen2.5-coder:3b")
        self.assertEqual(preflight["required_models"]["marketing"], "qwen2.5:3b")
        self.assertEqual(preflight["missing_models"], [])

    def test_model_preflight_empty_roles_requires_no_ollama(self):
        from llm import model_preflight

        with patch("llm.ollama_health") as health:
            preflight = model_preflight([])

        health.assert_not_called()
        self.assertTrue(preflight["ok"])
        self.assertEqual(preflight["code"], "NO_MODEL_WORK")
        self.assertEqual(preflight["required_models"], {})
        self.assertEqual(preflight["missing_models"], [])

    def test_opportunity_scoring_and_persistence(self):
        score = score_opportunity(
            "Customer support dashboard",
            "Small companies need a central workflow to track customer support tickets, replies, reporting, and follow-up work without paying for a large SaaS product.",
            "Small service companies",
            "A local-first support portal with reports and automation.",
        )

        self.assertGreaterEqual(score["score"], 75)
        self.assertEqual(score["recommendation"], "VALIDATE_NOW")

        item = create_opportunity(
            "Customer support dashboard",
            "Small companies need a central workflow to track customer support tickets, replies, reporting, and follow-up work without paying for a large SaaS product.",
            "Small service companies",
            "A local-first support portal with reports and automation.",
        )

        opportunities = list_opportunities()
        self.assertIn(item.id, {opportunity.id for opportunity in opportunities})

    def test_agent_file_permissions_block_dangerous_paths(self):
        self.assertEqual(validate_agent_file_write("frontend", "src/App.vue")[0], True)
        self.assertEqual(validate_agent_file_write("frontend", ".env")[0], False)
        self.assertEqual(validate_agent_file_write("backend", "../outside.py")[0], False)
        self.assertEqual(validate_agent_file_write("support", "app/main.py")[0], False)
        self.assertEqual(validate_agent_file_write("support", "docs/known-issue.md")[0], True)

    def test_agent_file_permissions_are_scoped_by_stack(self):
        self.assertEqual(validate_agent_file_write("backend", "app/main.py", "fastapi")[0], True)
        self.assertEqual(validate_agent_file_write("backend", "src/App.vue", "fastapi")[0], False)
        self.assertEqual(validate_agent_file_write("frontend", "src/App.vue", "vue")[0], True)
        self.assertEqual(validate_agent_file_write("backend", "src/Program.cs", "dotnet-api")[0], True)
        self.assertEqual(validate_agent_file_write("backend", "src/Program.cs", "fastapi")[0], False)

        allowed, reason = validate_agent_file_write("frontend", "src/App.vue", "fastapi")
        self.assertFalse(allowed)
        self.assertIn("fastapi", reason)

        # No stack_key argument still works and matches today's global permission set.
        self.assertEqual(validate_agent_file_write("frontend", "src/App.vue")[0], True)
        self.assertEqual(validate_agent_file_write("support", "app/main.py")[0], False)

    def test_agent_output_writer_skips_disallowed_files(self):
        output = """
{"files": [
  {"path": "docs/reply.md", "content": "Support response"},
  {"path": "app/main.py", "content": "print('nope')"},
  {"path": ".env", "content": "SECRET=value"}
]}
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            result = write_agent_output(
                "Permission Test",
                "Draft support reply",
                "Support Agent",
                output,
                output_dir=temp_dir,
                agent_key="support",
            )

            self.assertEqual(len(result["generated_files"]), 1)
            self.assertTrue((Path(temp_dir) / "docs" / "reply.md").exists())
            self.assertFalse((Path(temp_dir) / "app" / "main.py").exists())
            self.assertFalse((Path(temp_dir) / ".env").exists())
            self.assertEqual(len(result["skipped_files"]), 2)

    def test_write_agent_output_scopes_generated_files_by_stack(self):
        output = """
{"files": [
  {"path": "app/main.py", "content": "print('hi')"},
  {"path": "src/App.vue", "content": "<template></template>"}
]}
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            result = write_agent_output(
                "Stack Scoped Test",
                "Build backend API",
                "Backend Agent",
                output,
                output_dir=temp_dir,
                agent_key="backend",
                stack_key="fastapi",
            )

            self.assertEqual(len(result["generated_files"]), 1)
            self.assertTrue((Path(temp_dir) / "app" / "main.py").exists())
            self.assertFalse((Path(temp_dir) / "src" / "App.vue").exists())
            self.assertEqual(len(result["skipped_files"]), 1)
            self.assertIn("fastapi", result["skipped_files"][0]["reason"])

    def test_agent_output_parser_accepts_common_markdown_file_formats(self):
        output = """
Here are the changed files.

File: app/main.py
```python
print("hello")
```

path: tests/test_main.py
```python
def test_ok():
    assert True
```

### `README.md`
```markdown
# Project
```

src/App.vue
```vue
<template><main>Ready</main></template>
```

```python tools/check_health.py
print("ok")
```
"""
        files = extract_generated_files(output)
        paths = [path for path, _content in files]

        self.assertEqual(
            set(paths),
            {"tools/check_health.py", "app/main.py", "tests/test_main.py", "README.md", "src/App.vue"},
        )

    def test_agent_output_writer_writes_markdown_file_blocks(self):
        output = """
File: app/main.py
```python
from fastapi import FastAPI

app = FastAPI()

@app.get("/health")
def health():
    return {"ok": True}
```
"""
        with tempfile.TemporaryDirectory() as temp_dir:
            result = write_agent_output(
                "Markdown Parser Test",
                "Build backend API",
                "Backend Agent",
                output,
                output_dir=temp_dir,
                agent_key="backend",
            )

            self.assertEqual(len(result["generated_files"]), 1)
            self.assertTrue((Path(temp_dir) / "app" / "main.py").exists())

    def test_project_handoffs_preserve_validation_steps(self):
        from services.project_memory import append_handoff, read_recent_handoffs, update_project_memory

        with tempfile.TemporaryDirectory() as temp_dir:
            output = json.dumps({
                "summary": "Added customer API endpoint.",
                "files": [{"path": "app/main.py", "content": "print('ok')"}],
                "assumptions": ["SQLite remains acceptable for local use."],
                "risks": ["Authentication is not wired yet."],
                "validation_steps": ["python -m pytest tests/test_api.py"],
            })

            entry = append_handoff(
                temp_dir,
                "Build customer API",
                "Backend Agent",
                output,
                generated_files=["app/main.py"],
            )
            memory_file = update_project_memory(
                temp_dir,
                "Handoff Test",
                "Build customer API",
                "Backend Agent",
                output,
                generated_files=["app/main.py"],
            )
            recent = read_recent_handoffs(temp_dir)
            memory = Path(memory_file).read_text(encoding="utf-8")

        self.assertEqual(entry["validation_steps"], ["python -m pytest tests/test_api.py"])
        self.assertIn("Validated: python -m pytest tests/test_api.py", recent)
        self.assertIn("Validation: python -m pytest tests/test_api.py", memory)

    def test_runtime_smoke_test_shape(self):
        with patch("services.runtime_health.ollama_health", return_value={"ok": True, "base_url": "http://127.0.0.1:11434", "models": ["qwen2.5:3b"]}), \
             patch("services.runtime_health.model_preflight", return_value={"ok": True, "message": "ready", "missing_models": []}), \
             patch("services.runtime_health.gateway_health", return_value={"ok": True, "provider": "ollama"}):
            from services.runtime_health import smoke_test

            result = smoke_test()

        self.assertTrue(result["ok"])
        names = {item["name"] for item in result["checks"]}
        self.assertIn("API responds", names)
        self.assertIn("Database reachable and migrated", names)
        self.assertIn("support cannot write backend code", names)
        self.assertIn("all agents are senior specialists with more than 20 years of experience", names)
        self.assertIn("engineering reports to Senior Fullstack Engineer", names)
        self.assertIn("Fullstack and Marketing report to Manager", names)
        self.assertIn("Manager reports CEO approvals", names)

    def test_runtime_logs_shape(self):
        from services.runtime_health import runtime_logs

        result = runtime_logs()

        self.assertIn("startup_log", result)
        self.assertIn("exists", result)
        self.assertIn("content", result)
        self.assertIn("truncated", result)

    def test_task_file_output_validation_requires_real_files_for_implementation(self):
        result = validate_task_file_output(
            "Build backend API",
            "Create endpoints and update project files.",
            "backend",
            [],
        )
        self.assertFalse(result["ok"])
        self.assertTrue(result["requires_files"])

        planning = validate_task_file_output(
            "Create product brief",
            "Document scope and assumptions.",
            "manager",
            [],
        )
        self.assertTrue(planning["ok"])
        self.assertFalse(planning["requires_files"])

    def test_review_and_strategy_tasks_do_not_require_file_output(self):
        strategy = validate_task_file_output(
            "Create test strategy",
            "Review current project risks and describe the recommended testing approach.",
            "testing",
            [],
        )
        self.assertTrue(strategy["ok"])
        self.assertFalse(strategy["requires_files"])

        security = validate_task_file_output(
            "Review security and privacy risks",
            "Analyze likely security risks and privacy concerns.",
            "security",
            [],
        )
        self.assertTrue(security["ok"])
        self.assertFalse(security["requires_files"])

        fix = validate_task_file_output(
            "Fix failing build/test run",
            "Update tests or source files so the build passes.",
            "testing",
            [],
        )
        self.assertFalse(fix["ok"])
        self.assertTrue(fix["requires_files"])

    def test_acceptance_criteria_influence_task_file_validation(self):
        needs_files = validate_task_file_output(
            "Backend change",
            "Improve customer records.",
            "backend",
            [],
            acceptance_criteria="- Real project files are created or updated using relative paths.",
        )
        self.assertFalse(needs_files["ok"])
        self.assertTrue(needs_files["requires_files"])

        missing_tests = validate_task_file_output(
            "Build backend API",
            "Create API routes.",
            "backend",
            ["app/main.py", "app/service.py"],
            acceptance_criteria="- Unit tests are added for the API route.",
        )
        self.assertFalse(missing_tests["ok"])
        self.assertIn("require tests", missing_tests["message"])

        with_tests = validate_task_file_output(
            "Build backend API",
            "Create API routes.",
            "backend",
            ["app/main.py", "tests/test_api.py"],
            acceptance_criteria="- Unit tests are added for the API route.",
        )
        self.assertTrue(with_tests["ok"])

    def test_feature_validation_rejects_single_file_placeholder_output(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "src" / "App.vue"
            path.parent.mkdir()
            path.write_text("<template><h1>Placeholder dashboard</h1></template>\n", encoding="utf-8")

            result = validate_task_file_output(
                "Build dashboard",
                "Create the customer dashboard UI.",
                "frontend",
                [str(path)],
                project_path=temp_dir,
            )

        self.assertFalse(result["ok"])
        self.assertIn("placeholder", result["message"].lower())

    def test_focused_fix_allows_single_real_file_output(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "src" / "utils.py"
            path.parent.mkdir()
            path.write_text(
                "def format_ticket_title(value):\n"
                "    cleaned = ' '.join(str(value).strip().split())\n"
                "    return cleaned[:80] if cleaned else 'Untitled ticket'\n",
                encoding="utf-8",
            )

            result = validate_task_file_output(
                "Fix ticket title formatting bug",
                "Fix a bug in the existing formatter.",
                "backend",
                [str(path)],
                project_path=temp_dir,
            )

        self.assertTrue(result["ok"])

    def test_project_completeness_detects_placeholder_vue_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "package.json").write_text('{"scripts":{"build":"vite build"}}\n', encoding="utf-8")
            (root / "index.html").write_text('<div id="app"></div>\n', encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "main.js").write_text("import './App.vue'\n", encoding="utf-8")
            (root / "src" / "App.vue").write_text("<template><h1>Placeholder</h1></template>\n", encoding="utf-8")

            result = audit_project_completeness(0, project_path=temp_dir, stack="vue")

        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(any("Only" in item["message"] for item in result["findings"]))

    def test_project_file_editor_round_trip_and_path_safety(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(
                    name="Editor Test",
                    description="",
                    project_path=temp_dir,
                    status="ACTIVE",
                )
                db.add(project)
                db.commit()
                db.refresh(project)
                project_id = project.id
            finally:
                db.close()

            saved = write_project_file(project_id, "src/example.py", "print('hello')\n")
            loaded = read_project_file(project_id, "src/example.py")

            self.assertEqual(saved["path"], "src/example.py")
            self.assertEqual(loaded["content"], "print('hello')\n")
            self.assertTrue((Path(temp_dir) / "src" / "example.py").exists())

            with self.assertRaises(ValueError):
                write_project_file(project_id, "../outside.py", "print('nope')\n")

    def test_ceo_report_includes_release_decision_and_phase_gate(self):
        overview = {
            "project": {
                "id": 123,
                "name": "Release Packet",
                "project_path": "C:/Project/Release Packet",
            },
            "project_exists": True,
            "architecture_ready": True,
            "blueprint_ready": True,
            "milestone_total": 1,
            "stack": "fastapi",
            "latest_build": {"status": "PASSED"},
            "quality": {"status": "PASS", "findings": []},
            "completeness": {"status": "PASS", "findings": []},
            "security": {"status": "PASS", "findings": []},
            "pending_approvals": 0,
            "support_counts": {},
            "task_counts": {"NEEDS_CHANGES": 1, "BACKLOG": 2},
            "milestone_counts": {"PLANNED": 1},
            "recommended_next_action": {
                "label": "Run unfinished agent tasks",
                "reason": "Backend work needs correction.",
            },
            "specialist_split": {
                "phase_blockers": [
                    {
                        "task_id": 1,
                        "title": "Fix backend API",
                        "agent": "backend",
                        "status": "NEEDS_CHANGES",
                        "phase": 10,
                    }
                ],
                "blocked_agents": ["security", "testing", "fullstack"],
            },
            "agent_workload": [
                {
                    "agent": "backend",
                    "name": "Backend Agent",
                    "title": "Principal Backend Architect",
                    "task_total": 1,
                    "latest_task": {
                        "title": "Fix backend API",
                        "status": "NEEDS_CHANGES",
                        "acceptance_criteria": "- API returns expected response.",
                    },
                },
                {
                    "agent": "security",
                    "name": "Security Agent",
                    "title": "Principal Security Engineer",
                    "task_total": 1,
                    "latest_task": {"title": "Review security", "status": "BACKLOG"},
                },
            ],
        }

        with patch("services.project_report.project_overview", return_value=overview):
            from services.project_report import build_ceo_report

            report = build_ceo_report(123)

        self.assertFalse(report["ready"])
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("phase gate blocker", report["blockers"][0])
        self.assertIn("## Release Decision", report["report"])
        self.assertIn("## Phase Gate", report["report"])
        self.assertIn("Principal Backend Architect: NEEDS_CHANGES - Fix backend API", report["report"])
        self.assertIn("Acceptance Criteria Snapshot", report["report"])
        self.assertIn("API returns expected response", report["report"])

    def test_release_check_workflow_uses_ceo_report_decision(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = ProjectService.create_project("Release Workflow", "", temp_dir)
            report = {
                "project_id": project.id,
                "project_name": project.name,
                "ready": False,
                "decision": "BLOCKED",
                "blockers": ["1 phase gate blocker(s) prevent later specialist lanes."],
                "report": "# CEO Project Report\n\n## Release Decision\n- Decision: BLOCKED\n",
                "project_path": temp_dir,
                "overview": {"specialist_split": {"phase_blockers": [{"agent": "backend"}]}},
            }

            with patch("api.main.build_ceo_report", return_value=report):
                from api.main import project_workflow
                from api.schemas import ProjectWorkflowCreate

                result = project_workflow(
                    project.id,
                    ProjectWorkflowCreate(workflow="release_check"),
                    None,
                )

        self.assertFalse(result["ready"])
        self.assertEqual(result["decision"], "BLOCKED")
        self.assertEqual(result["blockers"], report["blockers"])
        self.assertIn("Release Decision", result["report"])
        self.assertEqual(result["overview"]["specialist_split"]["phase_blockers"][0]["agent"], "backend")

    def test_company_digest_includes_portfolio_readiness_and_next_steps(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            ready_project = ProjectService.create_project("Ready Portfolio", "", str(Path(temp_dir) / "ready"))
            blocked_project = ProjectService.create_project("Blocked Portfolio", "", str(Path(temp_dir) / "blocked"))
            reports = {
                ready_project.id: {
                    "project_id": ready_project.id,
                    "project_name": ready_project.name,
                    "ready": True,
                    "decision": "READY",
                    "blockers": [],
                    "overview": {
                        "readiness": {"score": 96, "label": "Launch ready"},
                        "recommended_next_action": {"label": "Run release readiness check"},
                        "operating_plan": [
                            {
                                "step": 1,
                                "label": "Run release readiness check",
                                "workflow": "release_check",
                                "can_run": True,
                                "reason": "Prepare the CEO release packet.",
                                "source_gap": "ready",
                            }
                        ],
                    },
                },
                blocked_project.id: {
                    "project_id": blocked_project.id,
                    "project_name": blocked_project.name,
                    "ready": False,
                    "decision": "BLOCKED",
                    "blockers": ["Latest build/test run has not passed."],
                    "overview": {
                        "readiness": {"score": 60, "label": "In progress"},
                        "recommended_next_action": {"label": "Build and repair"},
                        "operating_plan": [
                            {
                                "step": 1,
                                "label": "Build and repair",
                                "workflow": "build_until_pass",
                                "can_run": True,
                                "reason": "Run the build/test repair loop until the project passes.",
                                "source_gap": "build",
                            }
                        ],
                    },
                },
            }

            with patch("services.company_report.build_ceo_report", side_effect=lambda project_id: reports.get(project_id)), \
                 patch("services.company_report.finance_summary", return_value={"currency": "ZAR", "revenue": 0, "expenses": 0, "profit": 0}), \
                 patch("services.company_report.metric_summary", return_value={"entry_count": 0}):
                from services.company_report import build_company_digest

                digest = build_company_digest()

        self.assertEqual(digest["ready_projects"], 1)
        self.assertEqual(digest["blocked_projects"], 1)
        self.assertEqual(digest["average_readiness"], 78)
        self.assertIn("1/2 project(s) ready", digest["summary"])
        self.assertEqual(digest["project_health"][0]["project_name"], "Blocked Portfolio")
        self.assertEqual(digest["project_health"][0]["readiness_score"], 60)
        self.assertEqual(digest["portfolio_next_steps"][0]["workflow"], "build_until_pass")
        self.assertIn("## Portfolio Operating Plan", digest["report"])
        self.assertIn("Blocked Portfolio: Build and repair", digest["report"])

    def test_save_ceo_report_writes_latest_release_packet(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            overview = {
                "project": {
                    "id": 321,
                    "name": "Save Packet",
                    "project_path": temp_dir,
                },
                "project_exists": True,
                "architecture_ready": True,
                "blueprint_ready": True,
                "milestone_total": 1,
                "stack": "fastapi",
                "latest_build": {"status": "PASSED"},
                "quality": {"status": "PASS", "findings": []},
                "completeness": {"status": "PASS", "findings": []},
                "security": {"status": "PASS", "findings": []},
                "pending_approvals": 0,
                "support_counts": {},
                "task_counts": {"DONE": 1},
                "milestone_counts": {"COMPLETE": 1},
                "recommended_next_action": {"label": "Run release readiness check", "reason": "No blockers."},
                "specialist_split": {"phase_blockers": [], "blocked_agents": []},
                "agent_workload": [],
            }

            with patch("services.project_report.project_overview", return_value=overview):
                from services.project_report import save_ceo_report

                saved = save_ceo_report(321)

            latest_path = Path(saved["latest_path"])
            saved_path = Path(saved["saved_path"])

            self.assertEqual(saved["decision"], "READY")
            self.assertTrue(latest_path.exists())
            self.assertTrue(saved_path.exists())
            self.assertIn("Decision: READY", latest_path.read_text(encoding="utf-8"))

    def test_project_update_and_delete_cleanup(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = ProjectService.create_project("Original Name", "Original description", temp_dir)
            updated = ProjectService.update_project(project.id, {
                "name": "Renamed Project",
                "description": "Updated description",
                "status": "PAUSED",
            })

            self.assertEqual(updated.name, "Renamed Project")
            self.assertEqual(updated.description, "Updated description")
            self.assertEqual(updated.status, "PAUSED")

            db = SessionLocal()
            try:
                task = Task(project_id=project.id, title="Temporary task", description="")
                db.add(task)
                db.commit()
                db.refresh(task)
                db.add(Approval(task_id=task.id, title="Temporary approval", reason=""))
                db.add(AgentRun(task_id=task.id, agent_name="backend", status="COMPLETED"))
                db.commit()
                task_id = task.id
            finally:
                db.close()

            result = ProjectService.delete_project(project.id)

            db = SessionLocal()
            try:
                self.assertIsNone(db.query(Project).filter(Project.id == project.id).first())
                self.assertEqual(db.query(Task).filter(Task.project_id == project.id).count(), 0)
                self.assertEqual(db.query(Approval).filter(Approval.task_id == task_id).count(), 0)
                self.assertEqual(db.query(AgentRun).filter(AgentRun.task_id == task_id).count(), 0)
            finally:
                db.close()

            self.assertTrue(result["deleted"])
            self.assertTrue(Path(temp_dir).exists())

    def test_database_backup_restore_rolls_back_local_state(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            update_settings({"output_base_dir": temp_dir})
            db = SessionLocal()
            try:
                before = Project(name="Backup Before", description="", project_path=temp_dir, status="ACTIVE")
                db.add(before)
                db.commit()
                backup = create_backup()

                after = Project(name="Backup After", description="", project_path=temp_dir, status="ACTIVE")
                db.add(after)
                db.commit()
            finally:
                db.close()

            result = restore_backup(backup["backup_path"])

            db = SessionLocal()
            try:
                names = {project.name for project in db.query(Project).all()}
            finally:
                db.close()

            self.assertIn("Backup Before", names)
            self.assertNotIn("Backup After", names)
            self.assertEqual(result["restored_from"], backup["backup_path"])
            self.assertTrue(Path(result["pre_restore_backup"]).exists())

    def test_create_backup_generates_unique_filenames_even_when_clock_does_not_advance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            update_settings({"output_base_dir": temp_dir})
            frozen = datetime(2026, 1, 1, tzinfo=timezone.utc)
            with patch("services.backup_service.utc_now", return_value=frozen):
                first = create_backup()
                second = create_backup()

            self.assertNotEqual(first["backup_path"], second["backup_path"])
            self.assertTrue(Path(first["backup_path"]).exists())
            self.assertTrue(Path(second["backup_path"]).exists())

    def test_database_backup_restore_rolls_back_even_when_clock_does_not_advance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            update_settings({"output_base_dir": temp_dir})
            frozen = datetime(2026, 1, 1, tzinfo=timezone.utc)

            db = SessionLocal()
            try:
                before = Project(name="Frozen Backup Before", description="", project_path=temp_dir, status="ACTIVE")
                db.add(before)
                db.commit()

                with patch("services.backup_service.utc_now", return_value=frozen):
                    backup = create_backup()

                after = Project(name="Frozen Backup After", description="", project_path=temp_dir, status="ACTIVE")
                db.add(after)
                db.commit()
            finally:
                db.close()

            with patch("services.backup_service.utc_now", return_value=frozen):
                result = restore_backup(backup["backup_path"])

            db = SessionLocal()
            try:
                names = {project.name for project in db.query(Project).all()}
            finally:
                db.close()

            self.assertIn("Frozen Backup Before", names)
            self.assertNotIn("Frozen Backup After", names)
            self.assertEqual(result["restored_from"], backup["backup_path"])
            self.assertTrue(Path(result["pre_restore_backup"]).exists())
            self.assertNotEqual(result["pre_restore_backup"], backup["backup_path"])

    def test_approval_review_includes_completeness_and_diff_preview(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Approval Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(
                    project_id=project.id,
                    title="Build approval review",
                    description="",
                    assigned_agent="backend",
                    status="AWAITING_APPROVAL",
                )
                db.add(task)
                db.commit()
                db.refresh(task)
                run = AgentRun(
                    task_id=task.id,
                    agent_name="backend",
                    status="COMPLETED",
                    input_text="",
                    output_text="done",
                    output_files=json.dumps(["app/main.py", "tests/test_app.py"]),
                )
                db.add(run)
                db.commit()
                approval = Approval(task_id=task.id, title="Review backend work", reason="Generated code is ready.")
                db.add(approval)
                db.commit()
                db.refresh(approval)
                approval_id = approval.id
            finally:
                db.close()

            with patch("services.approval_service.audit_python_project", return_value={"status": "PASS", "findings": []}), \
                 patch("services.approval_service.audit_project_completeness", return_value={"status": "FAIL", "findings": [{"severity": "HIGH", "file": "app/main.py", "message": "Incomplete"}]}), \
                 patch("services.approval_service.scan_project_security", return_value={"status": "PASS", "findings": []}), \
                 patch("services.approval_service.git_status", return_value={
                     "is_repo": True,
                     "branch": "wacko/task-1-backend",
                     "status": " M app/main.py\n?? tests/test_app.py\n",
                     "diff": "diff --git a/app/main.py b/app/main.py\n+print('ready')\n",
                     "staged_diff": "",
                 }):
                from services.approval_service import approval_review_package

                review = approval_review_package(approval_id)

            self.assertEqual(review["completeness"]["status"], "FAIL")
            self.assertEqual(review["diff"]["changed_files"], ["app/main.py", "tests/test_app.py"])
            self.assertIn("+print('ready')", review["diff"]["preview"])
            self.assertEqual(review["output_files"], ["app/main.py", "tests/test_app.py"])

    def test_approval_routing_matches_company_hierarchy(self):
        from services.approval_routing import reviewer_for_agent

        self.assertEqual(reviewer_for_agent("frontend"), "fullstack")
        self.assertEqual(reviewer_for_agent("backend"), "fullstack")
        self.assertEqual(reviewer_for_agent("database"), "fullstack")
        self.assertEqual(reviewer_for_agent("security"), "fullstack")
        self.assertEqual(reviewer_for_agent("testing"), "fullstack")
        self.assertEqual(reviewer_for_agent("support"), "fullstack")
        self.assertEqual(reviewer_for_agent("database_builder"), "fullstack")
        self.assertEqual(reviewer_for_agent("designer"), "fullstack")
        self.assertEqual(reviewer_for_agent("fullstack"), "manager")
        self.assertEqual(reviewer_for_agent("marketing"), "manager")
        self.assertEqual(reviewer_for_agent("manager"), "ceo")
        self.assertEqual(reviewer_for_agent(" Backend "), "fullstack")
        self.assertEqual(reviewer_for_agent("MARKETING"), "manager")
        self.assertEqual(reviewer_for_agent("wizard"), "manager")

    def test_engineering_approval_auto_flows_through_fullstack_and_manager(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Hierarchy Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(
                    project_id=project.id,
                    title="Build backend workflow",
                    description="Create API endpoints and persistence.",
                    assigned_agent="backend",
                    status="AWAITING_APPROVAL",
                )
                db.add(task)
                db.commit()
                db.refresh(task)
                run = AgentRun(
                    task_id=task.id,
                    agent_name="backend",
                    status="COMPLETED",
                    input_text="",
                    output_text="done",
                    output_files=json.dumps(["app/main.py"]),
                )
                db.add(run)
                db.commit()
                task_id = task.id
            finally:
                db.close()

            review = {
                "latest_run": SimpleNamespace(status="COMPLETED"),
                "latest_build": None,
                "quality": {"status": "PASS", "findings": []},
                "completeness": {"status": "PASS", "findings": []},
                "security": {"status": "PASS", "findings": []},
            }

            with patch("services.approval_routing.approval_review_package", return_value=review):
                from services.approval_routing import create_routed_approval

                create_routed_approval(task_id, "backend", "Backend Agent")

            db = SessionLocal()
            try:
                approvals = db.query(Approval).filter(Approval.task_id == task_id).order_by(Approval.id).all()
                task = db.query(Task).filter(Task.id == task_id).first()
                reviewers = [approval.assigned_reviewer for approval in approvals]
                statuses = [approval.status for approval in approvals]
            finally:
                db.close()

            self.assertEqual(reviewers, ["fullstack", "manager"])
            self.assertEqual(statuses, ["APPROVED", "APPROVED"])
            self.assertEqual(task.status, "DONE")

    def test_manager_approval_still_waits_for_ceo(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="CEO Approval Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(
                    project_id=project.id,
                    title="Approve product strategy",
                    description="Manager asks CEO for strategic approval.",
                    assigned_agent="manager",
                    status="AWAITING_APPROVAL",
                )
                db.add(task)
                db.commit()
                db.refresh(task)
                task_id = task.id
            finally:
                db.close()

            from services.approval_routing import create_routed_approval

            approval = create_routed_approval(task_id, "manager", "Manager Agent")

            db = SessionLocal()
            try:
                saved = db.query(Approval).filter(Approval.id == approval.id).first()
            finally:
                db.close()

            self.assertEqual(saved.assigned_reviewer, "ceo")
            self.assertEqual(saved.status, "PENDING")

    def test_agents_api_exposes_reporting_lines(self):
        from api.main import list_agents

        data = list_agents()
        self.assertEqual(data["backend"]["reports_to"], "Senior Fullstack Engineer")
        self.assertEqual(data["fullstack"]["reports_to"], "Manager Agent")
        self.assertEqual(data["manager"]["reports_to"], "CEO")
        self.assertEqual(data["backend"]["title"], "Principal Backend Architect")
        self.assertGreater(data["backend"]["years_experience"], 20)
        self.assertIn("Owns API behavior", data["backend"]["task_focus"])

    def test_task_creation_normalizes_agent_lane(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = ProjectService.create_project("Agent Normalize", "", temp_dir)

            valid = TaskService.create_task(
                project.id,
                "Backend task",
                "",
                assigned_agent=" Backend ",
                acceptance_criteria="- API returns expected response.",
            )
            invalid = TaskService.create_task(
                project.id,
                "Unknown task",
                "",
                assigned_agent="wizard",
            )

        self.assertEqual(valid.assigned_agent, "backend")
        self.assertIn("API returns expected response", valid.acceptance_criteria)
        self.assertEqual(invalid.assigned_agent, "manager")

    def test_task_preflight_roles_follow_runnable_agent_lanes(self):
        from services.task_service import agent_roles_for_project_tasks, agent_roles_for_task

        with tempfile.TemporaryDirectory() as temp_dir:
            project = ProjectService.create_project("Preflight Roles", "", temp_dir)
            backend = TaskService.create_task(project.id, "Backend", "", assigned_agent="backend")
            fullstack = TaskService.create_task(project.id, "Fullstack", "", assigned_agent="fullstack")
            done = TaskService.create_task(project.id, "Done security", "", assigned_agent="security")
            TaskService.update_status(done.id, "DONE")

        self.assertEqual(agent_roles_for_task(backend.id), ["backend"])
        self.assertEqual(agent_roles_for_task(999999), [])
        self.assertEqual(agent_roles_for_project_tasks(project.id), ["backend", "fullstack"])
        self.assertEqual(agent_roles_for_project_tasks(project.id, skip_task_ids={backend.id}), ["fullstack"])

    def test_manager_prompt_and_normalization_use_senior_specialist_split(self):
        from services.company_service import create_manager_plan, normalize_plan

        model_plan = {
            "project_name": "Dashboard API",
            "project_description": "Build a dashboard with an API.",
            "manager_summary": "Split work between specialists.",
            "tasks": [
                {
                    "title": "Build backend API",
                    "description": "Create API routes and service behavior.",
                    "acceptance_criteria": "- Routes are implemented.\n- Service behavior is validated.",
                    "assigned_agent": "backend",
                    "priority": "HIGH",
                }
            ],
        }

        with patch("services.company_service.run_model", return_value=json.dumps(model_plan)) as run_model:
            plan = create_manager_plan("Build an API dashboard", "auto")

        prompt = run_model.call_args.args[1]
        self.assertIn("Available specialist roster", prompt)
        self.assertIn("more than 20 years of experience", prompt)
        self.assertIn("acceptance_criteria", prompt)
        self.assertIn("Split work across distinct specialists", prompt)
        self.assertIn("Principal Backend Architect", prompt)

        assigned = {task["assigned_agent"] for task in plan["tasks"]}
        self.assertTrue({"backend", "fullstack", "security", "testing"}.issubset(assigned))
        backend_task = next(task for task in plan["tasks"] if task["assigned_agent"] == "backend")
        self.assertIn("Routes are implemented", backend_task["acceptance_criteria"])

        normalized = normalize_plan("Build an API dashboard", {
            "tasks": [
                {
                    "title": "Use unknown role",
                    "description": "Create a dashboard API.",
                    "assigned_agent": "wizard",
                    "priority": "HIGH",
                }
            ]
        })
        normalized_agents = {task["assigned_agent"] for task in normalized["tasks"]}
        self.assertIn("manager", normalized_agents)
        self.assertTrue({"frontend", "backend", "fullstack", "security", "testing"}.issubset(normalized_agents))
        self.assertTrue(all(task["acceptance_criteria"] for task in normalized["tasks"]))

    def test_non_software_plan_is_not_forced_through_engineering_split(self):
        from services.company_service import normalize_plan

        normalized = normalize_plan("Draft a launch campaign", {
            "tasks": [
                {
                    "title": "Draft launch messaging",
                    "description": "Create positioning copy for a campaign.",
                    "assigned_agent": "marketing",
                    "priority": "MEDIUM",
                }
            ]
        })

        self.assertEqual([task["assigned_agent"] for task in normalized["tasks"]], ["marketing"])

    def test_agent_prompt_contains_senior_ownership_contract(self):
        from agents.registry import get_agent
        from services.orchestrator import build_agent_prompt

        prompt = build_agent_prompt(
            "Build backend workflow",
            "Create API endpoints and service behavior.",
            "- Endpoint accepts valid input.\n- Service behavior is covered by tests.",
            get_agent("backend"),
            "C:/Project/Example",
            "No context.",
            "No memory.",
            "No handoffs.",
            "Use FastAPI.",
            "fastapi",
        )

        self.assertIn("Principal Backend Architect", prompt)
        self.assertIn("23+ years of experience", prompt)
        self.assertIn("more than 20 years of experience", prompt)
        self.assertIn("Owns API behavior", prompt)
        self.assertIn("Definition of done:", prompt)
        self.assertIn("Endpoint accepts valid input", prompt)
        self.assertIn("Write scope:", prompt)
        self.assertIn("Reporting line:", prompt)

    def test_fullstack_generation_uses_integration_role_rules(self):
        from agents.developer.developer import developer_agent, role_from_prompt
        from services.ai_gateway import structured_file_change_prompt

        captured = {}

        def fake_generate(role, task):
            captured["role"] = role
            captured["task"] = task
            return "{}"

        with patch("agents.developer.developer.generate_file_change_response", side_effect=fake_generate):
            developer_agent("You are the Senior Fullstack Engineer. Integrate backend, database, and frontend work.")

        self.assertEqual(captured["role"], "fullstack")
        backend_prompt = (
            "You are the Backend Agent in Wacko Inc.\n\n"
            "Reporting line: backend reports to the Senior Fullstack Engineer."
        )
        self.assertEqual(role_from_prompt(backend_prompt), "backend")
        self.assertEqual(role_from_prompt("You are the Database Agent in Wacko Inc."), "database")
        self.assertEqual(role_from_prompt("You are the Frontend Agent in Wacko Inc."), "frontend")
        self.assertEqual(role_from_prompt("You are the Database Builder Agent in Wacko Inc."), "database_builder")
        self.assertEqual(role_from_prompt("You are the Designer Agent in Wacko Inc."), "designer")

        prompt = structured_file_change_prompt("fullstack", "Integrate the release.")
        self.assertIn("Senior Fullstack Engineer", prompt)
        self.assertIn("cross-stack integration", prompt)
        self.assertIn("validation commands", prompt)

    def test_designer_agent_is_registered_with_developer_handler_and_role_rules(self):
        from agents.developer.developer import developer_agent
        from agents.registry import AGENT_PROFILES
        from services.ai_gateway import structured_file_change_prompt

        self.assertIn("designer", AGENT_PROFILES)
        self.assertEqual(AGENT_PROFILES["designer"]["handler"], developer_agent)
        self.assertIn("capabilities", AGENT_PROFILES["designer"])

        prompt = structured_file_change_prompt("designer", "Design the login screen.")
        self.assertIn("design/spec.md", prompt)
        self.assertIn("design/mockups", prompt)
        self.assertIn("Do not write frontend/, backend/, or src/ files directly", prompt)

    def test_database_builder_agent_is_registered_with_developer_handler_and_role_rules(self):
        from agents.developer.developer import developer_agent
        from agents.registry import AGENT_PROFILES
        from services.ai_gateway import structured_file_change_prompt

        self.assertIn("database_builder", AGENT_PROFILES)
        self.assertEqual(AGENT_PROFILES["database_builder"]["handler"], developer_agent)

        architect_prompt = structured_file_change_prompt("database", "Design the schema for a ticketing system.")
        self.assertIn("db/schema-design.md", architect_prompt)
        self.assertIn("Do not write migration files", architect_prompt)

        builder_prompt = structured_file_change_prompt("database_builder", "Implement the ticketing schema.")
        self.assertIn("Implement exactly what db/schema-design.md specifies", builder_prompt)

    def test_project_overview_exposes_senior_work_split(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Split Overview", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                for title, agent in [
                    ("Build backend API", "backend"),
                    ("Review security", "security"),
                    ("Create regression tests", "testing"),
                    ("Integrate release", "fullstack"),
                ]:
                    db.add(Task(
                        project_id=project.id,
                        title=title,
                        description="",
                        assigned_agent=agent,
                        status="BACKLOG",
                    ))
                db.commit()
                project_id = project.id
            finally:
                db.close()

            with patch("services.project_overview.audit_python_project", return_value={"status": "PASS", "findings": []}), \
                 patch("services.project_overview.audit_project_completeness", return_value={"status": "PASS", "findings": []}), \
                 patch("services.project_overview.scan_project_security", return_value={"status": "PASS", "findings": []}):
                from services.project_overview import project_overview

                overview = project_overview(project_id)

        split = overview["specialist_split"]
        self.assertTrue(split["software_split_ready"])
        self.assertEqual(split["missing_core_agents"], [])
        self.assertGreaterEqual(split["assigned_agent_count"], 4)
        backend = next(agent for agent in overview["agent_workload"] if agent["agent"] == "backend")
        self.assertEqual(backend["title"], "Principal Backend Architect")
        self.assertGreater(backend["years_experience"], 20)
        self.assertEqual(backend["reports_to"], "Senior Fullstack Engineer")
        self.assertEqual(backend["delivery_stage"], "Implement specialist lane")

    def test_project_overview_exposes_phase_blockers(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Blocked Overview", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                project_id = project.id
                for title, agent, status in [
                    ("Fix backend API", "backend", "NEEDS_CHANGES"),
                    ("Review security", "security", "BACKLOG"),
                    ("Create regression tests", "testing", "BACKLOG"),
                    ("Integrate release", "fullstack", "BACKLOG"),
                ]:
                    db.add(Task(
                        project_id=project_id,
                        title=title,
                        description="",
                        assigned_agent=agent,
                        status=status,
                    ))
                db.commit()
            finally:
                db.close()

            with patch("services.project_overview.audit_python_project", return_value={"status": "PASS", "findings": []}), \
                 patch("services.project_overview.audit_project_completeness", return_value={"status": "PASS", "findings": []}), \
                 patch("services.project_overview.scan_project_security", return_value={"status": "PASS", "findings": []}):
                from services.project_overview import project_overview

                overview = project_overview(project_id)

        split = overview["specialist_split"]
        self.assertEqual(split["phase_blockers"][0]["agent"], "backend")
        self.assertEqual(split["phase_blockers"][0]["status"], "NEEDS_CHANGES")
        self.assertEqual(split["blocked_agents"], ["security", "testing", "fullstack"])

    def test_project_overview_scores_launch_ready_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / ".wacko").mkdir()
            (root / ".wacko" / "architecture.json").write_text("{}", encoding="utf-8")
            (root / ".wacko" / "system_blueprint.json").write_text("{}", encoding="utf-8")
            (root / "ARCHITECTURE.md").write_text("# Architecture\n", encoding="utf-8")
            (root / "SYSTEM_BLUEPRINT.md").write_text("# Blueprint\n", encoding="utf-8")
            db = SessionLocal()
            try:
                project = Project(name="Ready Overview", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                project_id = project.id
                milestone = Milestone(project_id=project_id, name="Release 1", status="DONE", sort_order=1)
                db.add(milestone)
                db.add(BuildRun(project_id=project_id, project_path=temp_dir, stack="python", status="PASSED"))
                for title, agent in [
                    ("Build frontend UI", "frontend"),
                    ("Build backend API", "backend"),
                    ("Design database schema", "database"),
                    ("Review security", "security"),
                    ("Create regression tests", "testing"),
                    ("Integrate release", "fullstack"),
                ]:
                    db.add(Task(
                        project_id=project_id,
                        title=title,
                        description="",
                        assigned_agent=agent,
                        status="COMPLETED",
                    ))
                db.commit()
            finally:
                db.close()

            with patch("services.project_overview.audit_python_project", return_value={"status": "PASS", "findings": []}), \
                 patch("services.project_overview.audit_project_completeness", return_value={"status": "PASS", "findings": []}), \
                 patch("services.project_overview.scan_project_security", return_value={"status": "PASS", "findings": []}):
                from services.project_overview import project_overview

                overview = project_overview(project_id)

        readiness = overview["readiness"]
        self.assertEqual(readiness["score"], 100)
        self.assertEqual(readiness["label"], "Launch ready")
        self.assertEqual(readiness["top_gaps"], [])
        self.assertTrue(all(check["status"] == "PASS" for check in readiness["checks"]))
        self.assertEqual(overview["operating_plan"][0]["workflow"], "release_check")
        self.assertTrue(overview["operating_plan"][0]["can_run"])

    def test_agent_profiles_have_complete_roster_fields(self):
        from agents.registry import AGENT_PROFILES

        required_fields = {"reports_to", "run_phase", "delivery_stage", "writes_code", "model_fallback"}
        valid_reports_to = {"fullstack", "manager", "ceo"}

        for key, profile in AGENT_PROFILES.items():
            missing = required_fields - profile.keys()
            self.assertFalse(missing, f"{key} is missing fields: {missing}")
            self.assertIn(profile["reports_to"], valid_reports_to, f"{key} has invalid reports_to: {profile['reports_to']}")
            self.assertIsInstance(profile["run_phase"], int, f"{key}'s run_phase must be an int")
            self.assertIsInstance(profile["writes_code"], bool, f"{key}'s writes_code must be a bool")
            self.assertIn("model_alias", profile, f"{key} is missing model_alias (use None if no alias)")

        self.assertEqual(
            {key for key, p in AGENT_PROFILES.items() if p["writes_code"]},
            {"frontend", "backend", "database_builder"},
        )
        self.assertEqual(AGENT_PROFILES["database"]["run_phase"], 7)
        self.assertEqual(AGENT_PROFILES["database_builder"]["run_phase"], 9)
        self.assertEqual(AGENT_PROFILES["manager"]["reports_to"], "ceo")
        self.assertEqual(AGENT_PROFILES["fullstack"]["reports_to"], "manager")
        self.assertEqual(AGENT_PROFILES["frontend"]["reports_to"], "fullstack")

    def test_project_overview_readiness_names_top_gaps(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Risky Overview", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                project_id = project.id
                db.add(Task(
                    project_id=project_id,
                    title="Fix backend API",
                    description="",
                    assigned_agent="backend",
                    status="NEEDS_CHANGES",
                ))
                db.commit()
            finally:
                db.close()

            with patch("services.project_overview.audit_python_project", return_value={"status": "FAIL", "findings": [{"severity": "HIGH", "file": "app.py", "message": "broken"}]}), \
                 patch("services.project_overview.audit_project_completeness", return_value={"status": "FAIL", "findings": [{"severity": "HIGH", "file": "", "message": "missing tests"}]}), \
                 patch("services.project_overview.scan_project_security", return_value={"status": "WARN", "findings": [{"severity": "HIGH", "file": "app.py", "message": "secret"}]}):
                from services.project_overview import project_overview

                overview = project_overview(project_id)

        readiness = overview["readiness"]
        self.assertLess(readiness["score"], 75)
        gap_keys = {gap["key"] for gap in readiness["top_gaps"]}
        self.assertIn("build", gap_keys)
        self.assertIn("project_files", {check["key"] for check in readiness["strengths"]})
        self.assertTrue(any(check["key"] == "security" and check["deduction"] > 0 for check in readiness["checks"]))
        plan = overview["operating_plan"]
        self.assertEqual(plan[0]["workflow"], "build_until_pass")
        self.assertTrue(plan[0]["can_run"])
        self.assertEqual(plan[0]["source_gap"], "build")

    def test_project_overview_operating_plan_waits_for_running_job(self):
        overview = {
            "latest_job": {"status": "RUNNING", "title": "Full agent build cycle"},
            "readiness": {"top_gaps": [{"key": "build", "deduction": 12}]},
        }

        from services.project_overview import operating_plan

        plan = operating_plan(overview)

        self.assertEqual(plan[0]["workflow"], "wait")
        self.assertFalse(plan[0]["can_run"])
        self.assertIn("RUNNING", plan[0]["reason"])

    def test_project_task_runner_orders_specialist_lanes_before_fullstack(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Lane Order", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                project_id = project.id
                for title, agent, priority in [
                    ("Integrate release", "fullstack", "HIGH"),
                    ("Create regression tests", "testing", "LOW"),
                    ("Build backend API", "backend", "MEDIUM"),
                    ("Design database schema", "database", "MEDIUM"),
                    ("Review security", "security", "HIGH"),
                    ("Build frontend UI", "frontend", "LOW"),
                ]:
                    db.add(Task(
                        project_id=project_id,
                        title=title,
                        description="",
                        assigned_agent=agent,
                        priority=priority,
                        status="BACKLOG",
                    ))
                db.commit()
            finally:
                db.close()

            seen = []
            events = []

            def fake_run_task(task_id, output_dir=None):
                db = SessionLocal()
                try:
                    task = db.query(Task).filter(Task.id == task_id).first()
                    seen.append(task.assigned_agent)
                finally:
                    db.close()
                return {"task_id": task_id, "status": "COMPLETED"}

            with patch("services.company_service.run_task", side_effect=fake_run_task):
                from services.company_service import run_project_tasks

                run_project_tasks(
                    project_id,
                    output_dir=temp_dir,
                    emit_event=lambda message, level="INFO", data=None: events.append((message, level, data)),
                )

        self.assertEqual(seen[:3], ["database", "backend", "frontend"])
        self.assertEqual(seen[3:5], ["security", "testing"])
        self.assertEqual(seen[5], "fullstack")
        event_messages = [event[0] for event in events]
        self.assertIn("Starting specialist phase 10.", event_messages)
        self.assertIn("Starting specialist phase 20.", event_messages)
        self.assertIn("Starting specialist phase 30.", event_messages)
        self.assertTrue(any("Running backend task #" in message for message in event_messages))
        self.assertTrue(any("finished with COMPLETED" in message for message in event_messages))

    def test_project_task_runner_blocks_later_phases_after_failed_phase(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Phase Gate", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                project_id = project.id
                for title, agent in [
                    ("Build backend API", "backend"),
                    ("Design database schema", "database"),
                    ("Create regression tests", "testing"),
                    ("Integrate release", "fullstack"),
                ]:
                    db.add(Task(
                        project_id=project_id,
                        title=title,
                        description="",
                        assigned_agent=agent,
                        priority="MEDIUM",
                        status="BACKLOG",
                    ))
                db.commit()
            finally:
                db.close()

            seen = []
            events = []

            def fake_run_task(task_id, output_dir=None):
                db = SessionLocal()
                try:
                    task = db.query(Task).filter(Task.id == task_id).first()
                    seen.append(task.assigned_agent)
                    status = "NEEDS_CHANGES" if task.assigned_agent == "backend" else "COMPLETED"
                    return {"task_id": task_id, "agent_name": task.assigned_agent, "status": status}
                finally:
                    db.close()

            with patch("services.company_service.run_task", side_effect=fake_run_task):
                from services.company_service import run_project_tasks

                results = run_project_tasks(
                    project_id,
                    output_dir=temp_dir,
                    emit_event=lambda message, level="INFO", data=None: events.append((message, level, data)),
                )

        self.assertEqual(seen, ["database", "backend"])
        blocked = [result for result in results if result["status"] == "BLOCKED"]
        self.assertEqual([result["agent_name"] for result in blocked], ["testing", "fullstack"])
        self.assertIn("Later specialist phases are blocked", blocked[0]["message"])
        warnings = [event for event in events if event[1] == "WARN"]
        self.assertEqual(len(warnings), 1)
        self.assertIn("Later specialist phases are blocked", warnings[0][0])
        self.assertEqual(
            [task["agent"] for task in warnings[0][2]["blocked_tasks"]],
            ["testing", "fullstack"],
        )

    def test_internal_approval_cannot_be_decided_by_ceo_endpoint(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Internal Approval API Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(
                    project_id=project.id,
                    title="Backend internal review",
                    description="Internal review should not be CEO-decidable.",
                    assigned_agent="backend",
                    status="AWAITING_APPROVAL",
                )
                db.add(task)
                db.commit()
                db.refresh(task)
                approval = Approval(
                    task_id=task.id,
                    title="Senior Fullstack Engineer review: Backend Agent",
                    reason="Internal technical review.",
                    assigned_reviewer="fullstack",
                )
                db.add(approval)
                db.commit()
                db.refresh(approval)
                approval_id = approval.id
            finally:
                db.close()

            from fastapi import HTTPException
            from api.main import decide_approval
            from api.schemas import ApprovalDecision

            with self.assertRaises(HTTPException) as error:
                decide_approval(approval_id, ApprovalDecision(status="APPROVED", notes=""))

        self.assertEqual(error.exception.status_code, 400)
        self.assertIn("internal company approval chain", error.exception.detail)

    def test_support_escalation_uses_specific_senior_lanes(self):
        from services.support_service import classify_ticket, escalate_ticket

        ui_classification = classify_ticket(
            "Feature request",
            "Could you add a mobile button layout for the dashboard?",
        )
        feature_classification = classify_ticket(
            "Feature request",
            "Could you add a saved template workflow for project setup?",
        )

        self.assertEqual(ui_classification["assigned_agent"], "frontend")
        self.assertEqual(feature_classification["assigned_agent"], "fullstack")

        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Support Escalation Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                ticket = SupportTicket(
                    project_id=project.id,
                    sender_email="customer@example.com",
                    subject="Feature request",
                    body="Could you add a saved template workflow for project setup?",
                )
                db.add(ticket)
                db.commit()
                db.refresh(ticket)
                ticket_id = ticket.id
            finally:
                db.close()

            result = escalate_ticket(ticket_id)

        self.assertIsNone(result["error"])
        self.assertEqual(result["task"].assigned_agent, "fullstack")
        self.assertEqual(result["task"].priority, "MEDIUM")

    def test_approval_comment_round_trip_and_cascade_delete(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Comment Model Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(project_id=project.id, title="Add comment support", description="")
                db.add(task)
                db.commit()
                db.refresh(task)
                approval = Approval(task_id=task.id, title="Review comment support", reason="")
                db.add(approval)
                db.commit()
                db.refresh(approval)
                approval_id = approval.id

                db.add(ApprovalComment(approval_id=approval_id, file_path="app/main.py", comment="Looks risky."))
                db.commit()
            finally:
                db.close()

            db = SessionLocal()
            try:
                saved_approval = db.query(Approval).filter(Approval.id == approval_id).first()
                self.assertEqual(len(saved_approval.comments), 1)
                self.assertEqual(saved_approval.comments[0].file_path, "app/main.py")
                self.assertEqual(saved_approval.comments[0].comment, "Looks risky.")

                db.delete(saved_approval)
                db.commit()
            finally:
                db.close()

            db = SessionLocal()
            try:
                self.assertEqual(db.query(ApprovalComment).filter(ApprovalComment.approval_id == approval_id).count(), 0)
            finally:
                db.close()

    def test_task_service_append_description_adds_blank_line_separator(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Append Description Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(project_id=project.id, title="Build widget", description="Original details.")
                db.add(task)
                db.commit()
                db.refresh(task)
                task_id = task.id
            finally:
                db.close()

            updated = TaskService.append_description(task_id, "Reviewer feedback (per-file):\n- app/main.py: fix this")

            self.assertEqual(
                updated.description,
                "Original details.\n\nReviewer feedback (per-file):\n- app/main.py: fix this",
            )

            self.assertIsNone(TaskService.append_description(999999, "unused"))

    def test_approval_comment_crud_and_feedback_formatting(self):
        from services.approval_service import create_comment, delete_comment, format_review_feedback, list_comments_for_approval

        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Comment CRUD Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(project_id=project.id, title="Build feature", description="")
                db.add(task)
                db.commit()
                db.refresh(task)
                approval = Approval(task_id=task.id, title="Review feature", reason="")
                db.add(approval)
                db.commit()
                db.refresh(approval)
                approval_id = approval.id
            finally:
                db.close()

            self.assertIsNone(create_comment(999999, "app/main.py", "orphan comment"))

            first = create_comment(approval_id, "app/main.py", "Missing error handling.")
            second = create_comment(approval_id, "app/schemas.py", "Field name is unclear.")
            self.assertIsNotNone(first)
            self.assertIsNotNone(second)

            comments = list_comments_for_approval(approval_id)
            self.assertEqual([c.file_path for c in comments], ["app/main.py", "app/schemas.py"])

            feedback = format_review_feedback(comments, "Please address both before resubmitting.")
            self.assertEqual(
                feedback,
                "Reviewer feedback (per-file):\n"
                "- app/main.py: Missing error handling.\n"
                "- app/schemas.py: Field name is unclear.\n\n"
                "Overall notes: Please address both before resubmitting.",
            )

            self.assertEqual(format_review_feedback([], ""), "")

            self.assertTrue(delete_comment(approval_id, first.id))
            self.assertFalse(delete_comment(approval_id, first.id))
            self.assertFalse(delete_comment(approval_id, 999999))

            remaining = list_comments_for_approval(approval_id)
            self.assertEqual([c.file_path for c in remaining], ["app/schemas.py"])

    def test_approval_review_package_includes_comments(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Review Comments Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(project_id=project.id, title="Build feature", description="", assigned_agent="backend", status="AWAITING_APPROVAL")
                db.add(task)
                db.commit()
                db.refresh(task)
                approval = Approval(task_id=task.id, title="Review feature", reason="")
                db.add(approval)
                db.commit()
                db.refresh(approval)
                approval_id = approval.id
                db.add(ApprovalComment(approval_id=approval_id, file_path="app/main.py", comment="Check this."))
                db.commit()
            finally:
                db.close()

            with patch("services.approval_service.audit_python_project", return_value={"status": "PASS", "findings": []}), \
                 patch("services.approval_service.audit_project_completeness", return_value={"status": "PASS", "findings": []}), \
                 patch("services.approval_service.scan_project_security", return_value={"status": "PASS", "findings": []}), \
                 patch("services.approval_service.git_status", return_value={"is_repo": False, "status": "", "diff": ""}):
                from services.approval_service import approval_review_package

                review = approval_review_package(approval_id)

            self.assertEqual(len(review["comments"]), 1)
            self.assertEqual(review["comments"][0].file_path, "app/main.py")

    def test_approval_comment_endpoints_create_and_delete(self):
        from api.main import add_approval_comment, remove_approval_comment
        from api.schemas import ApprovalCommentCreate
        from fastapi import HTTPException

        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Comment Endpoint Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(project_id=project.id, title="Build feature", description="")
                db.add(task)
                db.commit()
                db.refresh(task)
                approval = Approval(task_id=task.id, title="Review feature", reason="")
                db.add(approval)
                db.commit()
                db.refresh(approval)
                approval_id = approval.id
            finally:
                db.close()

            created = add_approval_comment(approval_id, ApprovalCommentCreate(file_path="app/main.py", comment="Needs a test."))
            self.assertEqual(created.file_path, "app/main.py")

            with self.assertRaises(HTTPException) as missing_approval:
                add_approval_comment(999999, ApprovalCommentCreate(file_path="app/main.py", comment="orphan"))
            self.assertEqual(missing_approval.exception.status_code, 404)

            result = remove_approval_comment(approval_id, created.id)
            self.assertEqual(result, {"deleted": True})

            with self.assertRaises(HTTPException) as missing_comment:
                remove_approval_comment(approval_id, created.id)
            self.assertEqual(missing_comment.exception.status_code, 404)

    def test_rejecting_approval_with_comments_appends_task_description(self):
        from api.main import decide_approval
        from api.schemas import ApprovalDecision
        from services.approval_service import create_comment

        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Rejection Feedback Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(
                    project_id=project.id,
                    title="Build feature",
                    description="Original task details.",
                    assigned_agent="backend",
                    status="AWAITING_APPROVAL",
                )
                db.add(task)
                db.commit()
                db.refresh(task)
                task_id = task.id
                approval = Approval(task_id=task_id, title="Review feature", reason="")
                db.add(approval)
                db.commit()
                db.refresh(approval)
                approval_id = approval.id
            finally:
                db.close()

            create_comment(approval_id, "app/main.py", "Add input validation here.")

            decide_approval(approval_id, ApprovalDecision(status="REJECTED", notes="Please revisit."))

            db = SessionLocal()
            try:
                updated_task = db.query(Task).filter(Task.id == task_id).first()
            finally:
                db.close()

            self.assertEqual(updated_task.status, "NEEDS_CHANGES")
            self.assertEqual(
                updated_task.description,
                "Original task details.\n\n"
                "Reviewer feedback (per-file):\n"
                "- app/main.py: Add input validation here.\n\n"
                "Overall notes: Please revisit.",
            )

    def test_rejecting_approval_without_comments_or_notes_leaves_description_unchanged(self):
        from api.main import decide_approval
        from api.schemas import ApprovalDecision

        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="No Feedback Rejection Test", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                task = Task(
                    project_id=project.id,
                    title="Build feature",
                    description="Original task details.",
                    assigned_agent="backend",
                    status="AWAITING_APPROVAL",
                )
                db.add(task)
                db.commit()
                db.refresh(task)
                task_id = task.id
                approval = Approval(task_id=task_id, title="Review feature", reason="")
                db.add(approval)
                db.commit()
                db.refresh(approval)
                approval_id = approval.id
            finally:
                db.close()

            decide_approval(approval_id, ApprovalDecision(status="REJECTED", notes=""))

            db = SessionLocal()
            try:
                updated_task = db.query(Task).filter(Task.id == task_id).first()
            finally:
                db.close()

            self.assertEqual(updated_task.status, "NEEDS_CHANGES")
            self.assertEqual(updated_task.description, "Original task details.")

    def test_stack_registry_loads_valid_files_and_skips_malformed_ones(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stacks_dir = Path(temp_dir)
            (stacks_dir / "widget.json").write_text(json.dumps({
                "key": "widget",
                "name": "Widget Stack",
                "description": "A test stack.",
                "role_extensions": {"backend": [".widget"]},
            }), encoding="utf-8")
            (stacks_dir / "broken.json").write_text(json.dumps({
                "key": "broken",
                "name": "Broken Stack",
            }), encoding="utf-8")
            (stacks_dir / "not-json.json").write_text("{not valid json", encoding="utf-8")

            loaded = stack_registry.load_stacks(stacks_dir)

            self.assertEqual(set(loaded.keys()), {"widget"})
            self.assertEqual(loaded["widget"]["role_extensions"], {"backend": [".widget"]})
            self.assertEqual(loaded["widget"].get("seed_files"), {})

            listed = stack_registry.list_stacks(stacks_dir)
            self.assertEqual(listed, {"widget": {"name": "Widget Stack", "description": "A test stack."}})

            self.assertEqual(stack_registry.get_stack("widget", stacks_dir)["key"], "widget")
            self.assertIsNone(stack_registry.get_stack("missing", stacks_dir))

    def test_load_stacks_warns_on_unknown_role_key(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stacks_dir = Path(temp_dir)
            (stacks_dir / "typo-stack.json").write_text(json.dumps({
                "key": "typo-stack",
                "name": "Typo Stack",
                "description": "Has a typo'd role key.",
                "role_extensions": {"backend": [".py"], "fronetnd": [".js"]},
                "ownership": {"backend": ["app/**"]},
            }), encoding="utf-8")

            with self.assertLogs("services.stack_registry", level="WARNING") as captured:
                loaded = stack_registry.load_stacks(stacks_dir)

            self.assertIn("typo-stack", loaded)
            self.assertTrue(any("fronetnd" in message for message in captured.output))

    def test_detect_stack_from_path_matches_builtin_fingerprints(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)

            fastapi_dir = root / "fastapi_project"
            (fastapi_dir / "app").mkdir(parents=True)
            (fastapi_dir / "app" / "main.py").write_text("", encoding="utf-8")
            self.assertEqual(stack_registry.detect_stack_from_path(str(fastapi_dir)), "fastapi")

            vue_dir = root / "vue_project"
            vue_dir.mkdir()
            (vue_dir / "package.json").write_text("{}", encoding="utf-8")
            (vue_dir / "index.html").write_text("", encoding="utf-8")
            self.assertEqual(stack_registry.detect_stack_from_path(str(vue_dir)), "vue")

            fullstack_dir = root / "fastapi_vue_project"
            (fullstack_dir / "backend").mkdir(parents=True)
            (fullstack_dir / "backend" / "requirements.txt").write_text("", encoding="utf-8")
            (fullstack_dir / "frontend").mkdir()
            (fullstack_dir / "frontend" / "package.json").write_text("{}", encoding="utf-8")
            self.assertEqual(stack_registry.detect_stack_from_path(str(fullstack_dir)), "fastapi-vue")

            dotnet_dir = root / "dotnet_project"
            (dotnet_dir / "src").mkdir(parents=True)
            (dotnet_dir / "src" / "Program.cs").write_text("", encoding="utf-8")
            self.assertEqual(stack_registry.detect_stack_from_path(str(dotnet_dir)), "dotnet-api")

            empty_dir = root / "unknown_project"
            empty_dir.mkdir()
            self.assertEqual(stack_registry.detect_stack_from_path(str(empty_dir)), "unknown")

    def test_check_toolchain_reports_missing_command_and_skips_when_absent(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stacks_dir = Path(temp_dir)
            (stacks_dir / "no-check.json").write_text(json.dumps({
                "key": "no-check",
                "name": "No Check Stack",
                "description": "Needs no toolchain.",
                "role_extensions": {"backend": [".txt"]},
            }), encoding="utf-8")
            (stacks_dir / "missing-tool.json").write_text(json.dumps({
                "key": "missing-tool",
                "name": "Missing Tool Stack",
                "description": "Needs a tool that is not installed.",
                "role_extensions": {"backend": [".txt"]},
                "toolchain_check": {
                    "command": "definitely-not-a-real-command-xyz",
                    "args": ["--version"],
                    "install_hint": "Install the definitely-not-a-real-command-xyz CLI.",
                },
            }), encoding="utf-8")
            (stacks_dir / "installed-tool.json").write_text(json.dumps({
                "key": "installed-tool",
                "name": "Installed Tool Stack",
                "description": "Needs Python, which is installed in this test environment.",
                "role_extensions": {"backend": [".py"]},
                "toolchain_check": {"command": "python", "args": ["--version"], "install_hint": "Install Python."},
            }), encoding="utf-8")

            ok, message = stack_registry.check_toolchain("no-check", stacks_dir=stacks_dir)
            self.assertTrue(ok)
            self.assertEqual(message, "")

            ok, message = stack_registry.check_toolchain("missing-tool", stacks_dir=stacks_dir)
            self.assertFalse(ok)
            self.assertIn("definitely-not-a-real-command-xyz", message)

            ok, message = stack_registry.check_toolchain("installed-tool", stacks_dir=stacks_dir)
            self.assertTrue(ok)
            self.assertEqual(message, "")

            error = stack_registry.ToolchainUnavailableError("Install X.")
            self.assertEqual(error.message, "Install X.")
            self.assertEqual(str(error), "Install X.")

    def test_template_for_falls_back_to_auto_for_unknown_stack(self):
        key, template = stack_registry.template_for("not-a-real-stack")
        self.assertEqual(key, "auto")
        self.assertEqual(template["name"], "Auto Select")

        key, template = stack_registry.template_for("fastapi")
        self.assertEqual(key, "fastapi")
        self.assertEqual(template["name"], "Python FastAPI API")

    def test_suggest_stack_for_goal_returns_registered_key_or_falls_back(self):
        with patch("services.stack_registry.run_model", return_value="fastapi-vue"):
            self.assertEqual(stack_registry.suggest_stack_for_goal("Build a CRM with a UI and an API"), "fastapi-vue")

        with patch("services.stack_registry.run_model", return_value="LOCAL_MODEL_UNAVAILABLE\n\nOllama could not be reached."):
            self.assertEqual(stack_registry.suggest_stack_for_goal("Build anything"), "fastapi-vue")

        with patch("services.stack_registry.run_model", return_value="auto"):
            self.assertEqual(stack_registry.suggest_stack_for_goal("Build anything"), "fastapi-vue")

    def test_seed_project_template_writes_files_and_blocks_on_missing_toolchain(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = stack_registry.seed_project_template("Widget Co", "Build a REST API", "fastapi", output_dir=temp_dir)

            self.assertEqual(result["stack"], "fastapi")
            self.assertTrue((Path(result["project_dir"]) / "app" / "main.py").exists())
            self.assertTrue((Path(result["project_dir"]) / "ARCHITECTURE.md").exists())

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("services.stack_registry.check_toolchain", return_value=(False, "Install a JDK.")):
                with self.assertRaises(stack_registry.ToolchainUnavailableError) as raised:
                    stack_registry.seed_project_template("Widget Co", "Build a REST API", "fastapi", output_dir=temp_dir)
                self.assertEqual(raised.exception.message, "Install a JDK.")

    def test_contract_for_stack_uses_registered_stack_layers_and_falls_back_for_unknown(self):
        from services.architecture_contract import contract_for_stack

        fastapi_contract = contract_for_stack("Widget Co", "fastapi", "Build a REST API")
        self.assertIn("api", fastapi_contract["layers"])
        self.assertIn("app/main.py", fastapi_contract["ownership"]["backend"])
        self.assertIn("Preserve working code unless a task explicitly requires replacing it.", fastapi_contract["rules"])

        unknown_contract = contract_for_stack("Widget Co", "some-future-stack", "Build something new")
        self.assertEqual(
            unknown_contract["layers"],
            {"application": "Follow the existing project structure and document any new layers."},
        )
        self.assertEqual(unknown_contract["ownership"]["frontend"], ["UI/client files"])

    def test_create_project_persists_stack_and_defaults_to_empty(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            project = ProjectService.create_project("Stack Test", "", project_path=temp_dir, stack="fastapi")
            self.assertEqual(project.stack, "fastapi")

            default_project = ProjectService.create_project("Stack Default Test", "", project_path=temp_dir)
            self.assertEqual(default_project.stack, "")

    def test_submit_company_goal_persists_confirmed_stack_on_project(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("services.company_service.create_manager_plan", return_value={
                "project_name": "Stack Flow Test",
                "project_description": "A test project.",
                "manager_summary": "Summary.",
                "tasks": [],
            }):
                result = submit_company_goal("Build a REST API", auto_start=False, output_dir=temp_dir, stack="fastapi")

            self.assertEqual(result["project"].stack, "fastapi")

    def test_suggest_stack_endpoint_returns_registered_key(self):
        from api.main import suggest_stack
        from api.schemas import StackSuggestRequest

        with patch("services.stack_registry.run_model", return_value="vue"):
            result = suggest_stack(StackSuggestRequest(goal="Build a marketing landing page"))

        self.assertEqual(result, {"suggested_stack": "vue"})

    def test_submit_goal_endpoint_returns_400_on_missing_toolchain(self):
        from api.main import submit_goal
        from api.schemas import CompanyGoalCreate
        from services.stack_registry import ToolchainUnavailableError
        from fastapi import BackgroundTasks, HTTPException

        with patch("api.main.model_preflight", return_value={"ok": True}), \
             patch("api.main.submit_company_goal", side_effect=ToolchainUnavailableError("Install a JDK.")):
            with self.assertRaises(HTTPException) as raised:
                submit_goal(CompanyGoalCreate(goal="Build a Java service", stack="java-spring"), BackgroundTasks())

        self.assertEqual(raised.exception.status_code, 400)
        self.assertEqual(raised.exception.detail, "Install a JDK.")

    def test_designer_permissions_are_stack_independent(self):
        for stack_key in ("fastapi", "vue", "fastapi-vue", "dotnet-api", "auto"):
            self.assertEqual(
                validate_agent_file_write("designer", "design/spec.md", stack_key)[0],
                True,
                f"designer should be able to write design/spec.md under {stack_key}",
            )
            self.assertEqual(
                validate_agent_file_write("designer", "design/mockups/login.html", stack_key)[0],
                True,
                f"designer should be able to write design/mockups/*.html under {stack_key}",
            )
            self.assertEqual(
                validate_agent_file_write("designer", "src/App.vue", stack_key)[0],
                False,
                f"designer should not be able to write .vue files under {stack_key}",
            )
            self.assertEqual(
                validate_agent_file_write("designer", "app/main.py", stack_key)[0],
                False,
                f"designer should not be able to write .py files under {stack_key}",
            )

    def test_designer_run_phase_precedes_frontend(self):
        from services.company_service import AGENT_RUN_PHASE, order_runnable_tasks

        self.assertLess(AGENT_RUN_PHASE["designer"], AGENT_RUN_PHASE["frontend"])

        with tempfile.TemporaryDirectory() as temp_dir:
            db = SessionLocal()
            try:
                project = Project(name="Designer Phase Order", description="", project_path=temp_dir, status="ACTIVE")
                db.add(project)
                db.commit()
                db.refresh(project)
                project_id = project.id
                for title, agent in [("Build the login screen", "frontend"), ("Create UX mockups", "designer")]:
                    db.add(Task(
                        project_id=project_id,
                        title=title,
                        description="",
                        assigned_agent=agent,
                        priority="HIGH",
                        status="BACKLOG",
                    ))
                db.commit()
                tasks = db.query(Task).filter(Task.project_id == project_id).all()
            finally:
                db.close()

            ordered = order_runnable_tasks(tasks)
            self.assertEqual([task.assigned_agent for task in ordered], ["designer", "frontend"])

    def test_default_tasks_include_designer_before_frontend(self):
        from services.company_service import DEFAULT_TASKS

        agents_in_order = [task["assigned_agent"] for task in DEFAULT_TASKS]
        self.assertIn("designer", agents_in_order)
        self.assertLess(agents_in_order.index("designer"), agents_in_order.index("frontend"))

    def test_default_acceptance_criteria_covers_designer_mockups(self):
        from services.company_service import default_acceptance_criteria

        criteria = default_acceptance_criteria({
            "assigned_agent": "designer",
            "title": "Create UX mockups",
            "description": "",
        })
        self.assertIn("design/mockups/", criteria)

    def test_designer_model_resolves_through_developer_alias(self):
        from llm import DEFAULT_PREFLIGHT_ROLES, model_for

        with patch("llm._settings", return_value={"ollama_developer_model": "qwen2.5-coder:3b"}):
            self.assertEqual(model_for("designer", "fallback-model"), "qwen2.5-coder:3b")

        self.assertIn("designer", DEFAULT_PREFLIGHT_ROLES)

    def test_fallback_tasks_for_goal_includes_designer_and_no_duplicate_agents(self):
        from services.company_service import fallback_tasks_for_goal

        tasks = fallback_tasks_for_goal("Build a CRM for local service businesses")
        agents = [task["assigned_agent"] for task in tasks]

        self.assertIn("designer", agents)
        self.assertEqual(len(agents), len(set(agents)), f"duplicate assigned_agent values in fallback plan: {agents}")

        tasks_no_domain = fallback_tasks_for_goal("Build a generic internal tool")
        agents_no_domain = [task["assigned_agent"] for task in tasks_no_domain]
        self.assertIn("designer", agents_no_domain)
        self.assertEqual(len(agents_no_domain), len(set(agents_no_domain)))

    def test_agent_prompt_reporting_line_names_designer(self):
        from agents.registry import get_agent
        from services.orchestrator import build_agent_prompt

        prompt = build_agent_prompt(
            "Build the login screen mockup",
            "Design the layout and produce an HTML mockup.",
            "- Mockup is a real HTML file.",
            get_agent("designer"),
            "C:/Project/Example",
            "No context.",
            "No memory.",
            "No handoffs.",
            "Use FastAPI.",
            "fastapi",
        )

        self.assertIn("designer", prompt.lower().split("reporting line:")[1].split(".")[0])

    def test_database_architect_and_builder_permissions_are_split(self):
        self.assertEqual(validate_agent_file_write("database", "db/schema-design.md", "fastapi")[0], True)
        self.assertEqual(validate_agent_file_write("database", "app/models.py", "fastapi")[0], False)
        self.assertEqual(validate_agent_file_write("database", "db/schema-design.md", "dotnet-api")[0], True)
        self.assertEqual(validate_agent_file_write("database", "src/Program.cs", "dotnet-api")[0], False)

        self.assertEqual(validate_agent_file_write("database_builder", "app/models.py", "fastapi")[0], True)
        self.assertEqual(validate_agent_file_write("database_builder", "migrations/0001_init.sql", "fastapi")[0], True)
        self.assertEqual(validate_agent_file_write("database_builder", "src/App.vue", "fastapi-vue")[0], False)
        self.assertEqual(validate_agent_file_write("database_builder", "DbContext.cs", "dotnet-api")[0], True)

    def test_database_builder_run_phase_between_architect_and_frontend(self):
        from services.company_service import AGENT_RUN_PHASE as COMPANY_PHASE
        from services.project_overview import AGENT_DELIVERY_STAGE, AGENT_RUN_PHASE as OVERVIEW_PHASE

        for phase_table in (COMPANY_PHASE, OVERVIEW_PHASE):
            self.assertLess(phase_table["database"], phase_table["database_builder"])
            self.assertLess(phase_table["database_builder"], phase_table["frontend"])

        self.assertIn("database_builder", AGENT_DELIVERY_STAGE)

    def test_run_phase_tables_are_identical_and_derived_from_registry(self):
        from agents.registry import AGENT_PROFILES
        from services.company_service import AGENT_RUN_PHASE as COMPANY_PHASE
        from services.project_overview import AGENT_DELIVERY_STAGE, AGENT_RUN_PHASE as OVERVIEW_PHASE

        self.assertEqual(COMPANY_PHASE, OVERVIEW_PHASE)
        for key, profile in AGENT_PROFILES.items():
            self.assertEqual(COMPANY_PHASE[key], profile["run_phase"])
            self.assertEqual(AGENT_DELIVERY_STAGE[key], profile["delivery_stage"])

    def test_default_tasks_split_database_into_architect_and_builder(self):
        from services.company_service import DEFAULT_TASKS

        agents_in_order = [task["assigned_agent"] for task in DEFAULT_TASKS]
        self.assertIn("database", agents_in_order)
        self.assertIn("database_builder", agents_in_order)
        self.assertLess(agents_in_order.index("database"), agents_in_order.index("database_builder"))
        self.assertLess(agents_in_order.index("database_builder"), agents_in_order.index("fullstack"))

    def test_default_acceptance_criteria_distinguishes_architect_from_builder(self):
        from services.company_service import default_acceptance_criteria

        architect_criteria = default_acceptance_criteria({
            "assigned_agent": "database",
            "title": "Design database schema",
            "description": "",
        })
        self.assertIn("schema design doc names every table", architect_criteria)
        self.assertNotIn("Real project files", architect_criteria)

        builder_criteria = default_acceptance_criteria({
            "assigned_agent": "database_builder",
            "title": "Implement database schema and migrations",
            "description": "",
        })
        self.assertIn("Real project files are created or updated using relative paths.", builder_criteria)

    def test_implementation_coverage_requires_database_builder_not_architect(self):
        from services.company_service import fallback_tasks_for_goal

        tasks = fallback_tasks_for_goal("Build a generic internal tool")
        agents = {task["assigned_agent"] for task in tasks}
        self.assertIn("database_builder", agents)

    def test_database_builder_model_resolves_through_developer_alias(self):
        from llm import DEFAULT_PREFLIGHT_ROLES, model_for

        with patch("llm._settings", return_value={"ollama_developer_model": "qwen2.5-coder:3b"}):
            self.assertEqual(model_for("database_builder", "fallback-model"), "qwen2.5-coder:3b")

        self.assertIn("database_builder", DEFAULT_PREFLIGHT_ROLES)

    def test_agent_prompt_reporting_line_names_database_builder(self):
        from agents.registry import get_agent
        from services.orchestrator import build_agent_prompt

        prompt = build_agent_prompt(
            "Implement the ticketing schema",
            "Create migrations and ORM models per the schema design doc.",
            "- Migration files exist and apply cleanly.",
            get_agent("database_builder"),
            "C:/Project/Example",
            "No context.",
            "No memory.",
            "No handoffs.",
            "Use FastAPI.",
            "fastapi",
        )

        reporting_clause = prompt.lower().split("reporting line:")[1].split(".")[0]
        self.assertIn("database builder", reporting_clause)

    def test_implementation_coverage_checks_use_database_builder_not_database(self):
        from services.company_service import fallback_tasks_for_goal
        from services.project_completeness import IMPLEMENTATION_AGENTS

        # is_software_delivery / implementation_agents: a plan naming only "database" (the
        # design-only architect) must not be treated as having real implementation coverage,
        # while a plan naming "database_builder" must be.
        self.assertIn("database_builder", IMPLEMENTATION_AGENTS)
        self.assertNotIn("database", IMPLEMENTATION_AGENTS)

        # fallback_tasks_for_goal already exercises is_software_delivery + implementation_agents
        # end-to-end; confirm a database-only goal still gets frontend/backend fallback coverage.
        tasks = fallback_tasks_for_goal("Build a generic internal tool")
        agents = {task["assigned_agent"] for task in tasks}
        self.assertIn("database_builder", agents)

    def test_project_overview_software_agents_includes_database_builder(self):
        import services.project_overview as project_overview

        self.assertIn("database_builder", project_overview.software_agents_for_test())
        self.assertNotIn("database", project_overview.software_agents_for_test())

    def test_model_selection_tables_derive_from_registry(self):
        from agents.registry import AGENT_PROFILES
        from llm import DEFAULT_PREFLIGHT_ROLES, MODEL_ROLE_ALIASES, model_for

        for key, profile in AGENT_PROFILES.items():
            self.assertIn(key, DEFAULT_PREFLIGHT_ROLES)
            if profile["model_alias"] is not None:
                self.assertEqual(MODEL_ROLE_ALIASES.get(key), profile["model_alias"])
            else:
                self.assertNotIn(key, MODEL_ROLE_ALIASES)

        self.assertIn("developer", DEFAULT_PREFLIGHT_ROLES)
        self.assertIn("reviewer", DEFAULT_PREFLIGHT_ROLES)

        with patch("llm._settings", return_value={"ollama_developer_model": "qwen2.5-coder:3b"}):
            self.assertEqual(model_for("database_builder", "fallback-model"), "qwen2.5-coder:3b")

    def test_prompt_text_roster_mentions_stay_in_sync_with_registry(self):
        from agents.registry import get_agent
        from services.approval_routing import ENGINEERING_AGENTS
        from services.orchestrator import build_agent_prompt

        prompt = build_agent_prompt(
            "Implement the ticketing schema",
            "Create migrations and ORM models per the schema design doc.",
            "- Migration files exist and apply cleanly.",
            get_agent("database_builder"),
            "C:/Project/Example",
            "No context.",
            "No memory.",
            "No handoffs.",
            "Use FastAPI.",
            "fastapi",
        )
        reporting_clause = prompt.lower().split("reporting line:")[1].split(".")[0]
        for agent_key in ENGINEERING_AGENTS:
            self.assertIn(agent_key.replace("_", " "), reporting_clause)

    def test_choose_fix_agent_rejects_a_role_with_no_write_permissions(self):
        from services.build_service import choose_fix_agent

        with patch("services.build_service._allowed_extensions_for", return_value=set()):
            with self.assertRaises(RuntimeError):
                choose_fix_agent("fastapi", {"output": "generic failure", "command": "pytest"}, None, None)

    def test_choose_fix_agent_still_returns_database_builder_for_schema_failures(self):
        from services.build_service import choose_fix_agent

        agent = choose_fix_agent("fastapi", {"output": "sqlalchemy.exc.OperationalError in models.py", "command": "pytest"}, None, None)
        self.assertEqual(agent, "database_builder")

    def test_choose_fix_agent_rejects_doc_only_fallback_permissions_with_real_stack_data(self):
        # Uses the real, unpatched _allowed_extensions_for against a live stack file
        # (stacks/dotnet-api.json has no "frontend" entry in role_extensions, so it
        # falls back to the doc-only MANAGER_EXTENSIONS set, which is non-empty but
        # cannot write any real fix file). This proves the safety net rejects the
        # doc-only fallback rather than treating "non-empty" as "can write a fix".
        from services.build_service import choose_fix_agent

        with self.assertRaises(RuntimeError):
            choose_fix_agent("dotnet-api", {"output": "vite build failed", "command": "npm run build"}, None, None)

    def test_gateway_health_lists_every_agent_profile_model(self):
        from agents.registry import AGENT_PROFILES
        from services.ai_gateway import gateway_health

        with patch("services.ai_gateway.ollama_health", return_value={"ok": False}):
            health = gateway_health()

        for key in AGENT_PROFILES:
            self.assertIn(key, health["models"], f"{key} is missing from gateway_health()'s models dict")

    def test_role_rules_and_role_summary_cover_every_non_manager_handled_role(self):
        from agents.developer.developer import developer_agent, role_from_prompt
        from agents.manager.manager import manager_agent
        from agents.registry import AGENT_PROFILES
        from services.agent_permissions import ROLE_SUMMARY
        from services.ai_gateway import structured_file_change_prompt

        for key, profile in AGENT_PROFILES.items():
            self.assertIn(key, ROLE_SUMMARY, f"{key} is missing a ROLE_SUMMARY entry")
            if profile["handler"] is not manager_agent:
                if profile["handler"] is developer_agent:
                    # Route through the real production path: registry key -> generated
                    # identity text -> role_from_prompt -> key, proving the round-trip
                    # actually recognizes this role's real generated identity string.
                    identity_prompt = f"You are the {profile['name']}.\nplaceholder task"
                    routed_key = role_from_prompt(identity_prompt)
                    self.assertEqual(
                        routed_key, key,
                        f"role_from_prompt did not recognize the generated identity string for '{key}'",
                    )
                    prompt = structured_file_change_prompt(routed_key, "placeholder task")
                else:
                    prompt = structured_file_change_prompt(key, "placeholder task")
                generic_fallback = "- Preserve the existing architecture and update only files required for the task.\n"
                self.assertNotIn(
                    generic_fallback, prompt,
                    f"{key} has no specific role_rules entry in ai_gateway.py (fell back to the generic default)",
                )

    def test_architecture_contract_ownership_covers_every_agent_profile(self):
        from agents.registry import AGENT_PROFILES
        from services.architecture_contract import contract_for_stack

        contract = contract_for_stack("Example Project", "fastapi", "Build a generic internal tool")
        ownership = contract["ownership"]
        for key in AGENT_PROFILES:
            self.assertIn(key, ownership, f"{key} has no ownership entry in contract_for_stack's fastapi output")
            self.assertTrue(ownership[key], f"{key}'s ownership entry in contract_for_stack is empty")

    def test_readme_lists_every_agent_profile_name(self):
        from agents.registry import AGENT_PROFILES

        readme_path = Path(__file__).resolve().parent.parent / "README.md"
        content = readme_path.read_text(encoding="utf-8")

        for key, profile in AGENT_PROFILES.items():
            self.assertIn(profile["name"], content, f"{key}'s display name '{profile['name']}' is missing from README.md")


if __name__ == "__main__":
    unittest.main()
