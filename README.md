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

The thin installer excludes `vendor/ollama-models`, which keeps the installer much smaller. After installation, pull the required models on the target PC. In development, run:

```powershell
.\scripts\install-ollama-models.ps1 -Fast
```

In an installed package, the same script lives under the app resources folder and writes models to `%APPDATA%\wacko-inc-os\ollama-models`, which is the model store the desktop app uses by default.

Use `-Fast` for the smaller `qwen2.5:3b` and `qwen2.5-coder:3b` models. Without `-Fast`, the script reads `.env` model settings and pulls those models. This mode needs an internet connection during setup/first run.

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
