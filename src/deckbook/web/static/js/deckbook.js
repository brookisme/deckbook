/**
 * @fileoverview Renders the page's math with KaTeX and exposes helpers shared by the other
 * scripts: `DECKBOOK_PAGE` (facts the builder writes on <body>), `renderMarkdownMath` (markdown +
 * LaTeX, used by comments and notes), `setupPanelResizer` (drag handle on a right-hand panel),
 * `BOOK_LAYOUT` (layout sizes), `SETTINGS` (display settings) and `TEXT_SIZE` (A−/A+).
 *
 * License: BSD 3-Clause
 */

//
// CONSTANTS
//
/** KaTeX options shared by the chapter text and the comments. */
const KATEX_OPTIONS = Object.freeze({
  throwOnError: false,
  strict: 'ignore',
  trust: false,
});

/** Delimiters recognised inside comments, longest first. */
const COMMENT_MATH_PATTERNS = [
  {re: /\$\$([\s\S]+?)\$\$/g, display: true},
  {re: /\\\[([\s\S]+?)\\\]/g, display: true},
  {re: /\\\(([\s\S]+?)\\\)/g, display: false},
  {re: /(?<![\\$])\$(?!\s)((?:\\\$|[^$\n])+?)(?<!\s)\$(?!\d)/g, display: false},
];

/**
 * Facts about this page, written by the builder on <body>: `root` is the path back to the site
 * root ('' or '../'), `store` prefixes every localStorage key (one per project), `file` is the
 * page's HTML file, `id` its old comment key (`<edition path>/<stem>`, or `<stem>` at the root;
 * kept to move comments saved in the browser before `comments`), `comments` its comment key
 * (`<edition id>/<stem>`), `edition` the edition id, and `pdfs` maps each PDF edition's id to
 * its folder (for note links like `[p. 3](#reading:p3)`).
 */
const DECKBOOK_PAGE = Object.freeze({
  root: document.body.dataset.root || '',
  store: document.body.dataset.store || 'deckbook',
  file: document.body.dataset.file || 'index.html',
  id: document.body.dataset.page || 'index',
  comments: document.body.dataset.comments || document.body.dataset.page || 'index',
  edition: document.body.dataset.edition || '',
  notesFile: document.body.dataset.notesFile || '',
  pdfs: Object.freeze(JSON.parse(document.body.dataset.pdfs || '{}')),
});

/** localStorage key remembering whether the contents sidebar is hidden. */
const LS_SIDEBAR = `${DECKBOOK_PAGE.store}-sidebar-closed`;

/**
 * Matches when the side panels become drawers over the text (keep in step with book.css).
 * On narrow screens the drawers start closed and opening them is not saved, so the wide-screen
 * layout the reader chose is kept.
 */
const NARROW_LAYOUT = window.matchMedia('(max-width: 1100px)');

/** Narrowest the book's text column may get when panels open, in rem (keep in step with
 *  `--main-min` in book.css). */
const MAIN_MIN_REM = 28;

/** Narrowest a right-hand panel can be dragged, in px. */
const MIN_PANEL_PX = 240;

/** Pixels moved per arrow-key press on a resize handle (Shift: 4x). */
const PANEL_KEY_STEP = 16;

/** Smallest font scale used to fit a wide display equation into the text column. */
const MIN_DISPLAY_SCALE = 0.7;

//
// PUBLIC
//
/**
 * Renders markdown with embedded LaTeX to HTML. Math is cut out before the markdown pass
 * (so `_` and `*` inside it are not treated as emphasis) and put back as KaTeX HTML.
 * Raw HTML in the markdown is shown as text, not inserted.
 * @param {string} source Markdown text.
 * @return {string} HTML.
 */
function renderMarkdownMath(source) {
  const pieces = [];
  let text = source;
  for (const {re, display} of COMMENT_MATH_PATTERNS) {
    text = text.replace(re, (_match, tex) => {
      pieces.push(katex.renderToString(tex, {...KATEX_OPTIONS, displayMode: display}));
      return `MATHPLACEHOLDER${pieces.length - 1}X`;
    });
  }
  const parsed = marked.parse(text, {gfm: true, breaks: true});
  return parsed.replace(/MATHPLACEHOLDER(\d+)X/g, (_m, i) => pieces[Number(i)]);
}

/**
 * Makes a right-hand panel resizable with a drag handle on its left edge. The width lives in a
 * CSS variable on <html> (book.css turns it into the panel's column, clamped so the text column
 * keeps its minimum width) and is saved as a setting (SETTINGS). With the handle focused, the arrow keys
 * change the width (Shift: 4x); double-click, Home or Enter goes back to the stylesheet default.
 * @param {{handle: ?Element, panel: !Element, cssVar: string, setting: string,
 *     closedClass: string, maxWidth: function(): number}} opts
 *     `closedClass` is the body class set while the panel is closed; `maxWidth` gives the
 *     current largest allowed width in px.
 * @return {?{width: function(): number, setWidth: function(number, boolean), reset: function()}}
 */
function setupPanelResizer(opts) {
  const {handle, panel, cssVar, setting, closedClass, maxWidth} = opts;
  if (!handle || !panel) return null;
  const root = document.documentElement;

  /** @return {number} The panel's open width in px (also while it is closed). */
  const width = () => {
    if (!document.body.classList.contains(closedClass) && panel.offsetWidth > 0) {
      return panel.offsetWidth;
    }
    const probe = document.createElement('div');
    probe.style.cssText = `position:absolute;visibility:hidden;width:var(${cssVar})`;
    document.body.appendChild(probe);
    const px = probe.offsetWidth;
    probe.remove();
    return px;
  };
  const setWidth = (px, save) => {
    const max = Math.max(MIN_PANEL_PX, maxWidth());
    const clamped = Math.round(Math.min(max, Math.max(MIN_PANEL_PX, px)));
    handle.setAttribute('aria-valuenow', String(clamped));
    if (save) SETTINGS.set(setting, clamped);
    else root.style.setProperty(cssVar, `${clamped}px`);
  };
  const reset = () => SETTINGS.set(setting, null);

  let startX = 0;
  let startWidth = 0;
  // The panel is on the right, so moving the pointer left makes it wider.
  const onMove = (ev) => setWidth(startWidth + (startX - ev.clientX), false);
  const onUp = (ev) => {
    handle.removeEventListener('pointermove', onMove);
    handle.removeEventListener('pointerup', onUp);
    handle.removeEventListener('pointercancel', onUp);
    if (handle.hasPointerCapture(ev.pointerId)) handle.releasePointerCapture(ev.pointerId);
    setWidth(width(), true);
    // Turn the open/close animation back on only after the final width has been drawn.
    requestAnimationFrame(() => document.body.classList.remove('resizing-panel'));
  };
  handle.addEventListener('pointerdown', (ev) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    startX = ev.clientX;
    startWidth = width();
    document.body.classList.add('resizing-panel');
    try {
      handle.setPointerCapture(ev.pointerId);  // keep getting moves off the thin handle
    } catch (err) {
      // Not a real active pointer (e.g. a synthetic event); dragging over the handle still works.
    }
    handle.addEventListener('pointermove', onMove);
    handle.addEventListener('pointerup', onUp);
    handle.addEventListener('pointercancel', onUp);
  });
  handle.addEventListener('dblclick', reset);
  handle.addEventListener('keydown', (ev) => {
    const step = PANEL_KEY_STEP * (ev.shiftKey ? 4 : 1);
    if (ev.key === 'ArrowLeft') setWidth(width() + step, true);
    else if (ev.key === 'ArrowRight') setWidth(width() - step, true);
    else if (ev.key === 'Home' || ev.key === 'Enter') reset();
    else return;
    ev.preventDefault();
    ev.stopPropagation();  // the arrows here resize; they must not also move the book
  });

  return {width, setWidth, reset};
}

/** Sizes the panels need to share the window (see book.css). */
const BOOK_LAYOUT = Object.freeze({
  /** @return {boolean} Whether the panels are drawers over the text. */
  isNarrow: () => NARROW_LAYOUT.matches,
  /** @return {number} Minimum width of the text column, in px. */
  mainMinPx: () => MAIN_MIN_REM * parseFloat(getComputedStyle(document.documentElement).fontSize),
  /** @return {number} Current width of the contents sidebar's column, in px. */
  sidebarWidth: () => {
    const sidebar = document.getElementById('sidebar');
    return sidebar && !document.body.classList.contains('sidebar-closed') ?
        sidebar.offsetWidth : 0;
  },
});

//
// INTERNAL
//
/**
 * Reads localStorage, which can be unavailable (private mode, some file:// setups).
 * @param {string} key
 * @return {?string}
 */
function storageGet_(key) {
  try {
    return localStorage.getItem(key);
  } catch (err) {
    return null;
  }
}

/**
 * Writes (or with `null` removes) a localStorage entry, ignoring storage errors.
 * @param {string} key
 * @param {?string} value
 */
function storageSet_(key, value) {
  try {
    if (value === null) localStorage.removeItem(key);
    else localStorage.setItem(key, value);
  } catch (err) {
    // The setting then only lasts for this page.
  }
}

/** Renders every `.math` element written by the site builder. */
function renderPageMath_() {
  for (const el of document.querySelectorAll('.math-inline, .math-display')) {
    const tex = el.textContent;
    el.dataset.tex = tex;
    katex.render(tex, el, {
      ...KATEX_OPTIONS,
      displayMode: el.classList.contains('math-display'),
    });
  }
}

/**
 * Shrinks display equations that are wider than the text column, down to
 * `MIN_DISPLAY_SCALE`. Equations that still do not fit get the `math-wide` class: they
 * scroll sideways, with the equation tag placed after the formula instead of on top of it.
 */
function fitDisplayMath_() {
  for (const el of document.querySelectorAll('.chapter .math-display')) {
    el.style.fontSize = '';
    el.classList.remove('math-wide');
    const available = el.clientWidth;
    const needed = displayWidth_(el);
    if (available === 0 || needed <= available + 1) continue;
    const scale = Math.max(MIN_DISPLAY_SCALE, (available / needed) * 0.98);
    el.style.fontSize = `${scale}em`;
    if (displayWidth_(el) > el.clientWidth + 1) el.classList.add('math-wide');
  }
}

/**
 * Width a display equation needs. The formula is centred and KaTeX pins the tag to the
 * right edge, so the two do not overlap only if the width is at least formula + 2 * tag.
 * @param {!Element} el A `.math-display` element.
 * @return {number} Width in pixels.
 */
function displayWidth_(el) {
  const bases = el.querySelectorAll('.katex-html > .base');
  const formula = [...bases].reduce((sum, b) => sum + b.getBoundingClientRect().width, 0);
  const tag = el.querySelector('.katex-html > .tag');
  const tagWidth = tag ? tag.getBoundingClientRect().width + 8 : 0;
  return Math.max(el.scrollWidth, formula + 2 * tagWidth);
}

/** Re-fits the display math whenever the text column changes width. */
function watchColumnWidth_() {
  const column = document.querySelector('.chapter');
  if (!column || typeof ResizeObserver === 'undefined') return;
  let pending = false;
  let lastWidth = -1;
  new ResizeObserver(() => {
    if (pending || column.clientWidth === lastWidth) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      lastWidth = column.clientWidth;
      fitDisplayMath_();
    });
  }).observe(column);
}

/**
 * Wires the contents sidebar's show/hide buttons and restores the saved state. On narrow
 * screens the sidebar is a drawer: it starts closed, closes on the backdrop, on Escape and when
 * a contents link is followed, and its state is not saved.
 */
function setupSidebarToggle_() {
  const toggle = document.getElementById('toggle-sidebar');
  const close = document.getElementById('close-sidebar');
  const sidebar = document.getElementById('sidebar');
  if (!toggle) return;
  const setClosed = (closed) => {
    document.body.classList.toggle('sidebar-closed', closed);
    toggle.setAttribute('aria-pressed', String(!closed));
    if (NARROW_LAYOUT.matches) return;
    try {
      localStorage.setItem(LS_SIDEBAR, closed ? '1' : '0');
    } catch (err) {
      // Storage can be unavailable (private mode); the toggle still works for this page.
    }
  };
  const restore = () => setClosed(NARROW_LAYOUT.matches || readSidebarClosed_());
  restore();
  NARROW_LAYOUT.addEventListener('change', restore);
  toggle.addEventListener('click', () =>
    setClosed(!document.body.classList.contains('sidebar-closed')));
  if (close) close.addEventListener('click', () => setClosed(true));
  const backdrop = document.getElementById('backdrop');
  if (backdrop) backdrop.addEventListener('click', () => setClosed(true));
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape' && NARROW_LAYOUT.matches) setClosed(true);
  });
  if (sidebar) {
    sidebar.addEventListener('click', (ev) => {
      if (NARROW_LAYOUT.matches && ev.target.closest('a')) setClosed(true);
    });
  }
}

/** @return {boolean} Whether the reader last hid the sidebar on a wide screen. */
function readSidebarClosed_() {
  try {
    return localStorage.getItem(LS_SIDEBAR) === '1';
  } catch (err) {
    return false;
  }
}

/**
 * Keeps the page's scroll-padding-top equal to the sticky top bar's height (plus a little), so a
 * heading the book jumps to is never hidden under the bar, even when the bar wraps to two rows.
 */
function watchTopbarHeight_() {
  const bar = document.querySelector('.topbar');
  if (!bar || typeof ResizeObserver === 'undefined') return;
  new ResizeObserver(() => {
    document.documentElement.style.scrollPaddingTop = `${Math.ceil(bar.offsetHeight) + 12}px`;
  }).observe(bar);
}

/**
 * The reader's display settings: fonts, text sizes, line spacing, column width and panel widths.
 * Each is a CSS variable on <html> (see book.css). Values that differ from the default are kept
 * in localStorage (so the inline script in the page's <head> applies them before the first
 * paint) and, when the server runs, in settings.json, which wins when the page loads, so the
 * settings follow the reader across ports and browsers. The settings panel (settings.js), the
 * A−/A+ buttons, ⌃⇧+/−/0 and the panel drag handles all go through `SETTINGS.set`.
 */
const SETTINGS = (() => {
  const LS_VALUES = `${DECKBOOK_PAGE.store}-settings`;
  const LS_CSS = `${DECKBOOK_PAGE.store}-settings-css`;
  const API_URL = `${DECKBOOK_PAGE.root}api/settings`;
  const SAVE_DELAY_MS = 300;
  /** Font choices: id → [label, CSS font-family]; 'default' leaves the stylesheet's font. */
  const FONTS = {
    text: {
      default: ['Iowan / Palatino (default)', ''],
      georgia: ['Georgia', 'Georgia, serif'],
      charter: ['Charter', 'Charter, "Bitstream Charter", "Sitka Text", Cambria, serif'],
      baskerville: ['Baskerville', 'Baskerville, "Baskerville Old Face", "Libre Baskerville", serif'],
      times: ['Times', '"Times New Roman", Times, serif'],
      system: ['System sans-serif', 'var(--sans)'],
      avenir: ['Avenir Next', '"Avenir Next", Avenir, "Segoe UI", sans-serif'],
      helvetica: ['Helvetica Neue', '"Helvetica Neue", Helvetica, Arial, sans-serif'],
    },
    mono: {
      default: ['SF Mono / Menlo (default)', ''],
      menlo: ['Menlo', 'Menlo, monospace'],
      monaco: ['Monaco', 'Monaco, monospace'],
      courier: ['Courier New', '"Courier New", Courier, monospace'],
      jetbrains: ['JetBrains Mono (if installed)', '"JetBrains Mono", "Fira Code", monospace'],
    },
  };
  /** name → where it goes and what it may be. `def: null` means the stylesheet's default. */
  const SPEC = {
    bookFont: {css: '--book-font', fonts: 'text', def: 'default', book: true},
    bookScale: {css: '--book-scale', def: 1, min: 0.5, max: 3, book: true},
    bookLeading: {css: '--book-leading', def: 1.65, min: 1.2, max: 2.4, book: true},
    measure: {css: '--measure', def: 44, min: 28, max: 90, unit: 'rem', book: true},
    notesFont: {css: '--notes-font', fonts: 'text', def: 'default'},
    editorFont: {css: '--editor-font', fonts: 'mono', def: 'default'},
    notesScale: {css: '--notes-scale', def: 1, min: 0.5, max: 3},
    sidebarW: {css: '--sidebar-w', def: null, min: 160, max: 800, unit: 'px'},
    panelW: {css: '--panel-w', def: null, min: 240, max: 4000, unit: 'px'},
    notesW: {css: '--notes-w', def: null, min: 240, max: 6000, unit: 'px'},
    searchW: {css: '--search-w', def: null, min: 240, max: 4000, unit: 'px'},
  };

  let values = {};
  let mode = 'local';  // 'server' once settings.json answered
  let saveTimer = 0;
  const listeners = [];

  /** @return {*} The setting's value (its default if unset). */
  function get(name) {
    return name in values ? values[name] : SPEC[name].def;
  }

  /** @return {boolean} Whether the setting differs from its default. */
  function isSet(name) {
    return name in values;
  }

  /**
   * Changes one setting (null: back to the default), applies it and saves it.
   * @param {string} name
   * @param {*} value
   */
  function set(name, value) {
    setMany({[name]: value});
  }

  /** Changes several settings at once; see `set`. */
  function setMany(changes, save = true) {
    const next = {...values};
    for (const [name, value] of Object.entries(changes)) {
      const clean = normalize_(name, value);
      if (clean === null) delete next[name];
      else next[name] = clean;
    }
    replace_(next, save);
  }

  /** Every setting back to its default. */
  function resetAll() {
    replace_({}, true);
  }

  /** @param {function(!Array<string>)} fn Called with the names that changed. */
  function onChange(fn) {
    listeners.push(fn);
  }

  /** @return {string} 'server' (saved to settings.json) or 'local' (this browser only). */
  function storage() {
    return mode;
  }

  /** @return {!Array<!Array<string>>} [id, label] pairs of the font choices for a setting. */
  function fontChoices(name) {
    return Object.entries(FONTS[SPEC[name].fonts]).map(([id, [label]]) => [id, label]);
  }

  //
  // INTERNAL
  //
  function normalize_(name, value) {
    const spec = SPEC[name];
    if (!spec || value === null || value === undefined || value === '') return null;
    if (spec.fonts) {
      return FONTS[spec.fonts][value] && value !== spec.def ? value : null;
    }
    const n = Number(value);
    if (!Number.isFinite(n)) return null;
    const clamped = Math.round(Math.min(spec.max, Math.max(spec.min, n)) * 1000) / 1000;
    return clamped === spec.def ? null : clamped;
  }

  function cssValue_(name, value) {
    const spec = SPEC[name];
    if (spec.fonts) return FONTS[spec.fonts][value][1] || null;
    return `${value}${spec.unit || ''}`;
  }

  function replace_(next, save) {
    const changed = Object.keys(SPEC).filter((n) => values[n] !== next[n]);
    if (!changed.length) return;
    const anchor = changed.some((n) => SPEC[n].book) ? readingAnchor_() : null;
    values = next;
    apply_();
    writeLocal_();
    if (changed.some((n) => SPEC[n].book)) {
      fitDisplayMath_();
      if (anchor) window.scrollBy(0, anchor.el.getBoundingClientRect().top - anchor.top);
    }
    for (const fn of listeners) fn(changed);
    if (save) scheduleSave_();
  }

  function apply_() {
    const root = document.documentElement;
    for (const [name, spec] of Object.entries(SPEC)) {
      const css = name in values ? cssValue_(name, values[name]) : null;
      if (css === null) root.style.removeProperty(spec.css);
      else root.style.setProperty(spec.css, css);
    }
  }

  function writeLocal_() {
    const css = {};
    for (const name of Object.keys(values)) {
      const v = cssValue_(name, values[name]);
      if (v !== null) css[SPEC[name].css] = v;
    }
    const empty = !Object.keys(values).length;
    storageSet_(LS_VALUES, empty ? null : JSON.stringify(values));
    storageSet_(LS_CSS, empty ? null : JSON.stringify(css));
  }

  /** Cleans a stored or received settings object. */
  function clean_(raw) {
    const out = {};
    if (!raw || typeof raw !== 'object') return out;
    for (const name of Object.keys(SPEC)) {
      const v = normalize_(name, raw[name]);
      if (v !== null) out[name] = v;
    }
    return out;
  }

  function scheduleSave_() {
    if (mode !== 'server') return;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(saveNow_, SAVE_DELAY_MS);
  }

  /** Sends a save that is still waiting (the page is being left or hidden). */
  function flushSave_() {
    if (!saveTimer) return;
    saveNow_();
  }

  async function saveNow_() {
    clearTimeout(saveTimer);
    saveTimer = 0;
    try {
      const resp = await fetch(API_URL, {method: 'PUT', keepalive: true,
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({settings: values})});
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    } catch (err) {
      mode = 'local';
      for (const fn of listeners) fn([]);
    }
  }

  /** Takes settings.json's values (or, if it does not exist yet, fills it from this browser). */
  async function loadFromServer_(first) {
    let data = null;
    try {
      const resp = await fetch(API_URL, {cache: 'no-store'});
      if (resp.ok) data = await resp.json();
    } catch (err) {
      data = null;
    }
    if (!data || typeof data.settings !== 'object') {
      if (first) for (const fn of listeners) fn([]);
      return;
    }
    mode = 'server';
    if (data.exists) {
      replace_(clean_(data.settings), false);
    } else if (first && Object.keys(values).length) {
      saveNow_();
    }
    if (first) for (const fn of listeners) fn([]);
  }

  /** The first block at the top of the window, to keep it in place while the text changes. */
  function readingAnchor_() {
    const top = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
    const blocks = document.querySelectorAll('.chapter > *, .chapter .box-body > *');
    for (const el of blocks) {
      const rect = el.getBoundingClientRect();
      if (rect.bottom > top) return {el, top: rect.top};
    }
    return null;
  }

  function init_() {
    let stored = null;
    try {
      stored = JSON.parse(storageGet_(LS_VALUES) || 'null');
    } catch (err) {
      stored = null;
    }
    values = clean_(stored);
    apply_();
    writeLocal_();
    loadFromServer_(true);
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') loadFromServer_(false);
      else flushSave_();
    });
    window.addEventListener('pagehide', flushSave_);
  }

  init_();
  return {get, isSet, set, setMany, resetAll, onChange, storage, fontChoices, SPEC};
})();

/**
 * Text size of the book (with the comment cards) and of the note: A− / 100% / A+ buttons
 * (`data-text-size="book:-1"` etc.) and ⌃⇧+ / ⌃⇧− / ⌃⇧0 (keys.js). Stored as the bookScale and
 * notesScale settings.
 */
const TEXT_SIZE = (() => {
  const STEPS = [0.7, 0.8, 0.9, 1, 1.1, 1.2, 1.3, 1.45, 1.6, 1.8, 2];

  /** @return {number} The current scale of 'book' or 'notes'. */
  function get(target) {
    return SETTINGS.get(`${target}Scale`);
  }

  /**
   * One step larger (dir 1) or smaller (-1), or back to 100% (0).
   * @param {string} target 'book' or 'notes'
   * @param {number} dir
   */
  function change(target, dir) {
    const now = get(target);
    let next = 1;
    if (dir > 0) next = STEPS.find((s) => s > now + 1e-6) ?? STEPS[STEPS.length - 1];
    if (dir < 0) next = [...STEPS].reverse().find((s) => s < now - 1e-6) ?? STEPS[0];
    SETTINGS.set(`${target}Scale`, next);
  }

  function showValues_() {
    for (const el of document.querySelectorAll('[data-scale-of]')) {
      el.textContent = `${Math.round(get(el.dataset.scaleOf) * 100)}%`;
    }
  }

  document.addEventListener('click', (ev) => {
    const button = ev.target.closest && ev.target.closest('[data-text-size]');
    if (!button) return;
    const [target, dir] = button.dataset.textSize.split(':');
    change(target, Number(dir));
  });
  SETTINGS.onChange(showValues_);
  showValues_();
  return {get, change, STEPS};
})();

/** Escapes raw HTML that appears in comment markdown. */
function configureMarked_() {
  const escape = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  marked.use({renderer: {html: (token) => escape(token.text ?? token.raw ?? '')}});
}

configureMarked_();
setupSidebarToggle_();
watchTopbarHeight_();
renderPageMath_();
fitDisplayMath_();
watchColumnWidth_();
window.renderMarkdownMath = renderMarkdownMath;
window.NARROW_LAYOUT = NARROW_LAYOUT;
window.setupPanelResizer = setupPanelResizer;
window.BOOK_LAYOUT = BOOK_LAYOUT;
window.TEXT_SIZE = TEXT_SIZE;
window.DECKBOOK_PAGE = DECKBOOK_PAGE;
window.SETTINGS = SETTINGS;
