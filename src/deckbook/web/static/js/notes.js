/**
 * @fileoverview The book-wide note: one long markdown + LaTeX document in a right-hand panel.
 *
 * - Edit ⇄ Rendered toggle (buttons, or ⌃⇧E from anywhere). In Rendered mode, `# 2`,
 *   `## 3.4 Any title`, `[label](#5.4)`, `[](#5.4)` and `[](#eq2.3)` become links that move the
 *   book (see BOOK_SECTIONS, written by the build into each edition's sections.js). Only the
 *   number of a heading counts.
 * - Saved automatically through `deckbook serve` to `notes/notes.md` (api/notes). Each save
 *   names the revision it was edited from, so a stale tab cannot silently overwrite a newer
 *   note: the server refuses and the panel offers "Load theirs" / "Keep mine". Unsaved text is
 *   also kept as a localStorage draft when leaving the page. Opened as a file (no server), the
 *   note lives in localStorage, with Export / Import. Clicking the file name in the status line
 *   lists the .md files in notes/ to switch to, or creates a new one; the choice is remembered
 *   (until the server is restarted with another `--notes-file`, which sets the default).
 *   Unsaved drafts, caret and scroll are kept per file. If the
 *   file is empty and this browser holds a note from browser-only mode, that note moves into it.
 * - `DeckNotes.insertSelection(range)` puts selected book text (math as its TeX source) into the
 *   note, and `DeckNotes.insertLink(range)` links to the section(s) holding it: at the editor's
 *   caret if the panel is open, or at the end if it is closed.
 * - `[p. 12](#reading:p12)` links to page 12 of the PDF edition `reading` (from any edition;
 *   PAGE.pdfs knows where each PDF edition is). In that edition it scrolls the PDF.
 *   `DeckNotes.insertInline(text)` puts such a link (or any inline text) into the note.
 * - `DeckNotes.syncTo(num)` scrolls the note to its heading for book position `num`, or to the
 *   closest numbered heading before it in book order.
 *
 * License: BSD 3-Clause
 */
(() => {
  'use strict';

  //
  // CONSTANTS
  //
  const PAGE = window.DECKBOOK_PAGE;
  const API_URL = `${PAGE.root}api/notes`;
  const LS_CLOSED = `${PAGE.store}-notes-closed`;
  const LS_MODE = `${PAGE.store}-notes-mode`;
  const LS_SCROLL = `${PAGE.store}-notes-scroll`;
  const LS_CARET = `${PAGE.store}-notes-caret`;
  /** An edition with its own note file (`notes_file:`) keeps its own text and file choice. */
  const LS_OWN = PAGE.notesFile ? `-${PAGE.edition}` : '';
  const LS_LOCAL_TEXT = `${PAGE.store}-notes-text${LS_OWN}`;
  const LS_DRAFT = `${PAGE.store}-notes-draft`;
  const LS_PENDING_SYNC = `${PAGE.store}-notes-sync`;
  const LS_FILE_CHOICE = `${PAGE.store}-notes-file${LS_OWN}`;
  /** Layout of the printed note (see printHtml_). */
  const PRINT_CSS = `
    @page { margin: 18mm 16mm; }
    html, body { background: #fff; }
    body { margin: 0; color: #111; font: 11pt/1.55 "Iowan Old Style", Palatino, Georgia, serif; }
    .note { max-width: 46rem; margin: 0 auto; }
    h1 { font-size: 18pt; margin: 1.2em 0 0.4em; } h2 { font-size: 14pt; margin: 1.1em 0 0.35em; }
    h3 { font-size: 12pt; margin: 1em 0 0.3em; }
    h1, h2, h3 { break-after: avoid; } h1:first-child, h2:first-child { margin-top: 0; }
    a { color: #1d4f80; text-decoration: none; } .note-num { margin-right: 0.35em; }
    blockquote { margin: 0.7em 0; padding: 0 0.9em; border-left: 3px solid #ccc; color: #444; }
    code { font: 0.88em "SF Mono", Menlo, monospace; }
    pre { background: #f4f2ec; padding: 0.6em; white-space: pre-wrap; break-inside: avoid; }
    table { border-collapse: collapse; margin: 0.8em 0; font: 10pt/1.45 -apple-system,
      "Helvetica Neue", Arial, sans-serif; break-inside: avoid; }
    th, td { border: 1px solid #bbb; padding: 0.3em 0.65em; vertical-align: top; }
    th { background: #f1efe8; font-weight: 600; }
    .katex-display { break-inside: avoid; }
    img { max-width: 100%; }`;
  const FILES_URL = `${PAGE.root}api/notes/files`;
  /** Same rule as the server's NOTES_FILE_RE. */
  const NOTE_FILE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.md$/;
  /** Quiet time after typing before the note is saved. */
  const SAVE_DELAY_MS = 800;
  /** Wait before retrying a save that failed because the server could not be reached. */
  const RETRY_DELAY_MS = 5000;
  /** Largest body sent with `keepalive` when the page is being left (browser limit 64 KiB). */
  const KEEPALIVE_MAX_CHARS = 60000;
  /** How long an inserted quote stays selected, so you can see where it went. */
  const INSERT_FLASH_MS = 900;
  /** An ATX markdown heading line (`#` … `######`). */
  const HEADING_LINE_RE = /^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/;
  /** A fenced code block's opening or closing line. */
  const FENCE_RE = /^ {0,3}(`{3,}|~{3,})/;
  /** `<a href="#5.4">label</a>`, accepted as another spelling of `[label](#5.4)`. */
  const HTML_LINK_RE = /<a\s+href=(["'])#([^"'\s]+)\1\s*>([\s\S]*?)<\/a>/gi;
  /** Characters compared when mapping a point in the Rendered view back to the markdown. */
  const PLAIN_CHAR_RE = /[\p{L}\p{N}]/u;
  /** Markdown left out of that comparison: math, link targets and HTML tags. */
  const PLAIN_SKIP_RE = new RegExp([
    String.raw`\$\$[\s\S]*?\$\$`, String.raw`\\\[[\s\S]*?\\\]`, String.raw`\\\([\s\S]*?\\\)`,
    String.raw`\$[^$\n]+\$`, String.raw`\]\([^)]*\)`, '<[^>]+>',
  ].join('|'), 'g');
  /** Elements whose text is never copied into the note. */
  const SKIP_SELECTOR = '.katex-mathml, .no-annotate, script, style, textarea, button';
  /** Elements that start a new paragraph when quoting a selection. */
  const BLOCK_TAGS = new Set(['P', 'LI', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'BLOCKQUOTE', 'PRE',
    'TABLE', 'TR', 'UL', 'OL', 'DIV', 'FIGURE', 'FIGCAPTION', 'SECTION', 'ARTICLE']);

  /** `#reading:p12`: page 12 of the PDF edition `reading`. */
  const PDF_LINK_RE = /^([a-z0-9][a-z0-9_-]*):p(\d+)$/;

  const SECTIONS = window.BOOK_SECTIONS || {order: [], items: {}};
  const ORDER_INDEX = new Map(SECTIONS.order.map((num, i) => [num, i]));
  const PAGE_FILE = PAGE.file;

  const panel = document.getElementById('notes-panel');
  const editor = document.getElementById('notes-editor');
  const view = document.getElementById('notes-view');
  const toggleButton = document.getElementById('toggle-notes');
  const statusEl = document.getElementById('notes-status');
  const conflictEl = document.getElementById('notes-conflict');
  const editButton = document.getElementById('notes-edit');
  const renderButton = document.getElementById('notes-render');

  /** @type {'server'|'local'} */
  let storageMode = 'server';
  /** Revision of the note on the server that the editor's text was edited from. */
  let revision = '';
  /** The text as last saved (or loaded). */
  let savedText = '';
  /** The other version while a conflict is waiting for "Load theirs" / "Keep mine". */
  let conflict = null;
  let saveTimer = 0;
  /** The save in flight, if any. */
  let saving = null;
  /** Set when a save is asked for while one is running. */
  let saveAgain = false;
  let resizer = null;
  /** Set once the note has been loaded, so early events don't save an empty note. */
  let ready = false;
  /** Name of the server's note file (`--notes-file`), e.g. "notes.md". */
  let noteFile = 'notes.md';
  /** Set when a browser-only note is being moved into an empty note file. */
  let movingLocalNote = false;
  /** The default note file: the edition's `notes_file:`, else the server's `--notes-file`. */
  let serverDefault = 'notes.md';
  /** The notes folder's name, as the server reports it (for the file label). */
  let notesFolder = 'notes';

  //
  // PUBLIC (entry point and API)
  //
  async function init() {
    if (!panel || !editor || !view) return;
    resizer = window.setupPanelResizer({
      handle: document.getElementById('notes-resizer'),
      panel,
      cssVar: '--notes-w',
      setting: 'notesW',
      closedClass: 'notes-closed',
      maxWidth: () => window.BOOK_LAYOUT.isNarrow() ? window.innerWidth :
          window.innerWidth - window.BOOK_LAYOUT.sidebarWidth() - commentsWidth_() -
          window.BOOK_LAYOUT.mainMinPx(),
    });
    setMode_(readStorage_(LS_MODE) === 'render' ? 'render' : 'edit', false);
    restoreClosed_();
    if (window.NARROW_LAYOUT) window.NARROW_LAYOUT.addEventListener('change', restoreClosed_);
    wireUi_();
    await load_();
    ready = true;
    if (movingLocalNote) {
      await save_();
      if (!isDirty_() && !conflict) {
        writeStorage_(LS_LOCAL_TEXT, null);
        setStatus_('saved', 'saved (moved here from this browser)');
      }
    }
    restoreCaret_();
    if (isOpen()) afterOpen_();
  }

  /** @return {boolean} Whether the notes panel is open. */
  function isOpen() {
    return !document.body.classList.contains('notes-closed');
  }

  function open() {
    setClosed_(false);
  }

  function close() {
    setClosed_(true);
  }

  function toggle() {
    setClosed_(isOpen());
  }

  /**
   * Flips between Edit and Rendered (⌃⇧E). Closed panel: opens it in Edit mode. Edit gets the
   * keyboard focus, with the caret where it was; Rendered gets it too, so the arrows scroll it.
   */
  function toggleMode() {
    const toEdit = !isOpen() || currentMode_() === 'render';
    if (!isOpen()) open();
    setMode_(toEdit ? 'edit' : 'render', true);
    (toEdit ? editor : view).focus({preventScroll: true});
  }

  /**
   * Saves now if there are unsaved changes (used before leaving the page).
   * @return {!Promise<void>}
   */
  async function flush() {
    if (!ready) return;
    clearTimeout(saveTimer);
    if (saving) await saving;
    if (isDirty_() && !conflict) await save_();
  }

  /**
   * Scrolls the note to its heading for book position `num` (see `pickHeading`). With the
   * panel closed, the target is remembered and applied when it next opens.
   * @param {string} num A chapter or section number, e.g. "3" or "3.4".
   */
  function syncTo(num) {
    if (!isOpen()) {
      writeStorage_(LS_PENDING_SYNC, num);
      return;
    }
    applySync_(num);
  }

  /**
   * Remembers a sync target for the next page (used just before keyboard navigation leaves).
   * @param {string} num
   */
  function syncAfterNavigation(num) {
    writeStorage_(LS_PENDING_SYNC, num);
  }

  /**
   * "→ Note": puts a selection from the book into the note as plain markdown, with math as TeX,
   * as its own paragraph(s). Open panel: at the editor's caret; closed panel: at the end. Opens
   * the panel and switches to Edit mode.
   * @param {!Range} range The selection, inside the chapter text.
   */
  function insertSelection(range) {
    const text = rangeToMarkdown_(range);
    if (text) insertBlock_(text, isOpen());
  }

  /**
   * "Link → Note": puts links to the section(s) holding a selection into the note, e.g.
   * `[§2.5 Sampling with the Cholesky factor](#2.5)`, one per section the selection touches.
   * Open panel: inline at the editor's caret; closed panel: on a new line at the end.
   * @param {!Range} range The selection, inside the chapter text.
   */
  function insertLink(range) {
    const nums = sectionsOf_(range);
    if (!nums.length) return;
    insertInline_(nums.map((num) => `[${labelFor_(num)}](#${num})`).join(', '), isOpen());
  }

  //
  // INTERNAL — headings and links
  //
  /**
   * The book number a heading's text stands for: `5.4 Big Frog House` → "5.4", `3` → "3",
   * `B.4 …` / `Appendix B …` → "B.4" / "B". A bare letter counts only alone (`# B`), so
   * `# A quick thought` is not Appendix A.
   * @param {string} text Heading text (without the #s).
   * @return {?string}
   */
  function headingNumber_(text) {
    const t = text.trim();
    let m = /^Appendix\s+([A-Z])(?:\.(\d+))?[.:]?(?=$|\s)/.exec(t);
    if (m) return m[2] ? `${m[1]}.${m[2]}` : m[1];
    m = /^(\d+(?:\.\d+)?|[A-Z]\.\d+)[.:]?(?=$|\s)/.exec(t);
    if (m) return m[1];
    m = /^([A-Z])$/.exec(t);
    return m ? m[1] : null;
  }

  /**
   * Numbered `#` / `##` headings of the note, in order, ignoring fenced code.
   * @param {string} text The note.
   * @return {!Array<{num: string, offset: number}>} `offset` is where the line starts.
   */
  function noteHeadings_(text) {
    const out = [];
    let fence = null;
    let offset = 0;
    for (const line of text.split('\n')) {
      const fenceMatch = FENCE_RE.exec(line);
      if (fence) {
        if (fenceMatch && fenceMatch[1][0] === fence[0] && fenceMatch[1].length >= fence.length) {
          fence = null;
        }
      } else if (fenceMatch) {
        fence = fenceMatch[1];
      } else {
        const m = HEADING_LINE_RE.exec(line);
        const num = m && m[1].length <= 2 ? headingNumber_(m[2]) : null;
        if (num) out.push({num, offset});
      }
      offset += line.length + 1;
    }
    return out;
  }

  /**
   * The note heading to show for book position `num`: its own heading if the note has one,
   * otherwise the closest numbered heading before it in book order (3.4 → 3.3 → … → 3 → the
   * last chapter-2 heading → …). The first of equal headings wins.
   * @param {string} num
   * @param {string} text The note.
   * @return {?{num: string, offset: number}}
   */
  function pickHeading(num, text) {
    const target = ORDER_INDEX.get(num);
    if (target === undefined) return null;
    let best = null;
    let bestIndex = -1;
    for (const h of noteHeadings_(text)) {
      const i = ORDER_INDEX.get(h.num);
      if (i === undefined || i > target || i <= bestIndex) continue;
      best = h;
      bestIndex = i;
    }
    return best;
  }

  /**
   * @param {string} num
   * @return {string} URL of a book position, e.g. "05_gp_regression.html#5-4-…".
   */
  function urlFor_(num) {
    const item = SECTIONS.items[num];
    return item.anchor ? `${item.page}#${item.anchor}` : item.page;
  }

  /**
   * Text shown for an empty link `[](#num)`.
   * @param {string} num
   * @return {string}
   */
  function labelFor_(num) {
    const item = SECTIONS.items[num];
    if (item.kind === 'equation') return item.title;
    if (item.kind === 'chapter') return `Chapter ${num}: ${item.title}`;
    if (item.kind === 'appendix') return `Appendix ${num}: ${item.title}`;
    return `§${num} ${item.title}`;
  }

  /** @param {string} num @return {string} Tooltip for a number that is not in the book. */
  function missingText_(num) {
    return num.startsWith('eq') ? `No equation (${num.slice(2)}) in the book` :
        `No chapter or section ${num} in the book`;
  }

  /** Renders the note into the Rendered view, with book links. */
  function render_() {
    const text = editor.value;
    if (!text.trim()) {
      view.innerHTML = '<p class="empty">Nothing here yet. Switch to Edit and start writing, or ' +
          'select text in the book and press → Note.</p>';
      return;
    }
    renderInto_(view, text);
  }

  /**
   * Renders note markdown into an element: markdown + LaTeX, numbered headings and `#N.M` /
   * `#eqN.M` links turned into links to the book.
   * @param {!Element} container
   * @param {string} text
   */
  function renderInto_(container, text) {
    container.innerHTML = window.renderMarkdownMath(text.replace(HTML_LINK_RE, '[$3](#$2)'));
    for (const h of container.querySelectorAll(':scope > h1, :scope > h2')) linkHeading_(h);
    for (const a of container.querySelectorAll('a[href]')) {
      if (a.classList.contains('note-link')) continue;
      const href = a.getAttribute('href');
      if (!href.startsWith('#')) {
        a.target = '_blank';
        a.rel = 'noopener';
        continue;
      }
      const num = decodeURIComponent(href.slice(1));
      const pdf = PDF_LINK_RE.exec(num);
      if (pdf && pdf[1] in PAGE.pdfs) {
        a.classList.add('note-link', 'pdf-link');
        a.dataset.pdf = pdf[1];
        a.dataset.pdfPage = pdf[2];
        a.href = `${PAGE.root}${PAGE.pdfs[pdf[1]]}index.html#page=${pdf[2]}`;
        if (!a.textContent.trim()) a.textContent = `p. ${pdf[2]}`;
      } else if (pdf) {
        a.classList.add('note-missing');
        a.title = `No PDF edition called ${pdf[1]}`;
        if (!a.textContent.trim()) a.textContent = href;
      } else if (SECTIONS.items[num]) {
        a.classList.add('note-link');
        a.dataset.target = num;
        a.href = urlFor_(num);
        if (!a.textContent.trim() && !a.querySelector('.katex')) a.textContent = labelFor_(num);
      } else {
        a.classList.add('note-missing');
        a.title = missingText_(num);
        if (!a.textContent.trim()) a.textContent = href;
      }
    }
  }

  /** Follows a PDF page link: scrolls this PDF edition, or saves the note and opens the PDF. */
  async function openPdfLink_(a) {
    if (window.DeckPdf && window.DeckPdf.edition === a.dataset.pdf) {
      window.DeckPdf.goToPage(Number(a.dataset.pdfPage));
      history.replaceState(null, '', `#page=${a.dataset.pdfPage}`);
      return;
    }
    await Promise.race([flush(), new Promise((resolve) => setTimeout(resolve, 2000))]);
    location.href = a.href;
  }

  /** Makes a numbered heading of the rendered note a link to its place in the book. */
  function linkHeading_(h) {
    const num = headingNumber_(h.textContent);
    if (!num) return;
    h.dataset.num = num;
    const item = SECTIONS.items[num];
    if (!item) {
      h.classList.add('note-missing');
      h.title = missingText_(num);
      return;
    }
    const a = document.createElement('a');
    a.className = 'note-link';
    a.dataset.target = num;
    a.href = urlFor_(num);
    a.title = `Go to ${labelFor_(num)}`;
    if (h.textContent.trim() === num) {
      a.innerHTML = `<span class="note-num"></span>`;
      a.firstChild.textContent = num;
      a.append(item.title);
    } else {
      a.append(...h.childNodes);
    }
    h.replaceChildren(a);
  }

  /**
   * Scrolls the note to the heading `pickHeading` chooses for `num`.
   * @param {string} num
   * @param {boolean=} flash Flash the heading (Rendered mode).
   */
  function applySync_(num, flash = true) {
    const h = pickHeading(num, editor.value);
    if (!h) return;
    if (currentMode_() === 'edit') {
      editor.scrollTop = Math.max(0, editorOffsetTop_(h.offset) - editorPadTop_());
      saveScroll_();
      return;
    }
    const el = [...view.querySelectorAll(':scope > h1[data-num], :scope > h2[data-num]')]
        .find((e) => e.dataset.num === h.num);
    if (!el) return;
    view.scrollTop += el.getBoundingClientRect().top - view.getBoundingClientRect().top - 8;
    if (flash) {
      el.classList.remove('note-target');
      void el.offsetWidth;  // restart the flash
      el.classList.add('note-target');
    }
    saveScroll_();
  }

  //
  // INTERNAL — quoting a selection
  //
  /**
   * Turns a selection in the book into markdown: text as plain text, each formula (touched at
   * all) as its TeX source, paragraphs separated by blank lines.
   * @param {!Range} range
   * @return {string}
   */
  function rangeToMarkdown_(range) {
    const rootNode = range.commonAncestorContainer;
    const root = rootNode.nodeType === Node.ELEMENT_NODE ? rootNode : rootNode.parentElement;
    const mathAncestor = root.closest('.math-inline, .math-display');
    if (mathAncestor) return mathMarkdown_(mathAncestor);
    const PARA = '\u0000';
    const BREAK = '\u0001';
    const parts = [];
    const walk = (node) => {
      if (!range.intersectsNode(node)) return;
      if (node.nodeType === Node.TEXT_NODE) {
        let s = node.data;
        if (node === range.endContainer) s = s.slice(0, range.endOffset);
        if (node === range.startContainer) s = s.slice(range.startOffset);
        parts.push(s.replace(/\s+/g, ' '));
        return;
      }
      if (node.nodeType !== Node.ELEMENT_NODE || node.matches(SKIP_SELECTOR)) return;
      if (node.matches('.math-inline, .math-display')) {
        const md = mathMarkdown_(node);  // the whole formula, even if only part was selected
        parts.push(node.classList.contains('math-display') ? `${PARA}${md}${PARA}` : md);
        return;
      }
      if (node.tagName === 'BR') {
        parts.push(node.closest('.textLayer') ? ' ' : BREAK);  // a PDF line end is a space
        return;
      }
      const block = BLOCK_TAGS.has(node.tagName);
      if (block) parts.push(PARA);
      if (node.tagName === 'TD' || node.tagName === 'TH') parts.push(' ');
      for (const child of node.childNodes) walk(child);
      if (block) parts.push(PARA);
    };
    walk(root);
    return parts.join('')
        .replace(/[^\S\n]+/g, ' ')
        .replace(new RegExp(`\\s*${BREAK}\\s*`, 'g'), '\n')
        .replace(new RegExp(`\\s*${PARA}[\\s${PARA}]*`, 'g'), '\n\n')
        .split('\n').map((line) => line.trim()).join('\n')
        .trim();
  }

  /**
   * @param {!Element} el A `.math-inline` / `.math-display` element (deckbook.js keeps its TeX in
   *     `data-tex`).
   * @return {string} `$tex$` or `$$tex$$`, on one line so it can sit in a quote.
   */
  function mathMarkdown_(el) {
    const tex = (el.dataset.tex || el.textContent).replace(/\s*\n\s*/g, ' ').trim();
    return el.classList.contains('math-display') ? `$$${tex}$$` : `$${tex}$`;
  }

  /**
   * The sections a selection touches, in book order: the one it starts in (or the chapter,
   * before the first section), then every section whose heading lies inside the selection.
   * @param {!Range} range
   * @return {!Array<string>} Empty on pages that are not part of the book (the index).
   */
  function sectionsOf_(range) {
    const start = range.startContainer;
    let first = null;
    const later = [];
    for (const num of SECTIONS.order) {
      const item = SECTIONS.items[num];
      if (item.page !== PAGE_FILE) continue;
      if (!item.anchor) {
        first = first || num;
        continue;
      }
      const el = document.getElementById(item.anchor);
      if (!el) continue;
      if (el === start || el.compareDocumentPosition(start) & Node.DOCUMENT_POSITION_FOLLOWING) {
        first = num;
      } else if (range.intersectsNode(el)) {
        later.push(num);
      }
    }
    return first ? [first, ...later] : later;
  }

  /**
   * Puts a block of markdown into the note as its own paragraph(s).
   * @param {string} block
   * @param {boolean} atCaret Insert at the editor's caret (true) or at the end (false).
   */
  function insertBlock_(block, atCaret) {
    const value = editor.value;
    const start = atCaret ? editor.selectionStart : value.length;
    const end = atCaret ? editor.selectionEnd : value.length;
    const before = value.slice(0, start);
    const after = value.slice(end);
    const prefix = !before || before.endsWith('\n\n') ? '' : before.endsWith('\n') ? '\n' : '\n\n';
    const suffix = !after ? '\n' : after.startsWith('\n\n') ? '' :
        after.startsWith('\n') ? '\n' : '\n\n';
    placeText_(start, end, prefix, block, suffix);
  }

  /**
   * Puts a short piece of markdown (a link) into the note. At the caret it goes inline, with a
   * space added where it would touch a word; at the end it starts a new line.
   * @param {string} piece
   * @param {boolean} atCaret Insert at the editor's caret (true) or at the end (false).
   */
  function insertInline_(piece, atCaret) {
    const value = editor.value;
    const start = atCaret ? editor.selectionStart : value.length;
    const end = atCaret ? editor.selectionEnd : value.length;
    let prefix = '';
    let suffix = '';
    if (atCaret) {
      if (start > 0 && !/\s|[([]/.test(value[start - 1])) prefix = ' ';
      if (end < value.length && !/\s|[.,;:!?)\]]/.test(value[end])) suffix = ' ';
    } else {
      prefix = !value || value.endsWith('\n') ? '' : '\n';
      suffix = '\n';
    }
    placeText_(start, end, prefix, piece, suffix);
  }

  /**
   * Replaces `start..end` of the note with `prefix + text + suffix`, opening the panel in Edit
   * mode, then briefly selects `text` so you can see where it went, and hands the keyboard back
   * to the book.
   */
  function placeText_(start, end, prefix, block, suffix) {
    open();
    setMode_('edit', true);
    editor.focus({preventScroll: true});
    editor.setSelectionRange(start, end);
    const text = prefix + block + suffix;
    // execCommand keeps the insert on the editor's undo stack (⌘Z takes it back).
    if (!document.execCommand('insertText', false, text)) {
      editor.setRangeText(text, start, end, 'end');
      editor.dispatchEvent(new Event('input', {bubbles: true}));
    }
    const blockStart = start + prefix.length;
    const blockEnd = blockStart + block.length;
    editor.setSelectionRange(blockStart, blockEnd);
    revealInEditor_(blockStart, blockEnd);
    // A panel that was closed is still sliding open; measure again once it has its width.
    setTimeout(() => revealInEditor_(blockStart, blockEnd), 260);
    setTimeout(() => {
      const untouched = editor.selectionStart === blockStart && editor.selectionEnd === blockEnd;
      if (!untouched) return;
      editor.setSelectionRange(blockEnd, blockEnd);
      saveCaret_();
      if (document.activeElement === editor) editor.blur();  // hand the keyboard back
    }, INSERT_FLASH_MS);
  }

  /**
   * Double-click in the Rendered view: switch to Edit with the caret at the place in the
   * markdown that was clicked, and that line at the same height in the panel.
   * @param {number} x
   * @param {number} y
   */
  function editAtPoint_(x, y) {
    const offset = sourceOffsetAt_(x, y);
    const fromTop = y - view.getBoundingClientRect().top;
    window.getSelection().removeAllRanges();  // the double-click selected a word
    setMode_('edit', true);
    editor.focus({preventScroll: true});
    if (offset === null) return;
    editor.setSelectionRange(offset, offset);
    editor.scrollTop = Math.max(0, editorOffsetTop_(offset) - fromTop);
    saveCaret_();
    saveScroll_();
  }

  /**
   * The offset in the note's markdown of a point in the Rendered view. The rendered text and the
   * markdown are compared as letters and digits only (markdown syntax, link targets and math
   * dropped), and the text just before the point is looked up in the markdown, with the text
   * just after it to choose between repeats. A click on math finds its LaTeX instead.
   * @param {number} x
   * @param {number} y
   * @return {?number} null if the point is not on the note's text.
   */
  function sourceOffsetAt_(x, y) {
    const hit = caretAt_(x, y);
    if (!hit || !view.contains(hit.node)) return null;
    const source = editor.value;
    const katexEl = (hit.node.nodeType === Node.ELEMENT_NODE ? hit.node :
        hit.node.parentElement).closest('.katex');
    const plain = plainSource_(source);
    const {before, after, total} = viewTextAround_(hit, katexEl);
    const guess = total ? before.length / total : 0;  // where in the note, as a fraction
    let at = matchPlain_(plain.text, before, after, guess);
    at = at === null ? Math.round(guess * source.length) : plain.map[at];
    if (katexEl) {
      const tex = (katexEl.querySelector('annotation') || {}).textContent;
      const found = tex ? nearestIndex_(source, tex.trim(), at) : -1;
      if (found >= 0) return found;
    }
    return Math.min(source.length, at);
  }

  /** @return {?{node: !Node, offset: number}} The text position under a point. */
  function caretAt_(x, y) {
    if (document.caretPositionFromPoint) {
      const pos = document.caretPositionFromPoint(x, y);
      return pos ? {node: pos.offsetNode, offset: pos.offset} : null;
    }
    if (document.caretRangeFromPoint) {
      const range = document.caretRangeFromPoint(x, y);
      return range ? {node: range.startContainer, offset: range.startOffset} : null;
    }
    return null;
  }

  /**
   * The markdown reduced to lower-case letters and digits, with math, link targets and HTML
   * tags left out, and a map from each kept character to the offset just after it.
   * @param {string} source
   * @return {{text: string, map: !Array<number>}}
   */
  function plainSource_(source) {
    const skip = new Uint8Array(source.length);
    for (const m of source.matchAll(PLAIN_SKIP_RE)) skip.fill(1, m.index, m.index + m[0].length);
    let text = '';
    const map = [];
    for (let i = 0; i < source.length; i++) {
      if (skip[i] || !PLAIN_CHAR_RE.test(source[i])) continue;
      text += source[i].toLowerCase();
      map.push(i + 1);
    }
    return {text, map};
  }

  /**
   * The rendered note's letters and digits before and after a point (math left out, as in
   * plainSource_).
   * @param {{node: !Node, offset: number}} hit
   * @param {?Element} katexEl Math the point is on: its text counts as "after".
   * @return {{before: string, after: string, total: number}}
   */
  function viewTextAround_(hit, katexEl) {
    const walker = document.createTreeWalker(view, NodeFilter.SHOW_TEXT);
    let before = '';
    let after = '';
    let seen = false;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (node.parentElement.closest('.katex')) {
        if (katexEl && katexEl.contains(node)) seen = true;
        continue;
      }
      const text = node.textContent;
      if (!seen && node === hit.node) {
        before += plainOf_(text.slice(0, hit.offset));
        after += plainOf_(text.slice(hit.offset));
        seen = true;
      } else if (seen) {
        after += plainOf_(text);
      } else {
        before += plainOf_(text);
      }
    }
    return {before, after, total: before.length + after.length};
  }

  /** @return {string} The letters and digits of a string, lower-cased. */
  function plainOf_(text) {
    let out = '';
    for (const ch of text) if (PLAIN_CHAR_RE.test(ch)) out += ch.toLowerCase();
    return out;
  }

  /**
   * Finds where `before` ends in `plain`, using the longest tail of `before` that is found,
   * then the most matching `after` characters, then nearness to `guess` (a fraction of the
   * note) to choose between repeats.
   * @return {?number} Index in `plain` of the last matched character, or null.
   */
  function matchPlain_(plain, before, after, guess) {
    if (!before) return null;
    for (const len of [40, 24, 14, 8, 4]) {
      const tail = before.slice(-len);
      if (tail.length < Math.min(len, before.length)) continue;
      let best = null;
      for (let i = plain.indexOf(tail); i >= 0; i = plain.indexOf(tail, i + 1)) {
        const end = i + tail.length;
        let same = 0;
        while (same < 40 && same < after.length && plain[end + same] === after[same]) same++;
        const score = same * 1000 - Math.abs(end / Math.max(1, plain.length) - guess) * 100;
        if (!best || score > best.score) best = {end, score};
      }
      if (best) return best.end - 1;
      if (tail.length === before.length) break;
    }
    return null;
  }

  /** @return {number} The occurrence of `needle` in `text` nearest to `near`, or -1. */
  function nearestIndex_(text, needle, near) {
    let best = -1;
    for (let i = text.indexOf(needle); i >= 0; i = text.indexOf(needle, i + 1)) {
      if (best < 0 || Math.abs(i - near) < Math.abs(best - near)) best = i;
    }
    return best;
  }

  /** Scrolls the editor so the text between two offsets is in view. */
  function revealInEditor_(from, to) {
    const top = editorOffsetTop_(from);
    const bottom = editorOffsetTop_(to) + parseFloat(getComputedStyle(editor).lineHeight || '20');
    const pad = editorPadTop_();
    if (top - pad < editor.scrollTop || bottom > editor.scrollTop + editor.clientHeight) {
      const fits = bottom - top < editor.clientHeight - 2 * pad;
      editor.scrollTop = Math.max(0, fits ? bottom - editor.clientHeight + pad : top - pad);
    }
    saveScroll_();
  }

  /**
   * Vertical position of a character inside the editor's content, measured on a copy of the
   * textarea (same width, font and wrapping).
   * @param {number} offset
   * @return {number} px from the top of the content (padding included).
   */
  function editorOffsetTop_(offset) {
    const style = getComputedStyle(editor);
    const mirror = document.createElement('div');
    for (const prop of ['boxSizing', 'width', 'paddingTop', 'paddingRight', 'paddingBottom',
      'paddingLeft', 'borderTopWidth', 'borderRightWidth', 'borderBottomWidth',
      'borderLeftWidth', 'borderStyle', 'fontFamily', 'fontSize', 'fontWeight', 'fontStyle',
      'lineHeight', 'letterSpacing', 'wordSpacing', 'tabSize', 'textIndent', 'textTransform']) {
      mirror.style[prop] = style[prop];
    }
    // The textarea's scrollbar takes width from its text; take the same from the copy.
    const scrollbar = editor.offsetWidth - editor.clientWidth -
        parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth);
    mirror.style.paddingRight = `${parseFloat(style.paddingRight) + scrollbar}px`;
    Object.assign(mirror.style, {position: 'absolute', visibility: 'hidden', top: '0',
      left: '-9999px', whiteSpace: 'pre-wrap', overflowWrap: 'break-word', overflow: 'hidden',
      height: 'auto'});
    mirror.textContent = editor.value.slice(0, offset);
    const marker = document.createElement('span');
    marker.textContent = '​';
    mirror.appendChild(marker);
    document.body.appendChild(mirror);
    const top = marker.offsetTop;
    mirror.remove();
    return top;
  }

  /** @return {number} The editor's top padding in px. */
  function editorPadTop_() {
    return parseFloat(getComputedStyle(editor).paddingTop) || 0;
  }

  //
  // INTERNAL — loading and saving
  //
  /**
   * First load: asks the server which files exist and which is the default, picks the file
   * (the remembered choice, unless the server's default changed since), and loads it. Without a
   * server the note lives in localStorage.
   */
  async function load_() {
    let listing = null;
    try {
      const resp = await fetch(FILES_URL, {cache: 'no-store'});
      if (resp.ok) listing = await resp.json();
    } catch (err) {
      listing = null;
    }
    if (!listing || typeof listing.default !== 'string') {
      storageMode = 'local';
      setFileLabel_('this browser only');
      savedText = readStorage_(LS_LOCAL_TEXT) || '';
      editor.value = savedText;
      setStatus_('local', 'note → this browser only (use Export to keep a copy)');
      if (currentMode_() === 'render') render_();
      return;
    }
    serverDefault = PAGE.notesFile || listing.default;
    if (typeof listing.folder === 'string' && listing.folder) notesFolder = listing.folder;
    const choice = readChoice_();
    noteFile = choice && choice.serverDefault === serverDefault ? choice.file : serverDefault;
    if (!(await loadFile_(true)) && noteFile !== serverDefault) {
      noteFile = serverDefault;
      writeStorage_(LS_FILE_CHOICE, null);
      await loadFile_(true);
    }
  }

  /**
   * Loads `noteFile` from the server into the editor, picking up an unsaved draft for it.
   * @param {boolean} allowMove On the first load, an empty file takes over a browser-only note.
   * @return {!Promise<boolean>} Whether the file could be loaded.
   */
  async function loadFile_(allowMove) {
    let server = null;
    try {
      const resp = await fetch(noteUrl_(), {cache: 'no-store'});
      if (resp.ok) server = await resp.json();
    } catch (err) {
      server = null;
    }
    if (!server || typeof server.text !== 'string') {
      setStatus_('error', `could not load ${notesFolder}/${noteFile}`);
      return false;
    }
    conflict = null;
    conflictEl.hidden = true;
    revision = server.revision;
    savedText = server.text;
    editor.value = server.text;
    setFileLabel_(`${notesFolder}/${noteFile}`);
    const localNote = readStorage_(LS_LOCAL_TEXT);
    const draft = readDraft_();
    if (allowMove && !server.text && localNote && localNote.trim()) {
      editor.value = localNote;  // saved by init() once loading is done
      movingLocalNote = true;
      setStatus_('unsaved', 'moving the browser-only note into the file…');
    } else if (draft && draft.text !== server.text) {
      editor.value = draft.text;
      if (draft.base === server.revision) {
        scheduleSave_(0);  // unsaved typing from last time, on top of the current note
      } else {
        showConflict_({text: server.text, revision: server.revision});
      }
    } else {
      writeStorage_(fileKey_(LS_DRAFT), null);
      setStatus_('saved', 'saved');
    }
    if (currentMode_() === 'render') render_();
    return true;
  }

  /**
   * Switches the panel to another note file, saving the current one first. A name that does
   * not exist yet is created as an empty file.
   * @param {string} name e.g. "notes.v2.md"
   */
  async function switchFile_(name) {
    if (storageMode !== 'server' || name === noteFile || conflict) return;
    await flush();
    writeDraft_();  // if the save did not go through, the text waits as this file's draft
    saveCaret_();
    saveScroll_();
    clearTimeout(saveTimer);
    const previous = noteFile;
    noteFile = name;
    if (!(await loadFile_(false))) {
      noteFile = previous;
      await loadFile_(false);
      return;
    }
    if (!revision && !editor.value) {
      try {  // create the empty file, so it shows up in the list
        await fetch(noteUrl_(), {method: 'PUT', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({text: '', base_revision: ''})});
      } catch (err) {
        // It is created by the first save instead.
      }
    }
    writeStorage_(LS_FILE_CHOICE, JSON.stringify({file: name, serverDefault}));
    restoreCaret_();
    if (currentMode_() === 'render') render_();
    const scroll = readScroll_();
    editor.scrollTop = scroll && scroll.edit !== undefined ? scroll.edit : 0;
    view.scrollTop = scroll && scroll.render !== undefined ? scroll.render : 0;
  }

  /** @return {?{file: string, serverDefault: string}} The remembered file choice. */
  function readChoice_() {
    try {
      const choice = JSON.parse(readStorage_(LS_FILE_CHOICE) || 'null');
      return choice && NOTE_FILE_RE.test(choice.file) ? choice : null;
    } catch (err) {
      return null;
    }
  }

  /** @return {string} The notes API URL for the current file. */
  function noteUrl_() {
    return `${API_URL}?file=${encodeURIComponent(noteFile)}`;
  }

  //
  // INTERNAL — the file menu
  //
  /** Opens (or closes) the list of note files under the file name. */
  async function toggleFileMenu_() {
    const menu = document.getElementById('notes-files');
    if (!menu.hidden) {
      closeFileMenu_();
      return;
    }
    if (storageMode !== 'server') return;
    let listing;
    try {
      const resp = await fetch(FILES_URL, {cache: 'no-store'});
      listing = await resp.json();
    } catch (err) {
      setStatus_('error', 'could not list the note files');
      return;
    }
    const list = menu.querySelector('.notes-files-list');
    list.replaceChildren();
    const names = listing.files.map((f) => f.name);
    if (!names.includes(noteFile)) listing.files.push({name: noteFile, size: 0, modified: ''});
    listing.files.sort((a, b) => a.name.localeCompare(b.name));
    for (const f of listing.files) {
      const item = document.createElement('button');
      item.type = 'button';
      item.className = 'notes-files-item';
      item.dataset.file = f.name;
      item.setAttribute('role', 'menuitemradio');
      item.setAttribute('aria-checked', String(f.name === noteFile));
      const name = document.createElement('span');
      name.className = 'name';
      name.textContent = f.name + (f.name === listing.default ? '  (default)' : '');
      const meta = document.createElement('span');
      meta.className = 'meta';
      meta.textContent = describeFile_(f);
      item.append(name, meta);
      item.addEventListener('click', async () => {
        if (refuseSwitch_()) return;
        closeFileMenu_();
        await switchFile_(f.name);
      });
      list.appendChild(item);
    }
    menu.querySelector('.notes-files-error').textContent = '';
    menu.querySelector('input').value = '';
    menu.hidden = false;
    document.getElementById('notes-file').setAttribute('aria-expanded', 'true');
  }

  function closeFileMenu_() {
    document.getElementById('notes-files').hidden = true;
    document.getElementById('notes-file').setAttribute('aria-expanded', 'false');
  }

  /** "Create": switch to a new file named in the menu's box (".md" is added if missing). */
  async function createFromMenu_(ev) {
    ev.preventDefault();
    const menu = document.getElementById('notes-files');
    let name = menu.querySelector('input').value.trim();
    if (name && !name.toLowerCase().endsWith('.md')) name += '.md';
    if (!NOTE_FILE_RE.test(name) || name.includes('..')) {
      menu.querySelector('.notes-files-error').textContent =
          'Use letters, digits, ".", "_" and "-", e.g. notes.v2.md';
      return;
    }
    if (refuseSwitch_()) return;
    closeFileMenu_();
    await switchFile_(name);
  }

  /** @return {boolean} True (with a message in the menu) while a conflict needs an answer. */
  function refuseSwitch_() {
    if (!conflict) return false;
    document.querySelector('#notes-files .notes-files-error').textContent =
        'This note changed somewhere else: choose "Load theirs" or "Keep mine" first.';
    return true;
  }

  /** @return {string} e.g. "2.1 KB · Dec 18, 2026, 3:04 PM", or "new" for a file not saved yet. */
  function describeFile_(f) {
    if (!f.modified) return 'new';
    const size = f.size < 1024 ? `${f.size} B` : `${(f.size / 1024).toFixed(1)} KB`;
    const when = new Date(f.modified).toLocaleString(undefined,
        {dateStyle: 'medium', timeStyle: 'short'});
    return `${size} · ${when}`;
  }

  /** @return {boolean} Whether the editor holds changes that are not saved. */
  function isDirty_() {
    return editor.value !== savedText;
  }

  function scheduleSave_(delay = SAVE_DELAY_MS) {
    clearTimeout(saveTimer);
    if (!ready && delay !== 0) return;
    if (conflict) return;
    saveTimer = setTimeout(() => save_(), delay);
  }

  /**
   * Saves the editor's text. Saves never overlap: a call made while one is running asks the
   * running one to go round again, so each PUT starts from the revision the last one returned.
   * @return {!Promise<void>}
   */
  function save_() {
    if (saving) {
      saveAgain = true;
      return saving;
    }
    saving = (async () => {
      do {
        saveAgain = false;
        await saveOnce_();
      } while (saveAgain && isDirty_() && !conflict);
    })().finally(() => {
      saving = null;
    });
    return saving;
  }

  /** One save of the current text: localStorage, or one PUT to the server. */
  async function saveOnce_() {
    const text = editor.value;
    if (storageMode === 'local') {
      if (writeStorage_(LS_LOCAL_TEXT, text)) {
        savedText = text;
        setStatus_('local', 'note → this browser only (use Export to keep a copy)');
      } else {
        setStatus_('error', 'not saved: browser storage is full or blocked; use Export');
      }
      return;
    }
    if (text === savedText) return;
    setStatus_('saving', 'saving…');
    let resp;
    try {
      resp = await fetch(noteUrl_(), {
        method: 'PUT',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({text, base_revision: revision}),
      });
    } catch (err) {
      writeDraft_();
      setStatus_('error', 'not saved: server unreachable (retrying; your text is kept)');
      clearTimeout(saveTimer);
      saveTimer = setTimeout(() => save_(), RETRY_DELAY_MS);
      return;
    }
    const body = await resp.json().catch(() => ({}));
    if (resp.status === 409) {
      writeDraft_();
      showConflict_({text: body.text, revision: body.revision});
      return;
    }
    if (!resp.ok) {
      writeDraft_();
      setStatus_('error', `not saved: ${body.error || resp.status}`);
      return;
    }
    revision = body.revision;
    savedText = text;
    if (isDirty_()) {
      setStatus_('unsaved', 'unsaved changes');
      scheduleSave_();
    } else {
      writeStorage_(fileKey_(LS_DRAFT), null);
      setStatus_('saved', 'saved');
    }
  }

  /** Checks for a note changed elsewhere (another tab, an edit on disk) when you come back. */
  async function checkForOutsideChange_() {
    if (storageMode !== 'server' || !ready || saving || conflict) return;
    let server;
    try {
      const resp = await fetch(noteUrl_(), {cache: 'no-store'});
      if (!resp.ok) return;
      server = await resp.json();
    } catch (err) {
      return;
    }
    if (server.revision === revision || saving) return;
    if (isDirty_()) {
      showConflict_(server);
      return;
    }
    const scroll = {edit: editor.scrollTop, render: view.scrollTop};
    const caret = [editor.selectionStart, editor.selectionEnd];
    revision = server.revision;
    savedText = server.text;
    editor.value = server.text;
    editor.setSelectionRange(...caret);
    if (currentMode_() === 'render') render_();
    editor.scrollTop = scroll.edit;
    view.scrollTop = scroll.render;
    setStatus_('saved', 'saved (reloaded: changed elsewhere)');
  }

  function showConflict_(theirs) {
    if (theirs.text === editor.value) {  // e.g. our own keepalive save from a page we left
      revision = theirs.revision;
      savedText = theirs.text;
      writeStorage_(fileKey_(LS_DRAFT), null);
      setStatus_('saved', 'saved');
      return;
    }
    clearTimeout(saveTimer);
    conflict = theirs;
    conflictEl.hidden = false;
    setStatus_('error', 'not saved: the note changed elsewhere');
    open();
  }

  /** "Load theirs": drop the text here and take the saved note. */
  function loadTheirs_() {
    if (!conflict) return;
    revision = conflict.revision;
    savedText = conflict.text;
    editor.value = conflict.text;
    conflict = null;
    conflictEl.hidden = true;
    writeStorage_(fileKey_(LS_DRAFT), null);
    if (currentMode_() === 'render') render_();
    setStatus_('saved', 'saved');
  }

  /** "Keep mine": save the text here over the other version. */
  function keepMine_() {
    if (!conflict) return;
    revision = conflict.revision;
    conflict = null;
    conflictEl.hidden = true;
    save_();
  }

  /** Keeps unsaved text in localStorage, so leaving the page or a failed save loses nothing. */
  function writeDraft_() {
    if (storageMode !== 'server' || !isDirty_()) return;
    writeStorage_(fileKey_(LS_DRAFT), JSON.stringify({text: editor.value, base: revision}));
  }

  /** @return {?{text: string, base: string}} */
  function readDraft_() {
    try {
      const draft = JSON.parse(readStorage_(fileKey_(LS_DRAFT)) || 'null');
      return draft && typeof draft.text === 'string' ? draft : null;
    } catch (err) {
      return null;
    }
  }

  /** Last chance to save when the page goes away: a draft, plus a keepalive request. */
  function onPageHide_() {
    saveCaret_();
    saveScroll_();
    if (!ready || storageMode !== 'server' || !isDirty_() || conflict) return;
    writeDraft_();
    if (saving || editor.value.length > KEEPALIVE_MAX_CHARS) return;
    try {
      fetch(noteUrl_(), {
        method: 'PUT',
        keepalive: true,
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({text: editor.value, base_revision: revision}),
      });
    } catch (err) {
      // The draft is kept and saved on the next visit.
    }
  }

  /**
   * The rendered note as a standalone, print-ready HTML page: KaTeX styles, print layout, and
   * links made absolute so they still lead to the book from a PDF (while the server runs).
   * @return {string}
   */
  function printHtml_() {
    const body = document.createElement('div');
    renderInto_(body, editor.value);
    for (const a of body.querySelectorAll('a[href]')) a.setAttribute('href', a.href);
    for (const el of body.querySelectorAll('.note-missing')) el.classList.remove('note-missing');
    const css = new URL(`${PAGE.root}static/vendor/katex/katex.min.css`, location.href).href;
    const title = (storageMode === 'server' ? noteFile : 'notes.md').replace(/\.md$/, '');
    const esc = (t) => t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>${esc(title)}</title><link rel="stylesheet" href="${css}"><style>${PRINT_CSS}</style>
</head><body><main class="note">${body.innerHTML}</main></body></html>`;
  }

  /**
   * "Print": opens the browser's print dialog for the rendered note alone (from there: Save as
   * PDF). The page is laid out in a hidden frame, so the book itself is not printed.
   */
  function printNote_() {
    if (!editor.value.trim()) {
      setStatus_('error', 'nothing to print: the note is empty');
      return;
    }
    const old = document.getElementById('notes-print-frame');
    if (old) old.remove();
    const frame = document.createElement('iframe');
    frame.id = 'notes-print-frame';
    frame.setAttribute('aria-hidden', 'true');
    frame.style.cssText = 'position:fixed;right:0;bottom:0;width:0;height:0;border:0;';
    frame.addEventListener('load', () => {
      const win = frame.contentWindow;
      const fontsReady = win.document.fonts ? win.document.fonts.ready : Promise.resolve();
      fontsReady.then(() => {
        win.focus();
        win.print();
      });
    }, {once: true});
    frame.srcdoc = printHtml_();
    document.body.appendChild(frame);
  }

  function exportNote_() {
    const blob = new Blob([editor.value], {type: 'text/markdown'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = storageMode === 'server' ? noteFile : 'notes.md';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  async function importNote_(file) {
    const text = await file.text();
    if (editor.value.trim() &&
        !confirm(`Replace your whole note with "${file.name}"? Export first to keep a copy.`)) {
      return;
    }
    editor.value = text;
    if (currentMode_() === 'render') render_();
    scheduleSave_(0);
  }

  //
  // INTERNAL — panel, mode and UI
  //
  function wireUi_() {
    toggleButton.addEventListener('click', toggle);
    document.getElementById('close-notes').addEventListener('click', close);
    editButton.addEventListener('click', () => setMode_('edit', true));
    renderButton.addEventListener('click', () => setMode_('render', true));
    document.getElementById('notes-load-theirs').addEventListener('click', loadTheirs_);
    document.getElementById('notes-file').addEventListener('click', toggleFileMenu_);
    document.getElementById('notes-files-new').addEventListener('submit', createFromMenu_);
    document.addEventListener('pointerdown', (ev) => {
      const menu = document.getElementById('notes-files');
      if (!menu.hidden && !ev.target.closest('#notes-files, #notes-file')) closeFileMenu_();
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key !== 'Escape' || document.getElementById('notes-files').hidden) return;
      ev.stopImmediatePropagation();  // only the menu closes, not the notes drawer
      closeFileMenu_();
      document.getElementById('notes-file').focus();
    }, true);
    document.getElementById('notes-keep-mine').addEventListener('click', keepMine_);
    document.getElementById('export-notes').addEventListener('click', exportNote_);
    document.getElementById('print-notes').addEventListener('click', printNote_);
    const fileInput = document.getElementById('import-notes-file');
    document.getElementById('import-notes').addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', async () => {
      if (fileInput.files.length) await importNote_(fileInput.files[0]);
      fileInput.value = '';
    });
    editor.addEventListener('input', () => {
      if (!ready) return;
      setStatus_('unsaved', 'unsaved changes');
      saveCaret_();
      scheduleSave_();
    });
    editor.addEventListener('blur', () => {
      saveCaret_();
      if (ready && isDirty_()) scheduleSave_(0);
    });
    for (const type of ['keyup', 'mouseup', 'select']) editor.addEventListener(type, saveCaret_);
    editor.addEventListener('keydown', (ev) => {
      // ⌘/Ctrl+Enter or ⌘/Ctrl+S: save now (and show it rendered with ⌘/Ctrl+Enter).
      if ((ev.metaKey || ev.ctrlKey) && (ev.key === 's' || ev.key === 'Enter')) {
        ev.preventDefault();
        scheduleSave_(0);
        if (ev.key === 'Enter') setMode_('render', true);
      }
    });
    let scrollTimer = 0;
    const onScroll = () => {
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(saveScroll_, 150);
    };
    editor.addEventListener('scroll', onScroll);
    view.addEventListener('scroll', onScroll);
    view.addEventListener('click', (ev) => {
      const a = ev.target.closest('a');
      if (!a) return;
      if (a.classList.contains('note-missing')) {
        ev.preventDefault();
        return;
      }
      if (!a.classList.contains('note-link') || ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
      ev.preventDefault();
      if (a.dataset.pdf) {
        openPdfLink_(a);
        return;
      }
      if (window.DeckNav) window.DeckNav.goTo(a.dataset.target, {flash: true});
      else location.href = a.href;
    });
    view.addEventListener('dblclick', (ev) => {
      if (!ev.target.closest('a')) editAtPoint_(ev.clientX, ev.clientY);
    });
    const backdrop = document.getElementById('backdrop');
    if (backdrop) backdrop.addEventListener('click', () => {
      if (window.BOOK_LAYOUT.isNarrow()) close();
    });
    document.addEventListener('keydown', (ev) => {
      const typing = ev.target instanceof Element && ev.target.closest('textarea, input');
      if (ev.key === 'Escape' && window.BOOK_LAYOUT.isNarrow() && !typing) close();
    });
    window.addEventListener('focus', checkForOutsideChange_);
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') {
        checkForOutsideChange_();
      } else {
        saveCaret_();
        saveScroll_();
        writeDraft_();
        if (ready && isDirty_() && !conflict) save_();
      }
    });
    window.addEventListener('pagehide', onPageHide_);
  }

  /**
   * Opens or closes the panel. On wide screens the state is remembered across pages; on narrow
   * screens the panel is a drawer that starts closed, and only one drawer is open at a time.
   */
  function setClosed_(closed) {
    const wasOpen = isOpen();
    document.body.classList.toggle('notes-closed', closed);
    toggleButton.setAttribute('aria-pressed', String(!closed));
    if (!window.BOOK_LAYOUT.isNarrow()) writeStorage_(LS_CLOSED, closed ? '1' : '0');
    if (closed) {
      if (wasOpen) {
        saveScroll_();
        if (panel.contains(document.activeElement)) document.activeElement.blur();
      }
      return;
    }
    if (window.BOOK_LAYOUT.isNarrow() && !document.body.classList.contains('panel-closed')) {
      document.getElementById('close-panel').click();
    }
    if (!wasOpen && ready) afterOpen_();
  }

  /** Default: closed; wide screens restore the last state, narrow screens start closed. */
  function restoreClosed_() {
    const closed = window.BOOK_LAYOUT.isNarrow() || readStorage_(LS_CLOSED) !== '0';
    document.body.classList.toggle('notes-closed', closed);
    toggleButton.setAttribute('aria-pressed', String(!closed));
  }

  /** Once the panel has its width: re-render, then apply a pending sync or the saved scroll. */
  function afterOpen_() {
    if (currentMode_() === 'render') render_();
    const pending = readStorage_(LS_PENDING_SYNC);
    writeStorage_(LS_PENDING_SYNC, null);
    const apply = (flash) => (pending ? applySync_(pending, flash) : restoreScroll_());
    requestAnimationFrame(() => apply(false));
    // The panel slides open (0.2 s) and text wraps differently until it has its final width.
    setTimeout(() => {
      if (isOpen()) apply(true);
    }, 260);
  }

  /**
   * @param {'edit'|'render'} mode
   * @param {boolean} remember Save the choice for the next page.
   */
  function setMode_(mode, remember) {
    const toRender = mode === 'render';
    if (toRender) render_();
    editor.hidden = toRender;
    view.hidden = !toRender;
    editButton.setAttribute('aria-pressed', String(!toRender));
    renderButton.setAttribute('aria-pressed', String(toRender));
    if (remember) writeStorage_(LS_MODE, mode);
    restoreScroll_();
  }

  /** @return {'edit'|'render'} */
  function currentMode_() {
    return view.hidden ? 'edit' : 'render';
  }

  function saveScroll_() {
    if (!isOpen()) return;
    const saved = readScroll_() || {};
    saved[currentMode_()] = currentMode_() === 'edit' ? editor.scrollTop : view.scrollTop;
    writeStorage_(fileKey_(LS_SCROLL), JSON.stringify(saved));
  }

  function restoreScroll_() {
    const saved = readScroll_();
    if (!saved || !isOpen()) return;
    if (currentMode_() === 'edit' && saved.edit !== undefined) editor.scrollTop = saved.edit;
    if (currentMode_() === 'render' && saved.render !== undefined) view.scrollTop = saved.render;
  }

  /** @return {?{edit: (number|undefined), render: (number|undefined)}} */
  function readScroll_() {
    try {
      return JSON.parse(readStorage_(fileKey_(LS_SCROLL)) || 'null');
    } catch (err) {
      return null;
    }
  }

  function saveCaret_() {
    const caret = [editor.selectionStart, editor.selectionEnd];
    writeStorage_(fileKey_(LS_CARET), JSON.stringify(caret));
  }

  function restoreCaret_() {
    try {
      const [start, end] = JSON.parse(readStorage_(fileKey_(LS_CARET)) || 'null') || [];
      if (Number.isInteger(start) && Number.isInteger(end)) {
        const n = editor.value.length;
        editor.setSelectionRange(Math.min(start, n), Math.min(end, n));
      }
    } catch (err) {
      // No usable caret saved; inserts go to the start until the editor is clicked.
    }
  }

  /** @return {number} Width of the comments panel's column, 0 when it is closed. */
  function commentsWidth_() {
    if (document.body.classList.contains('panel-closed')) return 0;
    const comments = document.getElementById('comments-panel');
    return comments ? comments.offsetWidth : 0;
  }

  /**
   * Key for a localStorage entry that belongs to the current note file.
   * @param {string} base
   * @return {string}
   */
  function fileKey_(base) {
    return `${base}:${noteFile}`;
  }

  /** @param {string} text Where the note is kept, shown in the panel's status line. */
  function setFileLabel_(text) {
    const label = document.getElementById('notes-file');
    if (!label) return;
    label.querySelector('.label').textContent = text;
    label.disabled = storageMode !== 'server';
  }

  /**
   * @param {'saved'|'saving'|'unsaved'|'error'|'local'} kind
   * @param {string} text
   */
  function setStatus_(kind, text) {
    statusEl.className = `notes-status ${kind}`;
    statusEl.textContent = text;
  }

  function readStorage_(key) {
    try {
      return localStorage.getItem(key);
    } catch (err) {
      return null;
    }
  }

  /** @return {boolean} Whether the write worked (`null` removes the key). */
  function writeStorage_(key, value) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
      return true;
    } catch (err) {
      return false;
    }
  }

  window.DeckNotes = {isOpen, open, close, toggle, toggleMode, flush, syncTo, syncAfterNavigation,
    insertSelection, insertLink, insertInline: (text) => insertInline_(text, isOpen()),
    printHtml: printHtml_, pickHeading, headingNumber: headingNumber_};
  init();
})();
