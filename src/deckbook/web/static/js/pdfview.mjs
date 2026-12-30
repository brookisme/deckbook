/**
 * @fileoverview The PDF edition's viewer (`layout: pdf`), on PDF.js's PDFViewer.
 *
 * - Pages are rendered lazily (the visible ones and their neighbours) with a text layer, so
 *   text can be selected, commented and highlighted as on other pages (annotate.js), and with
 *   the PDF's own annotations shown read-only.
 * - The contents sidebar lists the PDF's outline (if it has one) and its pages.
 * - `#page=N` in the URL opens page N; note links `[p. 3](#reading:p3)` lead here (notes.js).
 * - The page fits the column's width by default. The Width menu (or A− / A+)
 *   sets it to a share of the column instead, kept per edition in the browser; the middle
 *   button goes back to the fit. The width follows the column as panels open and close.
 * - "Export annotated PDF" writes the comments and highlights into a copy of the PDF as
 *   standard PDF annotations (pdf-lib, loaded on first use); the original is never changed.
 *
 * Other scripts use `window.DeckPdf` (set before the `deckpdf-ready` event on document), and
 * hear `deckpdf-textlayer` (detail: {page}) each time a page's text layer is (re)drawn.
 *
 * License: BSD 3-Clause
 */
import '../vendor/pdfjs/pdf.min.mjs';
import {EventBus, PDFLinkService, PDFViewer} from '../vendor/pdfjs/pdf_viewer.mjs';

//
// CONSTANTS
//
const pdfjsLib = globalThis.pdfjsLib;
const PAGE = window.DECKBOOK_PAGE;
const VENDOR = `${PAGE.root}static/vendor/`;
/** Pages ↑ / ↓ move by when the PDF has no outline. */
const PAGE_JUMP = 10;
/** Colours of exported annotations (RGB, 0–1): comments, highlights. */
const COMMENT_COLOR = [1, 0.8, 0.2];
const HIGHLIGHT_COLOR = [0.55, 0.85, 0.45];

const container = document.getElementById('pdf-container');
const viewerEl = document.getElementById('pdf-viewer');
const pageInput = document.getElementById('pdf-page');
const countEl = document.getElementById('pdf-count');
const statusEl = document.getElementById('pdf-status');
const kickerEl = document.querySelector('.topbar .kicker');
const widthSelect = document.getElementById('pdf-width');
const LS_WIDTH = `${PAGE.store}-pdf-width:${PAGE.edition}`;

let pdfDoc = null;
let viewer = null;
/** Page width as a share of the column (1: fit the width). */
let width = 1;
/** Column width the page was last fitted to. */
let fittedTo = 0;
/** Page numbers of the outline entries, sorted, for ↑ / ↓. */
let outlinePages = [];
/** Pages whose text layer turned out empty (scanned). */
const scannedPages = new Set();

//
// PUBLIC
//
const DeckPdf = {
  edition: PAGE.edition,
  /** The PDF's file name (as served next to this page). */
  file: container ? container.dataset.src : '',
  get pageCount() {
    return pdfDoc ? pdfDoc.numPages : 0;
  },
  /** @return {number} The page the reader is on. */
  currentPage() {
    return viewer ? viewer.currentPageNumber : 1;
  },
  /** Scrolls to page `n` (clamped). */
  goToPage(n) {
    if (!viewer || !pdfDoc) return;
    viewer.currentPageNumber = Math.min(pdfDoc.numPages, Math.max(1, Math.round(n)));
  },
  /** @return {?Element} Page `n`'s text layer, if it is drawn now. */
  textLayer(n) {
    const layer = viewerEl.querySelector(`.page[data-page-number="${n}"] .textLayer`);
    return layer && layer.dataset.deckReady === '1' ? layer : null;
  },
  /** @return {number} The page holding a node (0 if none). */
  pageOf(node) {
    const el = node && (node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement);
    const page = el && el.closest('.page[data-page-number]');
    return page ? Number(page.dataset.pageNumber) : 0;
  },
  /** @return {boolean} Whether page `n` has no text (a scan): page comments only. */
  isScanned(n) {
    return scannedPages.has(n);
  },
  /** Handles an arrow key (see keys.js). */
  key(name) {
    const now = this.currentPage();
    if (name === 'ArrowRight') this.goToPage(now + 1);
    else if (name === 'ArrowLeft') this.goToPage(now - 1);
    else if (name === 'ArrowDown') {
      this.goToPage(outlinePages.find((p) => p > now) ?? (outlinePages.length ? now : now +
          PAGE_JUMP));
    } else if (name === 'ArrowUp') {
      const before = outlinePages.filter((p) => p < now);
      this.goToPage(before.length ? before[before.length - 1] :
          outlinePages.length ? now : now - PAGE_JUMP);
    }
  },
  /** Steps the page width up (1) or down (-1) the Width menu, or fits the width (0). */
  zoom(dir) {
    if (!viewer) return;
    const steps = widths_();
    if (dir === 0 || !steps.length) {
      setWidth_(1);
      return;
    }
    const next = dir > 0 ? steps.find((w) => w > width + 1e-9) :
        [...steps].reverse().find((w) => w < width - 1e-9);
    setWidth_(next !== undefined ? next : width);
  },
  /**
   * Page `n`'s text layer drawn off screen at scale 1 (1 px = 1 PDF point), for exporting.
   * @return {!Promise<{element: !Element, viewport: !Object, remove: function()}>}
   */
  async offscreenLayer(n) {
    const page = await pdfDoc.getPage(n);
    const viewport = page.getViewport({scale: 1});
    const holder = document.createElement('div');
    holder.className = 'pdf-offscreen';
    holder.style.cssText = 'position:fixed;left:-100000px;top:0;--scale-factor:1;' +
        '--total-scale-factor:1;--user-unit:1;--scale-round-x:1px;--scale-round-y:1px;' +
        `width:${viewport.width}px;height:${viewport.height}px`;
    const element = document.createElement('div');
    element.className = 'textLayer';
    holder.append(element);
    document.body.append(holder);
    const layer = new pdfjsLib.TextLayer({
      textContentSource: await page.getTextContent(), container: element, viewport});
    await layer.render();
    return {element, viewport, remove: () => holder.remove()};
  },
  /**
   * Converts client rectangles in an off-screen layer to PDF rectangles [x1, y1, x2, y2].
   * @param {!Iterable<!DOMRect>} rects
   * @param {{element: !Element, viewport: !Object}} layer
   * @return {!Array<!Array<number>>}
   */
  toPdfRects(rects, layer) {
    const box = layer.element.getBoundingClientRect();
    const out = [];
    for (const r of rects) {
      if (r.width < 0.5 || r.height < 0.5) continue;
      const [x1, y1] = layer.viewport.convertToPdfPoint(r.left - box.left, r.bottom - box.top);
      const [x2, y2] = layer.viewport.convertToPdfPoint(r.right - box.left, r.top - box.top);
      out.push([Math.min(x1, x2), Math.min(y1, y2), Math.max(x1, x2), Math.max(y1, y2)]);
    }
    return mergeLines_(out);
  },
  /**
   * Downloads a copy of the PDF with these entries as annotations.
   * @param {!Array<{page: number, rects: !Array<!Array<number>>, text: string,
   *     kind: string, author: string, id: string, date: string}>} entries
   * @return {!Promise<number>} How many annotations were written.
   */
  async exportAnnotated(entries) {
    const PDFLib = await loadPdfLib_();
    const bytes = await pdfDoc.getData();
    const out = await PDFLib.PDFDocument.load(bytes, {updateMetadata: false});
    const pages = out.getPages();
    let written = 0;
    for (const entry of entries) {
      const page = pages[entry.page - 1];
      if (!page) continue;
      const dict = annotationDict_(PDFLib, out, page, entry);
      page.node.addAnnot(out.context.register(dict));
      written++;
    }
    const blob = new Blob([await out.save()], {type: 'application/pdf'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = DeckPdf.file.replace(/\.pdf$/i, '') + '-annotated.pdf';
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    return written;
  },
};

//
// INTERNAL — set-up
//
async function init_() {
  if (!container || !pdfjsLib) return;
  window.DeckPdf = DeckPdf;
  pdfjsLib.GlobalWorkerOptions.workerSrc = `${VENDOR}pdfjs/pdf.worker.min.mjs`;
  const eventBus = new EventBus();
  const linkService = new PDFLinkService({eventBus});
  viewer = new PDFViewer({
    container, viewer: viewerEl, eventBus, linkService,
    textLayerMode: 1,
    annotationMode: pdfjsLib.AnnotationMode.ENABLE,
    annotationEditorMode: pdfjsLib.AnnotationEditorType.DISABLE,
  });
  linkService.setViewer(viewer);
  eventBus.on('pagesinit', () => {
    const saved = Number(storageGet_(LS_WIDTH));
    width = saved > 0 ? saved : 1;
    applyWidth_();
    goToHash_();
    // keep the width as the column changes (panels opening and closing, the window resizing)
    new ResizeObserver(() => requestAnimationFrame(() => {
      if (container.clientWidth !== fittedTo) applyWidth_();
    })).observe(container);
  });
  eventBus.on('textlayerrendered', (ev) => {
    const layer = ev.source && ev.source.textLayer && ev.source.textLayer.div;
    if (!layer) return;
    layer.dataset.deckReady = '1';
    if (!layer.textContent.trim()) {
      scannedPages.add(ev.pageNumber);
      if (ev.pageNumber === DeckPdf.currentPage()) showStatus_();
    }
    document.dispatchEvent(new CustomEvent('deckpdf-textlayer', {detail: {page: ev.pageNumber}}));
  });
  eventBus.on('pagechanging', (ev) => showPage_(ev.pageNumber));
  eventBus.on('scalechanging', showZoom_);
  try {
    pdfDoc = await pdfjsLib.getDocument({
      url: container.dataset.src,
      cMapUrl: `${VENDOR}pdfjs/cmaps/`,
      cMapPacked: true,
      standardFontDataUrl: `${VENDOR}pdfjs/standard_fonts/`,
      wasmUrl: `${VENDOR}pdfjs/wasm/`,
    }).promise;
  } catch (err) {
    statusEl.textContent = `Could not open the PDF (${err.message}).`;
    statusEl.classList.add('warn');
    return;
  }
  viewer.setDocument(pdfDoc);
  linkService.setDocument(pdfDoc);
  countEl.textContent = String(pdfDoc.numPages);
  pageInput.max = String(pdfDoc.numPages);
  fillPageList_();
  await fillOutline_();
  wire_();
  showPage_(1);
  document.dispatchEvent(new CustomEvent('deckpdf-ready'));
}

function wire_() {
  pageInput.addEventListener('change', () => DeckPdf.goToPage(Number(pageInput.value) || 1));
  if (widthSelect) {
    widthSelect.addEventListener('change', () => setWidth_(Number(widthSelect.value) || 1));
  }
  const value = document.querySelector('[data-scale-of="book"]');
  if (value) value.title = 'Page width, as a share of the column; click to fit (⌃⇧0)';
  // A− / 100% / A+ zoom the PDF instead of the text (before deckbook.js sees the click).
  document.addEventListener('click', (ev) => {
    const button = ev.target.closest && ev.target.closest('[data-text-size^="book:"]');
    if (!button) return;
    ev.stopImmediatePropagation();
    ev.preventDefault();
    DeckPdf.zoom(Number(button.dataset.textSize.split(':')[1]));
  }, true);
  window.addEventListener('hashchange', goToHash_);
  for (const list of [document.getElementById('pdf-outline'),
    document.getElementById('pdf-page-list')]) {
    if (!list) continue;
    list.addEventListener('click', (ev) => {
      const a = ev.target.closest('a[data-page]');
      if (!a) return;
      ev.preventDefault();
      DeckPdf.goToPage(Number(a.dataset.page));
      history.replaceState(null, '', `#page=${a.dataset.page}`);
    });
  }
}

/** Opens `#page=N` from the URL. */
function goToHash_() {
  const m = /^#page=(\d+)$/.exec(location.hash);
  if (m) DeckPdf.goToPage(Number(m[1]));
}

function fillPageList_() {
  const list = document.getElementById('pdf-page-list');
  if (!list) return;
  const items = [];
  for (let n = 1; n <= pdfDoc.numPages; n++) {
    const li = document.createElement('li');
    const a = document.createElement('a');
    a.href = `#page=${n}`;
    a.dataset.page = String(n);
    a.textContent = `p. ${n}`;
    li.append(a);
    items.push(li);
  }
  list.replaceChildren(...items);
}

/** Lists the outline (bookmarks) in the sidebar, nested, each entry with its page. */
async function fillOutline_() {
  const list = document.getElementById('pdf-outline');
  const head = document.getElementById('pdf-outline-head');
  let outline = null;
  try {
    outline = await pdfDoc.getOutline();
  } catch (err) {
    outline = null;
  }
  if (!list || !outline || !outline.length) return;
  const pages = new Set();
  const build = async (items, into) => {
    for (const item of items) {
      const li = document.createElement('li');
      const page = await destPage_(item.dest);
      const a = document.createElement('a');
      a.textContent = item.title;
      if (page) {
        a.href = `#page=${page}`;
        a.dataset.page = String(page);
        pages.add(page);
      }
      li.append(a);
      if (item.items && item.items.length) {
        const sub = document.createElement('ol');
        sub.className = 'toc-sub';
        await build(item.items, sub);
        li.append(sub);
      }
      into.append(li);
    }
  };
  await build(outline, list);
  outlinePages = [...pages].sort((a, b) => a - b);
  if (head) head.hidden = false;
}

/** @return {!Promise<number>} The page an outline destination points to (0 if unknown). */
async function destPage_(dest) {
  try {
    const explicit = typeof dest === 'string' ? await pdfDoc.getDestination(dest) : dest;
    if (!Array.isArray(explicit)) return 0;
    const ref = explicit[0];
    return typeof ref === 'number' ? ref + 1 : (await pdfDoc.getPageIndex(ref)) + 1;
  } catch (err) {
    return 0;
  }
}

//
// INTERNAL — display
//
function showPage_(n) {
  if (pageInput && document.activeElement !== pageInput) pageInput.value = String(n);
  if (kickerEl) kickerEl.textContent = `p. ${n} of ${DeckPdf.pageCount}`;
  for (const a of document.querySelectorAll('#pdf-page-list a.current')) {
    a.classList.remove('current');
  }
  const link = document.querySelector(`#pdf-page-list a[data-page="${n}"]`);
  if (link) link.classList.add('current');
  showStatus_();
}

function showStatus_() {
  const n = DeckPdf.currentPage();
  statusEl.textContent = scannedPages.has(n) ?
      'No text on this page (a scan?): use + Page comment.' : '';
}

function showZoom_() {
  const value = document.querySelector('[data-scale-of="book"]');
  if (value) value.textContent = `${Math.round(width * 100)}%`;
  if (widthSelect) {
    const match = [...widthSelect.options].find((o) => Math.abs(Number(o.value) - width) < 1e-9);
    if (match) widthSelect.value = match.value;
  }
}

/** @return {!Array<number>} The Width menu's shares, smallest first. */
function widths_() {
  return widthSelect ? [...widthSelect.options].map((o) => Number(o.value)) : [1];
}

/** Sets the page width to `share` of the column, remembers it and redraws. */
function setWidth_(share) {
  width = share;
  storageSet_(LS_WIDTH, String(width));
  applyWidth_();
}

/** Scales the pages to `width` × the column's width. */
function applyWidth_() {
  if (!viewer || !viewer.pagesCount) return;
  fittedTo = container.clientWidth;
  viewer.currentScaleValue = 'page-width';
  if (Math.abs(width - 1) > 1e-9) viewer.currentScale = viewer.currentScale * width;
  showZoom_();
}

//
// INTERNAL — export
//
/** Loads pdf-lib (a classic script setting `window.PDFLib`) the first time it is needed. */
function loadPdfLib_() {
  if (window.PDFLib) return Promise.resolve(window.PDFLib);
  return new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = `${VENDOR}pdf-lib/pdf-lib.min.js`;
    script.onload = () => resolve(window.PDFLib);
    script.onerror = () => reject(new Error('could not load pdf-lib'));
    document.head.append(script);
  });
}

/** A /Highlight annotation (text comments and highlights) or a /Text note (page comments). */
function annotationDict_(PDFLib, doc, page, entry) {
  const {PDFHexString, PDFName} = PDFLib;
  const common = {
    Type: 'Annot',
    Contents: PDFHexString.fromText(entry.text || ''),
    T: PDFHexString.fromText(entry.author || 'deckbook'),
    NM: PDFHexString.fromText(`deckbook-${entry.id}`),
    M: PDFHexString.fromText(pdfDate_(entry.date)),
    F: 4,
    C: entry.kind === 'highlight' ? HIGHLIGHT_COLOR : COMMENT_COLOR,
  };
  if (!entry.rects.length) {
    const {height} = page.getSize();
    return doc.context.obj({
      ...common, Subtype: 'Text', Name: 'Comment', Open: false,
      Rect: [18, height - 42, 42, height - 18],
    });
  }
  const quads = [];
  for (const [x1, y1, x2, y2] of entry.rects) quads.push(x1, y2, x2, y2, x1, y1, x2, y1);
  const rect = [Math.min(...entry.rects.map((r) => r[0])),
    Math.min(...entry.rects.map((r) => r[1])), Math.max(...entry.rects.map((r) => r[2])),
    Math.max(...entry.rects.map((r) => r[3]))];
  const dict = doc.context.obj({...common, Subtype: 'Highlight', Rect: rect, QuadPoints: quads,
    CA: 0.5});
  dict.set(PDFName.of('Subj'), PDFHexString.fromText(
      entry.kind === 'highlight' ? 'Highlight' : 'Comment'));
  return dict;
}

/** @return {string} An ISO date as a PDF date, `D:YYYYMMDDHHmmSSZ`. */
function pdfDate_(iso) {
  const d = iso ? new Date(iso) : new Date();
  const two = (x) => String(x).padStart(2, '0');
  return isNaN(d) ? '' : `D:${d.getUTCFullYear()}${two(d.getUTCMonth() + 1)}` +
      `${two(d.getUTCDate())}${two(d.getUTCHours())}${two(d.getUTCMinutes())}` +
      `${two(d.getUTCSeconds())}Z`;
}

/** Joins rectangles on the same line (one per text node) into one per line. */
function mergeLines_(rects) {
  const sorted = rects.slice().sort((a, b) => b[3] - a[3] || a[0] - b[0]);
  const out = [];
  for (const r of sorted) {
    const last = out[out.length - 1];
    const sameLine = last && Math.abs(last[1] - r[1]) < 2 && Math.abs(last[3] - r[3]) < 2 &&
        r[0] <= last[2] + 4;
    if (sameLine) {
      last[2] = Math.max(last[2], r[2]);
      last[0] = Math.min(last[0], r[0]);
    } else {
      out.push(r.slice());
    }
  }
  return out;
}

//
// INTERNAL — helpers
//
function storageGet_(key) {
  try {
    return localStorage.getItem(key);
  } catch (err) {
    return null;
  }
}

function storageSet_(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (err) {
    // storage unavailable: the zoom is not remembered
  }
}

init_();
