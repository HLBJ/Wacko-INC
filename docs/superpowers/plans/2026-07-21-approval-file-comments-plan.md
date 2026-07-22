# Per-File Approval Comments & Filtering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the CEO filter changed files and leave per-file comments while reviewing an approval, and have those comments reach the specialist agent's next attempt when work is sent back.

**Architecture:** One new table (`approval_comments`) tied to `Approval` by FK. Two new CRUD endpoints plus a `comments` field added to the existing review-package endpoint. On rejection, comments are compiled into a text block and appended to the task's `description` — the same field `orchestrator.build_agent_prompt` already interpolates into the agent's next prompt, so no orchestrator changes are needed. Frontend adds filter/collapse to the existing (already-parsed) diff view and a small comment thread per file.

**Tech Stack:** FastAPI + SQLAlchemy (SQLite) backend, Vue 3 (single-file `App.vue`, no build-time test runner) frontend.

## Global Constraints

- No per-line/hunk comments — comments are per-file only (spec non-goal).
- No per-file approve/reject — Approve/Send Back still decide the whole approval (spec non-goal).
- Do not touch `services/git_service.py` or the diff-computation/parsing logic (`_diff_summary`, `parseUnifiedDiff`) — both are reused as-is.
- New tables need **no** `database/schema.py` migration entry: `database/schema.py::ensure_schema()` calls `Base.metadata.create_all(bind=engine)` before running `MIGRATIONS`, and `create_all` already creates any table backed by a new SQLAlchemy model that doesn't yet exist. The `MIGRATIONS`/`add_column_if_missing` machinery in that file exists only to add **columns to existing tables** (e.g. `tasks.milestone_id`) — it is not needed here and adding a no-op entry would be dead weight.
- Test command for one test: `python -m unittest tests.test_foundation_services.FoundationServiceTests.<test_name> -v` (run from repo root). Full suite: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests` (this is exactly what `scripts/check.ps1` runs).
- Frontend has no automated test runner (no vitest/jest in `package.json`). Verification for frontend changes is `npm run build:ui` (Vite build must succeed) — already part of `scripts/check.ps1`.

---

### Task 1: `ApprovalComment` model

**Files:**
- Modify: `database/models.py:77-91` (the `Approval` class)
- Test: `tests/test_foundation_services.py` (append before the final `if __name__ == "__main__":` block, currently at line 1462)

**Interfaces:**
- Produces: `database.models.ApprovalComment` with columns `id`, `approval_id`, `file_path`, `comment`, `created_at`; `Approval.comments` relationship (list of `ApprovalComment`, ordered by nothing in particular at the ORM level — ordering is applied at the query layer in Task 3).

- [ ] **Step 1: Write the failing test**

Add this import to the top of `tests/test_foundation_services.py`, in the existing `from database.models import ...` line (currently line 24):

```python
from database.models import AgentRun, Approval, ApprovalComment, BuildRun, Milestone, Project, SupportTicket, Task
```

Add this test method before the trailing `if __name__ == "__main__":` block:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_comment_round_trip_and_cascade_delete -v`
Expected: FAIL — `ImportError: cannot import name 'ApprovalComment' from 'database.models'`

- [ ] **Step 3: Implement the model**

In `database/models.py`, replace the `Approval` class (lines 77-91) with:

```python
class Approval(Base):
    __tablename__ = "approvals"

    id = Column(Integer, primary_key=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), nullable=False)
    title = Column(String, nullable=False)
    reason = Column(Text, default="")
    status = Column(String, default="PENDING")
    assigned_reviewer = Column(String, default="ceo")
    decision_notes = Column(Text, default="")
    created_at = Column(DateTime, default=utc_now)
    decided_at = Column(DateTime, nullable=True)

    task = relationship("Task", back_populates="approvals")
    comments = relationship("ApprovalComment", back_populates="approval", cascade="all, delete-orphan")


class ApprovalComment(Base):
    __tablename__ = "approval_comments"

    id = Column(Integer, primary_key=True)
    approval_id = Column(Integer, ForeignKey("approvals.id"), nullable=False)
    file_path = Column(String, nullable=False)
    comment = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utc_now)

    approval = relationship("Approval", back_populates="comments")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_comment_round_trip_and_cascade_delete -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add database/models.py tests/test_foundation_services.py
git commit -m "feat: add ApprovalComment model for per-file approval review comments"
```

---

### Task 2: `TaskService.append_description`

**Files:**
- Modify: `services/task_service.py:89-101` (add a new method after `update_status`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `database.models.Task` (unchanged).
- Produces: `TaskService.append_description(task_id: int, text: str) -> Task | None` — appends `text` to `task.description`, separated by a blank line if the existing description is non-empty; returns the refreshed `Task`, or `None` if the task doesn't exist.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_task_service_append_description_adds_blank_line_separator -v`
Expected: FAIL — `AttributeError: type object 'TaskService' has no attribute 'append_description'`

- [ ] **Step 3: Implement the method**

In `services/task_service.py`, add this method to `TaskService` immediately after `update_status` (after line 101, before `create_run` at line 103):

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_task_service_append_description_adds_blank_line_separator -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/task_service.py tests/test_foundation_services.py
git commit -m "feat: add TaskService.append_description for feeding reviewer feedback to agents"
```

---

### Task 3: Comment CRUD + feedback formatting in `approval_service.py`

**Files:**
- Modify: `services/approval_service.py` (whole file — add functions, extend `approval_review_package`)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `database.models.ApprovalComment` (Task 1), `database.models.Approval`.
- Produces:
  - `list_comments_for_approval(approval_id: int) -> list[ApprovalComment]` (ordered by `created_at` ascending)
  - `create_comment(approval_id: int, file_path: str, comment: str) -> ApprovalComment | None` (`None` if approval doesn't exist)
  - `delete_comment(approval_id: int, comment_id: int) -> bool`
  - `format_review_feedback(comments: list[ApprovalComment], notes: str = "") -> str` (empty string if no comments and no notes)
  - `approval_review_package(approval_id)`'s returned dict gains a `"comments"` key (list of `ApprovalComment`, same ordering as `list_comments_for_approval`).

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_comment_crud_and_feedback_formatting tests.test_foundation_services.FoundationServiceTests.test_approval_review_package_includes_comments -v`
Expected: FAIL — `ImportError: cannot import name 'create_comment' from 'services.approval_service'`

- [ ] **Step 3: Implement the service functions**

Replace the full contents of `services/approval_service.py` with:

```python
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
```

Note: the only structural change to `approval_review_package` beyond adding the `comments` key is moving the `return` statement outside the `try/finally` block (the original had the dict literal built and returned from inside `try`, which is functionally identical — this just makes room for calling `list_comments_for_approval`, which opens its own session, without nesting it inside the first session's `try` block).

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_comment_crud_and_feedback_formatting tests.test_foundation_services.FoundationServiceTests.test_approval_review_package_includes_comments tests.test_foundation_services.FoundationServiceTests.test_approval_review_includes_completeness_and_diff_preview -v`
Expected: PASS (all three — the last one is the pre-existing test for this file, run to confirm no regression)

- [ ] **Step 5: Commit**

```bash
git add services/approval_service.py tests/test_foundation_services.py
git commit -m "feat: add per-file comment CRUD and feedback formatting to approval_service"
```

---

### Task 4: API endpoints + rejection feedback wiring

**Files:**
- Modify: `api/schemas.py:69-71` (add a new schema near `ApprovalDecision`)
- Modify: `api/main.py:9` (imports), `api/main.py:25-26` (imports), `api/main.py:987-1041` (approval routes)
- Test: `tests/test_foundation_services.py`

**Interfaces:**
- Consumes: `services.approval_service.{create_comment, delete_comment, format_review_feedback, list_comments_for_approval}` (Task 3), `services.task_service.TaskService.append_description` (Task 2).
- Produces:
  - `POST /api/approvals/{approval_id}/comments` — body `ApprovalCommentCreate{file_path: str, comment: str}` → 404 if approval missing, else the created `ApprovalComment`.
  - `DELETE /api/approvals/{approval_id}/comments/{comment_id}` → 404 if missing, else `{"deleted": true}`.
  - `decide_approval` (existing endpoint, unchanged request/response shape): on any non-`APPROVED` decision, compiles that approval's comments + `payload.notes` into a feedback block and appends it to the task's `description` before flipping status to `NEEDS_CHANGES`.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_foundation_services.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_comment_endpoints_create_and_delete tests.test_foundation_services.FoundationServiceTests.test_rejecting_approval_with_comments_appends_task_description tests.test_foundation_services.FoundationServiceTests.test_rejecting_approval_without_comments_or_notes_leaves_description_unchanged -v`
Expected: FAIL — `ImportError: cannot import name 'add_approval_comment' from 'api.main'`

- [ ] **Step 3: Implement the schema, imports, and endpoints**

In `api/schemas.py`, add this class immediately after `ApprovalDecision` (after line 71):

```python
class ApprovalCommentCreate(BaseModel):
    file_path: str
    comment: str
```

In `api/main.py`, update the import line (currently line 9) to include the new schema:

```python
from api.schemas import ApprovalCommentCreate, ApprovalDecision, BackupRestoreCreate, BranchActionCreate, BuildRunCreate, CompanyGoalCreate, EmailQueueCreate, FinanceEntryCreate, GitActionCreate, KnowledgeArticleCreate, KnowledgeArticleUpdate, MetricEntryCreate, MilestoneUpdate, OpportunityCreate, OpportunityUpdate, ProjectCreate, ProjectFileSave, ProjectUpdate, ProjectUpdateCreate, ProjectWorkflowCreate, SettingsUpdate, SupportTicketCreate, SupportTicketUpdate, TaskCreate
```

Update the approval_service import line (currently line 26):

```python
from services.approval_service import approval_review_package, create_comment, delete_comment, format_review_feedback, list_comments_for_approval
```

Replace the whole approvals block (currently lines 987-1041) with:

```python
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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m unittest tests.test_foundation_services.FoundationServiceTests.test_approval_comment_endpoints_create_and_delete tests.test_foundation_services.FoundationServiceTests.test_rejecting_approval_with_comments_appends_task_description tests.test_foundation_services.FoundationServiceTests.test_rejecting_approval_without_comments_or_notes_leaves_description_unchanged tests.test_foundation_services.FoundationServiceTests.test_internal_approval_cannot_be_decided_by_ceo_endpoint -v`
Expected: PASS. (`test_internal_approval_cannot_be_decided_by_ceo_endpoint`, line 1378, is the pre-existing regression check for the `assigned_reviewer != "ceo"` 400 path, which must still pass unchanged.)

- [ ] **Step 5: Run the full suite to catch any regression**

Run: `python -W "ignore:The default datetime adapter is deprecated:DeprecationWarning" -m unittest discover -s tests`
Expected: All tests PASS.

- [ ] **Step 6: Commit**

```bash
git add api/schemas.py api/main.py tests/test_foundation_services.py
git commit -m "feat: add approval comment endpoints and feed rejection feedback to tasks"
```

---

### Task 5: Frontend — filter, collapse, and comment UI

**Files:**
- Modify: `frontend/src/App.vue:75` (state), `frontend/src/App.vue:100-102` (state), `frontend/src/App.vue:204-209` (computed), `frontend/src/App.vue:603-628` (actions), `frontend/src/App.vue:1484-1511` (template)
- Modify: `frontend/src/styles.css` (append new rules near `.tag-row`/`.diff-section`, currently ~line 596-871)

**Interfaces:**
- Consumes: `GET /api/approvals/{id}/review`'s new `comments` array (`{id, approval_id, file_path, comment, created_at}` per item), `POST /api/approvals/{id}/comments`, `DELETE /api/approvals/{id}/comments/{comment_id}` (Task 4).
- Produces: no new interfaces consumed by other tasks — this is the top of the stack.

- [ ] **Step 1: Add local UI state**

In `frontend/src/App.vue`, in the `state` reactive object, change line 100-102 from:

```js
  approvalReview: null,
  approvalNotes: "",
  approvalBusy: null,
```

to:

```js
  approvalReview: null,
  approvalNotes: "",
  approvalBusy: null,
  approvalFileFilter: "",
  approvalCollapsedFiles: [],
  approvalCommentDrafts: {},
  approvalCommentBusy: null,
```

(`approvalCollapsedFiles` is a plain array, not a `Set` — Vue's `reactive()` proxies plain objects/arrays more predictably than `Set` for template `v-if`/`includes` checks, and the existing codebase uses plain arrays/objects for all other state, e.g. `fileFilter` at line 95.)

- [ ] **Step 2: Add computed helpers**

In the computed-properties block, immediately after `approvalDiffSections` (currently line 209), add:

```js
const approvalChangedFiles = computed(() => {
  const files = state.approvalReview?.diff?.changed_files || [];
  const query = state.approvalFileFilter.trim().toLowerCase();
  if (!query) return files;
  return files.filter((file) => file.toLowerCase().includes(query));
});
const approvalCommentsByFile = computed(() => {
  const grouped = {};
  for (const comment of state.approvalReview?.comments || []) {
    if (!grouped[comment.file_path]) grouped[comment.file_path] = [];
    grouped[comment.file_path].push(comment);
  }
  return grouped;
});
const approvalVisibleDiffSections = computed(() =>
  approvalDiffSections.value.filter((section) => approvalChangedFiles.value.includes(section.file))
);
```

- [ ] **Step 3: Add actions**

In `frontend/src/App.vue`, replace `reviewApproval` (currently lines 603-611) with:

```js
async function reviewApproval(approvalId) {
  state.approvalBusy = approvalId;
  try {
    state.approvalReview = await api(`/api/approvals/${approvalId}/review`);
    state.approvalNotes = state.approvalReview.approval?.decision_notes || "";
    state.approvalFileFilter = "";
    state.approvalCollapsedFiles = [];
    state.approvalCommentDrafts = {};
  } finally {
    state.approvalBusy = null;
  }
}

function toggleApprovalFileCollapsed(file) {
  const index = state.approvalCollapsedFiles.indexOf(file);
  if (index === -1) {
    state.approvalCollapsedFiles.push(file);
  } else {
    state.approvalCollapsedFiles.splice(index, 1);
  }
}

async function addApprovalComment(approvalId, filePath) {
  const draft = (state.approvalCommentDrafts[filePath] || "").trim();
  if (!draft) return;
  state.approvalCommentBusy = filePath;
  try {
    const comment = await api(`/api/approvals/${approvalId}/comments`, {
      method: "POST",
      body: JSON.stringify({ file_path: filePath, comment: draft }),
    });
    state.approvalReview.comments = [...(state.approvalReview.comments || []), comment];
    state.approvalCommentDrafts[filePath] = "";
  } finally {
    state.approvalCommentBusy = null;
  }
}

async function removeApprovalComment(approvalId, commentId) {
  await api(`/api/approvals/${approvalId}/comments/${commentId}`, { method: "DELETE" });
  state.approvalReview.comments = (state.approvalReview.comments || []).filter((item) => item.id !== commentId);
}
```

Then update `decideApproval` (currently lines 613-628) — no functional change needed here, but reset the new state alongside the existing reset. Replace:

```js
async function decideApproval(approvalId, status) {
  state.approvalBusy = approvalId;
  const label = status === "APPROVED" ? "approved" : "sent back for changes";
  try {
    await api(`/api/approvals/${approvalId}/decision`, {
      method: "POST",
      body: JSON.stringify({ status, notes: state.approvalNotes || "" }),
    });
    showMessage(`Approval #${approvalId} ${label}.`);
    state.approvalReview = null;
    state.approvalNotes = "";
    await refresh();
  } finally {
    state.approvalBusy = null;
  }
}
```

with:

```js
async function decideApproval(approvalId, status) {
  state.approvalBusy = approvalId;
  const label = status === "APPROVED" ? "approved" : "sent back for changes";
  try {
    await api(`/api/approvals/${approvalId}/decision`, {
      method: "POST",
      body: JSON.stringify({ status, notes: state.approvalNotes || "" }),
    });
    showMessage(`Approval #${approvalId} ${label}.`);
    state.approvalReview = null;
    state.approvalNotes = "";
    state.approvalFileFilter = "";
    state.approvalCollapsedFiles = [];
    state.approvalCommentDrafts = {};
    await refresh();
  } finally {
    state.approvalBusy = null;
  }
}
```

- [ ] **Step 4: Update the template**

Replace the "Git Status" and "Diff Preview" `<article>` blocks (currently lines 1484-1511) with:

```html
              <article class="review-card">
                <h4>Changed Files</h4>
                <p class="muted">{{ state.approvalReview.git?.branch || "No git branch detected" }}</p>
                <input
                  v-if="state.approvalReview.diff?.changed_files?.length"
                  v-model="state.approvalFileFilter"
                  type="text"
                  placeholder="Filter changed files..."
                  class="file-filter-input"
                />
                <div class="tag-row">
                  <button
                    v-for="file in approvalChangedFiles"
                    :key="file"
                    type="button"
                    class="file-chip"
                    :class="{ collapsed: state.approvalCollapsedFiles.includes(file) }"
                    @click="toggleApprovalFileCollapsed(file)"
                  >
                    {{ file }}
                    <span v-if="approvalCommentsByFile[file]?.length" class="comment-count">{{ approvalCommentsByFile[file].length }}</span>
                  </button>
                </div>
                <p v-if="!state.approvalReview.diff?.changed_files?.length" class="empty">{{ state.approvalReview.diff?.message || "No changed files detected." }}</p>
                <p v-else-if="!approvalChangedFiles.length" class="empty">No changed files match "{{ state.approvalFileFilter }}".</p>
              </article>
              <article class="review-card diff-card">
                <div class="panel-head compact-head">
                  <h4>Diff Preview</h4>
                  <span v-if="state.approvalReview.diff?.truncated" class="pill warn">Tail hidden</span>
                </div>
                <div v-if="approvalVisibleDiffSections.length" class="diff-review">
                  <section
                    v-for="section in approvalVisibleDiffSections"
                    :key="section.file"
                    class="diff-section"
                    v-show="!state.approvalCollapsedFiles.includes(section.file)"
                  >
                    <h5>{{ section.file }}</h5>
                    <div class="diff-table">
                      <div class="diff-table-head">Before</div>
                      <div class="diff-table-head">After</div>
                      <template v-for="(row, index) in section.rows" :key="`${section.file}-${index}`">
                        <pre class="diff-cell" :class="row.type">{{ row.left }}</pre>
                        <pre class="diff-cell" :class="row.type">{{ row.right }}</pre>
                      </template>
                    </div>
                    <div class="file-comments">
                      <div v-for="comment in approvalCommentsByFile[section.file] || []" :key="comment.id" class="comment-item">
                        <p>{{ comment.comment }}</p>
                        <button class="secondary" type="button" @click="removeApprovalComment(state.approvalReview.approval.id, comment.id)">Remove</button>
                      </div>
                      <div class="comment-form">
                        <textarea
                          v-model="state.approvalCommentDrafts[section.file]"
                          rows="2"
                          placeholder="Add a comment on this file..."
                        ></textarea>
                        <button
                          class="secondary"
                          type="button"
                          :disabled="state.approvalCommentBusy === section.file"
                          @click="addApprovalComment(state.approvalReview.approval.id, section.file)"
                        >
                          Add comment
                        </button>
                      </div>
                    </div>
                  </section>
                </div>
                <pre v-else class="diff-viewer">{{ diffPreview(state.approvalReview.diff?.preview) }}</pre>
              </article>
```

Note: files with no matching diff section (untracked/new files show up in `changed_files` via `git status` but never in `git diff` output — a pre-existing quirk of `services/git_service.py::status`, not something this feature changes) simply have no expand/collapse target and no diff table, but their chip still appears in the filter list and comments can still be added by clicking the chip's file name into a comment (the comment form lives inside each diff section, so a file with no diff section has no comment box either — this matches the spec's scope, which only requires commenting on files that appear in the diff view; it does not require inventing a comment UI for files with no diff content).

- [ ] **Step 5: Verify the build**

Run: `npm run build:ui`
Expected: Vite build completes with no errors (exit code 0).

- [ ] **Step 6: Add supporting CSS**

Append to `frontend/src/styles.css`, after the existing `.tag-row span` rule (currently ends at line 871):

```css
.file-filter-input {
  width: 100%;
  margin: 8px 0;
  padding: 6px 10px;
  border: 1px solid var(--line);
  border-radius: calc(var(--radius) - 2px);
  background: var(--surface);
  color: var(--ink);
  font-size: 13px;
}

.file-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid transparent;
  border-radius: 999px;
  padding: 4px 8px;
  background: var(--surface-2);
  color: var(--muted);
  font-size: 12px;
  font-weight: 800;
  cursor: pointer;
}

.file-chip.collapsed {
  border-color: var(--line);
  opacity: 0.6;
}

.comment-count {
  border-radius: 999px;
  padding: 0 6px;
  background: var(--accent);
  color: #fff;
  font-size: 11px;
}

.file-comments {
  display: grid;
  gap: 8px;
  margin-top: 8px;
}

.comment-item {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid var(--line);
  border-radius: calc(var(--radius) - 2px);
  background: var(--surface);
}

.comment-item p {
  margin: 0;
  font-size: 13px;
}

.comment-form {
  display: grid;
  gap: 6px;
}

.comment-form textarea {
  width: 100%;
  resize: vertical;
}
```

- [ ] **Step 7: Verify the build again**

Run: `npm run build:ui`
Expected: Vite build completes with no errors (exit code 0).

- [ ] **Step 8: Commit**

```bash
git add frontend/src/App.vue frontend/src/styles.css
git commit -m "feat: add per-file filtering, collapsing, and comments to the approvals review UI"
```

---

### Task 6: Docs update and full verification

**Files:**
- Modify: `README.md:271` (remove the now-shipped "Next build targets" bullet, add a "What works in this v1" bullet)
- Modify: `RELEASE_NOTES.md:59` (update the known limitation)

**Interfaces:** None — documentation only.

- [ ] **Step 1: Update README.md**

In `README.md`, add this bullet to the "What works in this v1" list, immediately after the existing line 55 (`Reject weak agent output when...`):

```markdown
- Filter and comment on individual changed files during CEO approval review, with per-file feedback carried into the task the next time an agent works on it.
```

Then remove this line from the "Next build targets" list (currently line 271):

```markdown
- Richer approval code-review controls such as per-file filtering and comments.
```

- [ ] **Step 2: Update RELEASE_NOTES.md**

Replace line 59:

```markdown
- Approval diffs are useful for review, but do not yet support comments or per-file filtering.
```

with:

```markdown
- Approval diffs now support per-file filtering and comments; per-line/hunk comments and partial (per-file) approve/reject decisions are still not supported.
```

- [ ] **Step 3: Run the full verification suite**

Run: `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/check.ps1`
Expected: `All checks passed.` (this runs Python syntax check, JS syntax check, `npm run build:ui`, FastAPI import check, and the full `unittest discover` suite in one pass — the same command CI/manual release verification already uses).

- [ ] **Step 4: Commit**

```bash
git add README.md RELEASE_NOTES.md
git commit -m "docs: mark per-file approval comments and filtering as shipped"
```
