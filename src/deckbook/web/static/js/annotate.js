/**
 * @fileoverview Highlights and comments, and the selection toolbar.
 *
 * Select text in the chapter and press "+ Comment" to highlight it and attach a comment, or
 * "Highlight" to mark it without a comment (a different colour). Comments are markdown + LaTeX,
 * with a Rendered/Edit toggle. Clicking a card in the panel scrolls to its text.
 * Each entry has `kind` "comment" (the default, when absent) or "highlight". Its position is
 * stored as the quoted text plus some text before and after it, so it can be found again after
 * small edits to the chapter.
 *
 * Storage: through the server, one comment at a time (create, edit, delete), so readers commenting
 * at once can't overwrite each other. Locally (`deckbook serve`) they go to
 * `comments/<edition id>/<page>.json` in the project. If the server can't be reached (e.g. the page was opened
 * as a file, or the site is on a static host) they are kept in the browser's localStorage and can
 * be exported/imported as JSON.
 *
 * Each edition has its own comments: page ids are `<edition id>/<page>` (`data-comments` on
 * <body>; `comments/<edition id>/<page>.json` locally), and `data-root` on <body> ("../") points
 * the API and login paths back at the site root. Comments a browser kept under the old key
 * (`<page>` at the root, `<edition path>/<page>` elsewhere) move to the new one on first load.
 *
 * The panel's width can be dragged with the handle on its left edge (or set with the arrow keys
 * when the handle has focus; double-click resets it); it is the panelW setting (deckbook.js).
 *
 * The selection toolbar also offers "→ Note" and "Link → Note" when the notes are on (see
 * notes.js). With comments off, only the toolbar is wired.
 *
 * In a PDF edition (`layout: pdf`, see pdfview.mjs) the text is the PDF's text layer, one per
 * page, drawn lazily: a selection stays within one page, the anchor also stores its `page`, and
 * highlights are drawn (or found orphaned) when that page's text layer is drawn. A comment on a
 * page not drawn yet is neither. "+ Page comment" comments on a whole page (anchor with empty
 * `exact`; the only kind on a scanned page), Link → Note inserts `[p. 3](#<edition>:p3)`, and
 * "Export annotated PDF" writes every comment and highlight into a copy of the PDF.
 *
 * Hosted with logins, the server marks <html> with data-auth="on", data-role and data-user.
 * Viewers get no comment tools at all (auth.css hides them; this script does nothing). For
 * commenters, each comment shows its author, and only the author can edit or delete it (the
 * server enforces this too).
 *
 * License: BSD 3-Clause
 */
(() => {
  'use strict';

  //
  // CONSTANTS
  //
  /** Characters of context saved before and after a highlight. */
  const CONTEXT_LEN = 48;
  const PAGE = window.DECKBOOK_PAGE;
  /** Path from this page to the site root ('' or '../' outside the root edition). */
  const SITE_ROOT = PAGE.root;
  const API_ROOT = `${SITE_ROOT}api/comments/`;
  const LS_PREFIX = `${PAGE.store}-comments:`;
  const LS_PANEL = `${PAGE.store}-panel-closed`;
  /** Parts of the page that are never indexed for highlighting. */
  const SKIP_SELECTOR = '.katex-mathml, .no-annotate, script, style, textarea';
  /** This page's comment key: `<edition id>/<stem>` (API path and localStorage key). */
  const PAGE_ID = PAGE.comments;
  /** The key comments were saved under in the browser before they were kept per edition. */
  const OLD_PAGE_ID = PAGE.id;
  const ROOT_EL = document.documentElement;
  /** Whether the server requires logins. */
  const AUTH_ON = ROOT_EL.dataset.auth === 'on';
  const ROLE = ROOT_EL.dataset.role || '';
  const USER = ROOT_EL.dataset.user || '';
  /** Whether this is a PDF edition's viewer. */
  const PDF_MODE = document.body.classList.contains('layout-pdf');

  const article = document.getElementById('chapter');
  const list = document.getElementById('comment-list');
  const tools = document.getElementById('selection-tools');
  const addButton = document.getElementById('add-comment');
  const highlightButton = document.getElementById('add-highlight');
  const statusEl = document.getElementById('storage-status');
  const countEl = document.getElementById('comment-count');

  /** @type {!Array<!Object>} */
  let comments = [];
  /** @type {'server'|'local'} */
  let storageMode = 'server';
  /** Whether loading from the server failed while logins are on (nothing to fall back to). */
  let loadFailed = false;
  /** Offsets of the selection waiting for "+ Comment" / "Highlight", or null. */
  let pendingSelection = null;

  //
  // PUBLIC (entry point)
  //
  /** Loads comments, draws highlights and cards, and wires up the UI. */
  async function init() {
    const logout = document.getElementById('logout');
    if (logout && AUTH_ON) logout.title = USER ? `Signed in as ${USER}. Log out` : 'Log out';
    if (!article || !PAGE_ID || !tools) return;
    if (PDF_MODE) await pdfReady_();
    const commentsOn = Boolean(list) && !(AUTH_ON && ROLE !== 'commenter');  // viewers: none
    if (PDF_MODE) {
      document.addEventListener('deckpdf-textlayer', (ev) => drawPage_(ev.detail.page));
    }
    if (commentsOn) {
      restorePanel_();
      if (window.NARROW_LAYOUT) window.NARROW_LAYOUT.addEventListener('change', restorePanel_);
      wirePanelResizer_();
      await loadComments_();
      drawAll_();
    }
    wireUi_(commentsOn);
  }

  //
  // INTERNAL — text index
  //
  /**
   * Walks the visible text nodes of the article (or of one PDF page's text layer, where a
   * line break `<br>` counts as a space).
   * @param {!Element=} root
   * @return {{text: string, nodes: !Array<{node: !Text, start: number}>}}
   */
  function buildIndex_(root = article) {
    const nodes = [];
    let text = '';
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode(n) {
        if (n.nodeType === Node.ELEMENT_NODE) {
          return n.tagName === 'BR' && PDF_MODE ? NodeFilter.FILTER_ACCEPT :
              NodeFilter.FILTER_SKIP;
        }
        const parent = n.parentElement;
        if (!parent || parent.closest(SKIP_SELECTOR)) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (n.nodeType === Node.ELEMENT_NODE) {
        text += ' ';
        continue;
      }
      nodes.push({node: /** @type {!Text} */ (n), start: text.length});
      text += n.nodeValue;
    }
    return {text, nodes};
  }

  /**
   * Converts a DOM boundary point to an offset in the index text.
   * @param {!Object} index From buildIndex_.
   * @param {!Node} container
   * @param {number} offset
   * @return {number}
   */
  function pointToOffset_(index, container, offset) {
    if (container.nodeType === Node.TEXT_NODE) {
      const hit = index.nodes.find((e) => e.node === container);
      if (hit) return hit.start + offset;
    }
    const point = document.createRange();
    point.setStart(container, offset);
    point.collapse(true);
    for (const entry of index.nodes) {
      if (point.comparePoint(entry.node, 0) >= 0) return entry.start;
    }
    return index.text.length;
  }

  /**
   * Converts the current selection into index offsets, widened to whole math formulas.
   * @return {?{start: number, end: number}}
   */
  function selectionOffsets_() {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return null;
    const range = sel.getRangeAt(0).cloneRange();
    if (!article.contains(range.commonAncestorContainer)) return null;
    if (PDF_MODE) return pdfSelectionOffsets_(range);
    const startMath = closestEl_(range.startContainer, '.katex');
    const endMath = closestEl_(range.endContainer, '.katex');
    if (startMath) range.setStartBefore(startMath);
    if (endMath) range.setEndAfter(endMath);
    const index = buildIndex_();
    const start = pointToOffset_(index, range.startContainer, range.startOffset);
    const end = pointToOffset_(index, range.endContainer, range.endOffset);
    if (end <= start || !index.text.slice(start, end).trim()) return null;
    return {start, end};
  }

  /**
   * A selection in a PDF page's text layer, cut at the end of the page it starts on.
   * @param {!Range} range
   * @return {?{start: number, end: number, page: number}}
   */
  function pdfSelectionOffsets_(range) {
    const layer = closestEl_(range.startContainer, '.textLayer');
    if (!layer) return null;
    if (closestEl_(range.endContainer, '.textLayer') !== layer) {
      range.setEnd(layer, layer.childNodes.length);
    }
    const index = buildIndex_(layer);
    const start = pointToOffset_(index, range.startContainer, range.startOffset);
    const end = pointToOffset_(index, range.endContainer, range.endOffset);
    if (end <= start || !index.text.slice(start, end).trim()) return null;
    return {start, end, page: window.DeckPdf.pageOf(layer)};
  }

  /**
   * @param {!Node} node
   * @param {string} selector
   * @return {?Element}
   */
  function closestEl_(node, selector) {
    const el = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    return el ? el.closest(selector) : null;
  }

  //
  // INTERNAL — anchoring
  //
  /**
   * Builds a text-quote anchor for a span of the index text.
   * @return {{exact: string, prefix: string, suffix: string}}
   */
  function makeAnchor_(text, start, end) {
    return {
      exact: text.slice(start, end),
      prefix: text.slice(Math.max(0, start - CONTEXT_LEN), start),
      suffix: text.slice(end, end + CONTEXT_LEN),
    };
  }

  /**
   * Finds an anchor in the text: among all copies of the quote, the one whose surroundings
   * best match the saved prefix and suffix. Runs of whitespace are treated as a single space,
   * so re-wrapping the chapter's source lines does not lose highlights.
   * @return {?{start: number, end: number}}
   */
  function locateAnchor_(text, anchor) {
    if (!anchor || !anchor.exact) return null;
    const {out, map} = collapseWhitespace_(text);
    const exact = squash_(anchor.exact);
    const prefix = squash_(anchor.prefix || '');
    const suffix = squash_(anchor.suffix || '');
    if (!exact.trim()) return null;
    let best = null;
    let bestScore = -1;
    for (let i = out.indexOf(exact); i !== -1; i = out.indexOf(exact, i + 1)) {
      const score = commonSuffixLen_(out.slice(0, i), prefix) +
          commonPrefixLen_(out.slice(i + exact.length), suffix);
      if (score > bestScore) {
        best = {start: map[i], end: map[i + exact.length - 1] + 1};
        bestScore = score;
      }
    }
    return best;
  }

  /** Collapses whitespace runs to one space. */
  function squash_(s) {
    return s.replace(/\s+/g, ' ');
  }

  /**
   * Collapses whitespace runs to one space, keeping a map from each output character to its
   * position in the input.
   * @return {{out: string, map: !Array<number>}}
   */
  function collapseWhitespace_(text) {
    let out = '';
    const map = [];
    let prevSpace = false;
    for (let i = 0; i < text.length; i++) {
      const isSpace = /\s/.test(text[i]);
      if (isSpace && prevSpace) continue;
      out += isSpace ? ' ' : text[i];
      map.push(i);
      prevSpace = isSpace;
    }
    return {out, map};
  }

  function commonPrefixLen_(a, b) {
    let n = 0;
    while (n < a.length && n < b.length && a[n] === b[n]) n++;
    return n;
  }

  function commonSuffixLen_(a, b) {
    let n = 0;
    while (n < a.length && n < b.length && a[a.length - 1 - n] === b[b.length - 1 - n]) n++;
    return n;
  }

  //
  // INTERNAL — highlight marks
  //
  /** Wraps the text between two offsets in `<mark>` elements for a comment or highlight. */
  function wrapRange_(index, start, end, cid, kind) {
    const targets = index.nodes.filter(
        (e) => e.start < end && e.start + e.node.nodeValue.length > start);
    for (const entry of targets) {
      const s = Math.max(start, entry.start) - entry.start;
      const e = Math.min(end, entry.start + entry.node.nodeValue.length) - entry.start;
      let target = entry.node;
      if (s > 0) target = target.splitText(s);
      if (e - s < target.nodeValue.length) target.splitText(e - s);
      if (!target.nodeValue.trim() && target.parentElement.closest('.katex')) continue;
      const mark = document.createElement('mark');
      mark.className = kind === 'highlight' ? 'annot annot-highlight' : 'annot';
      mark.dataset.cid = cid;
      target.parentNode.insertBefore(mark, target);
      mark.appendChild(target);
    }
  }

  /** Removes the `<mark>` elements of one comment (or all, if cid is omitted) in `root`. */
  function unwrap_(cid, root = article) {
    const sel = cid ? `mark.annot[data-cid="${CSS.escape(cid)}"]` : 'mark.annot';
    for (const mark of root.querySelectorAll(sel)) {
      const parent = mark.parentNode;
      while (mark.firstChild) parent.insertBefore(mark.firstChild, mark);
      parent.removeChild(mark);
      parent.normalize();
    }
  }

  //
  // INTERNAL — drawing
  //
  /** Redraws every highlight and the comment list. */
  function drawAll_() {
    if (PDF_MODE) {
      for (const c of comments) {
        c._orphan = false;
        c._pos = 0;
      }
      for (let n = 1; n <= window.DeckPdf.pageCount; n++) drawPage_(n, false);
      comments.sort((a, b) => pageOf_(a) - pageOf_(b) || a._pos - b._pos ||
          (a.created || '').localeCompare(b.created || ''));
      list.replaceChildren(...comments.map(makeCard_));
      updateStatus_();
      return;
    }
    unwrap_();
    for (const c of comments) {
      const index = buildIndex_();
      const hit = locateAnchor_(index.text, c.anchor);
      c._pos = hit ? hit.start : Infinity;
      c._orphan = !hit;
      if (hit) wrapRange_(index, hit.start, hit.end, c.id, kindOf_(c));
    }
    comments.sort((a, b) => a._pos - b._pos || (a.created || '').localeCompare(b.created || ''));
    list.replaceChildren(...comments.map(makeCard_));
    updateStatus_();
  }

  /**
   * Draws the highlights of one PDF page, if its text layer is drawn, and updates its cards
   * (found, or orphaned).
   * @param {number} n The page.
   * @param {boolean=} cards Update the cards too (not while drawAll_ rebuilds them).
   */
  function drawPage_(n, cards = true) {
    if (!list) return;
    const layer = window.DeckPdf.textLayer(n);
    if (!layer) return;
    unwrap_(undefined, layer);
    for (const c of comments) {
      if (pageOf_(c) !== n || !c.anchor.exact) continue;
      const index = buildIndex_(layer);
      const hit = locateAnchor_(index.text, c.anchor);
      c._orphan = !hit;
      c._pos = hit ? hit.start : 0;
      if (hit) wrapRange_(index, hit.start, hit.end, c.id, kindOf_(c));
      if (!cards) continue;
      const card = list.querySelector(`.card[data-cid="${CSS.escape(c.id)}"]`);
      if (!card) continue;
      card.classList.toggle('orphan', c._orphan);
      const meta = card.querySelector('.meta');
      if (meta) setMeta_(meta, c, c.updated || c.created);
    }
  }

  /** @return {number} A comment's PDF page (0 outside PDF editions). */
  function pageOf_(c) {
    return (c.anchor && Number(c.anchor.page)) || 0;
  }

  /** @return {string} The text a card quotes: the selection, with its page in a PDF. */
  function quoteOf_(c, n) {
    const page = pageOf_(c);
    if (page && !c.anchor.exact) return `Page ${page}`;
    const text = shorten_(c.anchor.exact.replace(/\s+/g, ' '), n);
    return page ? `p. ${page} · ${text}` : text;
  }

  /** @return {!HTMLElement} The card for one comment or highlight. */
  function makeCard_(c) {
    const card = kindOf_(c) === 'highlight' ? makeHighlightCard_(c) : makeCommentCard_(c);
    card.addEventListener('click', (ev) => {
      if (ev.target.closest('button, textarea, a, input')) return;
      if (!window.getSelection().isCollapsed) return;  // the reader is selecting card text
      focusMark_(c.id);
    });
    card.addEventListener('mouseenter', () => setHot_(c.id, true));
    card.addEventListener('mouseleave', () => setHot_(c.id, false));
    return card;
  }

  /** @return {!HTMLElement} A highlight's card: the quoted text and a Delete button. */
  function makeHighlightCard_(c) {
    const card = document.createElement('div');
    card.className = 'card highlight-card' + (c._orphan ? ' orphan' : '');
    card.dataset.cid = c.id;
    card.title = c._orphan ? 'This text is no longer on the page' : 'Show in the text';
    const quote = document.createElement('blockquote');
    quote.className = 'quote';
    quote.textContent = quoteOf_(c, 280);
    const meta = document.createElement('span');
    meta.className = 'meta';
    setMeta_(meta, c, c.created);
    const actions = document.createElement('div');
    actions.className = 'actions';
    if (canEdit_(c)) {
      const del = button_('Delete', 'delete');
      del.addEventListener('click', () => deleteComment_(c.id));
      actions.append(del);
    }
    actions.append(meta);
    card.append(quote, actions);
    return card;
  }

  /** @return {!HTMLElement} A comment's card: quote, rendered/editable body, buttons. */
  function makeCommentCard_(c) {
    const card = document.createElement('div');
    card.className = 'card' + (c._orphan ? ' orphan' : '');
    card.dataset.cid = c.id;

    const quote = document.createElement('blockquote');
    quote.className = 'quote';
    quote.title = c._orphan ? 'This text is no longer on the page' : 'Show in the text';
    quote.textContent = quoteOf_(c, 140);

    const rendered = document.createElement('div');
    rendered.className = 'body-rendered';
    const editor = document.createElement('textarea');
    editor.className = 'body-editor';
    editor.value = c.body;
    editor.placeholder = 'Markdown + LaTeX, e.g. why is $K^{-1}$ symmetric?';
    editor.rows = 5;

    const toggle = button_('Edit', 'toggle');
    const del = button_('Delete', 'delete');
    const meta = document.createElement('span');
    meta.className = 'meta';
    setMeta_(meta, c, c.updated || c.created);
    const actions = document.createElement('div');
    actions.className = 'actions';
    if (canEdit_(c)) actions.append(toggle, del);
    actions.append(meta);

    card.append(quote, rendered, editor, actions);

    const setMode = (editing) => {
      card.classList.toggle('editing', editing);
      toggle.textContent = editing ? 'Rendered' : 'Edit';
      if (editing) {
        editor.focus();
      } else {
        rendered.innerHTML = c.body.trim() ?
            window.renderMarkdownMath(c.body) : '<p class="empty">(empty comment)</p>';
      }
    };
    const commit = async () => {
      if (editor.value === c.body || !canEdit_(c)) return;
      const body = editor.value;
      const how = await tryServer_(async () =>
        Object.assign(c, await api_('PATCH', commentPath_(c.id), {body})));
      if (how === 'failed') {
        editor.value = c.body;
        return;
      }
      if (how === 'local') {
        c.body = body;
        c.updated = new Date().toISOString();
        writeLocal_();
      }
      setMeta_(meta, c, c.updated);
    };
    toggle.addEventListener('click', async () => {
      const editing = card.classList.contains('editing');
      if (editing) await commit();
      setMode(!editing);
    });
    editor.addEventListener('keydown', async (ev) => {
      if ((ev.metaKey || ev.ctrlKey) && ev.key === 'Enter') {
        ev.preventDefault();
        await commit();
        setMode(false);
      } else if (ev.key === 'Escape') {
        editor.value = c.body;
        setMode(false);
      }
    });
    editor.addEventListener('blur', commit);
    del.addEventListener('click', async () => {
      if (c.body.trim() && !confirm('Delete this comment?')) return;
      await deleteComment_(c.id);
    });

    setMode(Boolean(c._startEditing) && canEdit_(c));
    delete c._startEditing;
    return card;
  }

  /** Marks a comment's highlight and card as active. */
  function setHot_(cid, on) {
    for (const m of article.querySelectorAll(`mark.annot[data-cid="${CSS.escape(cid)}"]`)) {
      m.classList.toggle('hot', on);
    }
    const card = list.querySelector(`.card[data-cid="${CSS.escape(cid)}"]`);
    if (card) card.classList.toggle('hot', on);
  }

  /** Scrolls the text to a comment's highlight and flashes it. */
  function focusMark_(cid) {
    const mark = article.querySelector(`mark.annot[data-cid="${CSS.escape(cid)}"]`);
    const c = comments.find((x) => x.id === cid);
    if (PDF_MODE && c && pageOf_(c) && (!mark || !c.anchor.exact)) {
      focusPdfPage_(c);
      return;
    }
    if (!mark) return;
    if (isNarrow_()) setPanelClosed_(true);  // the drawer would cover the text
    mark.scrollIntoView({behavior: 'smooth', block: 'center'});
    flash_(article.querySelectorAll(`mark.annot[data-cid="${CSS.escape(cid)}"]`));
  }

  /** Opens the panel and scrolls to a comment's card. */
  function focusCard_(cid) {
    setPanelClosed_(false);
    const card = list.querySelector(`.card[data-cid="${CSS.escape(cid)}"]`);
    if (!card) return;
    card.scrollIntoView({behavior: 'smooth', block: 'nearest'});
    flash_([card]);
  }

  /** Shows a comment's PDF page, then flashes its highlight once the page's text is drawn. */
  function focusPdfPage_(c) {
    if (isNarrow_()) setPanelClosed_(true);
    window.DeckPdf.goToPage(pageOf_(c));
    if (!c.anchor.exact) return;
    const flashMarks = () => {
      const marks = article.querySelectorAll(`mark.annot[data-cid="${CSS.escape(c.id)}"]`);
      if (!marks.length) return false;
      marks[0].scrollIntoView({behavior: 'smooth', block: 'center'});
      flash_(marks);
      return true;
    };
    if (flashMarks()) return;
    const onLayer = (ev) => {
      if (ev.detail.page === pageOf_(c) && flashMarks()) {
        document.removeEventListener('deckpdf-textlayer', onLayer);
      }
    };
    document.addEventListener('deckpdf-textlayer', onLayer);
    setTimeout(() => document.removeEventListener('deckpdf-textlayer', onLayer), 5000);
  }

  function flash_(elements) {
    for (const el of elements) {
      el.classList.remove('flash');
      void el.offsetWidth;  // restart the animation
      el.classList.add('flash');
    }
  }

  //
  // INTERNAL — creating / deleting
  //
  /**
   * Creates a comment (opened for editing) or a highlight on the pending selection.
   * @param {'comment'|'highlight'} kind
   */
  async function createFromSelection_(kind) {
    if (!pendingSelection) return;
    const {start, end, page} = pendingSelection;
    const layer = page ? window.DeckPdf.textLayer(page) : null;
    if (page && !layer) return;
    const index = buildIndex_(layer || article);
    const anchor = makeAnchor_(index.text, start, end);
    if (page) anchor.page = page;
    window.getSelection().removeAllRanges();
    hideAddButton_();
    await saveNew_({kind, anchor, body: ''});
  }

  /** "+ Page comment": a comment on the PDF page the reader is on, as a whole. */
  async function createPageComment_() {
    const page = window.DeckPdf.currentPage();
    await saveNew_({kind: 'comment', anchor: {exact: '', prefix: '', suffix: '', page},
      body: ''});
  }

  /** Saves a new comment or highlight (server or browser) and opens its card. */
  async function saveNew_(draft) {
    const kind = draft.kind;
    let comment = null;
    const how = await tryServer_(async () => {
      comment = await api_('POST', pagePath_(), draft);
    });
    if (how === 'failed') return;
    if (how === 'local') {
      const now = new Date().toISOString();
      comment = {id: newId_(), ...draft, created: now, updated: now};
    }
    comment._startEditing = kind === 'comment';
    comments.push(comment);
    if (how === 'local') writeLocal_();
    setPanelClosed_(false);
    drawAll_();
    updateStatus_();
    focusCard_(comment.id);
    if (kind !== 'comment') return;
    const editor = list.querySelector(`.card[data-cid="${CSS.escape(comment.id)}"] textarea`);
    if (editor) editor.focus();
  }

  async function deleteComment_(cid) {
    const how = await tryServer_(() => api_('DELETE', commentPath_(cid)));
    if (how === 'failed') return;
    comments = comments.filter((c) => c.id !== cid);
    if (how === 'local') writeLocal_();
    drawAll_();
  }

  function newId_() {
    if (crypto.randomUUID) return crypto.randomUUID();
    return `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
  }

  //
  // INTERNAL — storage
  //
  /** Comments without the in-memory helper fields. */
  function serializable_() {
    return comments.map((c) => {
      const out = {
        id: c.id, kind: kindOf_(c), anchor: c.anchor, body: c.body, created: c.created,
        updated: c.updated,
      };
      if (c.author) out.author = c.author;
      return out;
    });
  }

  /**
   * "Export annotated PDF": every comment and highlight, as annotations in a copy of the PDF.
   * Highlights are placed with each page's text drawn off screen at scale 1.
   */
  async function exportPdf_() {
    const button = document.getElementById('pdf-export');
    button.disabled = true;
    const entries = [];
    let skipped = 0;
    const layers = new Map();
    try {
      for (const c of comments) {
        const page = pageOf_(c);
        if (!page) continue;
        const entry = {page, rects: [], text: c.body || '', kind: kindOf_(c),
          author: c.author || '', id: c.id, date: c.updated || c.created};
        if (c.anchor.exact) {
          if (!layers.has(page)) layers.set(page, await window.DeckPdf.offscreenLayer(page));
          const layer = layers.get(page);
          const index = buildIndex_(layer.element);
          const hit = locateAnchor_(index.text, c.anchor);
          if (!hit) {
            skipped++;
            continue;
          }
          entry.rects = window.DeckPdf.toPdfRects(
              rangeOf_(index, hit.start, hit.end).getClientRects(), layer);
          if (!entry.rects.length) {
            skipped++;
            continue;
          }
        }
        entries.push(entry);
      }
      const written = await window.DeckPdf.exportAnnotated(entries);
      if (skipped) {
        alert(`Wrote ${written} annotation(s); ${skipped} whose text is no longer in the PDF ` +
              'were left out.');
      }
    } catch (err) {
      alert(`Export failed: ${err.message}`);
    } finally {
      for (const layer of layers.values()) layer.remove();
      button.disabled = false;
    }
  }

  /** @return {!Range} A DOM range over index offsets [start, end). */
  function rangeOf_(index, start, end) {
    const range = document.createRange();
    const at = (offset, isEnd) => {
      for (const e of index.nodes) {
        const len = e.node.nodeValue.length;
        if (offset < e.start + len || (isEnd && offset === e.start + len)) {
          return [e.node, Math.max(0, Math.min(len, offset - e.start))];
        }
      }
      const last = index.nodes[index.nodes.length - 1];
      return [last.node, last.node.nodeValue.length];
    };
    range.setStart(...at(start, false));
    range.setEnd(...at(end, true));
    return range;
  }

  /** @return {string} The API path of this page's comments (`paper/<page>` in the paper). */
  function pagePath_() {
    return PAGE_ID.split('/').map(encodeURIComponent).join('/');
  }

  /** @return {string} The API path of one comment. */
  function commentPath_(cid) {
    return `${pagePath_()}/${encodeURIComponent(cid)}`;
  }

  /**
   * Calls the comment API. A lost session sends the reader to the login page.
   * @param {string} method
   * @param {string} path Relative to API_ROOT.
   * @param {?Object=} body Sent as JSON.
   * @return {!Promise<*>} The decoded JSON reply.
   */
  async function api_(method, path, body = null) {
    const resp = await fetch(API_ROOT + path, {
      method,
      cache: 'no-store',
      headers: body ? {'Content-Type': 'application/json'} : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    if (resp.status === 401 && AUTH_ON) {
      location.href = `${SITE_ROOT}login?next=${encodeURIComponent(location.pathname)}`;
      throw new Error('logged out');
    }
    if (method === 'DELETE' && resp.status === 404) return {};  // already gone
    if (!resp.ok) {
      let message = '';
      try {
        message = (await resp.json()).error;
      } catch (err) {
        message = '';
      }
      throw new Error(message || `HTTP ${resp.status}`);
    }
    return resp.json();
  }

  /**
   * Runs a server operation if comments are on the server.
   * @param {function(): !Promise<*>} op
   * @return {!Promise<'ok'|'local'|'failed'>} 'local': do it in this browser instead (no
   *     server, or it failed without logins); 'failed': it failed and nothing should change.
   */
  async function tryServer_(op) {
    if (storageMode !== 'server') return 'local';
    try {
      await op();
      updateStatus_();
      return 'ok';
    } catch (err) {
      if (AUTH_ON) {
        alert(`Could not save the comment (${err.message}). Reload the page and try again.`);
        return 'failed';
      }
      storageMode = 'local';
      alert(`Could not save to the server (${err.message}). ` +
            'Comments are now kept in this browser only — use Export to keep a copy.');
      return 'local';
    }
  }

  async function loadComments_() {
    try {
      if (location.protocol === 'file:') throw new Error('opened as a file');
      comments = await api_('GET', pagePath_());
      storageMode = 'server';
    } catch (err) {
      if (AUTH_ON) {
        comments = [];
        loadFailed = true;
        return;
      }
      storageMode = 'local';
      comments = readLocal_();
    }
  }

  function readLocal_() {
    try {
      const old = localStorage.getItem(LS_PREFIX + OLD_PAGE_ID);
      if (old && OLD_PAGE_ID !== PAGE_ID && !localStorage.getItem(LS_PREFIX + PAGE_ID)) {
        localStorage.setItem(LS_PREFIX + PAGE_ID, old);  // saved before comments were per edition
        localStorage.removeItem(LS_PREFIX + OLD_PAGE_ID);
      }
      return JSON.parse(localStorage.getItem(LS_PREFIX + PAGE_ID) || '[]');
    } catch (err) {
      return [];
    }
  }

  function writeLocal_() {
    localStorage.setItem(LS_PREFIX + PAGE_ID, JSON.stringify(serializable_()));
    updateStatus_();
  }

  function updateStatus_() {
    countEl.textContent = comments.length ? `(${comments.length})` : '';
    if (loadFailed) {
      statusEl.textContent = 'comments unavailable';
      statusEl.title = 'Could not load comments from the server; reload to try again.';
      statusEl.className = 'storage-status warn';
    } else if (storageMode === 'server' && AUTH_ON) {
      statusEl.textContent = `commenting as ${USER}`;
      statusEl.title = 'Comments are shared with everyone who logs in to comment. ' +
          'You can edit and delete your own.';
      statusEl.className = 'storage-status ok';
    } else if (storageMode === 'server') {
      statusEl.textContent = 'comments → server';
      statusEl.title = `Saved to comments/${PAGE_ID}.json on the server`;
      statusEl.className = 'storage-status ok';
    } else {
      statusEl.textContent = 'comments → this browser only';
      statusEl.title = 'Run `deckbook serve` to save comments into the project; ' +
          'use Export to keep a copy.';
      statusEl.className = 'storage-status warn';
    }
  }

  function exportComments_() {
    const blob = new Blob([JSON.stringify(serializable_(), null, 2) + '\n'],
        {type: 'application/json'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${PAGE_ID.replace(/\//g, '-')}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  async function importComments_(file) {
    let incoming;
    try {
      incoming = JSON.parse(await file.text());
      if (!Array.isArray(incoming)) throw new Error('expected a JSON list');
    } catch (err) {
      alert(`Import failed: ${err.message}`);
      return;
    }
    const known = new Set(comments.map((c) => c.id));
    const fresh = incoming.filter((c) => c && c.id && c.anchor && !known.has(c.id))
        .map((c) => ({...c, kind: kindOf_(c), body: String(c.body ?? '')}));
    let added = 0;
    const how = await tryServer_(async () => {
      for (const c of fresh) {
        comments.push(await api_('POST', pagePath_(),
            {kind: c.kind, anchor: c.anchor, body: c.body}));
        added++;
      }
    });
    if (how === 'local') {
      comments.push(...fresh.slice(added));
      added = fresh.length;
      writeLocal_();
    }
    drawAll_();
    alert(`Imported ${added} comment(s).`);
  }

  //
  // INTERNAL — UI wiring
  //
  /** @param {boolean} commentsOn Whether to wire the comment tools and panel too. */
  function wireUi_(commentsOn) {
    document.addEventListener('mouseup', (ev) => {
      if (tools.contains(ev.target)) return;
      setTimeout(() => updateAddButton_(ev), 0);
    });
    document.addEventListener('keyup', (ev) => {
      if (ev.shiftKey) setTimeout(() => updateAddButton_(null), 0);
    });
    tools.addEventListener('mousedown', (ev) => ev.preventDefault());  // keep the selection
    const noteButton = document.getElementById('add-to-note');
    if (noteButton) noteButton.addEventListener('click', () => insertIntoNote_('text'));
    const linkButton = document.getElementById('add-link-to-note');
    if (linkButton) linkButton.addEventListener('click', () => insertIntoNote_('link'));
    if (PDF_MODE) {
      const pageButton = document.getElementById('pdf-page-comment');
      const exportButton = document.getElementById('pdf-export');
      if (!commentsOn) {
        for (const b of [pageButton, exportButton]) if (b) b.remove();
      } else {
        if (pageButton) pageButton.addEventListener('click', createPageComment_);
        if (exportButton) exportButton.addEventListener('click', exportPdf_);
      }
    }
    if (!commentsOn) {
      for (const b of [addButton, highlightButton]) if (b) b.remove();
      return;
    }
    addButton.addEventListener('click', () => createFromSelection_('comment'));
    highlightButton.addEventListener('click', () => createFromSelection_('highlight'));
    article.addEventListener('click', (ev) => {
      const mark = ev.target.closest && ev.target.closest('mark.annot');
      if (mark && window.getSelection().isCollapsed) focusCard_(mark.dataset.cid);
    });
    article.addEventListener('mouseover', (ev) => {
      const mark = ev.target.closest && ev.target.closest('mark.annot');
      if (mark) setHot_(mark.dataset.cid, true);
    });
    article.addEventListener('mouseout', (ev) => {
      const mark = ev.target.closest && ev.target.closest('mark.annot');
      if (mark) setHot_(mark.dataset.cid, false);
    });
    document.getElementById('toggle-panel').addEventListener('click', () =>
      setPanelClosed_(!document.body.classList.contains('panel-closed')));
    document.getElementById('close-panel').addEventListener('click', () => setPanelClosed_(true));
    const backdrop = document.getElementById('backdrop');
    if (backdrop) backdrop.addEventListener('click', () => setPanelClosed_(true));
    document.addEventListener('keydown', (ev) => {
      const typing = ev.target instanceof Element && ev.target.closest('textarea');
      if (ev.key === 'Escape' && isNarrow_() && !typing) {
        setPanelClosed_(true);
      }
    });
    document.getElementById('export-comments').addEventListener('click', exportComments_);
    const fileInput = document.getElementById('import-file');
    document.getElementById('import-comments').addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', async () => {
      if (fileInput.files.length) await importComments_(fileInput.files[0]);
      fileInput.value = '';
    });
  }

  function updateAddButton_(ev) {
    pendingSelection = selectionOffsets_();
    if (!pendingSelection) {
      hideAddButton_();
      return;
    }
    if (!tools.querySelector('button')) return;  // nothing to offer
    const rect = window.getSelection().getRangeAt(0).getBoundingClientRect();
    const x = ev ? ev.clientX : rect.right;
    tools.hidden = false;  // measure it before placing it
    const toolsWidth = tools.offsetWidth || 300;
    tools.style.left = `${Math.min(window.innerWidth - toolsWidth - 8, Math.max(8, x + 8))}px`;
    tools.style.top = `${Math.max(8, rect.top - 40)}px`;
  }

  /**
   * "→ Note" (the selected text) or "Link → Note" (links to its sections) into the book-wide
   * note; see notes.js.
   * @param {'text'|'link'} what
   */
  function insertIntoNote_(what) {
    const selection = window.getSelection();
    if (!pendingSelection || !selection.rangeCount || !window.DeckNotes) return;
    const range = selection.getRangeAt(0).cloneRange();
    const page = pendingSelection.page;
    hideAddButton_();
    selection.removeAllRanges();
    if (what === 'link' && page) {
      window.DeckNotes.insertInline(`[p. ${page}](#${PAGE.edition}:p${page})`);
    } else if (what === 'link') {
      window.DeckNotes.insertLink(range);
    } else {
      window.DeckNotes.insertSelection(range);
    }
  }

  /** Waits until the PDF viewer (pdfview.mjs, a module that runs after this script) is ready. */
  function pdfReady_() {
    if (window.DeckPdf && window.DeckPdf.pageCount) return Promise.resolve();
    return new Promise((resolve) => {
      document.addEventListener('deckpdf-ready', () => resolve(), {once: true});
    });
  }

  function hideAddButton_() {
    tools.hidden = true;
    pendingSelection = null;
  }

  /**
   * Shows or hides the comments panel. On narrow screens it is a drawer over the text, and its
   * state is not saved, so the reader's wide-screen choice is kept.
   */
  function setPanelClosed_(closed) {
    document.body.classList.toggle('panel-closed', closed);
    document.getElementById('toggle-panel').setAttribute('aria-pressed', String(!closed));
    // Narrow screens show one drawer at a time.
    if (!closed && isNarrow_() && window.DeckNotes && window.DeckNotes.isOpen()) {
      window.DeckNotes.close();
    }
    if (!isNarrow_()) storageSet_(LS_PANEL, closed ? '1' : '0');
  }

  /** Applies the saved panel state on wide screens; narrow screens start with it closed. */
  function restorePanel_() {
    setPanelClosed_(isNarrow_() || storageGet_(LS_PANEL) === '1');
  }

  /** The comments panel's drag handle; see setupPanelResizer in deckbook.js. */
  function wirePanelResizer_() {
    window.setupPanelResizer({
      handle: document.getElementById('panel-resizer'),
      panel: document.getElementById('comments-panel'),
      cssVar: '--panel-w',
      setting: 'panelW',
      closedClass: 'panel-closed',
      // Comments come before notes: only the sidebar and the text column limit them.
      maxWidth: () => window.BOOK_LAYOUT.isNarrow() ? window.innerWidth * 0.92 :
          window.innerWidth - window.BOOK_LAYOUT.sidebarWidth() - window.BOOK_LAYOUT.mainMinPx(),
    });
  }

  /** @return {boolean} Whether the panels are drawers over the text (see deckbook.js). */
  function isNarrow_() {
    return Boolean(window.NARROW_LAYOUT && window.NARROW_LAYOUT.matches);
  }

  //
  // INTERNAL — small helpers
  //
  function button_(label, cls) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = `btn small ${cls}`;
    b.textContent = label;
    return b;
  }

  /** @return {boolean} Whether the reader may edit or delete this entry. */
  function canEdit_(c) {
    return !AUTH_ON || (ROLE === 'commenter' && c.author === USER);
  }

  /** Fills a card's meta line: the author (when logins are on) and a date. */
  function setMeta_(meta, c, iso) {
    meta.replaceChildren();
    if (c.author) {
      const who = document.createElement('span');
      who.className = 'author';
      who.textContent = c.author;
      meta.append(who, ' · ');
    }
    meta.append(c._orphan ? 'text not found' : formatDate_(iso));
  }

  /** @return {'comment'|'highlight'} An entry's kind; entries saved before kinds are comments. */
  function kindOf_(c) {
    return c.kind === 'highlight' ? 'highlight' : 'comment';
  }

  function shorten_(s, n) {
    return s.length > n ? `${s.slice(0, n - 1)}…` : s;
  }

  function formatDate_(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    return isNaN(d) ? '' : d.toLocaleString(undefined, {dateStyle: 'medium', timeStyle: 'short'});
  }

  init();
})();
