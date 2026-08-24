<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import {
  Activity,
  BriefcaseBusiness,
  CheckCircle2,
  ClipboardList,
  Database,
  Gauge,
  GraduationCap,
  LayoutDashboard,
  LifeBuoy,
  Palette,
  Play,
  RefreshCw,
  Settings,
  ShieldCheck,
  Sparkles,
  TerminalSquare,
  Users,
  Workflow,
} from "@lucide/vue";

const defaultTheme = {
  mode: "light",
  accent: "#0d9488",
  page: "#f4f7f7",
  surface: "#ffffff",
  ink: "#182124",
  radius: 8,
  density: "comfortable",
};

const themeColorFields = [
  { key: "accent", label: "Accent" },
  { key: "page", label: "Page" },
  { key: "surface", label: "Surface" },
  { key: "ink", label: "Text" },
];

const navItems = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "runtime", label: "Runtime", icon: Activity },
  { id: "manager", label: "Manager", icon: Sparkles },
  { id: "projects", label: "Projects", icon: BriefcaseBusiness },
  { id: "command", label: "Command", icon: Workflow },
  { id: "files", label: "Files", icon: ClipboardList },
  { id: "tasks", label: "Tasks", icon: ClipboardList },
  { id: "approvals", label: "Approvals", icon: CheckCircle2 },
  { id: "operations", label: "Operations", icon: Database },
  { id: "knowledge", label: "Knowledge", icon: LifeBuoy },
  { id: "quality", label: "Quality", icon: ShieldCheck },
  { id: "jobs", label: "Jobs", icon: TerminalSquare },
  { id: "support", label: "Support", icon: LifeBuoy },
  { id: "agents", label: "Agents", icon: Users },
  { id: "coach", label: "Coach", icon: GraduationCap },
  { id: "settings", label: "Settings", icon: Settings },
  { id: "theme", label: "Theme", icon: Palette },
];

const state = reactive({
  view: localStorage.getItem("wacko:view") || "overview",
  loading: true,
  refreshing: false,
  error: "",
  toast: "",
  runtime: null,
  runtimeLogs: null,
  smoke: null,
  projects: [],
  tasks: [],
  runs: [],
  jobs: [],
  jobEvents: [],
  selectedJobId: "",
  agents: {},
  approvals: [],
  opportunities: [],
  financeEntries: [],
  financeSummary: null,
  metricEntries: [],
  metricSummary: null,
  emails: [],
  backups: [],
  digest: null,
  knowledgeArticles: [],
  knowledgeResults: [],
  buildRuns: [],
  supportTickets: [],
  settings: {},
  templates: {},
  coachProposals: [],
  coachTrigger: { targetRole: "", triggering: false },
  commandProjectId: null,
  manageProjectId: null,
  commandOverview: null,
  fileBrowser: null,
  selectedFile: null,
  fileFilter: "",
  fileDraft: "",
  fileDirty: false,
  updateInstructions: "",
  updateAutoStart: true,
  approvalReview: null,
  approvalNotes: "",
  approvalBusy: null,
  approvalFileFilter: "",
  approvalCollapsedFiles: [],
  approvalCommentDrafts: {},
  approvalCommentBusy: null,
  qualityReview: null,
  completenessReview: null,
  securityReview: null,
  releasePacket: null,
  theme: loadTheme(),
  goal: {
    text: "",
    output_dir: "",
    stack: "auto",
    auto_start: true,
    submitting: false,
  },
  taskForm: {
    project_id: "",
    title: "",
    assigned_agent: "backend",
    priority: "MEDIUM",
    description: "",
    acceptance_criteria: "",
    requires_approval: true,
  },
  supportForm: {
    project_id: "",
    sender_email: "",
    subject: "",
    body: "",
  },
  opportunityForm: {
    title: "",
    problem: "",
    target_customer: "",
    proposed_solution: "",
  },
  financeForm: {
    entry_type: "REVENUE",
    category: "",
    description: "",
    amount: 0,
    currency: "ZAR",
  },
  metricForm: {
    metric_name: "",
    metric_value: 1,
    unit: "count",
    source: "manual",
    notes: "",
  },
  emailForm: {
    to_email: "",
    subject: "",
    body: "",
  },
  knowledgeForm: {
    project_id: "",
    title: "",
    body: "",
    tags: "",
  },
  knowledgeQuery: "",
  projectEditor: {
    name: "",
    description: "",
    project_path: "",
    status: "ACTIVE",
  },
  deleteProjectConfirm: "",
  restoreBackupPath: "",
  restoreBackupConfirm: "",
  clearDatabaseConfirm: "",
});

const activeView = computed(() => navItems.find((item) => item.id === state.view) || navItems[0]);
const projectOptions = computed(() => state.projects.map((project) => ({ id: project.id, name: project.name })));
const selectedProject = computed(() => state.projects.find((project) => project.id === Number(state.commandProjectId)));
const managedProject = computed(() => state.projects.find((project) => project.id === Number(state.manageProjectId)));
const filteredProjectFiles = computed(() => {
  const files = state.fileBrowser?.files || [];
  const query = state.fileFilter.trim().toLowerCase();
  if (!query) return files;
  return files.filter((file) => file.path.toLowerCase().includes(query));
});
const latestRunByTask = computed(() => {
  const lookup = {};
  for (const run of state.runs) {
    if (!lookup[run.task_id]) lookup[run.task_id] = run;
  }
  return lookup;
});
const taskCounts = computed(() => countBy(state.tasks, "status"));
const activeJobs = computed(() => state.jobs.filter((job) => ["PENDING", "RUNNING"].includes(job.status)));
const selectedJob = computed(() => state.jobs.find((job) => job.id === Number(state.selectedJobId)) || null);
const visibleJobEvents = computed(() => {
  const selectedJobId = Number(state.selectedJobId || 0);
  if (selectedJobId) {
    return state.jobEvents.filter((event) => Number(event.job_id) === selectedJobId);
  }
  const projectId = Number(state.commandProjectId || 0);
  if (projectId) {
    return state.jobEvents.filter((event) => Number(event.project_id) === projectId);
  }
  return state.jobEvents;
});
const pendingApprovals = computed(() => state.approvals.filter((approval) => approval.status === "PENDING" && (approval.assigned_reviewer || "ceo") === "ceo"));
const decidedApprovals = computed(() => state.approvals.filter((approval) => approval.status !== "PENDING" && (approval.assigned_reviewer || "ceo") === "ceo"));
const internalApprovals = computed(() => state.approvals.filter((approval) => (approval.assigned_reviewer || "ceo") !== "ceo"));
const latestBuild = computed(() => state.buildRuns[0] || null);
const runtimeOk = computed(() => Boolean(state.runtime?.ok));
const approvalDiffSections = computed(() => parseUnifiedDiff(state.approvalReview?.diff?.preview || ""));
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
const ORG_LEVEL_DESCRIPTIONS = {
  CEO: "Approves strategy, plans, major scope, release, and business decisions.",
  "Manager Agent": "Owns market direction, sprint planning, delegation, readiness, and company reporting.",
  "Senior Fullstack Engineer": "Approves specialist engineering work before it reaches Manager review.",
};
const ORG_LEVEL_ORDER = ["CEO", "Manager Agent", "Senior Fullstack Engineer"];
const coachableAgents = computed(() =>
  Object.entries(state.agents || {}).filter(([key]) => !["coach", "manager"].includes(key))
);
const agentHierarchy = computed(() => {
  const groups = {};
  for (const agent of Object.values(state.agents || {})) {
    const reportsTo = agent.reports_to;
    if (!groups[reportsTo]) groups[reportsTo] = [];
    groups[reportsTo].push(`${agent.title || agent.name}, ${agentYears(agent)}+ years`);
  }
  return ORG_LEVEL_ORDER
    .filter((label) => groups[label])
    .map((label) => ({
      label,
      description: ORG_LEVEL_DESCRIPTIONS[label] || "",
      agents: groups[label],
    }));
});

function loadTheme() {
  try {
    return { ...defaultTheme, ...JSON.parse(localStorage.getItem("wacko:theme") || "{}") };
  } catch {
    return { ...defaultTheme };
  }
}

function applyTheme() {
  const theme = state.theme;
  const dark = theme.mode === "dark";
  const root = document.documentElement;
  root.style.setProperty("--accent", theme.accent);
  root.style.setProperty("--page", dark ? "#101416" : theme.page);
  root.style.setProperty("--surface", dark ? "#182024" : theme.surface);
  root.style.setProperty("--surface-2", dark ? "#202a2f" : "#f8fbfc");
  root.style.setProperty("--ink", dark ? "#f3f7f8" : theme.ink);
  root.style.setProperty("--muted", dark ? "#a9b8be" : "#5e6b73");
  root.style.setProperty("--line", dark ? "#2f3c42" : "#d7dee2");
  root.style.setProperty("--radius", `${theme.radius}px`);
  root.style.setProperty("--control-height", theme.density === "compact" ? "34px" : "40px");
  root.dataset.theme = theme.mode;
  localStorage.setItem("wacko:theme", JSON.stringify(theme));
}

watch(() => state.theme, applyTheme, { deep: true });
watch(() => state.view, (view) => localStorage.setItem("wacko:view", view));

function countBy(items, field) {
  return items.reduce((counts, item) => {
    const key = item[field] || "UNKNOWN";
    counts[key] = (counts[key] || 0) + 1;
    return counts;
  }, {});
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const text = await response.text();
    try {
      const payload = JSON.parse(text);
      throw new Error(payload.detail?.message || payload.detail || text || response.statusText);
    } catch (error) {
      if (error instanceof SyntaxError) {
        throw new Error(text || response.statusText);
      }
      throw error;
    }
  }
  return response.json();
}

async function refresh() {
  state.refreshing = true;
  try {
    const [
      runtime,
      projects,
      tasks,
      runs,
      jobs,
      jobEvents,
      agents,
      approvals,
      opportunities,
      financeEntries,
      financeSummary,
      metricEntries,
      metricSummary,
      emails,
      backups,
      digest,
      knowledgeArticles,
      buildRuns,
      supportTickets,
      settings,
      templates,
      coachProposals,
    ] = await Promise.all([
      api("/api/runtime/health"),
      api("/api/projects"),
      api("/api/tasks"),
      api("/api/runs"),
      api("/api/jobs"),
      api("/api/job-events"),
      api("/api/agents"),
      api("/api/approvals"),
      api("/api/opportunities"),
      api("/api/finance/entries"),
      api("/api/finance/summary"),
      api("/api/metrics/entries"),
      api("/api/metrics/summary"),
      api("/api/email/outbox"),
      api("/api/backups"),
      api("/api/company/digest"),
      api("/api/knowledge-articles"),
      api("/api/build-runs"),
      api("/api/support-tickets"),
      api("/api/settings"),
      api("/api/templates"),
      api("/api/coach/proposals"),
    ]);
    Object.assign(state, {
      runtime,
      projects,
      tasks,
      runs,
      jobs,
      jobEvents,
      agents,
      approvals,
      opportunities,
      financeEntries,
      financeSummary,
      metricEntries,
      metricSummary,
      emails,
      backups,
      digest,
      knowledgeArticles,
      buildRuns,
      supportTickets,
      settings,
      templates,
      coachProposals,
    });
    if (!state.commandProjectId && projects.length) {
      state.commandProjectId = projects[0].id;
    }
    if (!state.manageProjectId && projects.length) {
      selectProjectForManagement(projects[0], false);
    }
    if (state.commandProjectId) {
      await loadProjectOverview(false);
    }
  } catch (error) {
    state.error = error.message;
  } finally {
    state.loading = false;
    state.refreshing = false;
  }
}

async function loadProjectOverview(showToast = true) {
  if (!state.commandProjectId) return;
  const projectId = Number(state.commandProjectId);
  if (state.releasePacket?.project_id && Number(state.releasePacket.project_id) !== projectId) {
    state.releasePacket = null;
  }
  state.commandOverview = await api(`/api/projects/${state.commandProjectId}/overview`);
  if (showToast) showMessage("Project overview refreshed.");
}

async function loadProjectFiles(showToast = true) {
  if (!state.commandProjectId) return;
  state.fileBrowser = await api(`/api/projects/${state.commandProjectId}/files`);
  if (showToast) showMessage("Project files refreshed.");
}

async function openProjectFile(file) {
  if (!state.commandProjectId || !file?.readable) return;
  state.selectedFile = await api(`/api/projects/${state.commandProjectId}/files/content?path=${encodeURIComponent(file.path)}`);
  state.fileDraft = state.selectedFile.content || "";
  state.fileDirty = false;
}

async function saveProjectFile() {
  if (!state.commandProjectId || !state.selectedFile) return;
  state.selectedFile = await api(`/api/projects/${state.commandProjectId}/files/content`, {
    method: "PUT",
    body: JSON.stringify({ path: state.selectedFile.path, content: state.fileDraft }),
  });
  state.fileDirty = false;
  showMessage(`Saved ${state.selectedFile.path}.`);
  await loadProjectFiles(false);
}

function selectProjectForManagement(project, switchView = true) {
  if (!project) return;
  state.manageProjectId = project.id;
  state.projectEditor = {
    name: project.name || "",
    description: project.description || "",
    project_path: project.project_path || "",
    status: project.status || "ACTIVE",
  };
  state.deleteProjectConfirm = "";
  if (switchView) setView("projects");
}

async function saveManagedProject() {
  if (!state.manageProjectId || !state.projectEditor.name.trim()) return;
  const project = await api(`/api/projects/${state.manageProjectId}`, {
    method: "PATCH",
    body: JSON.stringify({
      name: state.projectEditor.name.trim(),
      description: state.projectEditor.description,
      project_path: state.projectEditor.project_path,
      status: state.projectEditor.status || "ACTIVE",
    }),
  });
  showMessage(`Project updated: ${project.name}.`);
  await refresh();
  selectProjectForManagement(project, false);
}

async function deleteManagedProject() {
  if (!state.manageProjectId || state.deleteProjectConfirm !== "DELETE") return;
  const deletedId = Number(state.manageProjectId);
  await api(`/api/projects/${deletedId}?confirm=DELETE`, { method: "DELETE" });
  state.deleteProjectConfirm = "";
  state.manageProjectId = null;
  if (Number(state.commandProjectId) === deletedId) {
    state.commandProjectId = null;
    state.commandOverview = null;
    state.fileBrowser = null;
    state.selectedFile = null;
    state.fileDraft = "";
    state.fileDirty = false;
  }
  showMessage("Project deleted from Wacko.");
  await refresh();
}

async function submitProjectUpdate() {
  if (!selectedProject.value?.project_path || !state.updateInstructions.trim()) return;
  const result = await api("/api/project-updates", {
    method: "POST",
    body: JSON.stringify({
      project_path: selectedProject.value.project_path,
      instructions: state.updateInstructions,
      auto_start: state.updateAutoStart,
    }),
  });
  state.updateInstructions = "";
  showMessage(result.job_id ? `Project update started as job #${result.job_id}.` : "Project update planned.");
  await refresh();
  state.view = "jobs";
}

async function runSmokeTest() {
  state.smoke = await api("/api/runtime/smoke-test", { method: "POST" });
  state.runtime = state.smoke.health;
  showMessage(state.smoke.ok ? "Local system test passed." : "Local system test found issues.");
}

async function loadRuntimeLogs() {
  state.runtimeLogs = await api("/api/runtime/logs");
  showMessage(state.runtimeLogs.exists ? "Startup logs loaded." : "No startup log found yet.");
}

async function submitGoal() {
  if (!state.goal.text.trim() || state.goal.submitting) return;
  state.goal.submitting = true;
  state.error = "";
  try {
    const result = await api("/api/goals", {
      method: "POST",
      body: JSON.stringify({
        goal: state.goal.text,
        auto_start: state.goal.auto_start,
        output_dir: state.goal.output_dir || null,
        stack: state.goal.stack || "auto",
      }),
    });
    state.goal.text = "";
    state.goal.output_dir = "";
    showMessage(`Project created: ${result.project?.name || "new project"}.`);
    await refresh();
    state.view = "command";
  } catch (error) {
    state.error = error.message;
  } finally {
    state.goal.submitting = false;
  }
}

async function triggerCoachReview() {
  if (state.coachTrigger.triggering) return;
  state.coachTrigger.triggering = true;
  state.error = "";
  try {
    const params = state.coachTrigger.targetRole ? `?target_role=${encodeURIComponent(state.coachTrigger.targetRole)}` : "";
    const result = await api(`/api/admin/coach/review${params}`, { method: "POST" });
    showMessage(`Coach review job #${result.job_id} enqueued.`);
    await refresh();
  } catch (error) {
    state.error = error.message;
  } finally {
    state.coachTrigger.triggering = false;
  }
}

async function suggestStack() {
  if (!state.goal.text.trim()) return;
  const result = await api("/api/stacks/suggest", {
    method: "POST",
    body: JSON.stringify({ goal: state.goal.text }),
  });
  state.goal.stack = result.suggested_stack;
}

async function runWorkflow(workflow) {
  if (!state.commandProjectId) return;
  const result = await api(`/api/projects/${state.commandProjectId}/workflow`, {
    method: "POST",
    body: JSON.stringify({
      workflow,
      max_fix_attempts: Number(state.settings.max_fix_attempts || 3),
      max_cycles: Number(state.settings.max_autopilot_cycles || 8),
      overwrite_architecture: workflow === "refresh_architecture" || workflow === "refresh_blueprint",
    }),
  });
  if (workflow === "health_check") {
    state.qualityReview = result.quality;
    state.completenessReview = result.completeness;
    state.securityReview = result.security;
    state.view = "quality";
  }
  if (workflow === "release_check") {
    state.releasePacket = result;
  }
  showMessage(result.job_id ? `Started ${workflow.replaceAll("_", " ")} as job #${result.job_id}.` : `${workflow.replaceAll("_", " ")} completed.`);
  await refresh();
}

async function openProjectCommand(projectId) {
  if (!projectId) return;
  state.commandProjectId = projectId;
  state.selectedJobId = "";
  state.view = "command";
  await loadProjectOverview(false);
}

async function runPortfolioStep(step) {
  if (!step?.project_id || !step?.workflow || !step.can_run) return;
  state.commandProjectId = step.project_id;
  state.selectedJobId = "";
  await runWorkflow(step.workflow);
}

async function loadCeoReport() {
  if (!state.commandProjectId) return;
  state.releasePacket = await api(`/api/projects/${state.commandProjectId}/ceo-report`);
  showMessage(`CEO report loaded: ${state.releasePacket.decision || (state.releasePacket.ready ? "READY" : "BLOCKED")}.`);
}

async function saveCeoReport() {
  if (!state.commandProjectId) return;
  state.releasePacket = await api(`/api/projects/${state.commandProjectId}/ceo-report/save`, { method: "POST" });
  showMessage(`CEO packet saved: ${state.releasePacket.latest_path || state.releasePacket.saved_path || "latest report"}.`);
}

async function runProjectBuild() {
  if (!state.commandProjectId) return;
  const result = await api(`/api/projects/${state.commandProjectId}/build`, {
    method: "POST",
    body: JSON.stringify({ auto_fix: true, max_fix_attempts: Number(state.settings.max_fix_attempts || 3) }),
  });
  showMessage(`Build job #${result.job_id} started.`);
  await refresh();
}

async function runQuality() {
  if (!state.commandProjectId) return;
  const [quality, completeness, security] = await Promise.all([
    api(`/api/projects/${state.commandProjectId}/quality`),
    api(`/api/projects/${state.commandProjectId}/completeness`),
    api(`/api/projects/${state.commandProjectId}/security`),
  ]);
  state.qualityReview = quality;
  state.completenessReview = completeness;
  state.securityReview = security;
  showMessage("Quality, completeness, and security checks completed.");
}

async function createTask() {
  const payload = {
    ...state.taskForm,
    project_id: Number(state.taskForm.project_id || state.commandProjectId),
    requires_approval: Boolean(state.taskForm.requires_approval),
  };
  if (!payload.project_id || !payload.title.trim()) return;
  await api("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
  Object.assign(state.taskForm, { title: "", description: "", acceptance_criteria: "" });
  showMessage("Task created.");
  await refresh();
}

async function runTask(taskId) {
  const result = await api(`/api/tasks/${taskId}/run`, { method: "POST" });
  showMessage(`Agent job #${result.job_id} started.`);
  await refresh();
}

async function reviewApproval(approvalId) {
  state.approvalBusy = approvalId;
  try {
    state.approvalReview = await api(`/api/approvals/${approvalId}/review`);
    state.approvalNotes = state.approvalReview.approval?.decision_notes || "";
    state.approvalFileFilter = "";
    state.approvalCollapsedFiles = [];
    state.approvalCommentDrafts = {};
    state.approvalCommentBusy = null;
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
    state.approvalCommentBusy = null;
    await refresh();
  } finally {
    state.approvalBusy = null;
  }
}

async function cancelJob(jobId) {
  await api(`/api/jobs/${jobId}/cancel`, { method: "POST" });
  showMessage(`Job #${jobId} cancelled.`);
  await refresh();
}

async function retryJob(jobId) {
  await api(`/api/jobs/${jobId}/retry`, { method: "POST" });
  showMessage(`Retry started for job #${jobId}.`);
  await refresh();
}

function selectJob(jobId) {
  state.selectedJobId = Number(state.selectedJobId) === Number(jobId) ? "" : jobId;
}

async function saveSettings() {
  state.settings = await api("/api/settings", {
    method: "PUT",
    body: JSON.stringify(state.settings),
  });
  showMessage("Settings saved.");
}

async function clearDatabase() {
  if (state.clearDatabaseConfirm !== "CLEAR") return;
  await api("/api/admin/clear-database", { method: "POST" });
  state.clearDatabaseConfirm = "";
  state.commandProjectId = null;
  state.manageProjectId = null;
  state.commandOverview = null;
  state.fileBrowser = null;
  state.selectedFile = null;
  state.fileDraft = "";
  state.fileDirty = false;
  showMessage("Database cleared.");
  await refresh();
}

async function createSupportTicket() {
  if (!state.supportForm.subject.trim() || !state.supportForm.body.trim()) return;
  await api("/api/support-tickets", {
    method: "POST",
    body: JSON.stringify({
      ...state.supportForm,
      project_id: state.supportForm.project_id ? Number(state.supportForm.project_id) : null,
    }),
  });
  Object.assign(state.supportForm, { sender_email: "", subject: "", body: "" });
  showMessage("Support ticket created.");
  await refresh();
}

async function triageTicket(ticketId) {
  await api(`/api/support-tickets/${ticketId}/triage`, { method: "POST" });
  showMessage("Ticket triaged.");
  await refresh();
}

async function escalateTicket(ticketId) {
  await api(`/api/support-tickets/${ticketId}/escalate`, { method: "POST" });
  showMessage("Development task created from ticket.");
  await refresh();
}

async function createOpportunity() {
  if (!state.opportunityForm.title.trim()) return;
  await api("/api/opportunities", { method: "POST", body: JSON.stringify(state.opportunityForm) });
  Object.assign(state.opportunityForm, { title: "", problem: "", target_customer: "", proposed_solution: "" });
  showMessage("Opportunity added.");
  await refresh();
}

async function convertOpportunity(opportunityId) {
  const result = await api(`/api/opportunities/${opportunityId}/convert`, { method: "POST" });
  showMessage(`Opportunity converted to ${result.project?.name || "a project"}.`);
  await refresh();
  state.view = "command";
}

async function createFinanceEntry() {
  if (!Number(state.financeForm.amount)) return;
  await api("/api/finance/entries", { method: "POST", body: JSON.stringify(state.financeForm) });
  Object.assign(state.financeForm, { category: "", description: "", amount: 0 });
  showMessage("Finance entry recorded.");
  await refresh();
}

async function createMetricEntry() {
  if (!state.metricForm.metric_name.trim()) return;
  await api("/api/metrics/entries", { method: "POST", body: JSON.stringify(state.metricForm) });
  Object.assign(state.metricForm, { metric_name: "", metric_value: 1, unit: "count", source: "manual", notes: "" });
  showMessage("Metric recorded.");
  await refresh();
}

async function queueEmail() {
  if (!state.emailForm.to_email.trim() || !state.emailForm.subject.trim()) return;
  await api("/api/email/outbox", { method: "POST", body: JSON.stringify(state.emailForm) });
  Object.assign(state.emailForm, { to_email: "", subject: "", body: "" });
  showMessage("Email queued.");
  await refresh();
}

async function sendEmail(emailId) {
  await api(`/api/email/outbox/${emailId}/send`, { method: "POST" });
  showMessage(`Email #${emailId} processed.`);
  await refresh();
}

async function sendQueuedEmail() {
  const results = await api("/api/email/outbox/send-queued", { method: "POST" });
  showMessage(`${results.length} queued emails processed.`);
  await refresh();
}

async function createBackup() {
  await api("/api/backups", { method: "POST" });
  showMessage("Database backup created.");
  await refresh();
}

async function restoreBackup() {
  if (!state.restoreBackupPath || state.restoreBackupConfirm !== "RESTORE") return;
  await api("/api/backups/restore", {
    method: "POST",
    body: JSON.stringify({
      backup_path: state.restoreBackupPath,
      confirm: state.restoreBackupConfirm,
    }),
  });
  state.restoreBackupConfirm = "";
  state.restoreBackupPath = "";
  state.commandProjectId = null;
  state.commandOverview = null;
  state.fileBrowser = null;
  state.selectedFile = null;
  state.fileDraft = "";
  state.fileDirty = false;
  showMessage("Database restored from backup.");
  await refresh();
}

async function saveDigest() {
  await api("/api/company/digest/save", { method: "POST" });
  showMessage("Company digest saved.");
}

async function createKnowledgeArticle() {
  if (!state.knowledgeForm.title.trim() || !state.knowledgeForm.body.trim()) return;
  await api("/api/knowledge-articles", {
    method: "POST",
    body: JSON.stringify({
      ...state.knowledgeForm,
      project_id: state.knowledgeForm.project_id ? Number(state.knowledgeForm.project_id) : null,
    }),
  });
  Object.assign(state.knowledgeForm, { project_id: "", title: "", body: "", tags: "" });
  showMessage("Knowledge article added.");
  await refresh();
}

async function searchKnowledge() {
  if (!state.knowledgeQuery.trim()) {
    state.knowledgeResults = [];
    return;
  }
  const params = new URLSearchParams({ q: state.knowledgeQuery });
  state.knowledgeResults = await api(`/api/knowledge-articles/search?${params.toString()}`);
}

function setView(view) {
  state.view = view;
  if (view === "files" && state.commandProjectId && !state.fileBrowser) {
    loadProjectFiles(false);
  }
}

function showMessage(message) {
  state.toast = message;
  window.setTimeout(() => {
    if (state.toast === message) state.toast = "";
  }, 3200);
}

function resetTheme() {
  state.theme = { ...defaultTheme };
  applyTheme();
}

function formatDate(value) {
  if (!value) return "";
  return new Date(value).toLocaleString();
}

function eventPayload(event) {
  try {
    return JSON.parse(event.data_json || "{}");
  } catch {
    return {};
  }
}

function jobLabel(jobId) {
  const job = state.jobs.find((item) => Number(item.id) === Number(jobId));
  if (!job) return `Job #${jobId}`;
  return `#${job.id} ${job.title || job.job_type}`;
}

function projectLabel(projectId) {
  const project = state.projects.find((item) => Number(item.id) === Number(projectId));
  return project?.name || (projectId ? `Project #${projectId}` : "Shared");
}

function jobEventContext(event) {
  const data = eventPayload(event);
  const parts = [];
  if (data.phase !== undefined) parts.push(`Phase ${data.phase}`);
  if (data.agent) parts.push(agentProfile(data.agent).title || data.agent);
  if (data.task_id) parts.push(`Task #${data.task_id}`);
  if (data.status) parts.push(data.status);
  if (data.result_count !== undefined) parts.push(`${data.result_count} result(s)`);
  return parts.join(" / ") || `${projectLabel(event.project_id)} / ${jobLabel(event.job_id)}`;
}

function jobEventDetails(event) {
  const data = eventPayload(event);
  if (Array.isArray(data.blocked_tasks) && data.blocked_tasks.length) {
    return `Blocked: ${data.blocked_tasks.map((task) => agentProfile(task.agent).title || task.agent).join(", ")}`;
  }
  if (Array.isArray(data.tasks) && data.tasks.length) {
    return `Queued: ${data.tasks.map((task) => `${task.agent} #${task.id}`).join(", ")}`;
  }
  if (data.build_status) return `Build status: ${data.build_status}`;
  if (data.error) return String(data.error).split("\n")[0];
  return "";
}

function readinessTone(score) {
  const value = Number(score || 0);
  if (value >= 90) return "PASS";
  if (value >= 55) return "WARN";
  return "FAIL";
}

function diffPreview(value) {
  return value?.trim() || "No diff content is available for this approval.";
}

function agentProfile(key) {
  return state.agents?.[key] || { name: key || "Agent", title: key || "Agent", years_experience: 21 };
}

function agentYears(profile) {
  return Math.max(Number(profile?.years_experience || 21), 21);
}

function agentDisplayName(key) {
  const profile = agentProfile(key);
  return `${profile.title || profile.name} (${agentYears(profile)}+ years)`;
}

function parseUnifiedDiff(diff) {
  const sections = [];
  let current = null;
  const ensureSection = (file = "Changes") => {
    if (!current) {
      current = { file, rows: [] };
      sections.push(current);
    }
    return current;
  };

  for (const line of diff.split("\n")) {
    if (line.startsWith("diff --git ")) {
      const parts = line.split(" ");
      const file = (parts[3] || parts[2] || "Changes").replace(/^b\//, "").replace(/^a\//, "");
      current = { file, rows: [] };
      sections.push(current);
      continue;
    }
    if (!line || line.startsWith("index ") || line.startsWith("--- ") || line.startsWith("+++ ")) {
      continue;
    }
    const section = ensureSection();
    if (line.startsWith("@@")) {
      section.rows.push({ type: "hunk", left: line, right: line });
    } else if (line.startsWith("+")) {
      section.rows.push({ type: "added", left: "", right: line.slice(1) });
    } else if (line.startsWith("-")) {
      section.rows.push({ type: "removed", left: line.slice(1), right: "" });
    } else if (line.startsWith(" ")) {
      const content = line.slice(1);
      section.rows.push({ type: "context", left: content, right: content });
    } else {
      section.rows.push({ type: "meta", left: line, right: line });
    }
  }

  return sections.filter((section) => section.rows.length);
}

function tone(status) {
  const value = String(status || "").toUpperCase();
  if (["FAIL", "FAILED", "ERROR", "HIGH", "CRITICAL", "NEEDS_CHANGES", "BLOCKED"].includes(value)) return "bad";
  if (["WARN", "PENDING", "RUNNING", "AWAITING_APPROVAL"].includes(value)) return "warn";
  if (["PASS", "PASSED", "READY", "COMPLETED", "DONE", true].includes(status) || value === "TRUE") return "good";
  return "neutral";
}

function reviewerName(value) {
  return {
    ceo: "CEO",
    manager: "Manager",
    fullstack: "Senior Fullstack Engineer",
  }[value || "ceo"] || value;
}

onMounted(() => {
  applyTheme();
  refresh();
  window.setInterval(refresh, 5000);
});
</script>

<template>
  <div class="app-shell">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-mark"><img src="/brand/wacko-icon.png" alt="Wacko Inc logo"></div>
        <div>
          <strong>Wacko Inc OS</strong>
          <span>AI startup command center</span>
        </div>
      </div>
      <nav>
        <button
          v-for="item in navItems"
          :key="item.id"
          type="button"
          :class="{ active: state.view === item.id }"
          @click="setView(item.id)"
        >
          <component :is="item.icon" :size="17" />
          <span>{{ item.label }}</span>
        </button>
      </nav>
    </aside>

    <main>
      <header class="topbar">
        <div>
          <p class="eyebrow">Local-first software company</p>
          <h1>{{ activeView.label }}</h1>
        </div>
        <div class="topbar-actions">
          <span class="pill" :class="tone(runtimeOk ? 'PASS' : 'FAIL')">
            <Gauge :size="15" />
            {{ runtimeOk ? "Runtime ready" : "Runtime issue" }}
          </span>
          <button class="icon-button" type="button" :disabled="state.refreshing" @click="refresh">
            <RefreshCw :size="17" />
            Refresh
          </button>
        </div>
      </header>

      <div v-if="state.error" class="alert bad dismissible">
        {{ state.error }}
        <button type="button" class="dismiss" @click="state.error = ''" aria-label="Dismiss">×</button>
      </div>
      <div v-if="state.toast" class="toast">{{ state.toast }}</div>

      <section v-if="state.view === 'overview'" class="view-grid">
        <article class="hero-panel">
          <div>
            <p class="eyebrow">Company state</p>
            <h2>{{ state.projects.length }} projects, {{ activeJobs.length }} active jobs</h2>
            <p>The interface is split into focused workspaces so navigation stays instant while agents do the slow work in the background.</p>
          </div>
          <button type="button" @click="setView('manager')">
            <Sparkles :size="17" />
            Give Manager a Goal
          </button>
        </article>

        <div class="metric-grid">
          <article class="metric"><span>Tasks</span><strong>{{ state.tasks.length }}</strong><small>{{ taskCounts.NEEDS_CHANGES || 0 }} need changes</small></article>
          <article class="metric action-metric" @click="setView('approvals')"><span>Approvals</span><strong>{{ pendingApprovals.length }}</strong><small>waiting for CEO</small></article>
          <article class="metric"><span>Latest Build</span><strong>{{ latestBuild?.status || "NONE" }}</strong><small>{{ latestBuild?.stack || "No build yet" }}</small></article>
          <article class="metric"><span>Support</span><strong>{{ state.supportTickets.length }}</strong><small>local support tickets</small></article>
        </div>

        <article class="panel">
          <h3>Recommended Next Step</h3>
          <p class="muted">{{ state.commandOverview?.recommended_next_action?.reason || "Create or select a project to get a recommendation." }}</p>
          <button v-if="state.commandOverview?.recommended_next_action?.can_run" type="button" @click="runWorkflow(state.commandOverview.recommended_next_action.workflow)">
            <Play :size="17" />
            {{ state.commandOverview.recommended_next_action.label }}
          </button>
        </article>
      </section>

      <section v-if="state.view === 'runtime'" class="view-grid">
        <div class="metric-grid">
          <article class="metric"><span>API</span><strong :class="tone(state.runtime?.api?.status)">{{ state.runtime?.api?.status || "..." }}</strong><small>{{ state.runtime?.api?.product }}</small></article>
          <article class="metric"><span>Database</span><strong :class="tone(state.runtime?.database?.status)">{{ state.runtime?.database?.status || "..." }}</strong><small>{{ state.runtime?.database?.message }}</small></article>
          <article class="metric"><span>Ollama</span><strong :class="tone(state.runtime?.ollama?.ok ? 'PASS' : 'FAIL')">{{ state.runtime?.ollama?.ok ? "PASS" : "FAIL" }}</strong><small>{{ state.runtime?.ollama?.base_url }}</small></article>
          <article class="metric"><span>Models</span><strong :class="tone(state.runtime?.model_preflight?.ok ? 'PASS' : 'FAIL')">{{ state.runtime?.model_preflight?.ok ? "PASS" : "FAIL" }}</strong><small>{{ state.runtime?.ollama?.models?.join(", ") }}</small></article>
          <article class="metric"><span>AI Gateway</span><strong :class="tone(state.runtime?.ai_gateway?.ok ? 'PASS' : 'FAIL')">{{ state.runtime?.ai_gateway?.provider || "..." }}</strong><small>local only</small></article>
          <article class="metric"><span>Queue</span><strong>{{ state.runtime?.queue?.active_workers || 0 }} / {{ state.runtime?.queue?.max_concurrent_jobs || 1 }}</strong><small>active workers</small></article>
        </div>
        <article class="panel">
          <div class="panel-head">
            <h3>Package Details</h3>
            <div class="command-strip">
              <button class="secondary" type="button" @click="loadRuntimeLogs">Load Logs</button>
              <button type="button" @click="runSmokeTest">Run Local System Test</button>
            </div>
          </div>
          <dl class="details">
            <dt>Mode</dt><dd>{{ state.runtime?.package?.desktop_mode ? "Desktop package" : "Web/dev" }}</dd>
            <dt>Python</dt><dd>{{ state.runtime?.package?.python }}</dd>
            <dt>Data</dt><dd>{{ state.runtime?.package?.data_dir }}</dd>
            <dt>Models</dt><dd>{{ state.runtime?.package?.ollama_models }}</dd>
            <dt>Logs</dt><dd>{{ state.runtime?.package?.startup_log }}</dd>
          </dl>
        </article>
        <article v-if="state.runtimeLogs" class="panel">
          <div class="panel-head">
            <div>
              <h3>Startup Logs</h3>
              <p class="muted">{{ state.runtimeLogs.exists ? state.runtimeLogs.startup_log : "No startup log exists for this run." }}</p>
            </div>
            <span v-if="state.runtimeLogs.truncated" class="pill warn">Tail only</span>
          </div>
          <pre class="log-viewer">{{ state.runtimeLogs.content || "No startup log content yet." }}</pre>
        </article>
        <article v-if="state.smoke" class="panel">
          <h3>Local System Test</h3>
          <div class="check-list">
            <div v-for="check in state.smoke.checks" :key="check.name" class="check-row">
              <span class="pill" :class="tone(check.status)">{{ check.status }}</span>
              <strong>{{ check.name }}</strong>
              <small>{{ check.detail }}</small>
            </div>
          </div>
        </article>
      </section>

      <section v-if="state.view === 'manager'" class="workspace">
        <article class="panel focus-panel">
          <h3>Give Manager a Goal</h3>
          <label>Goal<textarea v-model="state.goal.text" rows="7" placeholder="Build a CRM for local service businesses with contacts, tasks, follow-ups, reporting, tests, and security review."></textarea></label>
          <div class="form-grid">
            <label>Output directory<input v-model="state.goal.output_dir" placeholder="C:/Project/MyProduct"></label>
            <label>Template
              <div class="stack-picker">
                <select v-model="state.goal.stack"><option v-for="(template, key) in state.templates" :key="key" :value="key">{{ template.name }}</option></select>
                <button type="button" class="secondary" @click="suggestStack">Suggest stack</button>
              </div>
            </label>
          </div>
          <label class="check"><input v-model="state.goal.auto_start" type="checkbox"> Automatically start agents after planning</label>
          <button type="button" :disabled="state.goal.submitting" @click="submitGoal">
            <Sparkles :size="17" /> {{ state.goal.submitting ? "Working…" : "Start Company Workflow" }}
          </button>
          <p v-if="state.goal.submitting" class="muted">Manager is drafting the project plan — this can take a while on a local model.</p>
        </article>
      </section>

      <section v-if="state.view === 'projects'" class="split project-management">
        <article class="panel">
          <div class="panel-head">
            <div>
              <h3>Projects</h3>
              <p class="muted">{{ state.projects.length }} project(s) tracked locally</p>
            </div>
          </div>
          <div class="list">
            <div
              v-for="project in state.projects"
              :key="project.id"
              class="list-row tall project-row"
              :class="{ active: Number(state.manageProjectId) === project.id }"
            >
              <span class="pill neutral">{{ project.status }}</span>
              <div>
                <strong>{{ project.name }}</strong>
                <small>{{ project.project_path || "No project path" }}</small>
                <p>{{ project.description || "No description yet." }}</p>
              </div>
              <button class="secondary" type="button" @click="selectProjectForManagement(project)">Manage</button>
              <button type="button" @click="state.commandProjectId = project.id; setView('command')">Open</button>
            </div>
            <div v-if="!state.projects.length" class="empty">No projects yet. Start with the Manager view.</div>
          </div>
        </article>

        <article class="panel focus-panel">
          <div class="panel-head">
            <div>
              <h3>Project Details</h3>
              <p class="muted">{{ managedProject?.project_path || "Select a project to rename, update, or remove it from Wacko." }}</p>
            </div>
            <span v-if="managedProject" class="pill" :class="tone(managedProject.status)">{{ managedProject.status }}</span>
          </div>

          <template v-if="managedProject">
            <div class="form-grid">
              <label>Name<input v-model="state.projectEditor.name" placeholder="Project name"></label>
              <label>Status<select v-model="state.projectEditor.status"><option>ACTIVE</option><option>PAUSED</option><option>ARCHIVED</option><option>DONE</option></select></label>
            </div>
            <label>Description<textarea v-model="state.projectEditor.description" rows="4"></textarea></label>
            <label>Project path<input v-model="state.projectEditor.project_path" placeholder="C:/Project/MyProduct"></label>
            <div class="command-strip">
              <button type="button" :disabled="!state.projectEditor.name.trim()" @click="saveManagedProject">Save Project</button>
              <button class="secondary" type="button" @click="state.commandProjectId = managedProject.id; setView('command')">Open Command</button>
            </div>

            <div class="project-danger">
              <h4>Delete Project</h4>
              <p class="muted">This removes the project and related Wacko tasks, jobs, approvals, support tickets, metrics, and reports from the local database. It does not delete the project files on disk.</p>
              <label>Type DELETE to confirm<input v-model="state.deleteProjectConfirm" placeholder="DELETE"></label>
              <button class="danger-button" type="button" :disabled="state.deleteProjectConfirm !== 'DELETE'" @click="deleteManagedProject">Delete Project</button>
            </div>
          </template>

          <div v-else class="empty">Select a project from the list to manage it.</div>
        </article>
      </section>

      <section v-if="state.view === 'command'" class="workspace">
        <article class="panel">
          <div class="panel-head">
            <div>
              <h3>Project Command</h3>
              <p class="muted">{{ selectedProject?.project_path || "Select a project to command." }}</p>
            </div>
            <select v-model="state.commandProjectId" @change="loadProjectOverview">
              <option v-for="project in projectOptions" :key="project.id" :value="project.id">{{ project.name }}</option>
            </select>
          </div>
          <div class="command-strip">
            <button type="button" @click="runWorkflow('autopilot')">Autopilot</button>
            <button type="button" @click="runWorkflow('auto_next')">Auto Next</button>
            <button type="button" @click="runWorkflow('full_cycle')">Full Cycle</button>
            <button type="button" @click="runWorkflow('run_agents')">Run Specialist Team</button>
            <button type="button" @click="runProjectBuild">Build Until Pass</button>
            <button class="secondary" type="button" @click="runWorkflow('refresh_architecture')">Architecture</button>
            <button class="secondary" type="button" @click="runWorkflow('refresh_blueprint')">Blueprint</button>
            <button class="secondary" type="button" @click="runWorkflow('refresh_roadmap')">Roadmap</button>
            <button class="secondary" type="button" @click="runWorkflow('health_check')">Health Check</button>
            <button class="secondary" type="button" @click="runWorkflow('release_check')">Release Check</button>
            <button class="secondary" type="button" @click="loadCeoReport">CEO Report</button>
            <button class="secondary" type="button" @click="saveCeoReport">Save CEO Packet</button>
          </div>
        </article>
        <div class="metric-grid">
          <article class="metric">
            <span>Readiness</span>
            <strong :class="tone(readinessTone(state.commandOverview?.readiness?.score))">{{ state.commandOverview?.readiness?.score ?? 0 }}%</strong>
            <small>{{ state.commandOverview?.readiness?.label || "Not scored" }}</small>
          </article>
          <article class="metric"><span>Stack</span><strong>{{ state.commandOverview?.stack || "unknown" }}</strong><small>{{ state.commandOverview?.project_exists ? "Project folder exists" : "Missing folder" }}</small></article>
          <article class="metric"><span>Architecture</span><strong>{{ state.commandOverview?.architecture_ready ? "Ready" : "Missing" }}</strong><small>shared agent contract</small></article>
          <article class="metric"><span>Blueprint</span><strong>{{ state.commandOverview?.blueprint_ready ? "Ready" : "Missing" }}</strong><small>system scope</small></article>
          <article class="metric"><span>Build</span><strong>{{ state.commandOverview?.latest_build?.status || "NONE" }}</strong><small>{{ state.commandOverview?.latest_build?.command }}</small></article>
        </div>
        <article v-if="state.commandOverview?.readiness" class="panel readiness-panel">
          <div class="panel-head">
            <div>
              <h3>Readiness Score</h3>
              <p class="muted">{{ state.commandOverview.readiness.label }} / {{ state.commandOverview.readiness.score }}%</p>
            </div>
            <span class="pill" :class="tone(readinessTone(state.commandOverview.readiness.score))">{{ state.commandOverview.readiness.score }}%</span>
          </div>
          <div class="readiness-meter">
            <span :style="{ width: `${state.commandOverview.readiness.score}%` }"></span>
          </div>
          <div class="review-grid">
            <article class="review-card">
              <h4>Top Gaps</h4>
              <div v-if="state.commandOverview.readiness.top_gaps?.length" class="list compact-list">
                <div v-for="gap in state.commandOverview.readiness.top_gaps" :key="gap.key" class="finding">
                  <span class="pill warn">-{{ gap.deduction }}</span>
                  <strong>{{ gap.label }}</strong>
                  <p>{{ gap.detail }}</p>
                </div>
              </div>
              <p v-else class="empty">No readiness gaps detected.</p>
            </article>
            <article class="review-card">
              <h4>Strengths</h4>
              <div v-if="state.commandOverview.readiness.strengths?.length" class="tag-row">
                <span v-for="strength in state.commandOverview.readiness.strengths" :key="strength.key">{{ strength.label }}</span>
              </div>
              <p v-else class="empty">Strengths appear after project checks pass.</p>
            </article>
          </div>
        </article>
        <article v-if="state.commandOverview?.operating_plan?.length" class="panel">
          <div class="panel-head">
            <div>
              <h3>Operating Plan</h3>
              <p class="muted">Ordered moves to raise readiness and unblock the company.</p>
            </div>
            <button v-if="state.commandOverview.operating_plan[0]?.can_run" type="button" @click="runWorkflow(state.commandOverview.operating_plan[0].workflow)">
              Run Step 1
            </button>
          </div>
          <div class="operating-plan">
            <div v-for="step in state.commandOverview.operating_plan" :key="`${step.step}-${step.label}`" class="operating-step">
              <span class="pill neutral">{{ step.step }}</span>
              <div>
                <strong>{{ step.label }}</strong>
                <small>{{ step.workflow }} / {{ step.source_gap }}</small>
                <p>{{ step.reason }}</p>
              </div>
              <button v-if="step.can_run" class="secondary" type="button" @click="runWorkflow(step.workflow)">Run</button>
              <span v-else class="pill warn">Manual</span>
            </div>
          </div>
        </article>
        <article v-if="state.releasePacket" class="panel release-panel">
          <div class="panel-head">
            <div>
              <h3>CEO Release Packet</h3>
              <p class="muted">{{ state.releasePacket.ready ? "Release is ready for CEO approval." : "Release is blocked until the listed items are cleared." }}</p>
              <small v-if="state.releasePacket.latest_path || state.releasePacket.saved_path">
                Saved: {{ state.releasePacket.latest_path || state.releasePacket.saved_path }}
              </small>
            </div>
            <span class="pill" :class="tone(state.releasePacket.decision)">{{ state.releasePacket.decision || (state.releasePacket.ready ? "READY" : "BLOCKED") }}</span>
          </div>
          <div class="review-grid">
            <article class="review-card">
              <h4>Blockers</h4>
              <div v-if="state.releasePacket.blockers?.length" class="list compact-list">
                <div v-for="blocker in state.releasePacket.blockers" :key="blocker" class="finding">
                  <span class="pill bad">BLOCKER</span>
                  <p>{{ blocker }}</p>
                </div>
              </div>
              <p v-else class="empty">No release blockers reported.</p>
            </article>
            <article class="review-card">
              <h4>Report</h4>
              <pre class="release-report">{{ state.releasePacket.report || "No CEO report content returned." }}</pre>
            </article>
          </div>
        </article>
        <article class="panel">
          <div class="panel-head">
            <div>
              <h3>Specialist Work Split</h3>
              <p class="muted">
                {{ state.commandOverview?.specialist_split?.assigned_agent_count || 0 }} specialist lane(s)
                assigned across {{ state.commandOverview?.task_total || 0 }} task(s).
              </p>
            </div>
            <span class="pill" :class="tone(state.commandOverview?.specialist_split?.software_split_ready ? 'PASS' : 'WARN')">
              {{ state.commandOverview?.specialist_split?.software_split_ready ? "Balanced" : "Needs lanes" }}
            </span>
          </div>
          <div class="cards workload-cards">
            <article v-for="agent in state.commandOverview?.agent_workload || []" :key="agent.agent" class="card workload-card">
              <div class="panel-head compact-head">
                <div>
                  <h3>{{ agent.title || agent.name }}</h3>
                  <small>{{ agentYears(agent) }}+ years / reports to {{ agent.reports_to }}</small>
                </div>
                <span class="pill neutral">{{ agent.task_total }} task(s)</span>
              </div>
              <span class="pill neutral">{{ agent.delivery_stage || "Specialist lane" }}</span>
              <p class="agent-focus">{{ agent.task_focus }}</p>
              <small v-if="agent.latest_task">Latest: {{ agent.latest_task.status }} / {{ agent.latest_task.title }}</small>
              <small v-else>No assigned task yet.</small>
              <div class="tag-row">
                <span v-for="(count, status) in agent.task_counts" :key="status">{{ status }} {{ count }}</span>
              </div>
            </article>
          </div>
          <p v-if="state.commandOverview?.specialist_split?.missing_core_agents?.length" class="muted">
            Missing core software lanes: {{ state.commandOverview.specialist_split.missing_core_agents.map(agentDisplayName).join(", ") }}
          </p>
          <p v-if="state.commandOverview?.specialist_split?.blocked_agents?.length" class="muted">
            Waiting lanes: {{ state.commandOverview.specialist_split.blocked_agents.map(agentDisplayName).join(", ") }}.
            Blocked by {{ state.commandOverview.specialist_split.phase_blockers.map((task) => `${agentDisplayName(task.agent)} / ${task.status}`).join(", ") }}.
          </p>
        </article>
      </section>

      <section v-if="state.view === 'files'" class="split file-workspace">
        <article class="panel file-list-panel">
          <div class="panel-head">
            <div>
              <h3>Project Files</h3>
              <p class="muted">{{ state.fileBrowser?.project_path || selectedProject?.project_path || "Select a project to inspect." }}</p>
            </div>
            <button class="secondary" type="button" @click="loadProjectFiles">Refresh Files</button>
          </div>
          <label>Project<select v-model="state.commandProjectId" @change="loadProjectFiles(false)"><option v-for="project in projectOptions" :key="project.id" :value="project.id">{{ project.name }}</option></select></label>
          <label>Find file<input v-model="state.fileFilter" placeholder="src, README, package"></label>
          <div class="list file-list">
            <button
              v-for="file in filteredProjectFiles"
              :key="file.path"
              class="file-row"
              :class="{ active: state.selectedFile?.path === file.path }"
              type="button"
              :disabled="!file.readable"
              @click="openProjectFile(file)"
            >
              <span>{{ file.path }}</span>
              <small>{{ file.readable ? `${file.size} bytes` : "not previewable" }}</small>
            </button>
            <div v-if="state.fileBrowser && !filteredProjectFiles.length" class="empty">No files match the current filter.</div>
            <div v-if="!state.fileBrowser" class="empty">Choose a project and refresh the file list.</div>
          </div>
        </article>

        <article class="panel file-editor-panel">
          <div class="panel-head">
            <div>
              <h3>{{ state.selectedFile?.path || "File Editor" }}</h3>
              <p class="muted">{{ state.fileDirty ? "Unsaved changes" : state.selectedFile ? `${state.selectedFile.size} bytes` : "Open a text file to preview or edit it." }}</p>
            </div>
            <button type="button" :disabled="!state.selectedFile || !state.fileDirty" @click="saveProjectFile">Save File</button>
          </div>
          <textarea
            v-if="state.selectedFile"
            v-model="state.fileDraft"
            class="code-editor"
            spellcheck="false"
            @input="state.fileDirty = true"
          ></textarea>
          <div v-else class="empty">No file selected.</div>

          <div class="project-update-panel">
            <h3>Ask Agents To Update This Project</h3>
            <label>Instructions<textarea v-model="state.updateInstructions" rows="6" placeholder="Study this project and add authentication, improve the dashboard, fix bugs, or continue from the current files."></textarea></label>
            <label class="check"><input v-model="state.updateAutoStart" type="checkbox"> Automatically start agents after planning</label>
            <button type="button" :disabled="!selectedProject || !state.updateInstructions.trim()" @click="submitProjectUpdate">Start Update Workflow</button>
          </div>
        </article>
      </section>

      <section v-if="state.view === 'tasks'" class="split">
        <article class="panel">
          <h3>Create Task</h3>
          <label>Project<select v-model="state.taskForm.project_id"><option v-for="project in projectOptions" :key="project.id" :value="project.id">{{ project.name }}</option></select></label>
          <label>Title<input v-model="state.taskForm.title" placeholder="Build customer dashboard"></label>
          <div class="form-grid">
            <label>Agent<select v-model="state.taskForm.assigned_agent"><option v-for="(agent, key) in state.agents" :key="key" :value="key">{{ agentDisplayName(key) }}</option></select></label>
            <label>Priority<select v-model="state.taskForm.priority"><option>HIGH</option><option>MEDIUM</option><option>LOW</option></select></label>
          </div>
          <label>Details<textarea v-model="state.taskForm.description" rows="5"></textarea></label>
          <label>Acceptance Criteria<textarea v-model="state.taskForm.acceptance_criteria" rows="4"></textarea></label>
          <label class="check"><input v-model="state.taskForm.requires_approval" type="checkbox"> Requires approval</label>
          <button type="button" @click="createTask">Create Task</button>
        </article>
        <article class="panel">
          <h3>Task Board</h3>
          <div class="list">
            <div v-for="task in state.tasks" :key="task.id" class="list-row">
              <span class="pill" :class="tone(task.status)">{{ task.status }}</span>
              <div>
                <strong>{{ task.title }}</strong>
                <small>{{ agentDisplayName(task.assigned_agent) }} / {{ task.priority }}</small>
                <p v-if="task.acceptance_criteria" class="muted">{{ task.acceptance_criteria }}</p>
                <p v-if="latestRunByTask[task.id]?.status === 'NEEDS_CHANGES'" class="bad">
                  {{ latestRunByTask[task.id]?.output_text?.split('Wacko completeness review:')?.[1]?.trim() || "Latest run needs changes." }}
                </p>
                <small v-else-if="latestRunByTask[task.id]">Latest run: {{ latestRunByTask[task.id].status }}</small>
              </div>
              <button class="secondary" type="button" @click="runTask(task.id)">Run</button>
            </div>
          </div>
        </article>
      </section>

      <section v-if="state.view === 'approvals'" class="split approval-layout">
        <article class="panel">
          <div class="panel-head">
            <div>
              <h3>CEO Approval Queue</h3>
              <p class="muted">{{ pendingApprovals.length }} pending, {{ decidedApprovals.length }} decided</p>
            </div>
          </div>
          <div class="list">
            <div v-for="approval in pendingApprovals" :key="approval.id" class="list-row tall">
              <span class="pill" :class="tone(approval.status)">{{ approval.status }}</span>
              <div>
                <strong>#{{ approval.id }} {{ approval.title }}</strong>
                <small>Task #{{ approval.task_id }} / {{ formatDate(approval.created_at) }}</small>
                <p>{{ approval.reason }}</p>
              </div>
              <button class="secondary" type="button" :disabled="state.approvalBusy === approval.id" @click="reviewApproval(approval.id)">Review</button>
            </div>
            <div v-if="!pendingApprovals.length" class="empty">No approvals are waiting for CEO review.</div>
          </div>

          <h3>CEO Decision History</h3>
          <div class="list compact-list">
            <div v-for="approval in decidedApprovals" :key="approval.id" class="list-row">
              <span class="pill" :class="tone(approval.status)">{{ approval.status }}</span>
              <div>
                <strong>#{{ approval.id }} {{ approval.title }}</strong>
                <small>{{ formatDate(approval.decided_at) }}</small>
              </div>
              <button class="secondary" type="button" @click="reviewApproval(approval.id)">Open</button>
            </div>
            <div v-if="!decidedApprovals.length" class="empty">No CEO decisions yet.</div>
          </div>

          <h3>Internal Review History</h3>
          <div class="list compact-list">
            <div v-for="approval in internalApprovals" :key="approval.id" class="list-row">
              <span class="pill" :class="tone(approval.status)">{{ approval.status }}</span>
              <div>
                <strong>#{{ approval.id }} {{ approval.title }}</strong>
                <small>{{ reviewerName(approval.assigned_reviewer) }} / Task #{{ approval.task_id }} / {{ formatDate(approval.decided_at || approval.created_at) }}</small>
                <p v-if="approval.decision_notes">{{ approval.decision_notes }}</p>
              </div>
              <button class="secondary" type="button" @click="reviewApproval(approval.id)">Open</button>
            </div>
            <div v-if="!internalApprovals.length" class="empty">No internal reviews yet. Specialist work will be checked by the Senior Fullstack Engineer and Manager automatically.</div>
          </div>
        </article>

        <article class="panel">
          <div v-if="state.approvalReview" class="approval-review">
            <div class="panel-head">
              <div>
                <h3>{{ state.approvalReview.approval.title }}</h3>
                <p class="muted">{{ state.approvalReview.project_path || "No project path" }}</p>
              </div>
              <span class="pill" :class="tone(state.approvalReview.approval.status)">{{ state.approvalReview.approval.status }}</span>
            </div>

            <dl class="details">
              <dt>Task</dt><dd>#{{ state.approvalReview.task?.id }} {{ state.approvalReview.task?.title }}</dd>
              <dt>Agent</dt><dd>{{ agentDisplayName(state.approvalReview.task?.assigned_agent) }}</dd>
              <dt>Reviewer</dt><dd>{{ reviewerName(state.approvalReview.approval.assigned_reviewer) }}</dd>
              <dt>Branch</dt><dd>{{ state.approvalReview.branch_name || "none" }}</dd>
              <dt>Build</dt><dd><span class="pill" :class="tone(state.approvalReview.latest_build?.status)">{{ state.approvalReview.latest_build?.status || "No build" }}</span></dd>
              <dt>Quality</dt><dd><span class="pill" :class="tone(state.approvalReview.quality?.status)">{{ state.approvalReview.quality?.status || "Not run" }}</span></dd>
              <dt>Completeness</dt><dd><span class="pill" :class="tone(state.approvalReview.completeness?.status)">{{ state.approvalReview.completeness?.status || "Not run" }}</span></dd>
              <dt>Security</dt><dd><span class="pill" :class="tone(state.approvalReview.security?.status)">{{ state.approvalReview.security?.status || "Not run" }}</span></dd>
            </dl>

            <div class="review-grid">
              <article class="review-card">
                <h4>Files Changed</h4>
                <div v-if="state.approvalReview.output_files?.length" class="tag-row">
                  <span v-for="file in state.approvalReview.output_files" :key="file">{{ file }}</span>
                </div>
                <p v-else class="empty">No output files were reported by the latest run.</p>
              </article>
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
            </div>

            <div class="review-grid">
              <article class="review-card">
                <h4>Quality Findings</h4>
                <div v-for="finding in state.approvalReview.quality?.findings || []" :key="finding.message" class="finding">
                  <span class="pill" :class="tone(finding.severity)">{{ finding.severity }}</span>
                  <strong>{{ finding.file || "project" }}</strong>
                  <p>{{ finding.message }}</p>
                </div>
                <p v-if="!state.approvalReview.quality?.findings?.length" class="empty">No quality findings.</p>
              </article>
              <article class="review-card">
                <h4>Completeness Findings</h4>
                <div v-for="finding in state.approvalReview.completeness?.findings || []" :key="finding.message" class="finding">
                  <span class="pill" :class="tone(finding.severity)">{{ finding.severity }}</span>
                  <strong>{{ finding.file || "project" }}</strong>
                  <p>{{ finding.message }}</p>
                </div>
                <p v-if="!state.approvalReview.completeness?.findings?.length" class="empty">No completeness findings.</p>
              </article>
              <article class="review-card">
                <h4>Security Findings</h4>
                <div v-for="finding in state.approvalReview.security?.findings || []" :key="finding.message" class="finding">
                  <span class="pill" :class="tone(finding.severity)">{{ finding.severity }}</span>
                  <strong>{{ finding.file || "project" }}</strong>
                  <p>{{ finding.message }}</p>
                </div>
                <p v-if="!state.approvalReview.security?.findings?.length" class="empty">No security findings.</p>
              </article>
            </div>

            <label v-if="(state.approvalReview.approval.assigned_reviewer || 'ceo') === 'ceo' && state.approvalReview.approval.status === 'PENDING'">Decision notes<textarea v-model="state.approvalNotes" rows="4" placeholder="Add CEO notes. Use override only when intentionally accepting known blockers."></textarea></label>
            <div v-if="(state.approvalReview.approval.assigned_reviewer || 'ceo') === 'ceo' && state.approvalReview.approval.status === 'PENDING'" class="command-strip">
              <button type="button" :disabled="state.approvalBusy === state.approvalReview.approval.id" @click="decideApproval(state.approvalReview.approval.id, 'APPROVED')">Approve</button>
              <button class="secondary" type="button" :disabled="state.approvalBusy === state.approvalReview.approval.id" @click="decideApproval(state.approvalReview.approval.id, 'REJECTED')">Send Back</button>
            </div>
            <p v-else class="empty">{{ state.approvalReview.approval.decision_notes || "This review is read-only because it has already been handled by the company approval chain." }}</p>
          </div>
          <div v-else class="empty">Select an approval to inspect agent output, changed files, diff preview, build state, completeness, quality, and security findings.</div>
        </article>
      </section>

      <section v-if="state.view === 'operations'" class="workspace">
        <div class="metric-grid">
          <article class="metric"><span>Revenue</span><strong>{{ state.financeSummary?.currency }} {{ state.financeSummary?.revenue || 0 }}</strong><small>{{ state.financeSummary?.entry_count || 0 }} entries</small></article>
          <article class="metric"><span>Expenses</span><strong>{{ state.financeSummary?.currency }} {{ state.financeSummary?.expenses || 0 }}</strong><small>local books</small></article>
          <article class="metric"><span>Profit</span><strong :class="tone((state.financeSummary?.profit || 0) >= 0 ? 'PASS' : 'FAIL')">{{ state.financeSummary?.currency }} {{ state.financeSummary?.profit || 0 }}</strong><small>simple cash view</small></article>
          <article class="metric"><span>Metrics</span><strong>{{ state.metricSummary?.entry_count || 0 }}</strong><small>tracked signals</small></article>
        </div>

        <section class="split">
          <article class="panel">
            <h3>Opportunity Intake</h3>
            <label>Title<input v-model="state.opportunityForm.title" placeholder="Support portal for local service firms"></label>
            <label>Problem<textarea v-model="state.opportunityForm.problem" rows="3"></textarea></label>
            <div class="form-grid">
              <label>Target customer<input v-model="state.opportunityForm.target_customer"></label>
              <label>Proposed solution<input v-model="state.opportunityForm.proposed_solution"></label>
            </div>
            <button type="button" @click="createOpportunity">Add Opportunity</button>
          </article>
          <article class="panel">
            <h3>Opportunities</h3>
            <div class="list">
              <div v-for="opportunity in state.opportunities" :key="opportunity.id" class="list-row tall">
                <span class="pill" :class="tone(opportunity.priority_score >= 75 ? 'PASS' : opportunity.priority_score >= 55 ? 'WARN' : 'FAIL')">{{ opportunity.priority_score }}</span>
                <div>
                  <strong>{{ opportunity.title }}</strong>
                  <small>{{ opportunity.status }} / {{ opportunity.target_customer }}</small>
                  <p>{{ opportunity.validation_notes }}</p>
                </div>
                <button class="secondary" type="button" :disabled="Boolean(opportunity.created_project_id)" @click="convertOpportunity(opportunity.id)">Convert</button>
              </div>
            </div>
          </article>
        </section>

        <section class="split">
          <article class="panel">
            <h3>Finance Entry</h3>
            <div class="form-grid">
              <label>Type<select v-model="state.financeForm.entry_type"><option>REVENUE</option><option>EXPENSE</option></select></label>
              <label>Amount<input v-model.number="state.financeForm.amount" type="number" step="0.01"></label>
              <label>Currency<input v-model="state.financeForm.currency"></label>
              <label>Category<input v-model="state.financeForm.category"></label>
            </div>
            <label>Description<input v-model="state.financeForm.description"></label>
            <button type="button" @click="createFinanceEntry">Record Finance</button>
          </article>
          <article class="panel">
            <h3>Metric Entry</h3>
            <div class="form-grid">
              <label>Name<input v-model="state.metricForm.metric_name" placeholder="leads"></label>
              <label>Value<input v-model.number="state.metricForm.metric_value" type="number"></label>
              <label>Unit<input v-model="state.metricForm.unit"></label>
              <label>Source<input v-model="state.metricForm.source"></label>
            </div>
            <label>Notes<input v-model="state.metricForm.notes"></label>
            <button type="button" @click="createMetricEntry">Record Metric</button>
          </article>
        </section>

        <section class="split">
          <article class="panel">
            <div class="panel-head">
              <h3>Email Outbox</h3>
              <button class="secondary" type="button" @click="sendQueuedEmail">Send Queued</button>
            </div>
            <label>To<input v-model="state.emailForm.to_email" type="email"></label>
            <label>Subject<input v-model="state.emailForm.subject"></label>
            <label>Body<textarea v-model="state.emailForm.body" rows="4"></textarea></label>
            <button type="button" @click="queueEmail">Queue Email</button>
            <div class="list compact-list">
              <div v-for="email in state.emails" :key="email.id" class="list-row">
                <span class="pill" :class="tone(email.status)">{{ email.status }}</span>
                <div><strong>{{ email.subject }}</strong><small>{{ email.to_email }}</small></div>
                <button class="secondary" type="button" @click="sendEmail(email.id)">Send</button>
              </div>
            </div>
          </article>
          <article class="panel">
            <div class="panel-head">
              <h3>Company Digest & Backups</h3>
              <div class="command-strip">
                <button class="secondary" type="button" @click="saveDigest">Save Digest</button>
                <button type="button" @click="createBackup">Backup DB</button>
              </div>
            </div>
            <p class="muted">{{ state.digest?.summary || "Digest is ready when company activity exists." }}</p>
            <div class="digest-grid">
              <article>
                <span>Average Readiness</span>
                <strong :class="tone(readinessTone(state.digest?.average_readiness))">{{ state.digest?.average_readiness || 0 }}%</strong>
              </article>
              <article>
                <span>Ready</span>
                <strong>{{ state.digest?.ready_projects || 0 }}</strong>
              </article>
              <article>
                <span>Blocked</span>
                <strong :class="tone((state.digest?.blocked_projects || 0) ? 'WARN' : 'PASS')">{{ state.digest?.blocked_projects || 0 }}</strong>
              </article>
            </div>
            <div v-if="state.digest?.portfolio_next_steps?.length" class="list compact-list">
              <div v-for="step in state.digest.portfolio_next_steps" :key="`${step.project_id}-${step.step}`" class="list-row tall">
                <span class="pill neutral">{{ step.step }}</span>
                <div>
                  <strong>{{ step.project_name }} / {{ step.label }}</strong>
                  <small>{{ step.workflow }} / {{ step.can_run ? "runnable" : "manual" }}</small>
                  <p>{{ step.reason }}</p>
                </div>
                <button v-if="step.can_run" class="secondary" type="button" @click="runPortfolioStep(step)">Run</button>
                <button v-else class="secondary" type="button" @click="openProjectCommand(step.project_id)">Open</button>
              </div>
            </div>
            <div v-if="state.digest?.project_health?.length" class="list compact-list">
              <div v-for="project in state.digest.project_health" :key="project.project_id" class="list-row tall">
                <span class="pill" :class="tone(project.decision)">{{ project.decision }}</span>
                <div>
                  <strong>{{ project.project_name }}</strong>
                  <small>{{ project.readiness_score }}% / {{ project.readiness_label }} / {{ project.blocker_count }} blocker(s)</small>
                </div>
                <button class="secondary" type="button" @click="openProjectCommand(project.project_id)">Open</button>
              </div>
            </div>
            <div class="list compact-list">
              <div v-for="backup in state.backups" :key="backup.path" class="list-row">
                <span class="pill good">DB</span>
                <div><strong>{{ backup.path }}</strong><small>{{ backup.size }} bytes</small></div>
                <button class="secondary" type="button" @click="state.restoreBackupPath = backup.path; state.restoreBackupConfirm = ''">Select</button>
              </div>
            </div>
          </article>
        </section>
      </section>

      <section v-if="state.view === 'knowledge'" class="split">
        <article class="panel">
          <h3>Knowledge Base</h3>
          <label>Project<select v-model="state.knowledgeForm.project_id"><option value="">Shared</option><option v-for="project in projectOptions" :key="project.id" :value="project.id">{{ project.name }}</option></select></label>
          <label>Title<input v-model="state.knowledgeForm.title"></label>
          <label>Body<textarea v-model="state.knowledgeForm.body" rows="7"></textarea></label>
          <label>Tags<input v-model="state.knowledgeForm.tags" placeholder="billing, login, onboarding"></label>
          <button type="button" @click="createKnowledgeArticle">Add Article</button>
        </article>
        <article class="panel">
          <div class="panel-head">
            <h3>Articles</h3>
            <div class="command-strip">
              <input v-model="state.knowledgeQuery" placeholder="Search knowledge">
              <button class="secondary" type="button" @click="searchKnowledge">Search</button>
            </div>
          </div>
          <div class="list">
            <div v-for="article in (state.knowledgeResults.length ? state.knowledgeResults : state.knowledgeArticles)" :key="article.id" class="list-row tall">
              <span class="pill neutral">{{ article.tags || "article" }}</span>
              <div>
                <strong>{{ article.title }}</strong>
                <small>{{ article.status || `score ${article.score}` }}</small>
                <p>{{ article.body }}</p>
              </div>
            </div>
          </div>
        </article>
      </section>

      <section v-if="state.view === 'quality'" class="workspace">
        <article class="panel">
          <div class="panel-head">
            <h3>Quality, Completeness, Security</h3>
            <button type="button" @click="runQuality">Run Review</button>
          </div>
          <div class="review-grid">
            <div v-for="review in [state.qualityReview, state.completenessReview, state.securityReview]" :key="review?.project_path || Math.random()" class="review-card">
              <h4>{{ review?.stack ? "Completeness" : "Review" }} <span class="pill" :class="tone(review?.status)">{{ review?.status || "Not run" }}</span></h4>
              <p class="muted">{{ review?.project_path }}</p>
              <div v-for="finding in review?.findings || []" :key="finding.message" class="finding">
                <span class="pill" :class="tone(finding.severity)">{{ finding.severity }}</span>
                <strong>{{ finding.file || "project" }}</strong>
                <p>{{ finding.message }}</p>
              </div>
            </div>
          </div>
        </article>
      </section>

      <section v-if="state.view === 'jobs'" class="workspace">
        <article class="panel">
          <div class="panel-head">
            <div>
              <h3>Jobs</h3>
              <p class="muted">{{ activeJobs.length }} active job(s), {{ visibleJobEvents.length }} visible event(s)</p>
            </div>
            <select v-model="state.commandProjectId">
              <option value="">All projects</option>
              <option v-for="project in projectOptions" :key="project.id" :value="project.id">{{ project.name }}</option>
            </select>
          </div>
          <div class="list job-list">
            <div
              v-for="job in state.jobs"
              :key="job.id"
              class="list-row job-row"
              :class="{ active: Number(state.selectedJobId) === job.id }"
              @click="selectJob(job.id)"
            >
              <span class="pill" :class="tone(job.status)">{{ job.status }}</span>
              <div>
                <strong>#{{ job.id }} {{ job.title || job.job_type }}</strong>
                <small>{{ projectLabel(job.project_id) }} / {{ job.process_id ? `PID ${job.process_id}` : "queued or completed" }}</small>
              </div>
              <button v-if="['PENDING','RUNNING'].includes(job.status)" class="secondary" type="button" @click.stop="cancelJob(job.id)">Cancel</button>
              <button v-else class="secondary" type="button" @click.stop="retryJob(job.id)">Retry</button>
            </div>
            <p v-if="!state.jobs.length" class="empty">No jobs have been queued yet.</p>
          </div>
        </article>
        <article class="panel">
          <div class="panel-head">
            <div>
              <h3>Activity Trail</h3>
              <p class="muted">
                {{ selectedJob ? `Focused on ${jobLabel(selectedJob.id)}` : (state.commandProjectId ? `Filtered to ${projectLabel(state.commandProjectId)}` : "All project events") }}
              </p>
            </div>
            <button v-if="state.selectedJobId" class="secondary" type="button" @click="state.selectedJobId = ''">Clear Focus</button>
          </div>
          <div class="job-event-list">
            <div v-for="event in visibleJobEvents" :key="event.id" class="job-event">
              <span class="pill" :class="tone(event.level)">{{ event.level }}</span>
              <div>
                <strong>{{ event.message }}</strong>
                <small>{{ formatDate(event.created_at) }} / {{ jobEventContext(event) }}</small>
                <code v-if="jobEventDetails(event)" class="event-data">{{ jobEventDetails(event) }}</code>
              </div>
            </div>
            <p v-if="!visibleJobEvents.length" class="empty">No activity events match this filter.</p>
          </div>
        </article>
      </section>

      <section v-if="state.view === 'support'" class="split">
        <article class="panel">
          <h3>Create Support Ticket</h3>
          <label>Project<select v-model="state.supportForm.project_id"><option value="">No project</option><option v-for="project in projectOptions" :key="project.id" :value="project.id">{{ project.name }}</option></select></label>
          <label>Sender<input v-model="state.supportForm.sender_email" type="email" placeholder="customer@example.com"></label>
          <label>Subject<input v-model="state.supportForm.subject"></label>
          <label>Message<textarea v-model="state.supportForm.body" rows="6"></textarea></label>
          <button type="button" @click="createSupportTicket">Create Ticket</button>
        </article>
        <article class="panel">
          <h3>Tickets</h3>
          <div class="list">
            <div v-for="ticket in state.supportTickets" :key="ticket.id" class="list-row tall">
              <span class="pill" :class="tone(ticket.priority)">{{ ticket.priority }}</span>
              <div><strong>{{ ticket.subject }}</strong><small>{{ ticket.status }} / {{ ticket.category }}</small><p>{{ ticket.suggested_reply }}</p></div>
              <button class="secondary" type="button" @click="triageTicket(ticket.id)">Triage</button>
              <button class="secondary" type="button" @click="escalateTicket(ticket.id)">Escalate</button>
            </div>
          </div>
        </article>
      </section>

      <section v-if="state.view === 'agents'" class="workspace">
        <article class="panel">
          <div class="panel-head">
            <div>
              <h3>Company Approval Chain</h3>
              <p class="muted">Specialists are reviewed internally so only company-level decisions reach the CEO queue.</p>
            </div>
          </div>
          <p v-if="!agentHierarchy.length" class="muted">Loading organization chart…</p>
          <div v-else class="org-flow">
            <article v-for="level in agentHierarchy" :key="level.label" class="org-level">
              <h4>{{ level.label }}</h4>
              <p>{{ level.description }}</p>
              <div class="tag-row"><span v-for="agent in level.agents" :key="agent">{{ agent }}</span></div>
            </article>
          </div>
        </article>

        <div class="cards">
          <article v-for="(agent, key) in state.agents" :key="key" class="card">
            <div class="panel-head compact-head">
              <h3>{{ agent.name }}</h3>
              <span class="pill neutral">{{ agentYears(agent) }}+ years</span>
            </div>
            <strong class="agent-title">{{ agent.title || agent.name }}</strong>
            <small>Reports to {{ agent.reports_to }}</small>
            <p>{{ agent.description }}</p>
            <p class="agent-focus">{{ agent.task_focus }}</p>
            <p class="muted">{{ agent.seniority }}</p>
            <div class="tag-row"><span v-for="capability in agent.capabilities" :key="capability">{{ capability }}</span></div>
            <small>{{ agent.permissions?.scope }}</small>
          </article>
        </div>
      </section>

      <section v-if="state.view === 'coach'" class="workspace">
        <article class="panel focus-panel">
          <h3>Coach Agent</h3>
          <p class="muted">Coach analyzes rejections, build repairs, and security findings per role, and proposes prompt or model fixes. Every proposal requires your approval before anything changes — approved proposals appear as normal tasks in the Approvals queue.</p>
          <div class="form-grid">
            <label>Role (optional)
              <select v-model="state.coachTrigger.targetRole">
                <option value="">Full roster review</option>
                <option v-for="[key, agent] in coachableAgents" :key="key" :value="key">{{ agent.name }}</option>
              </select>
            </label>
          </div>
          <button type="button" :disabled="state.coachTrigger.triggering" @click="triggerCoachReview">
            <GraduationCap :size="17" /> {{ state.coachTrigger.triggering ? "Enqueuing…" : "Trigger review now" }}
          </button>
        </article>
        <article class="panel">
          <h3>Recent Proposals</h3>
          <p v-if="!state.coachProposals.length" class="muted">No coaching proposals yet.</p>
          <div v-else class="list">
            <div v-for="proposal in state.coachProposals" :key="proposal.id" class="list-row tall">
              <span class="pill" :class="tone(proposal.status)">{{ proposal.status }}</span>
              <div>
                <strong>{{ proposal.target_role }} — {{ proposal.fix_type }}</strong>
                <small>{{ proposal.trigger_reason }} / {{ proposal.created_at }}</small>
                <p>{{ proposal.evidence_summary }}</p>
              </div>
            </div>
          </div>
        </article>
      </section>

      <section v-if="state.view === 'settings'" class="workspace">
        <article class="panel focus-panel">
          <h3>Company Settings</h3>
          <div class="form-grid">
            <label>Output base directory<input v-model="state.settings.output_base_dir"></label>
            <label>Max fix attempts<input v-model.number="state.settings.max_fix_attempts" type="number" min="1"></label>
            <label>Max autopilot cycles<input v-model.number="state.settings.max_autopilot_cycles" type="number" min="1"></label>
            <label>Max concurrent jobs<input v-model.number="state.settings.max_concurrent_jobs" type="number" min="1" max="8"></label>
          </div>
          <label class="check"><input v-model="state.settings.local_only" type="checkbox"> Local AI only</label>
        </article>

        <article class="panel focus-panel">
          <h3>Local AI</h3>
          <div class="form-grid">
            <label>Ollama base URL<input v-model="state.settings.ollama_base_url" placeholder="http://127.0.0.1:11434"></label>
            <label>Default model<input v-model="state.settings.ollama_default_model"></label>
            <label>Manager model<input v-model="state.settings.ollama_manager_model"></label>
            <label>Developer model<input v-model="state.settings.ollama_developer_model"></label>
            <label>Reviewer model<input v-model="state.settings.ollama_reviewer_model"></label>
            <label>Security model<input v-model="state.settings.ollama_security_model"></label>
            <label>Testing model<input v-model="state.settings.ollama_testing_model"></label>
            <label>Response length<input v-model.number="state.settings.ollama_num_predict" type="number" min="256" step="128"></label>
          </div>
        </article>

        <article class="panel focus-panel">
          <h3>Desktop Startup</h3>
          <div class="form-grid">
            <label>App port<input v-model.number="state.settings.wacko_port" type="number" min="1024" max="65535"></label>
          </div>
          <label class="check"><input v-model="state.settings.wacko_start_ollama" type="checkbox"> Start Ollama with app</label>
          <label class="check"><input v-model="state.settings.wacko_keep_services_running" type="checkbox"> Keep services running after app closes</label>
        </article>

        <article class="panel focus-panel">
          <h3>Email</h3>
          <div class="form-grid">
            <label>Admin email<input v-model="state.settings.admin_email" type="email"></label>
            <label>SMTP host<input v-model="state.settings.smtp_host"></label>
            <label>SMTP port<input v-model.number="state.settings.smtp_port" type="number"></label>
            <label>SMTP username<input v-model="state.settings.smtp_username"></label>
            <label>SMTP password<input v-model="state.settings.smtp_password" type="password"></label>
            <label>From email<input v-model="state.settings.smtp_from_email" type="email"></label>
          </div>
          <label class="check"><input v-model="state.settings.email_dry_run" type="checkbox"> Email dry run</label>
          <button type="button" @click="saveSettings">Save Settings</button>
        </article>

        <article class="panel focus-panel">
          <div class="panel-head">
            <div>
              <h3>Database Backups</h3>
              <p class="muted">{{ state.backups.length }} local backup(s) available</p>
            </div>
            <button type="button" @click="createBackup">Create Backup</button>
          </div>
          <label>Backup to restore
            <select v-model="state.restoreBackupPath">
              <option value="">Select a backup</option>
              <option v-for="backup in state.backups" :key="backup.path" :value="backup.path">{{ backup.path }}</option>
            </select>
          </label>
          <label>Type RESTORE to confirm<input v-model="state.restoreBackupConfirm" placeholder="RESTORE"></label>
          <div class="command-strip">
            <button class="danger-button" type="button" :disabled="!state.restoreBackupPath || state.restoreBackupConfirm !== 'RESTORE'" @click="restoreBackup">Restore Backup</button>
          </div>
          <div class="list compact-list">
            <div v-for="backup in state.backups" :key="backup.path" class="list-row">
              <span class="pill good">DB</span>
              <div><strong>{{ backup.path }}</strong><small>{{ backup.size }} bytes / {{ formatDate(backup.modified * 1000) }}</small></div>
              <button class="secondary" type="button" @click="state.restoreBackupPath = backup.path; state.restoreBackupConfirm = ''">Use</button>
            </div>
            <div v-if="!state.backups.length" class="empty">No database backups have been created yet.</div>
          </div>
        </article>

        <article class="panel focus-panel danger-zone">
          <h3>Danger Zone</h3>
          <p class="muted">Clear all local company data, including projects, tasks, runs, approvals, tickets, knowledge, finance, metrics, jobs, and saved settings.</p>
          <label>Type CLEAR to confirm<input v-model="state.clearDatabaseConfirm" placeholder="CLEAR"></label>
          <button class="danger-button" type="button" :disabled="state.clearDatabaseConfirm !== 'CLEAR'" @click="clearDatabase">Clear Database</button>
        </article>
      </section>

      <section v-if="state.view === 'theme'" class="split">
        <article class="panel focus-panel">
          <h3>Theme Studio</h3>
          <div class="form-grid">
            <label>Mode<select v-model="state.theme.mode"><option value="light">Light</option><option value="dark">Dark</option></select></label>
            <label>Density<select v-model="state.theme.density"><option value="comfortable">Comfortable</option><option value="compact">Compact</option></select></label>
            <label v-for="field in themeColorFields" :key="field.key" class="color-field">
              <span>{{ field.label }}</span>
              <span class="color-control">
                <input v-model="state.theme[field.key]" type="color" :aria-label="field.label">
                <code>{{ state.theme[field.key] }}</code>
              </span>
            </label>
            <label>Radius<input v-model.number="state.theme.radius" type="range" min="4" max="18"></label>
          </div>
          <button class="secondary" type="button" @click="resetTheme">Reset Theme</button>
        </article>
        <article class="panel preview-panel">
          <h3>Preview</h3>
          <div class="metric-grid">
            <article class="metric"><span>Runtime</span><strong class="good">PASS</strong><small>Theme preview</small></article>
            <article class="metric"><span>Agent</span><strong>Backend</strong><small>Building API</small></article>
          </div>
          <div class="command-strip"><button>Primary</button><button class="secondary">Secondary</button></div>
        </article>
      </section>
    </main>
  </div>
</template>
