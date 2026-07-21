# Per-File Approval Comments & Filtering — Design

Status: Approved
Date: 2026-07-21
Source: README.md "Next build targets" — "Richer approval code-review controls such as per-file filtering and comments."

## Context

Wacko Inc OS routes agent-produced code changes through an approval flow. Today, `services/approval_service.py::approval_review_package()` assembles a review payload for a pending `Approval` that includes a single concatenated git diff blob (`diff.preview`, truncated at 12,000 chars) and a flat list of changed file names (`diff.changed_files`, parsed from `git status --short`). The frontend (`frontend/src/App.vue`) client-side parses that blob into per-file sections via `parseUnifiedDiff()` purely for display — there is no per-file interactivity, and the single `decision_notes` textarea is the only place a reviewer can leave feedback, applying to the whole approval.

This is a known gap (explicitly listed in README.md and RELEASE_NOTES.md). The CEO (sole human reviewer in this system) has no way to comment on a specific file, filter a large changed-file list down to what matters, or have that feedback reach the agent that will retry the work.

## Goals

1. Let the reviewer filter/search the changed-files list and collapse/expand individual file diffs.
2. Let the reviewer attach one or more comments to a specific file within a review.
3. When the reviewer sends work back (`REJECTED`), compile those per-file comments into the task's context so the next agent run sees exactly what needs to change.

## Non-goals

- Per-line/hunk comments (GitHub-style inline review). The CEO persona here reviews at the file level, not line-by-line; this is a bigger UI/data lift for a persona that doesn't need it today.
- Per-file approve/reject decisions. The Approve / Send Back decision continues to apply to the whole approval, unchanged. Comments are for review clarity and agent feedback, not partial acceptance.
- Comment resolve/unresolve state or threaded replies. Each review cycle creates a brand-new `Approval` row (`services/approval_routing.py::create_routed_approval`), so there is no cross-cycle state for "resolved" to track against.
- Restructuring how diffs are computed (`services/git_service.py` stays untouched). The existing single-blob diff + client-side per-file parsing already works; comments key off the same file paths already surfaced in `diff.changed_files`.

## Data model

New table, `approval_comments`. No `database/schema.py` migration entry is needed: `ensure_schema()` calls `Base.metadata.create_all(bind=engine)` before running `MIGRATIONS`, and `create_all` already creates any table backed by a new model that doesn't yet exist. The `MIGRATIONS`/`add_column_if_missing` machinery in that file exists only to add columns to existing tables.

```python
class ApprovalComment(Base):
    __tablename__ = "approval_comments"

    id = Column(Integer, primary_key=True)
    approval_id = Column(Integer, ForeignKey("approvals.id"), nullable=False)
    file_path = Column(String, nullable=False)
    comment = Column(Text, nullable=False)
    created_at = Column(DateTime, default=utc_now)

    approval = relationship("Approval", back_populates="comments")
```

Add `comments = relationship("ApprovalComment", back_populates="approval", cascade="all, delete-orphan")` to the `Approval` model (`database/models.py:77-91`).

`file_path` is stored verbatim as it appears in `diff.changed_files` (e.g. `services/git_service.py`) — no normalization needed since both are produced from the same git-status-derived list within one review cycle.

## API changes (`api/main.py`)

New endpoints, adjacent to the existing approval routes:

- `POST /api/approvals/{approval_id}/comments` — body `{file_path: str, comment: str}`. Validates the approval exists (404 otherwise). Creates and returns the new `ApprovalComment` row.
- `DELETE /api/approvals/{approval_id}/comments/{comment_id}` — removes a comment (lets the CEO correct a mistake before deciding). 404 if either id doesn't match.

Modified endpoint:

- `GET /api/approvals/{approval_id}/review` — `approval_review_package()` (`services/approval_service.py`) gains a `comments` key in its returned dict: all `ApprovalComment` rows for that approval, serialized as `{id, file_path, comment, created_at}`, ordered by `created_at`.

Unmodified: `POST /api/approvals/{approval_id}/decision` keeps its existing request shape (`{status, notes}`, `api/schemas.py::ApprovalDecision`). Its behavior changes internally (see next section) but nothing about its contract changes.

New schemas in `api/schemas.py`:

```python
class ApprovalCommentCreate(BaseModel):
    file_path: str
    comment: str
```

## Agent feedback loop

Today, `decide_approval` (`api/main.py:1000-1040`) on a non-`APPROVED` decision only flips `Task.status` to `NEEDS_CHANGES` via `TaskService.update_status`. The task's `description` — the exact field interpolated into the agent's next prompt under `orchestrator.build_agent_prompt`'s "Details:" section — is never touched, so reviewer feedback is invisible to the agent on retry.

This mirrors a gap the build-failure path already solved: `services/build_service.py::run_project_build()` composes a "Failure log" + "Focused fix summary" text block and creates a new task with that as its `description` when a build fails. We reuse that composition style but append to the *existing* task rather than creating a new one (since approvals don't spawn parallel tasks).

Changes:

1. **New method** `TaskService.append_description(task_id: int, text: str)` in `services/task_service.py` (alongside `update_status`/`update_branch`): loads the task, sets `task.description = (task.description or "") + "\n\n" + text`, commits.
2. **New helper** `format_review_feedback(comments: list[ApprovalComment], notes: str) -> str` in `services/approval_service.py`, styled after `build_service.format_fix_summary`:
   ```
   Reviewer feedback (per-file):
   - {file_path}: {comment}
   - {file_path}: {comment}

   Overall notes: {notes}
   ```
   Omits the "Overall notes" line if `notes` is empty; omits the whole block (no-op, nothing appended) if there are no comments and no notes.
3. In `decide_approval`, when `status != "APPROVED"`: after loading the approval and before `TaskService.update_status(...)`, fetch its comments, build the feedback block via `format_review_feedback`, and call `TaskService.append_description(approval.task_id, feedback_block)` if the block is non-empty.

This is CEO-only feedback — the internal auto-review path (`services/approval_routing.py::auto_decide_internal_approval`, used for fullstack/manager reviewers) is unaffected; it has no human comments to compile since it's automated pass/fail on quality/completeness/security signals.

## Frontend changes (`frontend/src/App.vue`)

Approvals detail pane (currently ~lines 1406-1551):

- **Changed Files list** (currently plain `<span>` tags, ~1486-1490): becomes clickable filter chips. Clicking a chip toggles that file's diff section collapsed/expanded below. A small text input above the list filters the chip list by filename substring (client-side `.filter()`, no new API call). Each chip shows a small comment-count badge when `comments` contains entries for that file.
- **Diff Preview section** (currently ~1492-1510, one continuous rendering of `approvalDiffSections`): each per-file section gets a collapse state (default: expanded, matching current behavior) driven by the chip clicks above, plus a comment thread underneath the diff table:
  - List of existing comments for that file (filtered from `state.approvalReview.comments` by `file_path`), each with a small delete button (calls the new DELETE endpoint, then refetches or splices locally).
  - A small textarea + "Add comment" button that POSTs to the new endpoint and appends the result to local state (no full page refetch needed).
- New reactive state: `state.fileFilterQuery` (string, search box) and `state.collapsedFiles` (Set of file paths currently collapsed) — both local UI state, not persisted.
- Decision controls (notes textarea, Approve/Send Back buttons, ~1544-1548) are unchanged.

No new Vue components are introduced — this repo is a single-file `App.vue` with no components directory; the change follows that existing convention rather than introducing a new pattern.

## Testing

Extend `tests/test_foundation_services.py` (existing approval fixtures ~lines 693-896):

1. Comment CRUD round-trip: create an approval, POST a comment, assert it appears in `GET .../review`'s `comments` array, DELETE it, assert it's gone.
2. Rejection feedback compilation: create an approval with two per-file comments and overall notes, call the decision endpoint with `REJECTED`, assert `Task.description` now contains a "Reviewer feedback" block listing both files' comments and the overall notes.
3. Approval with no comments: rejecting with empty comments and empty notes leaves `Task.description` unchanged (no empty "Reviewer feedback" block appended).
4. Regression: `GET .../review` and the decision endpoint's existing behavior (quality/completeness/build/security gating, `assigned_reviewer != "ceo"` rejection) still pass unchanged.
