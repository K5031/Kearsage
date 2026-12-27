// Minimal PDF viewer on PDF.js: works in any web engine (GTK WebKit has no built-in PDF viewer).
(() => {
  let pdfjs = null, doc = null, scale = 1, fitScale = 1, loadToken = 0, scrollBound = false;
  const pages = () => document.getElementById("pdf-pages");

  async function lib() {
    if (!pdfjs) {
      pdfjs = await import("/static/lib/pdf.min.mjs");
      pdfjs.GlobalWorkerOptions.workerSrc = "/static/lib/pdf.worker.min.mjs";
    }
    return pdfjs;
  }

  async function renderPage(holder) {
    if (holder.dataset.done === String(scale)) return;
    holder.dataset.done = String(scale);
    const page = await doc.getPage(+holder.dataset.n);
    const vp = page.getViewport({ scale });
    const dpr = window.devicePixelRatio || 1;
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(vp.width * dpr);
    canvas.height = Math.floor(vp.height * dpr);
    canvas.style.width = `${vp.width}px`;
    canvas.style.height = `${vp.height}px`;
    await page.render({ canvasContext: canvas.getContext("2d"), viewport: vp,
                        transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null }).promise;
    holder.replaceChildren(canvas);
  }

  // Render pages within ~one screen of the visible area.
  function renderVisible() {
    if (!doc) return;
    const box = pages();
    const top = box.scrollTop - box.clientHeight, bottom = box.scrollTop + box.clientHeight * 2;
    for (const h of box.querySelectorAll(".pdf-page")) {
      const y = h.offsetTop - box.offsetTop;
      if (y + h.offsetHeight >= top && y <= bottom) renderPage(h).catch((err) => console.warn("pdf page", err));
    }
  }

  async function layout() {
    const box = pages();
    const keep = box.scrollTop / (box.scrollHeight || 1);
    box.replaceChildren();
    if (!scrollBound) {
      let t = 0;
      box.addEventListener("scroll", () => { clearTimeout(t); t = setTimeout(renderVisible, 60); });
      new ResizeObserver(() => renderVisible()).observe(box);
      scrollBound = true;
    }
    const first = await doc.getPage(1);
    const base = first.getViewport({ scale });
    for (let n = 1; n <= doc.numPages; n++) {
      const h = document.createElement("div");
      h.className = "pdf-page";
      h.dataset.n = n;
      h.style.width = `${base.width}px`;
      h.style.height = `${base.height}px`;
      box.appendChild(h);
    }
    box.scrollTop = keep * box.scrollHeight;
    renderVisible();
    document.getElementById("pdf-zoom").textContent = `${Math.round((scale / fitScale) * 100)}%`;
  }

  window.loadPdf = async function (url) {
    const token = ++loadToken;
    const box = pages();
    box.innerHTML = `<div class="pdf-msg">Loading PDF…</div>`;
    try {
      const lib_ = await lib();
      const d = await lib_.getDocument(url).promise;
      if (token !== loadToken) { d.destroy(); return; }
      doc?.destroy();
      doc = d;
      const first = await doc.getPage(1);
      const w = first.getViewport({ scale: 1 }).width;
      fitScale = scale = Math.max(0.3, (box.clientWidth - 32) / w);
      document.getElementById("pdf-count").textContent = `${doc.numPages} pages`;
      await layout();
    } catch (e) {
      box.innerHTML = `<div class="pdf-msg">Couldn't show the PDF: ${window.escapeHtml(e.message)}</div>`;
    }
  };

  window.zoomPdf = function (dir) {
    if (!doc) return;
    scale = dir === 0 ? fitScale : Math.min(fitScale * 3, Math.max(fitScale * 0.4, scale * (dir > 0 ? 1.2 : 1 / 1.2)));
    layout();
  };
})();
