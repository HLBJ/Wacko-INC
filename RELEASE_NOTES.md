# Wacko Inc OS v0.1.0

First usable local-first desktop version.

## Included

- Vue 3 desktop/web control panel with separate workspaces for Overview, Runtime, Manager, Projects, Command, Files, Tasks, Approvals, Operations, Knowledge, Quality, Jobs, Support, Agents, Settings, and Theme.
- Electron desktop shell that starts Ollama, FastAPI, and the UI together.
- Bundled runtime support for Python and the Ollama executable, with model installation handled separately to keep the package small.
- Local SQLite database with migration checks, backup and restore support, and a guarded clear database action.
- Manager goal intake, delegated specialist tasks, background job queue, retries, cancellation, and live progress.
- Project file browser/editor plus existing-project study/update workflow.
- Project management controls for renaming, updating status/path/description, and deleting project records without deleting files on disk.
- CEO approval queue with review packets, completeness checks, diff preview, and approve/send-back decisions.
- Agent output validation that rejects empty, placeholder, and weak feature implementation output.
- Runtime health, smoke tests, and startup log viewer.
- Local AI configuration for Ollama URL, model names, response length, and startup behavior.
- Operations surfaces for opportunities, finance, metrics, email outbox, digests, and backups.
- Knowledge base and support triage/escalation workflows.
- Customizable theme controls.

## Verified Artifact

Use either the portable ZIP or the unpacked desktop build:

```text
dist-desktop/Wacko Inc OS-0.1.0-portable-windows.zip
```

```text
dist-desktop/win-unpacked/Wacko Inc OS.exe
```

This artifact has been smoke-tested with:

- API reachable
- Database reachable and migrated
- Ollama reachable
- Required models available after running the model installer
- AI gateway ready
- Job queue capacity valid
- Agent file permission checks passing

## First Run

1. Extract `dist-desktop/Wacko Inc OS-0.1.0-portable-windows.zip` or launch `dist-desktop/win-unpacked/Wacko Inc OS.exe`.
2. Install models once with `resources/app/scripts/install-ollama-models.bat -Fast` from the extracted package, or use Runtime to see which models are missing.
3. Run Runtime > local system test.
4. Confirm Settings for model names, output folder, startup behavior, email dry-run, and backups.
5. Create a database backup before major experiments.
6. Give Manager a system goal and review progress through Jobs, Files, Quality, and Approvals.
7. Use Projects to rename, pause/archive, or remove test project records without deleting generated files.

## Known Limitations

- NSIS installer packaging is still slow in this environment, so the verified v1 distribution is the portable ZIP/unpacked folder.
- Models require internet access during setup unless they are preinstalled in the configured Ollama model store.
- Real email inbox ingestion and marketing research connectors are not complete.
- Approval diffs now support per-file filtering and comments; per-line/hunk comments and partial (per-file) approve/reject decisions are still not supported.
- Adding a brand-new stack still requires hand-authoring a `stacks/*.json` file (no in-app stack editor yet); toolchain checks run once at project creation and are not re-checked later.
