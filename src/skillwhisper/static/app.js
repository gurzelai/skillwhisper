import { el, markdown } from "./markdown.js";

const TOKEN = document.body.dataset.token;
const $ = (id) => document.getElementById(id);

const NO_FILTERS = { src: "own", project: "", tag: "", untagged: false, problems: false, mine: false };
const state = { ...NO_FILTERS, skills: [], sort: "source", open: null, manage: false, renaming: "" };

const OWN = ["project", "global"];
const ORDER = ["project", "global", "claudeai", "plugin"];
const LABEL = { project: "Project", global: "Global", claudeai: "claude.ai", plugin: "Plugin" };
const SOURCE_HELP = {
  own: "Global and project skills: the ones you can tag",
  project: "Skills inside a project's .claude/skills: Claude only sees them from that project",
  global: "Skills in ~/.claude/skills, available in every session",
  claudeai: "Skills synced from claude.ai (read-only)",
  plugin: "Skills of the plugins you installed, including disabled ones (read-only)",
  "": "Every skill found on this machine",
};
// Hidden tags that correct the automatic "made by me" guess.
const MINE = "mine";
const NOT_MINE = "notmine";

const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
const fold = (s) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const isOwn = (s) => OWN.includes(s.source);
const looksMine = (s) => isOwn(s) && !s.installed;
const isMine = (s) => !s.tags.includes(NOT_MINE) && (looksMine(s) || s.tags.includes(MINE));
const shownTags = (s) => s.tags.filter((t) => t !== MINE && t !== NOT_MINE);
const projectName = (s) => (s.project ? s.project.split("/").pop() : "");
const inSource = (s) => !state.src || (state.src === "own" ? isOwn(s) : s.source === state.src);

/** Where a skill lives: the heading of its group in the list. */
function place(s) {
  if (s.source === "project") return { key: s.project, name: projectName(s), note: "Only visible from this project" };
  if (s.source === "global") return { key: "global", name: "Global", note: "Available in every session" };
  if (s.source === "claudeai") return { key: "claudeai", name: "claude.ai", note: "Synced, read-only" };
  const note = s.enabled ? "Plugin, read-only" : "Plugin, installed but disabled";
  return { key: `plugin:${s.plugin}`, name: s.plugin || "Plugin", note };
}

function lockReason(s) {
  if (s.editable) return "";
  if (s.problems.length) return "Read-only: its SKILL.md has problems. Fix the file and rescan to unlock it.";
  return `Read-only: ${LABEL[s.source]} skills are managed elsewhere, and an update would overwrite your tags.`;
}

function howToUse(s) {
  if (s.source === "global") return "Available in every Claude session"; // promoted ones too
  if (s.project) return `cd '${s.project.replace(/'/g, "'\\''")}' && claude`;
  if (!s.plugin) return `Provided by ${LABEL[s.source]}`;
  return `Provided by the plugin ${s.plugin}${s.enabled ? "" : ", which is disabled: enable it with /plugin"}`;
}

// -- server ---------------------------------------------------------------
async function api(path, options = {}) {
  let response;
  try {
    const headers = { "Content-Type": "application/json", "X-Skillwhisper-Token": TOKEN };
    response = await fetch(path, { ...options, headers });
  } catch (error) {
    $("banner").hidden = false;
    throw error;
  }
  $("banner").hidden = true;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  return data;
}

function setData(data) {
  state.skills = data.skills;
  $("notice").textContent = (data.warnings || []).join(" | ");
  render();
  if (!state.open) return;
  const open = state.skills.find((s) => s.id === state.open);
  if (open) fillPanel(open);
  else closePanel();
}

// -- list -----------------------------------------------------------------
function visible() {
  const words = fold($("q").value).split(/\s+/).filter(Boolean); // every word, in any order
  const matches = (s) => {
    const text = fold([s.name, s.plugin || "", ...s.tags, s.description].join(" "));
    return words.every((w) => text.includes(w));
  };
  const byName = (a, b) => a.name.localeCompare(b.name);
  const order = {
    name: byName,
    recent: (a, b) => b.modified.localeCompare(a.modified) || byName(a, b),
    source: (a, b) =>
      ORDER.indexOf(a.source) - ORDER.indexOf(b.source) ||
      place(a).name.localeCompare(place(b).name) ||
      place(a).key.localeCompare(place(b).key) ||
      byName(a, b),
  };
  return state.skills
    .filter((s) =>
      inSource(s) &&
      (!state.mine || isMine(s)) &&
      (!state.project || projectName(s) === state.project) &&
      (!state.tag || s.tags.includes(state.tag)) &&
      (!state.untagged || !shownTags(s).length) &&
      (!state.problems || s.problems.length) &&
      matches(s))
    .sort(order[state.sort]);
}

function tagChip(tag, element = "span") {
  let hue = 0;
  for (const c of tag) hue = (hue * 31 + c.charCodeAt(0)) % 360;
  const chip = el(element, tag, "tag");
  chip.style.setProperty("--hue", hue);
  return chip;
}

function skillRow(s) {
  const row = el("button", undefined, "skill");
  row.dataset.id = s.id;
  row.setAttribute("aria-current", String(state.open === s.id));
  const head = el("span", undefined, "skill-head");
  head.append(el("span", s.name, "skill-name"));
  if (state.sort !== "source") head.append(el("span", place(s).name, "skill-place"));
  if (s.problems.length) {
    const bad = el("span", plural(s.problems.length, "problem"), "bad");
    bad.title = s.problems.join("\n");
    head.append(bad);
  }
  if (state.sort === "recent") head.append(el("time", s.modified));
  row.append(head, el("span", s.description || "No description", "skill-text"));
  if (shownTags(s).length) {
    const tags = el("span", undefined, "tags");
    tags.append(...shownTags(s).map((t) => tagChip(t)));
    row.append(tags);
  }
  row.onclick = () => openPanel(s);
  return row;
}

function groups(skills) {
  const found = new Map();
  for (const s of skills) {
    const where = place(s);
    if (!found.has(where.key)) found.set(where.key, { ...where, source: s.source, skills: [] });
    found.get(where.key).skills.push(s);
  }
  return [...found.values()].map((group) => {
    const section = el("section", undefined, "group");
    section.dataset.source = group.source;
    const head = el("header");
    head.append(el("h2", group.name), el("p", group.note));
    section.append(head, ...group.skills.map(skillRow));
    return section;
  });
}

function emptyState() {
  const box = el("div", undefined, "empty");
  if (!state.skills.length) {
    box.append(el("p", "No skills yet. Write one in ~/.claude/skills or in a project's .claude/skills, then press Rescan."));
    return box;
  }
  const clear = el("button", "Clear all filters");
  clear.onclick = () => {
    Object.assign(state, NO_FILTERS);
    $("q").value = "";
    syncControls();
    render();
  };
  box.append(el("p", "No skill matches these filters."), clear);
  return box;
}

function renderList() {
  const list = visible();
  $("count").textContent = `${list.length} of ${plural(state.skills.length, "skill")}`;
  if (!list.length) $("list").replaceChildren(emptyState());
  else $("list").replaceChildren(...(state.sort === "source" ? groups(list) : list.map(skillRow)));
}

function renderLead() {
  const own = state.skills.filter(isOwn);
  const hidden = own.filter((s) => s.source === "project");
  const places = new Set(own.map((s) => place(s).key)).size;
  $("lead-main").textContent = `${plural(own.length, "skill")} in ${plural(places, "place")}.`;
  $("lead-hidden").textContent = hidden.length
    ? `${hidden.length} of them only ${hidden.length === 1 ? "works" : "work"} inside ${hidden.length === 1 ? "its" : "their"} own project. Claude cannot see them from anywhere else.`
    : "";
}

// -- filters --------------------------------------------------------------
function filterItem(label, count, pressed, help, onclick, source) {
  const item = el("button", undefined, "filter");
  if (source) item.dataset.source = source;
  item.title = help;
  item.setAttribute("aria-pressed", String(pressed));
  item.append(el("span", label), el("span", String(count), "n"));
  item.onclick = onclick;
  return item;
}

function renderSources() {
  const pick = (src) => () => {
    Object.assign(state, { src, project: "" });
    render();
  };
  const count = (src) => state.skills.filter((s) => s.source === src).length;
  $("srcbar").replaceChildren(
    filterItem("Your skills", state.skills.filter(isOwn).length, state.src === "own", SOURCE_HELP.own, pick("own")),
    ...ORDER.filter(count).map((src) =>
      filterItem(LABEL[src], count(src), state.src === src, SOURCE_HELP[src], pick(src), src)),
    filterItem("All sources", state.skills.length, state.src === "", SOURCE_HELP[""], pick("")),
  );
}

function renderProjects() {
  const counts = {};
  for (const s of state.skills) if (s.project) counts[projectName(s)] = (counts[projectName(s)] || 0) + 1;
  $("projbar").replaceChildren(...Object.keys(counts).sort().map((name) =>
    filterItem(name, counts[name], state.project === name, `Skills of the project ${name}`, () => {
      state.project = state.project === name ? "" : name;
      if (state.project) state.src = "project";
      render();
    })));
}

function renderTags() {
  const counts = {};
  for (const s of state.skills.filter(inSource)) for (const t of shownTags(s)) counts[t] = (counts[t] || 0) + 1;
  if (state.tag && !counts[state.tag]) counts[state.tag] = 0; // keep the active tag so it can be switched off
  const names = Object.keys(counts).sort((a, b) => counts[b] - counts[a] || a.localeCompare(b));
  $("tagbar").replaceChildren(...names.map((t) => {
    if (state.renaming === t) return renameForm(t);
    const chip = tagChip(t, "button");
    chip.append(el("span", String(counts[t]), "n"));
    chip.title = `Show only skills tagged "${t}"`;
    chip.setAttribute("aria-pressed", String(state.tag === t));
    chip.onclick = () => {
      state.tag = state.tag === t ? "" : t;
      render();
    };
    return state.manage ? manageGroup(t, chip) : chip;
  }));
  if (!names.length) $("tagbar").append(el("p", "No tags yet. Open a skill to add one.", "hint"));
  $("taglist").replaceChildren(...names.map((t) => {
    const option = el("option");
    option.value = t;
    return option;
  }));
}

function manageGroup(tag, chip) {
  const box = el("span", undefined, "manage");
  const rename = el("button", "Rename");
  rename.setAttribute("aria-label", `Rename tag ${tag}`);
  rename.onclick = () => {
    state.renaming = tag;
    render();
    document.querySelector(".rename input").select();
  };
  const remove = el("button", "Remove");
  remove.setAttribute("aria-label", `Remove tag ${tag} from all your skills`);
  remove.onclick = () => {
    if (confirm(`Remove tag "${tag}" from all your skills?`)) editTagEverywhere(tag, "");
  };
  box.append(chip, rename, remove);
  return box;
}

function renameForm(tag) {
  const form = el("form", undefined, "rename");
  const input = el("input");
  input.value = tag;
  input.required = true;
  input.setAttribute("aria-label", `New name for tag ${tag}`);
  const cancel = el("button", "Cancel");
  cancel.type = "button";
  const stop = () => {
    state.renaming = "";
    render();
  };
  cancel.onclick = stop;
  input.onkeydown = (event) => {
    if (event.key !== "Escape") return;
    event.stopPropagation();
    stop();
  };
  form.onsubmit = (event) => {
    event.preventDefault();
    const name = input.value.trim();
    state.renaming = "";
    if (name && name !== tag) editTagEverywhere(tag, name);
    else render();
  };
  form.append(input, el("button", "Save"), cancel);
  return form;
}

async function editTagEverywhere(from, to) {
  try {
    const data = await api("/api/tags/rename", { method: "POST", body: JSON.stringify({ from, to }) });
    if (state.tag === from) state.tag = to;
    setData(data);
    const failed = data.failed.length ? ` Failed: ${data.failed.join("; ")}` : "";
    $("notice").textContent = `${to ? "Renamed" : "Removed"} "${from}" in ${plural(data.changed, "skill")}.${failed}`;
  } catch (error) {
    render();
    $("notice").textContent = `Error: ${error.message}`;
  }
}

function render() {
  // a filter that no longer matches anything (tag renamed, project gone) must not trap the view
  if (!state.skills.some((s) => s.tags.includes(state.tag))) state.tag = "";
  if (!state.skills.some((s) => projectName(s) === state.project)) state.project = "";
  $("minecount").textContent = state.skills.filter(isMine).length;
  renderLead();
  renderSources();
  renderProjects();
  renderTags();
  renderList();
  saveHash();
}

// Filters live in the URL hash, so a reload keeps the view.
function saveHash() {
  const params = new URLSearchParams();
  if (state.src !== "own") params.set("src", state.src || "all");
  if (state.project) params.set("project", state.project);
  if (state.tag) params.set("tag", state.tag);
  if ($("q").value) params.set("q", $("q").value);
  for (const key of ["untagged", "problems", "mine"]) if (state[key]) params.set(key, "1");
  if (state.sort !== "source") params.set("sort", state.sort);
  const hash = params.toString();
  history.replaceState(null, "", location.pathname + (hash ? `#${hash}` : ""));
}

function loadHash() {
  const params = new URLSearchParams(location.hash.slice(1));
  const src = params.get("src");
  if (src === "all") state.src = "";
  else if (ORDER.includes(src)) state.src = src;
  state.project = params.get("project") || "";
  state.tag = params.get("tag") || "";
  $("q").value = params.get("q") || "";
  for (const key of ["untagged", "problems", "mine"]) state[key] = params.get(key) === "1";
  if (["name", "recent"].includes(params.get("sort"))) state.sort = params.get("sort");
  syncControls();
}

function syncControls() {
  for (const key of ["untagged", "problems"]) $(key).setAttribute("aria-pressed", String(state[key]));
  $("mineonly").checked = state.mine;
  $("sort").value = state.sort;
}

// -- detail panel ---------------------------------------------------------
const rowOf = (id) => document.querySelector(`.skill[data-id="${id}"]`);

function fillPanel(s) {
  const locked = !s.editable;
  const where = place(s);
  $("d-name").textContent = s.name;
  $("d-place").textContent = `${where.name}. ${where.note}.`;
  $("d-desc").textContent = s.description;
  $("d-problems").textContent = s.problems.join("; ");
  $("d-how").textContent = howToUse(s);
  $("copy").hidden = s.source !== "project";
  $("d-path").textContent = `${s.path}, modified ${s.modified}`;
  $("d-tags").replaceChildren(...shownTags(s).map((t) => {
    if (locked) return tagChip(t);
    const chip = tagChip(t, "button");
    chip.append(el("span", "\u00d7", "n"));
    chip.setAttribute("aria-label", `Remove tag ${t}`);
    chip.onclick = () => saveTags(s, s.tags.filter((x) => x !== t));
    return chip;
  }));
  $("tagform").hidden = locked;
  $("mine").hidden = locked;
  $("mine").textContent = isMine(s) ? "Counted as made by you. Not yours?" : "Not counted as made by you. Is it yours?";
  $("mine").onclick = () => {
    const wanted = !isMine(s);
    const correction = wanted === looksMine(s) ? [] : [wanted ? MINE : NOT_MINE];
    saveTags(s, [...shownTags(s), ...correction]);
  };
  if (locked) $("msg").textContent = lockReason(s);
}

function showContent(text) {
  $("d-md").replaceChildren(markdown(text));
  $("d-content").textContent = text;
}

async function loadContent(id) {
  const { content } = await api(`/api/skills/${id}/content`);
  if (state.open === id) showContent(content); // a slow answer must not land on another skill
}

function markCurrentRow() {
  for (const row of document.querySelectorAll(".skill")) {
    row.setAttribute("aria-current", String(row.dataset.id === state.open));
  }
}

async function openPanel(s) {
  state.open = s.id;
  $("msg").textContent = "";
  $("d-content").textContent = "";
  $("d-md").textContent = "Loading...";
  fillPanel(s);
  $("panel").hidden = false;
  $("layout").classList.add("with-panel");
  $("panel").scrollTop = 0;
  markCurrentRow();
  $("close").focus({ preventScroll: true });
  try {
    await loadContent(s.id);
  } catch (error) {
    if (state.open === s.id) $("d-md").textContent = `Cannot load: ${error.message}`;
  }
}

function closePanel() {
  if (!state.open) return;
  const row = rowOf(state.open);
  state.open = null;
  $("panel").hidden = true;
  $("layout").classList.remove("with-panel");
  markCurrentRow();
  row?.focus();
}

async function saveTags(s, tags, undoing = false) {
  try {
    const updated = await api(`/api/skills/${s.id}/tags`, { method: "PUT", body: JSON.stringify({ tags }) });
    state.skills = state.skills.map((x) => (x.id === s.id ? updated : x));
    render();
    if (state.open !== s.id) return;
    fillPanel(updated);
    $("msg").textContent = undoing ? "Undone." : "Saved. ";
    if (!undoing) {
      const undo = el("button", "Undo");
      undo.onclick = () => saveTags(updated, s.tags, true);
      $("msg").append(undo);
    }
    await loadContent(s.id);
  } catch (error) {
    $("msg").textContent = `Error: ${error.message}`;
  }
}

// -- events ---------------------------------------------------------------
$("tagform").onsubmit = (event) => {
  event.preventDefault();
  const s = state.skills.find((x) => x.id === state.open);
  const tag = $("newtag").value.trim();
  if (!s || !tag) return;
  $("newtag").value = "";
  saveTags(s, [...s.tags, tag]);
};

$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("d-how").textContent);
    $("copy").textContent = "Copied";
    setTimeout(() => ($("copy").textContent = "Copy"), 1500);
  } catch {
    $("msg").textContent = "Copy failed: select the command and copy it by hand.";
  }
};

$("rawtoggle").onclick = () => {
  const raw = $("d-content").hidden;
  $("d-content").hidden = !raw;
  $("d-md").hidden = raw;
  $("rawtoggle").setAttribute("aria-pressed", String(raw));
};

$("close").onclick = closePanel;
$("q").oninput = render;
$("sort").onchange = () => {
  state.sort = $("sort").value;
  render();
};
$("mineonly").onchange = () => {
  state.mine = $("mineonly").checked;
  render();
};
$("manage").onclick = () => {
  state.manage = !state.manage;
  state.renaming = "";
  $("manage").setAttribute("aria-pressed", String(state.manage));
  render();
};
for (const key of ["untagged", "problems"]) {
  $(key).onclick = () => {
    state[key] = !state[key];
    syncControls();
    render();
  };
}

$("rescan").onclick = async () => {
  $("rescan").disabled = true;
  $("progress").hidden = false;
  // the scan is fast: keep the bar long enough to notice
  const noticeable = new Promise((done) => setTimeout(done, 500));
  try {
    const data = await api("/api/scan", { method: "POST", body: "{}" });
    await noticeable;
    setData(data);
  } catch (error) {
    $("notice").textContent = `Error: ${error.message}`;
  } finally {
    $("rescan").disabled = false;
    $("progress").hidden = true;
  }
};

document.onkeydown = (event) => {
  const focused = document.activeElement;
  if (event.key === "Escape") closePanel();
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.key === "/" && !focused.matches("input, select")) {
    event.preventDefault();
    $("q").focus();
  }
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (step && focused.matches(".skill, #q")) {
    const rows = [...document.querySelectorAll(".skill")];
    const next = rows[rows.indexOf(focused) + step];
    if (!next) return;
    event.preventDefault();
    next.focus();
  }
};

// On a narrow window the filters start folded; on a wide one there is no control to unfold them.
const narrow = matchMedia("(max-width: 800px)");
const foldFilters = () => ($("filters").open = !narrow.matches);
narrow.onchange = foldFilters;
foldFilters();
loadHash();
api("/api/skills").then(setData).catch((error) => {
  $("notice").textContent = `Error: ${error.message}`;
});
