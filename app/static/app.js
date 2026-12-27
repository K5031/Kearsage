const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = window.escapeHtml;

const state = { config: null, feed: [], paper: null, level: "medium", gistAbort: null, chatBusy: false };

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
  if (!state.config.has_key) banner("Add your Anthropic API key to get explanations and AI-ranked papers.", "warn", { label: "Open settings", fn: openSettings });
}

function openSettings() {
  const c = state.config;
  $("#s-key").value = "";
  $("#s-key-hint").textContent = c.has_key ? `Saved key: ${c.key_hint}. Leave blank to keep it.` : "Get one at console.anthropic.com.";
  $("#s-interests").value = c.interests.join("\n");
  $("#s-cats").value = c.categories.join(", ");
  $("#s-level").innerHTML = c.levels.map((l) => `<option value="${l.id}" ${l.id === c.level ? "selected" : ""}>${l.label}</option>`).join("");
  $("#settings").showModal();
}
$("#settings-btn").onclick = openSettings;
$("#settings-form").addEventListener("submit", async (e) => {
  if (e.submitter?.value !== "save") return;
  const body = {
    interests: $("#s-interests").value.split("\n").map((s) => s.trim()).filter(Boolean),
    categories: $("#s-cats").value.split(",").map((s) => s.trim()).filter(Boolean),
    level: $("#s-level").value,
  };
  const key = $("#s-key").value.trim();
  if (key) body.api_key = key;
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

// ---------------- discover
async function loadFeed() {
  const f = await api("/api/feed");
  state.feed = f.papers;
  $("#feed-updated").textContent = f.updated ? `Updated ${new Date(f.updated * 1000).toLocaleString()}` : "";
  const cats = [...new Set(state.feed.flatMap((p) => p.categories))].sort();
  const topics = [...new Set(state.feed.flatMap((p) => p.matched || []))].sort();
  const keep = (sel, opts) => { const v = sel.value; sel.innerHTML = `<option value="">All</option>` + opts.map((o) => `<option ${o === v ? "selected" : ""}>${esc(o)}</option>`).join(""); };
  keep($("#f-cat"), cats);
  keep($("#f-topic"), topics);
  renderFeed();
}

function renderFeed() {
  const text = $("#f-text").value.toLowerCase();
  const imp = +$("#f-imp").value, rel = +$("#f-rel").value, age = +$("#f-age").value;
  const cat = $("#f-cat").value, topic = $("#f-topic").value, code = $("#f-code").checked, hide = $("#f-hide").checked;
  $("#f-imp-v").textContent = imp; $("#f-rel-v").textContent = rel;
  const cutoff = age ? new Date(Date.now() - age * 864e5).toISOString().slice(0, 10) : "";
  let list = state.feed.filter((p) =>
    (!text || (p.title + " " + p.abstract + " " + Object.values(p.plain || {}).join(" ")).toLowerCase().includes(text)) &&
    (imp <= 1 || (p.importance || 0) >= imp) &&
    (rel <= 1 || (p.relevance || 0) >= rel) &&
    (!cutoff || p.published >= cutoff) &&
    (!cat || p.categories.includes(cat)) &&
    (!topic || (p.matched || []).includes(topic)) &&
    (!code || p.has_code) && (!hide || !p.in_library));
  const key = {
    score: (p) => (p.importance || 0) * (p.relevance || 0),
    importance: (p) => p.importance || 0, relevance: (p) => p.relevance || 0,
    date: (p) => p.published, citations: (p) => p.citations || 0,
  }[$("#f-sort").value];
  list.sort((a, b) => (key(b) > key(a) ? 1 : key(b) < key(a) ? -1 : 0));
  $("#feed-count").textContent = state.feed.length ? `${list.length} of ${state.feed.length} papers` : "";
  const el = $("#feed-list");
  if (!state.feed.length) { el.innerHTML = `<div class="empty"><h3>No papers yet</h3><p class="muted">Set your interests in Settings, then press <b>Search</b> to pull recent arXiv papers and have them ranked for you.</p></div>`; return; }
  if (!list.length) { el.innerHTML = `<p class="muted">No papers match these filters.</p>`; return; }
  const score = (label, v) => `<span>${label} <b>${v || "–"}</b></span>`;
  el.innerHTML = list.slice(0, 200).map((p) => `
    <article class="card" data-id="${esc(p.id)}">
      ${plainTitle(p) ? `<h3>${esc(plainTitle(p))}</h3><div class="orig-title">${esc(p.title)}</div>` : `<h3>${esc(p.title)}</h3>`}
      <div class="meta">
        ${score("Importance", p.importance)}${score("Relevance", p.relevance)}
        ${p.citations != null ? `<span>${p.citations} citations</span>` : ""}
        ${p.has_code ? `<span>Code</span>` : ""}
        <span>${esc(p.published)}</span>
        <span>${esc(p.authors.slice(0, 3).join(", "))}${p.authors.length > 3 ? " et al." : ""}</span>
      </div>
      ${p.why ? `<p class="why">${esc(p.why)}</p>` : ""}
      <details><summary>Abstract</summary><p class="small">${esc(p.abstract)}</p></details>
      <div class="card-actions">
        <button class="gist">Get the gist</button>
        <button class="save" ${p.in_library ? "disabled" : ""}>${p.in_library ? "Saved" : "Save"}</button>
        <a href="${esc(p.url)}" target="_blank" rel="noopener">arXiv</a>
        ${(p.tags || []).length ? `<span class="tag">${(p.tags || []).map(esc).join(", ")}</span>` : ""}
      </div>
    </article>`).join("");
  $$(".card").forEach((c) => {
    const p = state.feed.find((x) => x.id === c.dataset.id);
    $(".gist", c).onclick = () => openPaper({ query: p.id, paper: p });
    $(".save", c).onclick = async (e) => { await api("/api/save", { method: "POST", body: JSON.stringify({ paper: p }) }); p.in_library = true; e.target.textContent = "Saved"; e.target.disabled = true; };
  });
}
["#f-text", "#f-imp", "#f-rel", "#f-age", "#f-cat", "#f-topic", "#f-code", "#f-hide", "#f-sort"].forEach((s) => $(s).addEventListener("input", renderFeed));

$("#d-run").onclick = async () => {
  if (!state.config.interests.length) return banner("Add at least one interest in Settings first.", "warn", { label: "Open settings", fn: openSettings });
  const res = await api("/api/discover", { method: "POST", body: JSON.stringify({ days: +$("#d-days").value }) });
  if (res.started === false) banner("A search is already running.", "info");
  pollDiscover();
};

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
  const note = $("#feed-updated"), was = note.textContent;
  note.innerHTML = `<span class="spinner"></span>Simplifying titles…`;
  try {
    const res = await api("/api/plain-titles", { method: "POST", body: JSON.stringify({ level }) });
    state.feed.forEach((p) => { if (res.titles[p.id]) (p.plain = p.plain || {})[res.level] = res.titles[p.id]; });
    if (res.level === state.level) renderFeed();
  } catch (err) { banner(`Couldn't simplify titles: ${err.message}`); }
  finally { titlesBusy = null; note.textContent = was; }
}

async function pollDiscover() {
  $("#d-run").disabled = true; $("#d-run").textContent = "Searching…";
  for (;;) {
    const s = await api("/api/discover/status");
    $("#d-log").innerHTML = s.log.slice(-6).map((l) => `<div>${esc(l)}</div>`).join("");
    if (!s.running) break;
    await new Promise((r) => setTimeout(r, 1200));
  }
  $("#d-run").disabled = false; $("#d-run").textContent = "Search";
  loadFeed();
}

// ---------------- boot
(async () => {
  await loadConfig();
  await loadFeed();
  const s = await api("/api/discover/status");
  if (s.running) pollDiscover();
})();
