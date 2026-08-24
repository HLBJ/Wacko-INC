# Desktop First-Launch Model Download — Design

Status: Approved
Date: 2026-08-24

## Context

Wacko Inc OS's desktop packaging already has a "thin installer" mode (`npm run package:thin-installer`, `scripts/package-desktop.ps1 -ThinInstaller`) that excludes the multi-gigabyte `vendor/ollama-models` directory from the installer, keeping the download small. Today, closing that gap is entirely manual: after installing, the user must remember to run `scripts/install-ollama-models.ps1` themselves. `desktop/electron-main.js::verifyRequiredModels()` already detects missing models on every app start and logs a warning listing the exact `ollama pull` commands needed, but it never runs them — the app just opens in a degraded state (agent workflows blocked) until the user manually intervenes.

This spec makes the thin installer genuinely self-sufficient: on first launch, if required models are missing, the app downloads them itself, with a real progress screen, before proceeding — no manual script, no missed step.

## Goals

1. A user who installs the thin installer and launches the app for the first time ends up with working agent workflows, without ever running a separate script by hand.
2. Show real progress (per-model download percentage) during the wait, since pulling `qwen2.5:3b` + `qwen2.5-coder:3b` can take several minutes on a home connection.
3. Never trap the user: a failed or interrupted download offers Retry and "Continue without models" (falling through to today's existing degraded-mode behavior), never a dead end.
4. Keep the installer's own size and reliability unaffected — the download happens after installation succeeds, not during it.

## Non-goals

- Downloading the Ollama binary or the Python runtime on demand — both stay bundled in the installer. They're small (Ollama ~150MB) and stable; only the multi-gigabyte models benefit meaningfully from being deferred.
- Changing the "full" (non-thin) installer's behavior, which still bundles `vendor/ollama-models` directly and needs no download step at all.
- Any change to the backend's own `model_preflight` check or the web (non-desktop) deployment path — this is desktop-launcher-specific.
- A settings UI for choosing which models to download — first-launch download always targets the same model set `verifyRequiredModels()`/`requiredModels()` already compute today (the `.env`-configured models, or the small `-Fast` defaults when `.env` doesn't override them).

## Architecture

### Trigger point

In `desktop/electron-main.js::createWindow()`, before `startServices()` runs (which currently calls `startOllama()` → `verifyRequiredModels()` → warn-and-continue), a new step `ensureModelsDownloaded()` runs once Ollama itself is confirmed running (download requires a live `ollama serve` to pull into). Concretely, `startOllama()`'s existing flow — start/detect Ollama, then call `verifyRequiredModels()` — is extended: when `verifyRequiredModels()` reports missing models, instead of only logging and returning `false`, it hands the missing-model list to `ensureModelsDownloaded(missing)`, which is the new download orchestration function. This keeps the existing detection logic (`fetchJson` against `/api/tags`) as the single source of truth for "what's missing" — no duplicated logic.

### Download orchestration

`ensureModelsDownloaded(missing)` is skipped entirely if `WACKO_AUTO_DOWNLOAD_MODELS=false` (see Configuration below) — in that case, behavior is unchanged from today (log and continue). Otherwise, it opens a new small `BrowserWindow` (the progress window, see below) and, for each missing model in sequence, spawns `<ollama> pull <model>` (reusing `findOllama()`'s existing resolution of the bundled/system Ollama executable) with `OLLAMA_MODELS` pointed at the same model store `serviceEnv()` already configures. `ollama pull` streams newline-delimited JSON progress objects on stdout, each shaped like `{"status": "pulling manifest", ...}` or, during an actual layer download, `{"status": "downloading", "digest": "...", "total": <bytes>, "completed": <bytes>}`. The orchestration function parses each line, computes a percentage (`completed / total`), and forwards `{model, status, percent}` to the progress window via `webContents.send(...)` (Electron's standard main→renderer IPC push channel — no new dependency).

If a `pull` process exits non-zero, the orchestration function stops (does not attempt subsequent models) and sends a `{error: message}` payload to the progress window instead of a percentage update, surfacing the failure and offering Retry/Skip (see Failure handling).

### Progress window

A new, minimal `desktop/download-progress.html` + inline `<script>` (no framework, matching the rest of `desktop/`'s plain-Node style) renders: the current model name, a `<progress>` element bound to the percentage IPC messages, and, only on error, the last error line plus "Retry" and "Continue without models" buttons. This window is modal-like in spirit (blocks proceeding to the main app window) but is a normal `BrowserWindow`, not a native dialog, since a native dialog can't host a live-updating progress bar. It is created and destroyed entirely within `ensureModelsDownloaded()`'s lifetime — the main window (`createWindow()`'s existing `mainWindow`) is not created until either all models are confirmed present or the user clicks "Continue without models."

"Retry" re-invokes the same per-model pull loop from the model that failed (not from the beginning — already-completed models are skipped, since `ollama pull` on an already-present model is a fast no-op verification anyway, so re-running the whole list on retry is also safe and simpler; the design leaves this as an implementation-time choice with no behavioral difference visible to the user). "Continue without models" closes the progress window and proceeds exactly as today's code path already does when `verifyRequiredModels()` returns `false` and `REQUIRE_MODELS_ON_START` is not set — the main window opens, agent workflows stay blocked until models are installed by whatever means.

### Configuration

One new environment variable:

- `WACKO_AUTO_DOWNLOAD_MODELS` (default: `true`) — set to `false` to disable the first-launch download entirely and keep today's log-a-warning-and-continue behavior verbatim. This matters for restricted-network environments where an administrator provisions models by another means (e.g., copying a pre-populated `OLLAMA_MODELS` directory) and doesn't want the app attempting a network call on every fresh install.

No other new variables: which models to download is still governed entirely by the existing `OLLAMA_MANAGER_MODEL`/`OLLAMA_REVIEWER_MODEL`/`OLLAMA_DEVELOPER_MODEL`/`OLLAMA_SECURITY_MODEL`/`OLLAMA_TESTING_MODEL` variables (or their small defaults) that `requiredModels()` already computes today — this design adds a download step, not a new model-selection mechanism.

## Testing

No existing JS test suite covers `desktop/` (only `npm run check:js`, a syntax check). Verification is manual, run against the actual packaged installer:

1. Build the thin installer (`npm run package:thin-installer`), install it on a machine/VM with Ollama's model store empty.
2. Launch the app — confirm the progress window appears, shows real per-model percentages advancing, and the main window opens automatically once both models finish.
3. Relaunch the app — confirm `ensureModelsDownloaded()` is skipped entirely (models already present) and startup is as fast as today.
4. Disconnect the network mid-download — confirm the progress window shows the error and both buttons; confirm "Retry" resumes correctly once network is restored, and "Continue without models" opens the main window in today's existing degraded state.
5. Set `WACKO_AUTO_DOWNLOAD_MODELS=false` in `.env` — confirm behavior matches today's code exactly (log-only, no progress window ever appears).

## Rollout safety

This is additive and gated behind a kill switch (`WACKO_AUTO_DOWNLOAD_MODELS=false`). The existing detection logic (`verifyRequiredModels()`) is unchanged; only its "missing models" outcome gains a new, optional handler. The full (non-thin) installer's behavior is untouched, since its bundled models mean `verifyRequiredModels()` never reports anything missing on a normal first run.
