# Wacko Inc OS

A local-first control panel for running a small AI software company from one machine.

## What works in this v1

- Submit one CEO goal to the Manager Agent.
- Automatically create a project and delegated specialist tasks.
- Automatically start specialist agents after planning.
- Route specialist engineering work through a Senior Fullstack Engineer before Manager review, so the CEO is not asked to approve every technical task.
- Seed new projects from pluggable stack definitions (`stacks/*.json`) — ships with Auto, FastAPI, Vue, FastAPI + Vue, and .NET API; add a new language or framework by dropping in one more JSON file, no code changes required.
- Suggest a project stack from the goal text via a local LLM call, let the CEO confirm or override it, and check the required local toolchain (Python/Node/.NET/etc.) is installed before creating the project.
- Generate stack-independent system blueprints for any software domain, not only support/helpdesk projects.
- Generate and save project briefs so agents have a product-level description for any kind of system.
- Create project roadmaps with release milestones for MVP, domain workflow, hardening, and release candidate stages.
- Assign tasks to roadmap milestones and save `ROADMAP.md` into project folders.
- Ask agents to study and update an existing project folder.
- Create projects.
- Create tasks and assign them to specialist agents.
- Run agent tasks through the local Ollama-backed agent pipeline.
- Write generated project files to `C:/Project/<Project_Name>` by default.
- Run stack-aware build/test checks and capture logs.
- Create fix tasks automatically when build/test checks fail.
- Initialize Git, inspect diffs, and commit generated project changes.
- Approve and commit change sets, or reject and revert uncommitted project changes.
- Run agent tasks on isolated `wacko/task-*` Git branches.
- Track background agent/build work as jobs.
- Run long jobs in separate worker processes.
- Queue background jobs with a configurable local concurrency limit.
- Cancel pending/running jobs and terminate active worker processes when possible.
- Retry completed, failed, or cancelled jobs.
- Use a Project Command Center with Autopilot, Auto Next Step, Full Cycle, Build Until Pass, health checks, and release readiness checks.
- Inspect runtime health for API, database, Ollama, required models, AI gateway, queue capacity, packaged mode, and startup logs.
- Run an in-app local system smoke test from the dashboard, including runtime, database, model, permissions, queue, and approval-chain checks.
- Show each agent department's project workload in the command center.
- Check Ollama/model readiness before starting workflows that need AI generation.
- Manage company settings for default automation behavior.
- Configure local AI models, Ollama URL, startup behavior, SMTP, and desktop service options from the Settings page.
- Rename, edit, pause/archive, or delete specific project records from the Projects page without deleting project files on disk.
- Clear the local database from Settings with an explicit confirmation gate.
- Enforce per-agent file write permissions so support/manager roles cannot silently write application code or secret files.
- Track startup opportunities, score them, validate them, and convert them into software projects.
- Track basic startup finances with revenue, expenses, and profit summary.
- Track startup/product metrics such as leads, demos, users, conversions, and support volume.
- Create support tickets, triage them, draft replies, and escalate product issues into agent tasks.
- Maintain a local knowledge base that support triage can use for suggested replies.
- Queue email notifications in a local outbox. Email is dry-run by default until SMTP is configured.
- Generate per-project CEO reports and company-wide CEO digests.
- Create local SQLite backups before risky experiments.
- Run isolated unit tests without touching the real `aicompany.db`.
- Track agent runs and outputs.
- Require CEO approval for plans, strategy, major scope/release decisions, and other Manager-level gates.
- Track internal Fullstack/Manager approvals separately from CEO approvals.
- Approve or reject completed work from the dashboard.
- Browse generated project files, preview/edit text files, and ask agents to study/update an existing project.
- Reject weak agent output when implementation tasks produce no real files, tiny placeholder files, or a one-file non-vertical-slice for larger app/system work.
- Filter and comment on individual changed files during CEO approval review, with per-file feedback carried into the task the next time an agent works on it.

## Agent workforce

- Manager Agent
- Senior Fullstack Engineer
- Frontend Agent
- Designer Agent
- Backend Agent
- Database Agent
- Database Builder Agent
- Security Agent
- Testing Agent
- Marketing Agent
- Support Agent
- Coach Agent

Reporting line:

- Frontend, Backend, Database, Database Builder, Security, Testing, Support, and Designer report to the Senior Fullstack Engineer for internal technical approval.
- Senior Fullstack Engineer and Marketing report to the Manager for internal business/readiness approval.
- Coach Agent reports to the Manager with performance analysis and proposed prompt/model fixes.
- Manager reports plans, strategy, scope, and release/business decisions to the CEO.

## Run locally

Install Python 3.12 or newer, then install dependencies:

```powershell
pip install -r requirements.txt
```

Ollama is only required when the Manager or specialist agents need to think or generate code. You can keep Ollama stopped while browsing the dashboard, reviewing files, running deterministic quality/security checks, and checking existing build logs.

When you want agents to run, start Ollama and make sure these models are available:

```powershell
ollama pull qwen3:8b
ollama pull qwen2.5-coder:7b
```

If those models are too slow on your machine, use smaller models:

```powershell
ollama pull qwen2.5:3b
ollama pull qwen2.5-coder:3b
```

Or use the local setup helper:

```powershell
.\scripts\setup-models.ps1 -Fast
```

**Model names must match exactly.** `ollama pull qwen2.5-coder` (with no tag, or a different tag like `qwen2.5-coder:3b-instruct`) does **not** satisfy `qwen2.5-coder:3b` — the app checks for the exact tag. Run `ollama list` and compare against the tags above; if they don't match, re-pull with the exact tag or edit `.env`'s `OLLAMA_*_MODEL` values to match what you actually have installed.

Then create a `.env` file from `.env.example` and set:

```text
OLLAMA_MANAGER_MODEL=qwen2.5:3b
OLLAMA_REVIEWER_MODEL=qwen2.5:3b
OLLAMA_DEVELOPER_MODEL=qwen2.5-coder:3b
OLLAMA_SECURITY_MODEL=qwen2.5-coder:3b
OLLAMA_TESTING_MODEL=qwen2.5-coder:3b
OLLAMA_TIMEOUT_SECONDS=99999
OUTPUT_BASE_DIR=C:/Project
```

Start the app:

```powershell
.\scripts\start-company.ps1 -Port 8199
```

Open:

```text
http://127.0.0.1:8199
```

To also try starting Ollama from the launcher:

```powershell
.\scripts\start-company.ps1 -Port 8199 -StartOllama
```

From Git Bash, use the shell wrapper instead of running the PowerShell script directly:

```bash
./scripts/start-company.sh -Port 8199
```

Stop the app:

```powershell
.\scripts\stop-dev.ps1 -Port 8199
```

### Rebuilding the frontend

`api/static/` ships as a pre-built bundle, so the steps above are enough if you haven't touched `frontend/`. If you edit any frontend source file, rebuild it before starting the app:

```powershell
npm install
npm run build:ui
```

This requires **Node.js 18 or newer**. If `npm run build:ui` fails with `Unexpected token '||='`, your active Node version is too old (Vite 6 needs a modern JS runtime) — switch to Node 18+ (e.g. `nvm use 18` or newer) and try again. The app itself (the running Python API) has no Node requirement; only rebuilding the UI does.

### Coach Agent (self-improvement)

Coach analyzes rejections, build repairs, and security findings per role and proposes prompt or model fixes — every proposal requires your approval before anything changes. It runs automatically (a background scheduler checks periodically, and rejections/security findings can trigger it immediately), or you can trigger a review yourself:

- **UI:** open the "Coach" tab, optionally pick a role, and click "Trigger review now." Recent proposals are listed below the trigger form.
- **API:** `POST /api/admin/coach/review` (optional `?target_role=<role>` query param; omit for a full-roster review).

Coach uses the `manager` model tier (`qwen2.5:3b` by default) — make sure that model is pulled if you want reviews to actually draft a proposal rather than fail on the LLM call.

### Troubleshooting: submitting a goal seems to do nothing

If clicking "Start Company Workflow" (or any other action button) appears to do nothing, check for a dismissible error banner in the bottom-right corner — it now persists until you close it or take another action. The most common cause is a model-name mismatch: open `http://127.0.0.1:8199/api/runtime/health` and check `model_preflight.missing_models`. Every agent role's configured model (see `.env` and the models list above) must be pulled under its *exact* tag — `ollama pull qwen2.5-coder` alone is not the same as `qwen2.5-coder:3b`. Run `ollama list` to see what's actually installed and reconcile it against `.env`.

Run as a desktop app:

```powershell
npm install
.\scripts\start-desktop.ps1 -Port 8199
```

The desktop launcher starts Ollama, checks the configured local models, starts the API, and opens the UI as one supervised app. If Python, Ollama, or the API fails, startup stops with an alert containing the cause and recent logs. If models are missing, the app still opens and agent workflows remain blocked until the models are installed.

From Git Bash:

```bash
./scripts/start-desktop.sh -Port 8199
```

To leave the local services running after closing the window:

```powershell
.\scripts\start-desktop.ps1 -Port 8199 -KeepServicesRunning
```

Build an unpacked desktop package:

```powershell
.\scripts\prepare-node-tool.ps1
npm install
.\scripts\prepare-desktop-runtime.ps1
.\scripts\desktop-preflight.ps1 -RequireBundledRuntime -AllowMissingModels
.\scripts\package-desktop.ps1 -DirOnly -RequireBundledRuntime -ThinInstaller
```

This produces:

```text
dist-desktop/win-unpacked/Wacko Inc OS.exe
```

That unpacked folder is the verified v1 desktop artifact. It includes the app, bundled Python runtime, and bundled Ollama executable. Ollama models are intentionally installed separately to keep the app package small.

Build a smaller online installer:

```powershell
.\scripts\prepare-node-tool.ps1
npm install
.\scripts\prepare-desktop-runtime.ps1
.\scripts\package-desktop.ps1 -ThinInstaller -RequireBundledRuntime
```

The thin installer excludes `vendor/ollama-models`, which keeps the installer much smaller. As of this version, you no longer need to run a separate script afterward: **on first launch, if required models are missing, the app downloads them itself**, showing a progress screen before the main window opens. This needs an internet connection on first run only — once models are downloaded, later launches start normally with no network dependency for that step.

The auto-download targets the small `-Fast` model set (`qwen2.5:3b`, `qwen2.5-coder:3b`) unless `.env` specifies different models. If the download fails or you have no internet connection on first launch, the progress screen offers "Retry" and "Continue without models" — the latter opens the app in the same degraded state as before (agent workflows blocked until models are installed by any means).

To disable the automatic download entirely (e.g., in a restricted-network environment where an administrator provisions models another way), set in `.env`:

```text
WACKO_AUTO_DOWNLOAD_MODELS=false
```

You can still pull models manually at any time, in development or in an installed package:

```powershell
.\scripts\install-ollama-models.ps1 -Fast
```

In an installed package, the same script lives under the app resources folder and writes models to `%APPDATA%\wacko-inc-os\ollama-models`, which is the model store the desktop app uses by default.

To make missing models fatal during startup, set:

```powershell
WACKO_REQUIRE_MODELS_ON_START=true
```

## First run checklist

1. Open `dist-desktop/win-unpacked/Wacko Inc OS.exe`.
2. Go to Runtime and run the local system test. API, database, Ollama, models, AI gateway, queue, permissions, and approval-chain checks should pass.
3. Go to Settings and confirm the output directory, Ollama model names, app port, email dry-run mode, and backup settings.
4. Create a database backup before starting a serious project or before restoring old data.
5. Use Manager to describe the system you want. Keep auto-start enabled when you want the manager to plan and delegate immediately.
6. Review Jobs for progress, Files for generated project code, Quality for build/completeness/security checks, and Approvals for final CEO decisions. Internal Fullstack and Manager reviews are shown for traceability but are handled automatically.
7. Use Projects to rename, pause/archive, or remove test project records. Deleting a project record does not delete the generated project folder.
8. Use Settings > Database Backups to restore a backup. The app creates a safety backup before restoring.

For the same unpacked build explicitly:

```powershell
.\scripts\package-desktop.ps1 -DirOnly -RequireBundledRuntime -ThinInstaller
```

Large ZIP packaging can still be slow on Windows. The script keeps ZIP creation as an explicit opt-in:

```powershell
.\scripts\package-desktop.ps1 -PortableZip -RequireBundledRuntime -ThinInstaller
```

The NSIS installer target is still available for smaller builds where models are not embedded:

```powershell
.\scripts\package-desktop.ps1 -ThinInstaller -RequireBundledRuntime
```

Run local checks:

```powershell
.\scripts\check.ps1
```

For mobile access on your local network, bind to all interfaces:

```powershell
.\scripts\start-company.ps1 -HostName 0.0.0.0 -Port 8199
```

Then open `http://YOUR_PC_IP:8199` from your phone while connected to the same network.

## Safety model

This project is designed around approval gates. Agents can draft work, plans, reviews, emails, and marketing copy, but high-impact actions should remain CEO-approved:

- Deployments
- External emails
- Publishing posts or ads
- Purchases
- Data deletion
- Authentication/security changes
- Access to private customer data

## Next build targets

- Optional offline packaging flow for users who deliberately want to bundle model stores.
- Support inbox ingestion from real email accounts.
- Marketing research connectors.
- Additional UI polish after real-world project runs expose friction.
