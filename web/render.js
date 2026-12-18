// Runs inside each rendered part: paginate with Paged.js, add running heads,
// then expose layout data (page count, anchor pages, cross-part link boxes).
(async function () {
  try { await main(); } catch (e) { window.__layoutError = String(e && e.stack || e); throw e; }
})();

async function main() {
  const P = window.PART;

  // Index: turn section-title links into page numbers once layout is known.
  if (P.anchors) {
    document.querySelectorAll("a.ixref").forEach((a) => {
      const label = P.anchors[a.getAttribute("href").slice(1)];
      if (label) a.textContent = label;
    });
    document.querySelectorAll(".content p, .content li > p").forEach((p) => {
      const seen = new Set();
      p.querySelectorAll("a.ixref").forEach((a) => {
        if (!seen.has(a.textContent)) return seen.add(a.textContent);
        const prev = a.previousSibling;
        if (prev && prev.nodeType === 3) prev.textContent = prev.textContent.replace(/(,\s*|\s*[–-]\s*)$/, "");
        a.remove();
      });
    });
  }

  await Promise.all([
    '400 10pt "Book Serif"', 'italic 400 10pt "Book Serif"', '600 10pt "Book Serif"',
    '400 10pt "Book Sans"', '600 10pt "Book Sans"', '700 10pt "Book Sans"', 'italic 400 10pt "Book Sans"',
    '400 10pt "Book Mono"',
  ].map((f) => document.fonts.load(f)));
  // unicode-range fonts (Book Serif KR, ~240 subsets) load only for the characters used; paginating
  // before they arrive lays lines out in a fallback font, and the screen then differs from the PDF
  const text = document.body.innerText;
  await Promise.all(['400 10pt "Book Serif KR"', '600 10pt "Book Serif KR"'].map((f) => document.fonts.load(f, text)));
  await document.fonts.ready;
  await Promise.all([...document.images].map((img) => img.complete ? 0 : new Promise((r) => { img.onload = img.onerror = r; })));

  await window.PagedPolyfill.preview();

  const roman = (n) => {
    const t = [[1000, "M"], [900, "CM"], [500, "D"], [400, "CD"], [100, "C"], [90, "XC"], [50, "L"], [40, "XL"], [10, "X"], [9, "IX"], [5, "V"], [4, "IV"], [1, "I"]];
    let s = "";
    for (const [v, r] of t) while (n >= v) { s += r; n -= v; }
    return s;
  };
  const label = (n) => (P.style === "roman" ? roman(n) : String(n));
  const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);

  const pages = [...document.querySelectorAll(".pagedjs_page")];
  pages.forEach((pg, i) => {
    const n = P.start + i;
    if (!P.heads || (i === 0 && P.opener)) return;
    if (pg.classList.contains("pagedjs_blank_page")) return;
    const rh = document.createElement("div");
    const left = n % 2 === 0;
    rh.className = "runhead " + (left ? "rh-left" : "rh-right");
    rh.innerHTML = left
      ? `<span class="folio">${label(n)}</span><span class="bar"></span><span>${esc(P.leftHead)}</span>`
      : `<span>${P.rightHeadHtml}</span><span class="bar"></span><span class="folio">${label(n)}</span>`;
    pg.querySelector(".pagedjs_pagebox").appendChild(rh);
  });

  const anchors = {};
  const links = [];
  pages.forEach((pg, i) => {
    pg.querySelectorAll(".pagedjs_page_content [id]").forEach((el) => {
      if (!(el.id in anchors)) anchors[el.id] = i;
    });
  });
  pages.forEach((pg, i) => {
    const box = pg.getBoundingClientRect();
    pg.querySelectorAll("a[data-part]").forEach((a) => {
      if (a.dataset.part === P.key) return;
      for (const r of a.getClientRects()) {
        links.push({
          page: i, part: a.dataset.part, target: a.getAttribute("href").slice(1),
          rect: [(r.left - box.left) * 0.75, (r.top - box.top) * 0.75, (r.right - box.left) * 0.75, (r.bottom - box.top) * 0.75],
        });
      }
    });
  });
  // for the PDF view (pdfview.js): where each anchor sits on its page and every link's boxes, in pt
  const anchorY = {};
  const viewLinks = [];
  pages.forEach((pg, i) => {
    const box = pg.getBoundingClientRect();
    pg.querySelectorAll(".pagedjs_page_content [id]").forEach((el) => {
      if (!(el.id in anchorY) && anchors[el.id] === i) anchorY[el.id] = (el.getBoundingClientRect().top - box.top) * 0.75;
    });
    pg.querySelectorAll(".pagedjs_page_content a[href]").forEach((a) => {
      const href = a.getAttribute("href");
      for (const r of a.getClientRects()) {
        viewLinks.push({
          page: i, href, part: a.dataset.part || null,
          rect: [(r.left - box.left) * 0.75, (r.top - box.top) * 0.75, (r.right - box.left) * 0.75, (r.bottom - box.top) * 0.75],
        });
      }
    });
  });
  window.__layout = { pages: pages.length, anchors, links, anchorY, viewLinks };

  // viewer integration
  document.addEventListener("click", (e) => {
    const a = e.target.closest("a");
    if (!a) return;
    const href = a.getAttribute("href") || "";
    if (href.startsWith("#")) {
      e.preventDefault();
      if (a.dataset.part && a.dataset.part !== P.key) {
        parent.postMessage({ type: "goto", part: a.dataset.part, id: href.slice(1) }, "*");
      } else {
        document.getElementById(href.slice(1))?.scrollIntoView({ block: "center" });
      }
    } else if (href) {
      e.preventDefault();
      window.open(href, "_blank", "noopener");
    }
  });
  const target = location.hash.slice(1);
  if (target) document.getElementById(target)?.scrollIntoView({ block: "center" });
  if (parent !== window) parent.postMessage({ type: "rendered", key: P.key, pages: pages.length }, "*");
}
