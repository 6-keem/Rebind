// The reader's view of a typeset part: the PDF Chrome made (exactly what is downloaded), drawn by
// PDF.js. Same page markup as the live layout (.pagedjs_page in .pagedjs_pages), so the reader's
// zoom, spread view and anchor scrolling work unchanged. Text is selectable (PDF.js text layer);
// links and anchors come from the build (VIEW.links / VIEW.anchors, positions in pt).
import * as pdfjs from "/static/vendor/pdfjs/pdf.min.mjs";

pdfjs.GlobalWorkerOptions.workerSrc = "/static/vendor/pdfjs/pdf.worker.min.mjs";

const V = window.VIEW;
const PX = 96 / 72; // CSS px per pt

(async function () {
  const doc = await pdfjs.getDocument({ url: V.pdf, isEvalSupported: false }).promise;
  const first = (await doc.getPage(1)).getViewport({ scale: PX });
  const root = document.documentElement;
  root.style.setProperty("--pagedjs-width", `${first.width}px`);
  root.style.setProperty("--pagedjs-height", `${first.height}px`);

  const box = document.querySelector(".pagedjs_pages");
  const pages = [];
  for (let i = 0; i < doc.numPages; i++) {
    const n = V.start + i;
    const right = V.style === "none" || n % 2 === 1;
    const el = document.createElement("div");
    el.className = `pagedjs_page pv-page ${right ? "pagedjs_right_page" : "pagedjs_left_page"}${i === 0 ? " pagedjs_first_page" : ""}`;
    el.style.width = `${first.width}px`;
    el.style.height = `${first.height}px`;
    el.dataset.index = String(i);
    box.appendChild(el);
    pages.push(el);
  }

  for (const [id, [page, y]] of Object.entries(V.anchors)) {
    const a = document.createElement("span");
    a.id = id;
    a.className = "pv-anchor";
    a.style.top = `${y * PX}px`;
    pages[page]?.appendChild(a);
  }
  for (const l of V.links) {
    const [x0, y0, x1, y1] = l.rect;
    const a = document.createElement("a");
    a.className = "pv-link";
    a.href = l.href;
    if (l.part) a.dataset.part = l.part;
    Object.assign(a.style, {
      left: `${x0 * PX}px`, top: `${y0 * PX}px`, width: `${(x1 - x0) * PX}px`, height: `${(y1 - y0) * PX}px`,
    });
    pages[l.page]?.appendChild(a);
  }

  // draw pages near the viewport, drop the ones far away (canvases are large)
  const zoom = () => parseFloat(root.style.getPropertyValue("--view-zoom")) || 1; // set by the reader
  const quality = () => Math.min(2, Math.max(1, zoom())) * (window.devicePixelRatio || 1);
  const drawn = new Map(); // page element -> quality it was drawn at
  async function draw(el) {
    const q = quality();
    if (drawn.get(el) === q) return;
    drawn.set(el, q);
    const page = await doc.getPage(Number(el.dataset.index) + 1);
    const canvas = document.createElement("canvas");
    const vp = page.getViewport({ scale: PX * q });
    canvas.width = Math.floor(vp.width);
    canvas.height = Math.floor(vp.height);
    canvas.className = "pv-canvas";
    await page.render({ canvas, viewport: vp }).promise;
    if (drawn.get(el) !== q) return; // dropped or redrawn meanwhile
    el.querySelector(".pv-canvas")?.remove();
    el.prepend(canvas);
    if (!el.querySelector(".textLayer")) {
      const layer = document.createElement("div");
      layer.className = "textLayer";
      el.appendChild(layer);
      await new pdfjs.TextLayer({
        textContentSource: page.streamTextContent(), container: layer, viewport: page.getViewport({ scale: PX }),
      }).render();
    }
  }
  function drop(el) {
    drawn.delete(el);
    el.querySelector(".pv-canvas")?.remove();
    el.querySelector(".textLayer")?.remove();
  }
  const visible = new Set();
  const io = new IntersectionObserver((entries) => {
    for (const e of entries) {
      if (e.isIntersecting) { visible.add(e.target); draw(e.target); }
      else { visible.delete(e.target); drop(e.target); }
    }
  }, { rootMargin: "1500px 0px" });
  pages.forEach((el) => io.observe(el));
  // zooming in: draw the near pages again, sharper
  let t;
  new MutationObserver(() => {
    clearTimeout(t);
    t = setTimeout(() => visible.forEach(draw), 250);
  }).observe(root, { attributes: true, attributeFilter: ["style"] });

  document.addEventListener("click", (e) => {
    const a = e.target.closest("a");
    if (!a) return;
    const href = a.getAttribute("href") || "";
    e.preventDefault();
    if (href.startsWith("#")) {
      if (a.dataset.part && a.dataset.part !== V.key) {
        parent.postMessage({ type: "goto", part: a.dataset.part, id: href.slice(1) }, "*");
      } else {
        document.getElementById(href.slice(1))?.scrollIntoView({ block: "center" });
      }
    } else if (href) {
      window.open(href, "_blank", "noopener");
    }
  });

  const target = location.hash.slice(1);
  if (target) document.getElementById(target)?.scrollIntoView({ block: "center" });
  if (parent !== window) parent.postMessage({ type: "rendered", key: V.key, pages: pages.length }, "*");
})();
