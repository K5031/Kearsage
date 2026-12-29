const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = window.escapeHtml;

const state = { config: null, mode: "new", feed: [], query: null, paper: null, level: "medium", gistAbort: null, chatBusy: false };

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.json();
}

function banner(msg, kind = "error", action) {
  const b = $("#banner");
  b.className = `banner ${kind}`;
  b.innerHTML = `<span>${esc(msg)}</span>${action ? `<button class="ghost small" id="banner-act">${esc(action.label)}</button>` : ""}<button class="icon small" id="banner-x">✕</button>`;
  $("#banner-x").onclick = () => b.classList.add("hidden");
  if (action) $("#banner-act").onclick = () => { b.classList.add("hidden"); action.fn(); };
  if (kind === "info") setTimeout(() => b.classList.add("hidden"), 4000);
}

// Reads an SSE stream from fetch() and calls onEvent per JSON message.
async function stream(path, opts, onEvent, signal) {
  const r = await fetch(path, { ...opts, signal });
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch {}
    throw new Error(msg);
  }
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 2);
      if (line.startsWith("data:")) onEvent(JSON.parse(line.slice(5)));
    }
  }
}

function throttle(fn, ms) {
  let t = 0, pending = null;
  const run = (...a) => {
    pending = a;
    if (t) return;
    t = setTimeout(() => { t = 0; fn(...pending); }, ms);
  };
  run.cancel = () => { clearTimeout(t); t = 0; };
  return run;
}

// ---------------- views
function show(view) {
  $$(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  if (view === "library") loadLibrary();
  if (view === "reader" && state.paper && state.gistLevel !== state.level) loadGist();
}
$$(".tabs button").forEach((b) => (b.onclick = () => show(b.dataset.view)));

// ---------------- settings
async function loadConfig() {
  state.config = await api("/api/config");
  state.level = state.config.level;
  $("#d-interests").textContent = "Your interests: " + (state.config.interests.join(", ") || "none yet. Add some in Settings.");
  buildLevels();
  showPlainSwitch();
  if (!state.config.has_key) banner("Add your Anthropic API key to get explanations, and relevance to your interests in Discover.", "warn", { label: "Open settings", fn: openSettings });
}

function openSettings() {
  const c = state.config;
  $("#s-key").value = "";
  $("#s-key-hint").textContent = c.has_key ? `Saved key: ${c.key_hint}. Leave blank to keep it.` : "Get one at console.anthropic.com.";
  $("#s-interests").value = c.interests.join("\n");
  $("#s-s2key").value = "";
  $("#s-s2key-hint").textContent = c.has_s2_key ? "Saved. Leave blank to keep it." : "Get one at semanticscholar.org/product/api.";
  $("#s-level").innerHTML = c.levels.map((l) => `<option value="${l.id}" ${l.id === c.level ? "selected" : ""}>${l.label}</option>`).join("");
  $("#settings").showModal();
}
$("#settings-btn").onclick = openSettings;
$("#settings-form").addEventListener("submit", async (e) => {
  if (e.submitter?.value !== "save") return;
  const body = {
    interests: $("#s-interests").value.split("\n").map((s) => s.trim()).filter(Boolean),
    level: $("#s-level").value,
  };
  const key = $("#s-key").value.trim();
  if (key) body.api_key = key;
  const s2 = $("#s-s2key").value.trim();
  if (s2) body.s2_key = s2;
  try {
    await api("/api/config", { method: "POST", body: JSON.stringify(body) });
    await loadConfig();
    if (state.config.has_key) $("#banner").classList.add("hidden");
    banner("Settings saved", "info");
  } catch (err) { banner(err.message); }
});

// ---------------- levels
const LEVEL_HINTS = {
  noob: "Explain like I'm five, no maths",
  apprentice: "Knows the basics, simple terms only",
  medium: "Comfortable with the field, key equations explained in words",
  tuff: "Most of the technical detail, equations included",
  god: "Full technical, nothing simplified",
};
function buildLevels() {
  $$(".levels").forEach((box) => {
    box.innerHTML = state.config.levels.map((l) =>
      `<button data-level="${l.id}" title="${esc(LEVEL_HINTS[l.id] || "")}" class="${l.id === state.level ? "active" : ""}">${esc(l.label)}</button>`).join("");
    $$("button", box).forEach((b) => (b.onclick = () => setLevel(b.dataset.level)));
  });
  markGeneratedLevels();
}
function markGeneratedLevels() {
  const have = state.paper?.gist_levels || [];
  $$("#levels button").forEach((b) => b.classList.toggle("ready", have.includes(b.dataset.level)));
}
async function setLevel(level) {
  if (level === state.level) return;
  state.level = level;
  $$(".levels button").forEach((b) => b.classList.toggle("active", b.dataset.level === level));
  api("/api/config", { method: "POST", body: JSON.stringify({ level }) }).catch(() => {});
  // Only write a new explanation if the reader is on screen; otherwise do it when you go back to it.
  if (state.paper && $("#view-reader").classList.contains("active")) loadGist();
  showPlainInReader();
  if (plainOn()) { renderFeed(); ensurePlainTitles(); }
}

// ---------------- opening papers
$("#open-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = $("#open-input").value.trim();
  if (q) openPaper({ query: q });
});

async function openPaper(body) {
  const btn = $("#open-form .primary");
  btn.disabled = true; btn.textContent = "Fetching…";
  try {
    const res = await api("/api/open", { method: "POST", body: JSON.stringify(body) });
    if (res.candidates) return pickCandidate(res.candidates);
    $("#open-input").value = "";
    enterReader(res.paper);
  } catch (err) { banner(err.message); }
  finally { btn.disabled = false; btn.textContent = "Open"; }
}

function pickCandidate(cands) {
  $("#pick-list").innerHTML = cands.map((p, i) => `
    <button type="button" class="cand" data-i="${i}">
      <b>${esc(p.title)}</b><span class="muted small">${esc(p.authors.slice(0, 3).join(", "))}${p.authors.length > 3 ? " et al." : ""} · ${esc(p.published)} · arXiv:${esc(p.id)}</span>
    </button>`).join("");
  $$("#pick-list .cand").forEach((b) => (b.onclick = () => { $("#pick").close(); openPaper({ query: cands[b.dataset.i].id, paper: cands[b.dataset.i] }); }));
  $("#pick").showModal();
}

$("#upload").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  if (!f) return;
  try {
    const r = await fetch(`/api/upload?name=${encodeURIComponent(f.name)}`, { method: "POST", body: f });
    const j = await r.json();
    if (!r.ok) throw new Error(j.detail);
    enterReader(j.paper);
  } catch (err) { banner(err.message); }
  e.target.value = "";
});

// ---------------- reader
async function enterReader(paper) {
  if (state.paper?.id !== paper.id) {
    state.paper = paper;
    const lib = await api("/api/library");
    state.paper = lib.find((p) => p.id === paper.id) || paper;
  }
  const p = state.paper;
  $("#tab-reader").disabled = false;
  $("#r-title").textContent = p.title;
  showPlainInReader();
  const authors = (p.authors || []).slice(0, 6).join(", ") + ((p.authors || []).length > 6 ? " et al." : "");
  $("#r-meta").innerHTML = [authors && esc(authors), p.published && esc(p.published),
    p.url && `<a href="${esc(p.url)}" target="_blank" rel="noopener">arXiv:${esc(p.id)} ↗</a>`,
    `<a href="/api/pdf/${encodeURIComponent(p.id)}" target="_blank">Open PDF in its own window ↗</a>`].filter(Boolean).join(" · ");
  loadPdf(`/api/pdf/${encodeURIComponent(p.id)}`);
  show("reader");
  subTab("gist");
  markGeneratedLevels();
  loadGist();
  loadChat();
}

$("#toggle-pdf").onclick = () => {
  const hidden = $("#split").classList.toggle("no-pdf");
  $("#toggle-pdf").textContent = hidden ? "Show PDF" : "Hide PDF";
};

function subTab(name) {
  $$(".subtabs [data-sub]").forEach((b) => b.classList.toggle("active", b.dataset.sub === name));
  $$(".sub").forEach((s) => s.classList.toggle("active", s.id === `sub-${name}`));
  $("#regen").style.visibility = name === "gist" ? "visible" : "hidden";
}
$$(".subtabs [data-sub]").forEach((b) => (b.onclick = () => subTab(b.dataset.sub)));

$("#regen").onclick = () => loadGist(true);

async function loadGist(regen = false) {
  const p = state.paper, level = state.level;
  state.gistLevel = level;
  state.gistAbort?.abort();
  const ctl = new AbortController();
  state.gistAbort = ctl;
  const el = $("#gist"), status = $("#gist-status");
  const label = state.config.levels.find((l) => l.id === level)?.label;
  el.innerHTML = "";
  let text = "";
  const draw = throttle(() => { if (!ctl.signal.aborted) renderMarkdown(el, text, false); }, 250);
  const setStatus = (s) => { status.classList.toggle("hidden", !s); status.innerHTML = s ? `<span class="spinner"></span>${esc(s)}` : ""; };
  setStatus(`Writing the ${label} explanation…`);
  try {
    await stream(`/api/gist/${encodeURIComponent(p.id)}?level=${level}&regen=${regen ? 1 : 0}`, {}, (ev) => {
      if (ctl.signal.aborted) return;
      if (ev.type === "status") setStatus(ev.status === "Thinking…" ? `Thinking it through at ${label} level…` : ev.status);
      else if (ev.type === "text") { text += ev.text; setStatus(`Writing (${label})…`); draw(); }
      else if (ev.type === "error") {
        setStatus("");
        el.innerHTML = `<div class="error-box">${esc(ev.error)}</div>`;
        if (ev.nokey) banner(ev.error, "warn", { label: "Open settings", fn: openSettings });
      } else if (ev.type === "done") {
        setStatus("");
        draw.cancel();
        renderMarkdown(el, text, true);
        if (!(p.gist_levels || []).includes(level)) (p.gist_levels = p.gist_levels || []).push(level);
        markGeneratedLevels();
      }
    }, ctl.signal);
  } catch (err) {
    if (err.name !== "AbortError") { setStatus(""); el.innerHTML = `<div class="error-box">${esc(err.message)}</div>`; }
  }
}

// ---------------- chat
const SUGGESTIONS = ["What's actually new here?", "Explain Figure 1 to me", "What do I need to know before reading this?",
  "How does this compare to earlier work?", "Is the evidence convincing?", "Could I use this in practice?"];
$("#suggest").innerHTML = SUGGESTIONS.map((s) => `<button type="button" class="chip">${esc(s)}</button>`).join("");
$$("#suggest .chip").forEach((c) => (c.onclick = () => ask(c.textContent)));

function chatMsg(role, content) {
  const d = document.createElement("div");
  d.className = `msg ${role}`;
  const body = document.createElement("div");
  body.className = "md";
  d.appendChild(body);
  if (role === "user") body.textContent = content; else renderMarkdown(body, content, true);
  $("#chat").appendChild(d);
  $("#chat").scrollTop = $("#chat").scrollHeight;
  return body;
}

async function loadChat() {
  $("#chat").innerHTML = "";
  const hist = await api(`/api/chat/${encodeURIComponent(state.paper.id)}`);
  hist.forEach((m) => chatMsg(m.role, m.content));
  $("#suggest").classList.toggle("hidden", hist.length > 0);
}

async function ask(q) {
  if (state.chatBusy || !q.trim()) return;
  state.chatBusy = true;
  $("#suggest").classList.add("hidden");
  $("#chat-input").value = "";
  chatMsg("user", q);
  const body = chatMsg("assistant", "");
  body.innerHTML = `<span class="spinner"></span><span class="muted">Looking through the paper…</span>`;
  let text = "";
  const draw = throttle(() => { renderMarkdown(body, text, false); $("#chat").scrollTop = $("#chat").scrollHeight; }, 200);
  try {
    await stream(`/api/chat/${encodeURIComponent(state.paper.id)}`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: q, level: state.level }) },
      (ev) => {
        if (ev.type === "text") { text += ev.text; draw(); }
        else if (ev.type === "error") { body.innerHTML = `<div class="error-box">${esc(ev.error)}</div>`; if (ev.nokey) banner(ev.error, "warn", { label: "Open settings", fn: openSettings }); }
        else if (ev.type === "done") { draw.cancel(); renderMarkdown(body, text, true); }
      });
  } catch (err) { body.innerHTML = `<div class="error-box">${esc(err.message)}</div>`; }
  state.chatBusy = false;
}
$("#chat-form").addEventListener("submit", (e) => { e.preventDefault(); ask($("#chat-input").value); });
$("#chat-input").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask($("#chat-input").value); } });
$("#chat-clear").onclick = async () => { await api(`/api/chat/${encodeURIComponent(state.paper.id)}`, { method: "DELETE" }); loadChat(); };

// ---------------- library
async function loadLibrary() {
  const lib = await api("/api/library");
  const el = $("#lib-list");
  if (!lib.length) { el.innerHTML = `<p class="muted">Nothing here yet. Open a paper from the top bar, or save one from Discover.</p>`; return; }
  el.innerHTML = lib.map((p) => `
    <div class="lib-item" data-id="${esc(p.id)}">
      <div class="lib-main">
        <b>${esc(p.title)}</b>
        <span class="muted small">${esc((p.authors || []).slice(0, 3).join(", "))}${(p.authors || []).length > 3 ? " et al." : ""} · ${esc(p.published || "")} ${p.source === "local" ? "· uploaded PDF" : ""}</span>
        <span class="small muted">${p.gist_levels.length ? "Explained at " + p.gist_levels.map((l) => esc(state.config.levels.find((x) => x.id === l)?.label || l)).join(", ") : p.saved && !p.has_pdf ? "Saved for later" : ""}</span>
      </div>
      <button class="small open">${p.has_pdf ? "Open" : "Get the gist"}</button>
      <button class="ghost small del" title="Remove from library">Remove</button>
    </div>`).join("");
  $$(".lib-item").forEach((row) => {
    const p = lib.find((x) => x.id === row.dataset.id);
    $(".open", row).onclick = () => p.has_pdf ? enterReader(p) : openPaper({ query: p.id, paper: p });
    $(".del", row).onclick = async () => { await api(`/api/library/${encodeURIComponent(p.id)}`, { method: "DELETE" }); if (state.paper?.id === p.id) { state.paper = null; $("#tab-reader").disabled = true; } loadLibrary(); };
  });
}

// ---------------- discover: "new" (Hugging Face, upvotes) and "classics" (Semantic Scholar, citations)
const SORTS = {
  new: [["match", "Best match (relevance, then upvotes)"], ["upvotes", "Upvotes"], ["relevance", "Relevance"], ["date", "Newest"]],
  classics: [["citations", "Citations"], ["influential", "Influential citations"], ["date", "Newest"], ["oldest", "Oldest"]],
};
const NOTES = {
  new: "Upvotes are how many people on Hugging Face liked the paper. Relevance is Claude's judgement against your interests.",
  classics: "Influential citations count only papers that build on the work, not ones that just mention it.",
};

function setMode(mode) {
  state.mode = mode;
  localStorage.setItem("discoverMode", mode);
  $$("#d-modes button").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
  $$(".only-new").forEach((e) => e.classList.toggle("hidden", mode !== "new"));
  $$(".only-classics").forEach((e) => e.classList.toggle("hidden", mode !== "classics"));
  $("#f-sort").innerHTML = SORTS[mode].map(([v, l]) => `<option value="${v}">${esc(l)}</option>`).join("");
  $("#f-note").textContent = NOTES[mode];
  loadFeed();
}
$$("#d-modes button").forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));

async function loadFeed() {
  const mode = state.mode;
  const f = await api(`/api/feed?mode=${mode}`);
  if (mode !== state.mode) return;
  state.feed = f.papers;
  state.query = f.query || null;
  if (mode === "classics" && f.query && !$("#d-topic").value) {
    $("#d-topic").value = f.query.topic || "";
    $("#d-from").value = f.query.year_from || "";
    $("#d-to").value = f.query.year_to || "";
  }
  $("#feed-updated").textContent = f.updated ? `Updated ${new Date(f.updated * 1000).toLocaleString()}` : "";
  const tags = [...new Set(state.feed.flatMap((p) => p.tags || []))].sort();
  const sel = $("#f-tag"), v = sel.value;
  sel.innerHTML = `<option value="">All</option>` + tags.map((o) => `<option ${o === v ? "selected" : ""}>${esc(o)}</option>`).join("");
  renderFeed();
}

const num = (n) => (n || 0).toLocaleString();

function renderFeed() {
  const mode = state.mode, text = $("#f-text").value.toLowerCase(), hide = $("#f-hide").checked;
  const rel = +$("#f-rel").value, up = +$("#f-up").value, age = +$("#f-age").value, tag = $("#f-tag").value;
  const code = $("#f-code").checked, cites = +$("#f-cites").value, openable = $("#f-open").checked;
  $("#f-rel-v").textContent = rel;
  const cutoff = age ? new Date(Date.now() - age * 864e5).toISOString().slice(0, 10) : "";
  const list = state.feed.filter((p) =>
    (!text || (p.title + " " + p.abstract + " " + Object.values(p.plain || {}).join(" ")).toLowerCase().includes(text)) &&
    (!hide || !p.in_library) &&
    (mode !== "new" || ((rel <= 1 || (p.relevance || 0) >= rel) && (p.upvotes || 0) >= up &&
      (!cutoff || p.published >= cutoff) && (!tag || (p.tags || []).includes(tag)) && (!code || p.has_code))) &&
    (mode !== "classics" || ((p.citations || 0) >= cites && (!openable || p.openable))));
  const key = {
    match: (p) => (p.relevance || 0) * Math.log10((p.upvotes || 0) + 10),
    upvotes: (p) => p.upvotes || 0, relevance: (p) => p.relevance || 0,
    citations: (p) => p.citations || 0, influential: (p) => p.influential || 0,
    date: (p) => p.published, oldest: (p) => -(+p.published || Infinity),
  }[$("#f-sort").value] || ((p) => 0);
  list.sort((a, b) => (key(b) > key(a) ? 1 : key(b) < key(a) ? -1 : 0));
  $("#feed-count").textContent = state.feed.length ? `${list.length} of ${state.feed.length} papers` : "";
  const el = $("#feed-list");
  if (!state.feed.length) {
    el.innerHTML = mode === "new"
      ? `<div class="empty"><h3>No papers yet</h3><p class="muted">Press <b>Search</b> to get the new papers people are upvoting. With an API key, Claude also judges how relevant each one is to your interests.</p></div>`
      : `<div class="empty"><h3>No classics yet</h3><p class="muted">Type a topic, optionally a range of years, and press <b>Search</b> to see its most cited papers.</p></div>`;
    return;
  }
  if (!list.length) { el.innerHTML = `<p class="muted">No papers match these filters.</p>`; return; }
  const authors = (p) => `<span>${esc(p.authors.slice(0, 3).join(", "))}${p.authors.length > 3 ? " et al." : ""}</span>`;
  const meta = (p) => mode === "new"
    ? `<span><b>${num(p.upvotes)}</b> upvotes</span><span>Relevance <b>${p.relevance || "–"}</b></span>
       ${p.has_code ? `<span>Code</span>` : ""}<span>${esc(p.published)}</span>${authors(p)}`
    : `<span><b>${num(p.citations)}</b> citations</span><span>${num(p.influential)} influential</span>
       <span>${esc(p.published)}</span>${p.venue ? `<span>${esc(p.venue)}</span>` : ""}${authors(p)}`;
  const canOpen = (p) => mode === "new" || p.openable;
  el.innerHTML = list.slice(0, 200).map((p) => `
    <article class="card" data-id="${esc(p.id)}">
      <h3>${canOpen(p) ? `<button class="title">${esc(plainTitle(p) || p.title)}</button>` : esc(plainTitle(p) || p.title)}</h3>
      ${plainTitle(p) ? `<div class="orig-title">${esc(p.title)}</div>` : ""}
      <div class="meta">${meta(p)}</div>
      ${p.why ? `<p class="why">${esc(p.why)}</p>` : ""}
      ${p.abstract ? `<details><summary>Abstract</summary><p class="small">${esc(p.abstract)}</p></details>` : ""}
      <div class="card-actions">
        ${canOpen(p)
          ? `<button class="save" ${p.in_library ? "disabled" : ""}>${p.in_library ? "Saved" : "Save"}</button>`
          : `<span class="muted small">Not on arXiv, so it can't be opened here</span>`}
        <a href="${esc(p.url)}" target="_blank" rel="noopener">${p.url?.includes("arxiv.org") ? "arXiv" : "Semantic Scholar"}</a>
        ${(p.tags || []).length ? `<span class="tag">${(p.tags || []).map(esc).join(", ")}</span>` : ""}
      </div>
    </article>`).join("");
  $$(".card").forEach((c) => {
    const p = state.feed.find((x) => x.id === c.dataset.id);
    if (!$(".title", c)) return;
    $(".title", c).onclick = () => openPaper({ query: p.id, paper: p });
    $(".save", c).onclick = async (e) => { await api("/api/save", { method: "POST", body: JSON.stringify({ paper: p }) }); p.in_library = true; e.target.textContent = "Saved"; e.target.disabled = true; };
  });
}
["#f-text", "#f-up", "#f-rel", "#f-age", "#f-tag", "#f-code", "#f-cites", "#f-open", "#f-hide", "#f-sort"].forEach((s) => $(s).addEventListener("input", renderFeed));

$("#d-run").onclick = async () => {
  const body = state.mode === "new"
    ? { mode: "new", days: +$("#d-days").value }
    : { mode: "classics", topic: $("#d-topic").value.trim(), year_from: $("#d-from").value, year_to: $("#d-to").value };
  if (state.mode === "classics" && !body.topic) return banner("Type a topic first, like “reinforcement learning”.", "warn");
  try {
    const res = await api("/api/discover", { method: "POST", body: JSON.stringify(body) });
    if (res.started === false) banner("A search is already running.", "info");
    pollDiscover(state.mode);
  } catch (err) { banner(err.message); }
};
$("#d-topic").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#d-run").click(); });

// ---------------- plain-English titles
// Saved in the settings so Search on the server skips titles too when this is off.
const plainOn = () => state.config?.plain_titles !== false;
const plainTitle = (p) => (plainOn() && p.plain?.[state.level]) || "";
function showPlainSwitch() {
  $("#f-plain").checked = plainOn();
  $("#d-levels").classList.toggle("hidden", !plainOn());
}
$("#f-plain").addEventListener("change", (e) => {
  state.config.plain_titles = e.target.checked;
  api("/api/config", { method: "POST", body: JSON.stringify({ plain_titles: e.target.checked }) }).catch(() => {});
  showPlainSwitch();
  renderFeed();
  showPlainInReader();
  ensurePlainTitles();
});

function showPlainInReader() {
  const t = state.paper && plainOn() ? state.paper.plain?.[state.level] : "";
  $("#r-plain").textContent = t || "";
  $("#r-plain").classList.toggle("hidden", !t);
}

let titlesBusy = null;
async function ensurePlainTitles() {
  const level = state.level;
  if (!plainOn() || !state.config.has_key || titlesBusy === level) return;
  if (!state.feed.some((p) => !p.plain?.[level])) return;
  titlesBusy = level;
  const note = $("#feed-updated"), was = note.textContent, mode = state.mode;
  note.innerHTML = `<span class="spinner"></span>Simplifying titles…`;
  try {
    const res = await api("/api/plain-titles", { method: "POST", body: JSON.stringify({ level, mode }) });
    if (mode !== state.mode) return;
    state.feed.forEach((p) => { if (res.titles[p.id]) (p.plain = p.plain || {})[res.level] = res.titles[p.id]; });
    if (res.level === state.level) renderFeed();
  } catch (err) { banner(`Couldn't simplify titles: ${err.message}`); }
  finally { titlesBusy = null; if (mode === state.mode) note.textContent = was; }
}

async function pollDiscover(mode = state.mode) {
  $("#d-run").disabled = true; $("#d-run").textContent = "Searching…";
  for (;;) {
    const s = await api("/api/discover/status");
    $("#d-log").innerHTML = s.log.slice(-6).map((l) => `<div>${esc(l)}</div>`).join("");
    if (!s.running) break;
    await new Promise((r) => setTimeout(r, 1200));
  }
  $("#d-run").disabled = false; $("#d-run").textContent = "Search";
  if (mode === state.mode) loadFeed();
}

// ---------------- boot
(async () => {
  await loadConfig();
  setMode(localStorage.getItem("discoverMode") === "classics" ? "classics" : "new");
  const s = await api("/api/discover/status");
  if (s.running) pollDiscover();
})();
