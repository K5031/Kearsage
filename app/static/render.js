// Markdown + math + mermaid diagrams + Chart.js charts + verdict cards, safe to call repeatedly while streaming.
(() => {
  const dark = matchMedia("(prefers-color-scheme: dark)").matches;
  mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: dark ? "dark" : "neutral",
                       flowchart: { htmlLabels: false, curve: "basis" } });
  Chart.defaults.color = dark ? "#8d8d90" : "#77777a";
  Chart.defaults.borderColor = dark ? "#2b2b2b" : "#ececea";
  Chart.defaults.plugins.legend.labels.boxWidth = 10;
  Chart.defaults.font.family = getComputedStyle(document.documentElement).getPropertyValue("--font") || "system-ui";
  const PALETTE = dark ? ["#d6d6d4", "#8d8d90", "#5a5a5d", "#b0b0ae", "#707073", "#3f3f42"]
                       : ["#2a2a2a", "#9a9a9c", "#cfcfcd", "#5c5c5e", "#b5b5b3", "#7a7a7c"];

  const svgCache = new Map();
  let mmId = 0;

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // Pull math out before markdown so marked doesn't mangle backslashes/underscores.
  function protectMath(md) {
    const maths = [];
    const parts = md.split(/(```[\s\S]*?(?:```|$))/g); // keep code fences untouched
    const out = parts.map((part) => {
      if (part.startsWith("```")) return part;
      const put = (tex, display) => { maths.push({ tex, display }); return `@@MATH${maths.length - 1}@@`; };
      return part
        .replace(/\$\$([\s\S]+?)\$\$/g, (_, t) => put(t, true))
        .replace(/\\\[([\s\S]+?)\\\]/g, (_, t) => put(t, true))
        .replace(/\\\(([\s\S]+?)\\\)/g, (_, t) => put(t, false))
        .replace(/(^|[^\\$\w])\$(?!\s)([^\n$]+?)(?<!\s)\$(?!\w)/g, (_, pre, t) => pre + put(t, false));
    }).join("");
    return { md: out, maths };
  }

  function restoreMath(html, maths) {
    return html.replace(/@@MATH(\d+)@@/g, (_, i) => {
      const m = maths[+i];
      try { return katex.renderToString(m.tex, { displayMode: m.display, throwOnError: false, output: "html" }); }
      catch { return esc(m.tex); }
    });
  }

  function verdictCard(json) {
    let v;
    try { v = JSON.parse(json); } catch { return null; }
    const score = Math.max(1, Math.min(10, +v.score || 0));
    const list = (arr) => (arr || []).map((x) => `<li>${esc(x)}</li>`).join("");
    const word = score >= 8 ? "Read it" : score >= 6 ? "Probably worth it" : score >= 4 ? "Skim it" : "Probably skip";
    const sub = [v.novelty, v.read_time_min != null && `~${v.read_time_min} min to read`].filter(Boolean).map(esc).join(" · ");
    return `<div class="verdict">
      <div class="v-head">
        <div class="v-score">${score}<span>/10</span></div>
        <div class="v-word">${word}</div>
        <div class="v-sub">${sub}</div>
      </div>
      <p class="v-line">${esc(v.one_line || "")}</p>
      <div class="v-grid">
        <div><h4>Read it if</h4><ul>${list(v.read_if)}</ul></div>
        <div><h4>Skip it if</h4><ul>${list(v.skip_if)}</ul></div>
        <div><h4>You'll need</h4><ul>${list(v.prerequisites)}</ul></div>
        <div><h4>Start with</h4><ul>${list(v.start_with)}</ul></div>
      </div>
    </div>`;
  }

  function themeChart(cfg) {
    cfg.options = cfg.options || {};
    cfg.options.responsive = true;
    cfg.options.maintainAspectRatio = false;
    const many = (cfg.data?.datasets || []).length === 1 && ["pie", "doughnut", "polarArea"].includes(cfg.type);
    (cfg.data?.datasets || []).forEach((ds, i) => {
      const c = PALETTE[i % PALETTE.length];
      if (!ds.backgroundColor) ds.backgroundColor = many ? PALETTE : (cfg.type === "line" || cfg.type === "radar" ? c + "33" : c);
      if (!ds.borderColor) ds.borderColor = c;
      if (cfg.type === "bar" && ds.borderRadius == null) ds.borderRadius = 0;
      if (cfg.type === "bar") ds.maxBarThickness = 36;
    });
    return cfg;
  }

  async function enhance(root, complete) {
    const blocks = [...root.querySelectorAll("pre > code")];
    for (let i = 0; i < blocks.length; i++) {
      const code = blocks[i];
      const lang = (code.className.match(/language-(\w+)/) || [])[1];
      if (!["mermaid", "chart", "verdict"].includes(lang)) continue;
      const pre = code.parentElement;
      const src = code.textContent;
      const isLast = i === blocks.length - 1;
      if (!complete && isLast) { // still streaming in
        pre.outerHTML = `<div class="placeholder">${lang === "verdict" ? "Weighing it up…" : lang === "chart" ? "Plotting a chart…" : "Drawing a diagram…"}</div>`;
        continue;
      }
      if (lang === "verdict") {
        const card = verdictCard(src);
        if (card) pre.outerHTML = card;
      } else if (lang === "chart") {
        let cfg;
        try { cfg = JSON.parse(src); } catch { pre.insertAdjacentHTML("beforebegin", `<p class="muted small">Couldn't draw this chart (bad data):</p>`); continue; }
        const wrap = document.createElement("div");
        wrap.className = "chart";
        const canvas = document.createElement("canvas");
        wrap.appendChild(canvas);
        pre.replaceWith(wrap);
        try { new Chart(canvas, themeChart(cfg)); } catch (e) { wrap.outerHTML = `<p class="muted small">Couldn't draw this chart: ${esc(e.message)}</p>`; }
      } else if (lang === "mermaid") {
        const holder = document.createElement("div");
        holder.className = "diagram";
        pre.replaceWith(holder);
        if (svgCache.has(src)) { holder.innerHTML = svgCache.get(src); continue; }
        try {
          const { svg } = await mermaid.render(`mm${++mmId}`, src);
          svgCache.set(src, svg);
          holder.innerHTML = svg;
        } catch (e) {
          const bad = `<details class="diagram-error"><summary>Diagram couldn't be drawn. Show its source</summary><pre>${esc(src)}</pre></details>`;
          svgCache.set(src, bad);
          holder.innerHTML = bad;
          document.querySelectorAll("body > [id^='dmm']").forEach((n) => n.remove()); // mermaid error leftovers
        }
      }
    }
  }

  // Paper text can steer what Claude writes: no forms, styles or remote images in its output.
  const SANITIZE = { FORBID_TAGS: ["style", "form", "input", "button", "textarea", "select", "img"] };
  window.renderMarkdown = function (el, md, complete = true) {
    const { md: safe, maths } = protectMath(md);
    let html = DOMPurify.sanitize(marked.parse(safe, { gfm: true, breaks: false }), SANITIZE);
    html = restoreMath(html, maths);
    el.innerHTML = html;
    el.querySelectorAll("a[href^='http']").forEach((a) => { a.target = "_blank"; a.rel = "noopener"; });
    return enhance(el, complete);
  };
  window.escapeHtml = esc;
})();
