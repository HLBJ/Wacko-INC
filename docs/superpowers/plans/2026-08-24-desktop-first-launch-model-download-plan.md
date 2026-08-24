# Desktop First-Launch Model Download Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the desktop app's thin installer self-sufficient — on first launch, if required Ollama models are missing, the app downloads them itself with a real progress screen, instead of just logging a warning and leaving agent workflows blocked until the user manually runs a separate script.

**Architecture:** A new, Electron-independent module (`desktop/model-downloader.js`) owns the pure parsing/orchestration logic for pulling models and reporting progress; `desktop/electron-main.js` wires that module into its existing `startOllama()`/`verifyRequiredModels()` flow and owns a small new progress `BrowserWindow` (`desktop/download-progress.html` + `desktop/download-preload.js`) that the user sees while models download.

**Tech Stack:** Electron 31, Node.js (CommonJS, no bundler — `desktop/` files are loaded directly by Electron's main process), plain HTML/JS for the renderer (no framework, matching the rest of `desktop/`).

**Spec:** `docs/superpowers/specs/2026-08-24-desktop-first-launch-model-download-design.md`

## Global Constraints

- No new npm dependencies — use only Electron's built-in `ipcMain`/`ipcRenderer`/`contextBridge` and Node's built-ins (`child_process`, `fs`, `path`).
- `desktop/` has no test framework today (only `npm run check:js`, a syntax check) — any automated test in this plan is a small standalone Node script run directly with `node`, not a framework.
- The new download step must be skippable via `WACKO_AUTO_DOWNLOAD_MODELS=false` (already added to `.env.example` in the prior brainstorming step) — when set, behavior must be byte-for-byte identical to today's code (log-only, no window, no download).
- The full (non-thin) installer's behavior must be unaffected — it never has missing models on a normal first run, so this new code path simply never triggers for it.
- Must not block the app from opening: a failed/interrupted download always offers a path to continue in today's existing degraded mode.

---

### Task 1: `parseOllamaPullLine` — pure progress-line parser

**Files:**
- Create: `desktop/model-downloader.js`
- Test: `desktop/model-downloader.test.js`

**Interfaces:**
- Produces: `parseOllamaPullLine(line: string) -> { status: string, percent: number | null } | null` — exported via `module.exports`.

- [ ] **Step 1: Write the failing test**

Create `desktop/model-downloader.test.js`:

```javascript
const assert = require("assert");
const { parseOllamaPullLine } = require("./model-downloader");

function run() {
  // A manifest-pulling status line, no byte progress yet.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"pulling manifest"}'),
    { status: "pulling manifest", percent: null }
  );

  // A layer-downloading line with byte progress.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"pulling 8934d96d3f08","total":1000,"completed":250}'),
    { status: "pulling 8934d96d3f08", percent: 25 }
  );

  // Completed layer.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"pulling 8934d96d3f08","total":1000,"completed":1000}'),
    { status: "pulling 8934d96d3f08", percent: 100 }
  );

  // A terminal success line.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"success"}'),
    { status: "success", percent: null }
  );

  // Blank lines (ollama emits these between JSON lines sometimes) are ignored.
  assert.strictEqual(parseOllamaPullLine(""), null);
  assert.strictEqual(parseOllamaPullLine("   "), null);

  // Non-JSON garbage (should never happen, but must not throw) is ignored.
  assert.strictEqual(parseOllamaPullLine("not json at all"), null);

  // total present but zero must not divide-by-zero into NaN/Infinity.
  assert.deepStrictEqual(
    parseOllamaPullLine('{"status":"pulling manifest","total":0,"completed":0}'),
    { status: "pulling manifest", percent: null }
  );

  console.log("model-downloader.test.js: all assertions passed");
}

run();
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node desktop/model-downloader.test.js`
Expected: FAIL with `Error: Cannot find module './model-downloader'` (the file doesn't exist yet).

- [ ] **Step 3: Create `desktop/model-downloader.js` with `parseOllamaPullLine`**

```javascript
function parseOllamaPullLine(line) {
  const trimmed = (line || "").trim();
  if (!trimmed) {
    return null;
  }
  let parsed;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return null;
  }
  if (!parsed || typeof parsed.status !== "string") {
    return null;
  }
  let percent = null;
  if (typeof parsed.total === "number" && typeof parsed.completed === "number" && parsed.total > 0) {
    percent = Math.round((parsed.completed / parsed.total) * 100);
  }
  return { status: parsed.status, percent };
}

module.exports = { parseOllamaPullLine };
```

- [ ] **Step 4: Run test to verify it passes**

Run: `node desktop/model-downloader.test.js`
Expected: prints `model-downloader.test.js: all assertions passed` and exits with code 0.

- [ ] **Step 5: Run the syntax check on the whole desktop folder**

Run: `npm run check:js`
Expected: passes (this only checks `desktop/electron-main.js` today — check the script's exact args in `package.json`; if it only lists `electron-main.js`, that's fine, this task's own test script already proves `model-downloader.js` parses correctly).

- [ ] **Step 6: Commit**

```bash
git add desktop/model-downloader.js desktop/model-downloader.test.js
git commit -m "feat: add parseOllamaPullLine for desktop model-download progress parsing"
```

---

### Task 2: `ensureModelsDownloaded` — download orchestration

**Files:**
- Modify: `desktop/model-downloader.js`
- Test: `desktop/model-downloader.test.js`

**Interfaces:**
- Consumes: `parseOllamaPullLine` (Task 1, same file).
- Produces: `ensureModelsDownloaded(models: string[], options) -> Promise<void>`, exported alongside `parseOllamaPullLine`. `options` is `{ ollamaExe: string, ollamaModelsDir: string, spawnFn: Function, onModelStart: (model: string) => void, onProgress: (model: string, status: string, percent: number | null) => void, onModelDone: (model: string) => void }`. Rejects with an `Error` whose `.message` includes the failing model's name if any `pull` exits non-zero; on rejection, no further models in the list are attempted.

- [ ] **Step 1: Write the failing test**

Append to `desktop/model-downloader.test.js`, before the final `run();` call at the bottom of the file (add this as a new async function and call it from `run()`):

```javascript
async function runAsyncTests() {
  const { ensureModelsDownloaded } = require("./model-downloader");

  // Fake spawn: simulates a successful two-model pull with progress lines.
  function makeFakeSpawn(scriptByModel) {
    return function fakeSpawn(exe, args) {
      const model = args[args.length - 1];
      const lines = scriptByModel[model] || [];
      const listeners = { stdout: [], exit: [] };
      const child = {
        stdout: { on: (event, cb) => { if (event === "data") listeners.stdout.push(cb); } },
        stderr: { on: () => {} },
        on: (event, cb) => { if (event === "exit") listeners.exit.push(cb); },
      };
      setImmediate(() => {
        for (const line of lines) {
          listeners.stdout.forEach((cb) => cb(Buffer.from(line + "\n")));
        }
        listeners.exit.forEach((cb) => cb(0));
      });
      return child;
    };
  }

  const progressEvents = [];
  const started = [];
  const done = [];

  await ensureModelsDownloaded(["model-a", "model-b"], {
    ollamaExe: "fake-ollama",
    ollamaModelsDir: "/fake/dir",
    spawnFn: makeFakeSpawn({
      "model-a": ['{"status":"pulling manifest"}', '{"status":"success"}'],
      "model-b": ['{"status":"pulling manifest"}', '{"status":"success"}'],
    }),
    onModelStart: (model) => started.push(model),
    onProgress: (model, status, percent) => progressEvents.push({ model, status, percent }),
    onModelDone: (model) => done.push(model),
  });

  assert.deepStrictEqual(started, ["model-a", "model-b"]);
  assert.deepStrictEqual(done, ["model-a", "model-b"]);
  assert.strictEqual(progressEvents.length, 4);
  assert.strictEqual(progressEvents[0].model, "model-a");
  assert.strictEqual(progressEvents[0].status, "pulling manifest");

  // Failure case: model-a fails, model-b must never start.
  const failStarted = [];
  let caughtError = null;
  try {
    await ensureModelsDownloaded(["model-a", "model-b"], {
      ollamaExe: "fake-ollama",
      ollamaModelsDir: "/fake/dir",
      spawnFn: function fakeFailingSpawn(exe, args) {
        const model = args[args.length - 1];
        failStarted.push(model);
        const listeners = { stdout: [], exit: [] };
        const child = {
          stdout: { on: (event, cb) => { if (event === "data") listeners.stdout.push(cb); } },
          stderr: { on: () => {} },
          on: (event, cb) => { if (event === "exit") listeners.exit.push(cb); },
        };
        setImmediate(() => listeners.exit.forEach((cb) => cb(1)));
        return child;
      },
      onModelStart: () => {},
      onProgress: () => {},
      onModelDone: () => {},
    });
  } catch (error) {
    caughtError = error;
  }
  assert.ok(caughtError, "expected ensureModelsDownloaded to reject on a failing pull");
  assert.ok(caughtError.message.includes("model-a"), "error message should name the failing model");
  assert.deepStrictEqual(failStarted, ["model-a"], "model-b must not be attempted after model-a fails");

  console.log("model-downloader.test.js: async assertions passed");
}

runAsyncTests().then(() => run()).catch((error) => {
  console.error(error);
  process.exit(1);
});
```

Remove the old bare `run();` call at the bottom of the file (Task 1 left it there) — replace it with the `runAsyncTests().then(() => run())...` block above, since Node scripts run top-to-bottom and the async assertions must complete before the process is considered passing.

- [ ] **Step 2: Run test to verify it fails**

Run: `node desktop/model-downloader.test.js`
Expected: FAIL — `ensureModelsDownloaded` is not exported yet (`TypeError: ensureModelsDownloaded is not a function`).

- [ ] **Step 3: Add `ensureModelsDownloaded` to `desktop/model-downloader.js`**

```javascript
function ensureModelsDownloaded(models, options) {
  const { ollamaExe, ollamaModelsDir, spawnFn, onModelStart, onProgress, onModelDone } = options;

  function pullOne(model) {
    return new Promise((resolve, reject) => {
      onModelStart(model);
      const child = spawnFn(ollamaExe, ["pull", model], {
        env: { ...process.env, OLLAMA_MODELS: ollamaModelsDir },
        windowsHide: true,
      });

      let buffer = "";
      child.stdout.on("data", (chunk) => {
        buffer += chunk.toString();
        const lines = buffer.split("\n");
        buffer = lines.pop();
        for (const line of lines) {
          const parsed = parseOllamaPullLine(line);
          if (parsed) {
            onProgress(model, parsed.status, parsed.percent);
          }
        }
      });
      child.stderr.on("data", () => {
        // ollama pull writes some progress to stderr too on certain versions; the
        // stdout parser above is the source of truth, stderr is not parsed to
        // avoid double-counting the same progress line from two streams.
      });

      child.on("exit", (code) => {
        if (code === 0) {
          onModelDone(model);
          resolve();
        } else {
          reject(new Error(`Failed to pull model '${model}' (ollama exited with code ${code}).`));
        }
      });
    });
  }

  return models.reduce(
    (chain, model) => chain.then(() => pullOne(model)),
    Promise.resolve()
  );
}

module.exports = { parseOllamaPullLine, ensureModelsDownloaded };
```

`models.reduce(...)` chains the pulls sequentially (one at a time, in list order) rather than `Promise.all` (parallel) — this matches the spec's "sequence" wording and keeps the progress window showing one clear model at a time rather than several interleaved progress streams.

- [ ] **Step 4: Run test to verify it passes**

Run: `node desktop/model-downloader.test.js`
Expected: prints both `model-downloader.test.js: async assertions passed` and `model-downloader.test.js: all assertions passed`, exits with code 0.

- [ ] **Step 5: Commit**

```bash
git add desktop/model-downloader.js desktop/model-downloader.test.js
git commit -m "feat: add ensureModelsDownloaded sequential pull orchestration"
```

---

### Task 3: Progress window UI (preload + HTML)

**Files:**
- Create: `desktop/download-preload.js`
- Create: `desktop/download-progress.html`

**Interfaces:**
- Consumes: nothing from earlier tasks directly (this is renderer-side UI); it establishes the IPC channel *names* that Task 4's main-process code must send/receive on: `download:progress` (main→renderer, payload `{ model, status, percent }`), `download:error` (main→renderer, payload `{ model, message }`), `download:retry` (renderer→main, no payload), `download:skip` (renderer→main, no payload).
- Produces: `window.downloadAPI.onProgress(callback)`, `window.downloadAPI.onError(callback)`, `window.downloadAPI.retry()`, `window.downloadAPI.skip()` — exposed via `contextBridge` in the preload script, consumed by the inline script in `download-progress.html`.

- [ ] **Step 1: Create `desktop/download-preload.js`**

```javascript
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("downloadAPI", {
  onProgress: (callback) => {
    ipcRenderer.on("download:progress", (_event, payload) => callback(payload));
  },
  onError: (callback) => {
    ipcRenderer.on("download:error", (_event, payload) => callback(payload));
  },
  retry: () => ipcRenderer.send("download:retry"),
  skip: () => ipcRenderer.send("download:skip"),
});
```

- [ ] **Step 2: Verify the preload script has no syntax errors**

Run: `node --check desktop/download-preload.js`
Expected: no output, exit code 0.

- [ ] **Step 3: Create `desktop/download-progress.html`**

```html
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>Wacko Inc OS — Setting up</title>
  <style>
    body {
      font-family: -apple-system, "Segoe UI", sans-serif;
      background: #182124;
      color: #f4f7f7;
      margin: 0;
      padding: 32px;
      display: flex;
      flex-direction: column;
      justify-content: center;
      height: 100vh;
      box-sizing: border-box;
    }
    h1 { font-size: 16px; margin: 0 0 4px; }
    p.model-name { font-size: 14px; color: #9fb0b3; margin: 0 0 16px; }
    progress { width: 100%; height: 18px; }
    p.status-line { font-size: 12px; color: #9fb0b3; margin: 8px 0 0; }
    .error-box { display: none; margin-top: 20px; padding: 12px; border: 1px solid #c0504d; border-radius: 6px; }
    .error-box.visible { display: block; }
    .error-box p { margin: 0 0 12px; font-size: 13px; }
    button {
      margin-right: 8px;
      padding: 8px 14px;
      border-radius: 6px;
      border: 1px solid #3a4a4d;
      background: #223034;
      color: #f4f7f7;
      cursor: pointer;
    }
    button:hover { background: #2b3d41; }
  </style>
</head>
<body>
  <h1>Downloading required local AI models…</h1>
  <p class="model-name" id="model-name">Preparing…</p>
  <progress id="progress-bar" value="0" max="100"></progress>
  <p class="status-line" id="status-line"></p>

  <div class="error-box" id="error-box">
    <p id="error-message"></p>
    <button id="retry-button">Retry</button>
    <button id="skip-button">Continue without models</button>
  </div>

  <script>
    const modelNameEl = document.getElementById("model-name");
    const progressBarEl = document.getElementById("progress-bar");
    const statusLineEl = document.getElementById("status-line");
    const errorBoxEl = document.getElementById("error-box");
    const errorMessageEl = document.getElementById("error-message");

    window.downloadAPI.onProgress(({ model, status, percent }) => {
      errorBoxEl.classList.remove("visible");
      modelNameEl.textContent = model;
      statusLineEl.textContent = status;
      if (percent === null) {
        progressBarEl.removeAttribute("value");
      } else {
        progressBarEl.value = percent;
      }
    });

    window.downloadAPI.onError(({ model, message }) => {
      modelNameEl.textContent = model;
      errorMessageEl.textContent = message;
      errorBoxEl.classList.add("visible");
    });

    document.getElementById("retry-button").addEventListener("click", () => {
      errorBoxEl.classList.remove("visible");
      window.downloadAPI.retry();
    });

    document.getElementById("skip-button").addEventListener("click", () => {
      window.downloadAPI.skip();
    });
  </script>
</body>
</html>
```

- [ ] **Step 4: Manually verify the HTML is well-formed**

Open `desktop/download-progress.html` directly in a regular browser (double-click it, or `start desktop/download-progress.html` on Windows). Expected: the page renders with the heading, an indeterminate progress bar, and no console errors — `window.downloadAPI` will be `undefined` outside Electron (expected, since `contextBridge` only exists inside Electron's preload context), so clicking nothing and just confirming the static layout renders is sufficient at this step; full interactivity is verified in Task 4's manual test.

- [ ] **Step 5: Commit**

```bash
git add desktop/download-preload.js desktop/download-progress.html
git commit -m "feat: add first-launch model download progress window UI"
```

---

### Task 4: Wire download orchestration into `electron-main.js`

**Files:**
- Modify: `desktop/electron-main.js`

**Interfaces:**
- Consumes: `ensureModelsDownloaded` (Task 2, `desktop/model-downloader.js`); the IPC channel names and `window.downloadAPI` contract established in Task 3.
- Produces: `desktop/electron-main.js`'s `startOllama()` gains a first-launch download path; no new exports (this is the application entry point).

- [ ] **Step 1: Add the import and the new environment flag**

Near the top of `desktop/electron-main.js`, after the existing `const { spawn, spawnSync } = require("child_process");` line, add:

```javascript
const { ensureModelsDownloaded } = require("./model-downloader");
```

Near the other `const ... = process.env...` lines (alongside `REQUIRE_MODELS_ON_START`), add:

```javascript
const AUTO_DOWNLOAD_MODELS = process.env.WACKO_AUTO_DOWNLOAD_MODELS !== "false";
```

- [ ] **Step 2: Add IPC imports**

Change the first line of the file (currently):

```javascript
const { app, BrowserWindow, dialog } = require("electron");
```

to:

```javascript
const { app, BrowserWindow, dialog, ipcMain } = require("electron");
```

- [ ] **Step 3: Add the download-window orchestration function**

Add this new function after `verifyRequiredModels()` (which currently ends around line 235 with `return true;` and its closing brace):

```javascript
function openDownloadWindow() {
  const win = new BrowserWindow({
    width: 480,
    height: 320,
    resizable: false,
    title: "Wacko Inc OS — Setting up",
    icon: APP_ICON,
    webPreferences: {
      preload: path.join(__dirname, "download-preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  win.setMenuBarVisibility(false);
  win.loadFile(path.join(__dirname, "download-progress.html"));
  return win;
}

function downloadMissingModels(missing) {
  return new Promise((resolve, reject) => {
    const win = openDownloadWindow();
    let settled = false;

    function cleanupListeners() {
      ipcMain.removeListener("download:retry", onRetry);
      ipcMain.removeListener("download:skip", onSkip);
    }

    function attempt() {
      ensureModelsDownloaded(missing, {
        ollamaExe: findOllama(),
        ollamaModelsDir: serviceEnv().OLLAMA_MODELS,
        spawnFn: spawn,
        onModelStart: (model) => appendLog("ollama", `Downloading model: ${model}`),
        onProgress: (model, status, percent) => {
          if (!win.isDestroyed()) {
            win.webContents.send("download:progress", { model, status, percent });
          }
        },
        onModelDone: (model) => appendLog("ollama", `Finished downloading: ${model}`),
      })
        .then(() => {
          if (settled) return;
          settled = true;
          cleanupListeners();
          if (!win.isDestroyed()) {
            win.close();
          }
          resolve();
        })
        .catch((error) => {
          appendLog("ollama", `Model download failed: ${error.message}`);
          if (!win.isDestroyed()) {
            win.webContents.send("download:error", { model: "", message: error.message });
          }
          // Wait for the user to click Retry or Skip; do not resolve/reject yet.
        });
    }

    function onRetry() {
      attempt();
    }

    function onSkip() {
      if (settled) return;
      settled = true;
      cleanupListeners();
      if (!win.isDestroyed()) {
        win.close();
      }
      resolve();
    }

    ipcMain.on("download:retry", onRetry);
    ipcMain.on("download:skip", onSkip);

    win.on("closed", () => {
      if (!settled) {
        settled = true;
        cleanupListeners();
        resolve();
      }
    });

    attempt();
  });
}
```

`downloadMissingModels` always resolves (never rejects) — a permanently-skipped or window-closed download is not a startup failure, it's the documented degraded mode. `attempt()` is re-callable so "Retry" re-runs `ensureModelsDownloaded` over the full `missing` list again from the start (re-pulling an already-fully-downloaded model is a fast no-op verification for `ollama pull`, so this is simpler than tracking partial completion across retries and has no visible downside).

- [ ] **Step 4: Call it from `verifyRequiredModels()`**

Change `verifyRequiredModels()` (currently):

```javascript
async function verifyRequiredModels() {
  const tags = await fetchJson(`${OLLAMA_URL}/api/tags`, 10000);
  const installed = new Set((tags.models || []).map((model) => model.name));
  const missing = requiredModels().filter((model) => !installed.has(model));
  if (missing.length) {
    const message = [
      "Ollama is running, but required local models are missing.",
      `Missing: ${missing.join(", ")}`,
      "",
      "Install them once with:",
      ...missing.map((model) => `ollama pull ${model}`),
      "",
      "The app will still open, but agent workflows will stay blocked until models are installed.",
    ].join("\n");
    if (REQUIRE_MODELS_ON_START) {
      throw new Error(message);
    }
    appendLog("ollama", message);
    return false;
  }
  appendLog("ollama", `Required models are installed: ${requiredModels().join(", ")}.`);
  return true;
}
```

to:

```javascript
async function verifyRequiredModels() {
  const tags = await fetchJson(`${OLLAMA_URL}/api/tags`, 10000);
  const installed = new Set((tags.models || []).map((model) => model.name));
  const missing = requiredModels().filter((model) => !installed.has(model));
  if (missing.length) {
    if (AUTO_DOWNLOAD_MODELS) {
      appendLog("ollama", `Missing models detected, starting first-launch download: ${missing.join(", ")}.`);
      await downloadMissingModels(missing);
      const recheckTags = await fetchJson(`${OLLAMA_URL}/api/tags`, 10000);
      const recheckInstalled = new Set((recheckTags.models || []).map((model) => model.name));
      const stillMissing = requiredModels().filter((model) => !recheckInstalled.has(model));
      if (stillMissing.length) {
        appendLog("ollama", `Continuing without models: ${stillMissing.join(", ")} still missing.`);
        return false;
      }
      appendLog("ollama", `Required models are installed: ${requiredModels().join(", ")}.`);
      return true;
    }
    const message = [
      "Ollama is running, but required local models are missing.",
      `Missing: ${missing.join(", ")}`,
      "",
      "Install them once with:",
      ...missing.map((model) => `ollama pull ${model}`),
      "",
      "The app will still open, but agent workflows will stay blocked until models are installed.",
    ].join("\n");
    if (REQUIRE_MODELS_ON_START) {
      throw new Error(message);
    }
    appendLog("ollama", message);
    return false;
  }
  appendLog("ollama", `Required models are installed: ${requiredModels().join(", ")}.`);
  return true;
}
```

This performs exactly one extra `/api/tags` re-check after `downloadMissingModels` resolves, regardless of whether the user retried, downloaded successfully, or clicked "Continue without models" — no recursion, no loop risk. If models are still missing after the download attempt (the skip path), it falls through to the same `return false` outcome as today's degraded mode, just without the "install with ollama pull" log message (the download attempt already explained what happened via `appendLog` calls inside `downloadMissingModels`).

- [ ] **Step 5: Verify the whole file has no syntax errors**

Run: `npm run check:js`
Expected: passes with no output (exit code 0).

- [ ] **Step 6: Manual end-to-end verification**

This step cannot be automated (no Ollama/Electron test harness exists in this repo). Run manually:

1. Ensure at least one required model (from `requiredModels()`) is NOT installed: `ollama rm qwen2.5:3b` (or whichever model you have) if needed, or point `OLLAMA_MODELS` at an empty temp directory via `.env`.
2. Run `npm run desktop:dev` (starts Electron in dev mode against local source, per the existing `desktop:dev` script).
3. Confirm the download progress window appears, shows the model name and an advancing progress bar, and the main app window opens automatically once the download finishes.
4. Relaunch (`npm run desktop:dev` again) — confirm the download window does NOT appear this time (models already present) and startup proceeds directly to the main window.
5. Repeat step 1, then disconnect network before launching, launch, and confirm the progress window shows the "Retry"/"Continue without models" buttons on failure; click "Continue without models" and confirm the main window opens in the existing degraded state (check `/api/runtime/health`'s `model_preflight.ok` is `false` there, matching today's pre-existing behavior for missing models).
6. Set `WACKO_AUTO_DOWNLOAD_MODELS=false` in `.env`, repeat step 1, launch, and confirm NO download window ever appears — only the existing log-only behavior (check `%APPDATA%\wacko-inc-os\logs\startup.log` for the "Ollama is running, but required local models are missing." message, unchanged from before this plan).

Record the outcome of each of these 6 checks in your task report — this task cannot be marked complete without them, since it is this plan's only end-to-end proof the feature works.

- [ ] **Step 7: Commit**

```bash
git add desktop/electron-main.js
git commit -m "feat: auto-download missing Ollama models on first desktop launch"
```

---

### Task 5: README documentation

**Files:**
- Modify: `README.md`

**Interfaces:** None — documentation only.

- [ ] **Step 1: Add an "Online installer" section**

In `README.md`, find the existing "Build a smaller online installer" paragraph (currently reads: "The thin installer excludes `vendor/ollama-models`, which keeps the installer much smaller. After installation, pull the required models on the target PC. In development, run: `.\scripts\install-ollama-models.ps1 -Fast`..."). Replace that paragraph and the two that follow it (ending at "...This mode needs an internet connection during setup/first run.") with:

```markdown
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
```

- [ ] **Step 2: Verify the resulting README section reads correctly**

Open `README.md` and read the "Build a smaller online installer" section (and the paragraphs immediately after it) end to end — confirm there's no leftover duplicate content from the text you replaced, and that the surrounding sections ("Build an unpacked desktop package" above, and whatever follows) still flow correctly with no orphaned headings or broken cross-references.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: document the online installer's automatic first-launch model download"
```

---
