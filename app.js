/* ===== DOM REFS ===== */
const form = document.getElementById("generator-form");
const output = document.getElementById("markdown-output");
const previewSurface = document.getElementById("preview-surface");
const statusPill = document.getElementById("status-pill");
const errorBox = document.getElementById("error-box");
const noticeBox = document.getElementById("notice-box");
const providerHealth = document.getElementById("provider-health");
const copyButton = document.getElementById("copy-button");
const downloadButton = document.getElementById("download-button");
const submitButton = document.getElementById("submit-button");
const colorInput = document.getElementById("color");
const customColorInput = document.getElementById("custom-color");
const modeInput = document.getElementById("mode");
const providerInput = document.getElementById("llm");
const repoUrlInput = document.getElementById("repo-url");
const lineCountEl = document.getElementById("line-count");
const outputPanes = document.getElementById("output-panes");

const sectionChips = [...document.querySelectorAll(".section-chip")];
const previewTabs = [...document.querySelectorAll(".otab")];
const previewPanes = [...document.querySelectorAll(".output-pane")];
const presetButtons = [...document.querySelectorAll(".preset-button")];
const settingsTabs = [...document.querySelectorAll(".stab")];
const settingsPanes = [...document.querySelectorAll(".stab-pane")];

/* ===== CONSTANTS ===== */
const PROFILE_SECTIONS = [
  "typing", "badges", "snake", "about", "ventures", "opensource",
  "tech", "stats", "contrib_graph", "trophies", "quote", "social",
];

const PROJECT_SECTIONS = [
  "typing", "badges", "about", "features", "install", "usage",
  "tree", "tech", "contribute",
];

const SECTION_PRESETS = {
  profile: {
    minimal: ["typing", "badges", "about", "tech", "social"],
    showcase: ["typing", "badges", "snake", "about", "tech", "stats", "trophies", "social"],
    full: PROFILE_SECTIONS,
  },
  project: {
    minimal: ["typing", "badges", "about", "install", "usage", "tech"],
    showcase: ["typing", "badges", "about", "features", "install", "usage", "tech", "tree"],
    full: PROJECT_SECTIONS,
  },
};

let latestMarkdown = "";
let activePreset = "showcase";
let sectionsMode = null;
let providerChosen = false;

/* ===== SETTINGS TABS ===== */
function showSettingsTab(name, focus = false) {
  settingsTabs.forEach((tab) => {
    const active = tab.dataset.stab === name;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", String(active));
    tab.tabIndex = active ? 0 : -1;
    if (active && focus) tab.focus();
  });
  settingsPanes.forEach((pane) => {
    pane.classList.toggle("is-hidden", pane.dataset.stabPane !== name);
  });
}

settingsTabs.forEach((tab, index) => {
  tab.addEventListener("click", () => showSettingsTab(tab.dataset.stab));
  tab.addEventListener("keydown", (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const next = settingsTabs[(index + step + settingsTabs.length) % settingsTabs.length];
    showSettingsTab(next.dataset.stab, true);
  });
});

/* ===== HELPERS ===== */
function setStatus(state, text) {
  statusPill.className = `status-pill ${state}`;
  statusPill.textContent = text;
}

function showMessage(box, message) {
  box.textContent = message;
  box.hidden = !message;
}

function enableActions(enabled) {
  copyButton.disabled = !enabled;
  downloadButton.disabled = !enabled;
}

function updateLineCount() {
  const lines = latestMarkdown ? latestMarkdown.split("\n").length : 0;
  const words = latestMarkdown ? latestMarkdown.trim().split(/\s+/).filter(Boolean).length : 0;
  lineCountEl.textContent = `${lines} lines · ${words} words`;
}

function setSubmitLoading(loading) {
  const label = submitButton.querySelector(".btn-label");
  const spinner = submitButton.querySelector(".btn-spinner");
  if (loading) {
    label.textContent = "Generating...";
    spinner.hidden = false;
    submitButton.disabled = true;
  } else {
    label.textContent = "Generate";
    spinner.hidden = true;
    submitButton.disabled = false;
  }
}

function setPressed(button, pressed) {
  button.classList.toggle("active", pressed);
  button.setAttribute("aria-pressed", String(pressed));
}

/* ===== SEGMENTED CONTROLS ===== */
function setActiveSegment(target, value) {
  document.querySelectorAll(`[data-target="${target}"]`).forEach((btn) => {
    setPressed(btn, btn.dataset.value === value);
  });
}

function setActiveTheme(value) {
  document.querySelectorAll(".color-dot").forEach((btn) => {
    setPressed(btn, btn.dataset.color === value.toUpperCase());
  });
}

/* ===== OUTPUT VIEW SWITCHING ===== */
function setOutputView(mode) {
  previewTabs.forEach((t) => setPressed(t, t.dataset.tab === mode));

  if (mode === "split") {
    outputPanes.classList.add("split-mode");
    previewPanes.forEach((p) => p.classList.remove("is-hidden"));
  } else {
    outputPanes.classList.remove("split-mode");
    previewPanes.forEach((p) => {
      p.classList.toggle("is-hidden", p.dataset.pane !== mode);
    });
  }
}

function setActivePreset(preset) {
  presetButtons.forEach((btn) => setPressed(btn, btn.dataset.preset === preset));
}

/* ===== MODE / URL INFERENCE ===== */
function inferModeFromUrl(url) {
  try {
    const parsed = new URL(url.trim());
    if (!["github.com", "www.github.com"].includes(parsed.hostname)) return "profile";
    const parts = parsed.pathname.split("/").filter(Boolean);
    return parts.length >= 2 ? "project" : "profile";
  } catch {
    return "profile";
  }
}

function resolveEffectiveMode() {
  return modeInput.value === "auto" ? inferModeFromUrl(repoUrlInput.value) : modeInput.value;
}

function normalizeHex(value) {
  const n = value.trim().replace(/^#/, "").toUpperCase();
  return /^[0-9A-F]{6}$/.test(n) ? n : null;
}

/* ===== SECTIONS ===== */
function syncSections() {
  // Only a change of README type resets the chips, so typing a URL keeps manual choices.
  if (resolveEffectiveMode() !== sectionsMode) applySectionPreset(activePreset);
}

function getSelectedSections() {
  return sectionChips
    .map((c) => c.querySelector("input"))
    .filter((cb) => cb.checked && !cb.disabled)
    .map((cb) => cb.value);
}

function applySectionPreset(preset) {
  activePreset = preset;
  sectionsMode = resolveEffectiveMode();
  const selected = new Set(SECTION_PRESETS[sectionsMode][preset]);

  sectionChips.forEach((chip) => {
    const cb = chip.querySelector("input");
    const allowed = chip.dataset.modes === "all" || chip.dataset.modes === sectionsMode;
    cb.disabled = !allowed;
    cb.checked = allowed && selected.has(cb.value);
    chip.classList.toggle("is-disabled", !allowed);
  });
  setActivePreset(preset);
}

/* ===== PAYLOAD ===== */
function getPayload() {
  const fd = new FormData(form);
  const payload = Object.fromEntries(fd.entries());
  payload.sections = getSelectedSections();
  if (!payload.icons || !payload.icons.trim()) delete payload.icons;
  return payload;
}

/* ===== RENDER PREVIEW ===== */
// Mirrors what GitHub strips, so the preview matches the published README.
const SANITIZE_OPTIONS = {
  FORBID_TAGS: ["style", "form", "button", "textarea", "select"],
  FORBID_ATTR: ["style", "class", "id", "name"],
};

if (window.DOMPurify) {
  window.DOMPurify.addHook("afterSanitizeAttributes", (node) => {
    if (node.tagName === "A" && node.hasAttribute("href")) {
      node.setAttribute("target", "_blank");
      node.setAttribute("rel", "noopener noreferrer");
    }
  });
}

function renderPreview(markdown) {
  if (!markdown.trim()) {
    previewSurface.textContent = "Generate a README to see the preview.";
    return;
  }

  // Generated Markdown contains text written by strangers. Never insert it unsanitized.
  if (window.marked && window.DOMPurify) {
    previewSurface.innerHTML = window.DOMPurify.sanitize(window.marked.parse(markdown, { gfm: true }), SANITIZE_OPTIONS);
    return;
  }
  const pre = document.createElement("pre");
  pre.textContent = markdown;
  previewSurface.replaceChildren(pre);
}

/* ===== PROVIDER HEALTH ===== */
const PROVIDER_LABELS = { nvidia: "NVIDIA", groq: "Groq", gemini: "Gemini", openai: "OpenAI" };

function selectSegment(target, value) {
  document.getElementById(target).value = value;
  setActiveSegment(target, value);
}

function healthChip(text, online) {
  const chip = document.createElement("span");
  chip.className = `health-chip ${online ? "online" : "offline"}`;
  chip.textContent = text;
  return chip;
}

async function loadProviderHealth() {
  try {
    const res = await fetch("/api/generate");
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error();

    const names = Object.keys(PROVIDER_LABELS);
    const ready = names.filter((name) => data.providers?.[name]);
    if (!ready.length) {
      providerHealth.replaceChildren(
        healthChip("No AI provider is configured here. READMEs are built from a template.", false),
      );
      return;
    }
    providerHealth.replaceChildren(
      ...names.map((name) => healthChip(`${PROVIDER_LABELS[name]} ${ready.includes(name) ? "ready" : "not configured"}`, ready.includes(name))),
    );
    if (!providerChosen && !ready.includes(providerInput.value)) selectSegment("llm", ready[0]);
  } catch {
    providerHealth.replaceChildren(healthChip("Could not check the providers", false));
  }
}

/* ===== GENERATE ===== */
async function requestReadme(payload) {
  let res;
  try {
    res = await fetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  } catch {
    throw new Error("Could not reach the server. Check your connection and try again.");
  }
  // The platform answers with a plain text page when the function times out.
  const data = await res.json().catch(() => null);
  if (!data) throw new Error(`The server did not finish the request (HTTP ${res.status}). Try again.`);
  if (!res.ok || !data.ok) throw new Error(data.error || "Generation failed.");
  return data;
}

async function generateReadme(event) {
  event.preventDefault();
  showMessage(errorBox, "");
  showMessage(noticeBox, "");
  const payload = getPayload();
  if (!payload.sections.length) {
    showSettingsTab("sections");
    showMessage(errorBox, "Select at least one section.");
    return;
  }

  setStatus("loading", "Generating...");
  setSubmitLoading(true);
  try {
    const data = await requestReadme(payload);
    output.value = data.markdown;
    updateOutput();
    showMessage(noticeBox, data.notice || "");
    setStatus("success", "Done");
    setOutputView("split");
  } catch (err) {
    setStatus("error", "Failed");
    showMessage(errorBox, err.message);
  } finally {
    setSubmitLoading(false);
  }
}

function updateOutput() {
  latestMarkdown = output.value;
  renderPreview(latestMarkdown);
  updateLineCount();
  enableActions(Boolean(latestMarkdown.trim()));
}

/* ===== EVENT LISTENERS ===== */
form.addEventListener("submit", generateReadme);

// The browser cannot point at an invalid field inside a hidden tab, so open that tab first.
form.addEventListener("invalid", (e) => {
  const pane = e.target.closest(".stab-pane");
  if (pane) showSettingsTab(pane.dataset.stabPane);
}, true);

// Ctrl+Enter to generate
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    if (!submitButton.disabled) form.requestSubmit();
  }
});

// Segmented buttons
[...document.querySelectorAll(".seg[data-target]")].forEach((btn) => {
  btn.addEventListener("click", () => {
    const { target, value } = btn.dataset;
    selectSegment(target, value);
    if (target === "llm") providerChosen = true;
    syncSections();
  });
});

// Color dots
[...document.querySelectorAll(".color-dot")].forEach((dot) => {
  dot.addEventListener("click", () => {
    colorInput.value = dot.dataset.color;
    customColorInput.value = `#${dot.dataset.color}`;
    customColorInput.setCustomValidity("");
    setActiveTheme(dot.dataset.color);
  });
});

customColorInput.addEventListener("input", () => {
  const hex = normalizeHex(customColorInput.value);
  customColorInput.setCustomValidity(hex ? "" : "Enter a hex color such as #A855F7.");
  if (!hex) return;
  colorInput.value = hex;
  setActiveTheme(hex);
});

repoUrlInput.addEventListener("input", syncSections);

sectionChips.forEach((chip) => {
  chip.querySelector("input").addEventListener("change", () => setActivePreset(null));
});

presetButtons.forEach((btn) => {
  btn.addEventListener("click", () => applySectionPreset(btn.dataset.preset));
});

// Sample buttons
[...document.querySelectorAll(".sample-button")].forEach((btn) => {
  btn.addEventListener("click", () => {
    repoUrlInput.value = btn.dataset.sample;
    selectSegment("mode", "auto");
    syncSections();
    repoUrlInput.focus();
  });
});

// Output tabs (markdown / preview / split)
previewTabs.forEach((tab) => {
  tab.addEventListener("click", () => setOutputView(tab.dataset.tab));
});

// Live edit → re-render
output.addEventListener("input", updateOutput);

// Copy
const copyLabel = document.getElementById("copy-label");
let copyTimer;
copyButton.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(latestMarkdown);
    copyLabel.textContent = "Copied!";
    setStatus("success", "Copied");
    clearTimeout(copyTimer);
    copyTimer = setTimeout(() => { copyLabel.textContent = "Copy"; }, 2000);
  } catch {
    setStatus("error", "Copy failed");
  }
});

// Download
downloadButton.addEventListener("click", () => {
  const blob = new Blob([latestMarkdown], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "README.md";
  a.click();
  URL.revokeObjectURL(url);
});

/* ===== INIT ===== */
latestMarkdown = [
  "# README Preview",
  "",
  "Paste a GitHub profile or repository URL above and hit **Generate** (or press `Ctrl+Enter`).",
  "",
  "- Switch between **Markdown**, **Preview**, and **Split** view",
  "- Apply minimal, showcase, or full section presets",
  "- Customize colors, headers, animations, badges, and more",
].join("\n");

output.value = latestMarkdown;
customColorInput.value = `#${colorInput.value}`;
renderPreview(latestMarkdown);
updateLineCount();
setStatus("idle", "Idle");
setActiveTheme(colorInput.value);
setActiveSegment("mode", modeInput.value);
setActiveSegment("llm", providerInput.value);
setOutputView("markdown");
showSettingsTab("source");
syncSections();
loadProviderHealth();
