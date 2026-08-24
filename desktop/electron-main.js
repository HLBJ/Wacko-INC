const { app, BrowserWindow, dialog, ipcMain } = require("electron");
const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");
const http = require("http");
const { ensureModelsDownloaded } = require("./model-downloader");

const ROOT = path.resolve(__dirname, "..");
const APP_ICON = path.join(__dirname, "assets", "icon.png");

app.setPath("userData", path.join(app.getPath("appData"), "wacko-inc-os"));

function loadEnvFile() {
  const envPath = path.join(ROOT, ".env");
  if (!fs.existsSync(envPath)) {
    return;
  }
  const lines = fs.readFileSync(envPath, "utf8").split(/\r?\n/);
  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#") || !trimmed.includes("=")) {
      continue;
    }
    const index = trimmed.indexOf("=");
    const key = trimmed.slice(0, index).trim();
    const value = trimmed.slice(index + 1).trim().replace(/^["']|["']$/g, "");
    if (key && process.env[key] === undefined) {
      process.env[key] = value;
    }
  }
}

loadEnvFile();

const PORT = Number(process.env.WACKO_PORT || 8199);
const HOST = process.env.WACKO_HOST || "127.0.0.1";
const URL = `http://${HOST}:${PORT}/`;
const OLLAMA_HOST = process.env.OLLAMA_HOST || "127.0.0.1:11434";
const OLLAMA_URL = (process.env.OLLAMA_BASE_URL || `http://${OLLAMA_HOST}`).replace(/\/$/, "");
const START_OLLAMA = process.env.WACKO_START_OLLAMA !== "false";
const KEEP_SERVICES_RUNNING = process.env.WACKO_KEEP_SERVICES_RUNNING === "true";
const REQUIRE_MODELS_ON_START = process.env.WACKO_REQUIRE_MODELS_ON_START === "true";
const AUTO_DOWNLOAD_MODELS = process.env.WACKO_AUTO_DOWNLOAD_MODELS !== "false";

let mainWindow = null;
let ollamaProcess = null;
let backendProcess = null;
let startupLogs = [];

function appendLog(service, message) {
  const text = `[${service}] ${message}`;
  startupLogs.push(text);
  if (startupLogs.length > 80) {
    startupLogs = startupLogs.slice(-80);
  }
  console.log(text);
  if (app.isReady()) {
    try {
      const logDir = path.join(app.getPath("userData"), "logs");
      fs.mkdirSync(logDir, { recursive: true });
      fs.appendFileSync(path.join(logDir, "startup.log"), `${new Date().toISOString()} ${text}\n`, "utf8");
    } catch {
      // Startup logging is best effort; service startup should not fail because logging failed.
    }
  }
}

function commandExists(command) {
  const checker = process.platform === "win32" ? "where" : "which";
  const result = spawnSync(checker, [command], { encoding: "utf8" });
  return result.status === 0;
}

function candidatePythonPaths() {
  const candidates = [
    process.env.WACKO_PYTHON_PATH,
    path.join(process.resourcesPath || ROOT, "runtime", "python", "python.exe"),
    path.join(ROOT, "runtime", "python", "python.exe"),
    path.join(process.env.USERPROFILE || "", ".cache", "codex-runtimes", "codex-primary-runtime", "dependencies", "python", "python.exe"),
  ].filter(Boolean);

  if (commandExists("python")) {
    candidates.push("python");
  }
  return candidates;
}

function findPython() {
  const python = candidatePythonPaths().find((candidate) => candidate === "python" || fs.existsSync(candidate));
  if (!python) {
    throw new Error(
      "Python runtime was not found. Set WACKO_PYTHON_PATH or package runtime/python/python.exe with the app."
    );
  }
  return python;
}

function candidateOllamaPaths() {
  const executable = process.platform === "win32" ? "ollama.exe" : "ollama";
  const candidates = [
    process.env.OLLAMA_EXE,
    path.join(process.resourcesPath || ROOT, "vendor", "ollama", executable),
    path.join(ROOT, "vendor", "ollama", executable),
  ].filter(Boolean);

  if (commandExists("ollama")) {
    candidates.push("ollama");
  }
  return candidates;
}

function findOllama() {
  return candidateOllamaPaths().find((candidate) => candidate === "ollama" || fs.existsSync(candidate));
}

function requiredModels() {
  return Array.from(new Set([
    process.env.OLLAMA_MANAGER_MODEL || process.env.OLLAMA_DEFAULT_MODEL || "qwen2.5:3b",
    process.env.OLLAMA_REVIEWER_MODEL || process.env.OLLAMA_DEFAULT_MODEL || "qwen2.5:3b",
    process.env.OLLAMA_DEVELOPER_MODEL || process.env.OLLAMA_DEFAULT_MODEL || "qwen2.5-coder:3b",
    process.env.OLLAMA_SECURITY_MODEL || process.env.OLLAMA_DEFAULT_MODEL || "qwen2.5-coder:3b",
    process.env.OLLAMA_TESTING_MODEL || process.env.OLLAMA_DEFAULT_MODEL || "qwen2.5-coder:3b",
  ]));
}

function fetchJson(url, timeoutMs = 10000) {
  return new Promise((resolve, reject) => {
    const request = http.get(url, (response) => {
      let body = "";
      response.setEncoding("utf8");
      response.on("data", (chunk) => {
        body += chunk;
      });
      response.on("end", () => {
        if (response.statusCode < 200 || response.statusCode >= 300) {
          reject(new Error(`${url} returned HTTP ${response.statusCode}: ${body.slice(0, 500)}`));
          return;
        }
        try {
          resolve(JSON.parse(body));
        } catch (error) {
          reject(new Error(`${url} returned invalid JSON: ${error.message}`));
        }
      });
    });
    request.on("error", reject);
    request.setTimeout(timeoutMs, () => {
      request.destroy(new Error(`Timed out reading ${url}`));
    });
  });
}

function waitForServer(url, timeoutMs = 30000) {
  const started = Date.now();
  return new Promise((resolve, reject) => {
    const attempt = () => {
      const request = http.get(url, (response) => {
        response.resume();
        resolve();
      });
      request.on("error", () => {
        if (Date.now() - started > timeoutMs) {
          reject(new Error(`Timed out waiting for ${url}`));
          return;
        }
        setTimeout(attempt, 500);
      });
      request.setTimeout(1000, () => {
        request.destroy();
      });
    };
    attempt();
  });
}

async function isServerReady(url) {
  try {
    await waitForServer(url, 1000);
    return true;
  } catch {
    return false;
  }
}

function serviceEnv() {
  const dataDir = process.env.WACKO_DATA_DIR || path.join(app.getPath("userData"), "data");
  const modelsDir = process.env.OLLAMA_MODELS || path.join(app.getPath("userData"), "ollama-models");
  fs.mkdirSync(dataDir, { recursive: true });
  fs.mkdirSync(modelsDir, { recursive: true });
  return {
    ...process.env,
    OLLAMA_HOST,
    OLLAMA_MODELS: modelsDir,
    OLLAMA_BASE_URL: OLLAMA_URL,
    WACKO_APP_ROOT: ROOT,
    WACKO_DATA_DIR: dataDir,
    WACKO_DESKTOP_MODE: "true",
    DATABASE_URL: process.env.DATABASE_URL || `sqlite:///${path.join(dataDir, "aicompany.db").replace(/\\/g, "/")}`,
  };
}

function seedBundledModels() {
  if (process.env.OLLAMA_MODELS) {
    return;
  }
  const source = path.join(process.resourcesPath || ROOT, "vendor", "ollama-models");
  const destination = path.join(app.getPath("userData"), "ollama-models");
  if (!fs.existsSync(source) || fs.existsSync(path.join(destination, "manifests"))) {
    return;
  }
  appendLog("ollama", `Seeding bundled model store from ${source}.`);
  fs.cpSync(source, destination, { recursive: true, force: false, errorOnExist: false });
}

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

function openDownloadWindow(onReady) {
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
  win.webContents.once("did-finish-load", () => {
    onReady();
  });
  win.loadFile(path.join(__dirname, "download-progress.html"));
  return win;
}

function downloadMissingModels(missing) {
  return new Promise((resolve, reject) => {
    let settled = false;
    let win = null;

    function cleanupListeners() {
      ipcMain.removeListener("download:retry", onRetry);
      ipcMain.removeListener("download:skip", onSkip);
    }

    function attempt() {
      ensureModelsDownloaded(missing, {
        ollamaBaseUrl: OLLAMA_URL,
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
            win.webContents.send("download:error", { model: error.model || "", message: error.message });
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

    win = openDownloadWindow(() => {
      attempt();
    });

    win.on("closed", () => {
      if (!settled) {
        settled = true;
        cleanupListeners();
        resolve();
      }
    });
  });
}

async function startOllama() {
  if (!START_OLLAMA) {
    appendLog("ollama", "Skipped by WACKO_START_OLLAMA=false.");
    return;
  }
  seedBundledModels();
  if (await isServerReady(`${OLLAMA_URL}/api/tags`)) {
    appendLog("ollama", `Already running at ${OLLAMA_URL}.`);
    await verifyRequiredModels();
    return;
  }

  const ollama = findOllama();
  if (!ollama) {
    throw new Error(
      "Ollama executable was not found. Install Ollama, set OLLAMA_EXE, or package vendor/ollama/ollama.exe with the app."
    );
  }

  appendLog("ollama", `Starting ${ollama} serve.`);
  ollamaProcess = spawn(ollama, ["serve"], {
    cwd: ROOT,
    windowsHide: true,
    env: serviceEnv(),
  });
  ollamaProcess.stdout.on("data", (data) => appendLog("ollama", data.toString().trim()));
  ollamaProcess.stderr.on("data", (data) => appendLog("ollama", data.toString().trim()));
  ollamaProcess.on("exit", (code) => {
    appendLog("ollama", `Exited with code ${code}.`);
    ollamaProcess = null;
  });

  await waitForServer(`${OLLAMA_URL}/api/tags`, 45000);
  await verifyRequiredModels();
}

async function backendHealth() {
  try {
    const health = await fetchJson(`${URL}api/health`, 1500);
    return health && health.product === "Wacko Inc OS" ? health : null;
  } catch {
    return null;
  }
}

async function assertBackendPortIsUsable() {
  const health = await backendHealth();
  if (health) {
    appendLog("api", `Existing Wacko Inc OS backend detected at ${URL}. Reusing it.`);
    return "reuse";
  }
  if (await isServerReady(URL)) {
    throw new Error(
      `Port ${PORT} on ${HOST} is already in use by another service. Close that process or set WACKO_PORT to a free port.`
    );
  }
  return "start";
}

async function startBackend() {
  if (backendProcess) {
    return;
  }

  const action = await assertBackendPortIsUsable();
  if (action === "reuse") {
    return;
  }

  const python = findPython();
  appendLog("api", `Starting FastAPI with ${python} at ${URL}.`);
  backendProcess = spawn(
    python,
    ["-m", "uvicorn", "api.main:app", "--host", HOST, "--port", String(PORT)],
    {
      cwd: ROOT,
      windowsHide: true,
      env: serviceEnv(),
    }
  );
  backendProcess.stdout.on("data", (data) => appendLog("api", data.toString().trim()));
  backendProcess.stderr.on("data", (data) => appendLog("api", data.toString().trim()));

  backendProcess.on("exit", (code) => {
    appendLog("api", `Exited with code ${code}.`);
    backendProcess = null;
  });
}

function stopProcess(child, service) {
  if (!child || child.killed) {
    return;
  }
  try {
    if (process.platform === "win32" && child.pid) {
      spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true });
    } else {
      child.kill("SIGTERM");
    }
    appendLog(service, "Stop requested.");
  } catch {
    appendLog(service, "Stop request failed.");
  }
}

function stopServices() {
  if (KEEP_SERVICES_RUNNING) {
    appendLog("supervisor", "Leaving services running in background.");
    return;
  }
  stopProcess(backendProcess, "api");
  stopProcess(ollamaProcess, "ollama");
}

async function startServices() {
  try {
    await startOllama();
    await startBackend();
    await waitForServer(URL, 45000);
    const health = await backendHealth();
    if (!health) {
      throw new Error(`Backend started on ${URL}, but /api/health did not identify Wacko Inc OS.`);
    }
  } catch (error) {
    const cause = [error.message, "", "Recent startup logs:", ...startupLogs.slice(-20)].join("\n");
    throw new Error(cause);
  }
}

async function createWindow() {
  try {
    await startServices();
  } catch (error) {
    dialog.showErrorBox("Wacko Inc OS startup failed", error.message);
    app.quit();
    return;
  }

  mainWindow = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 1040,
    minHeight: 720,
    title: "Wacko Inc OS",
    icon: APP_ICON,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  await mainWindow.loadURL(URL);
}

app.whenReady().then(createWindow);

app.on("window-all-closed", () => {
  if (!mainWindow) {
    return;
  }
  stopServices();
  if (process.platform !== "darwin") {
    app.quit();
  }
});

app.on("before-quit", () => {
  stopServices();
});
