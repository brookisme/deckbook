/**
 * @fileoverview Search: find a phrase in the page and in the whole edition.
 *
 * - The search box in the top bar (`/` focuses it) highlights every match in the article
 *   (`<mark class="find-hit">`). "k / n" and ▲ ▼ (Enter, Shift+Enter) step through them; past
 *   the last match of the page they go on to the next page with matches, and back.
 * - The results panel (feature `search_panel`: `auto` opens it when a search starts, except on
 *   narrow screens where it is a drawer over the text; `manual` leaves that to its button) lists every match in the edition, grouped by page, with some
 *   context. Clicking one goes there.
 * - Matching is by phrase, ignoring case and accents; any run of spaces matches any run.
 * - The index (`search-index.js`, built by deckbook/search.py) is loaded on the first search.
 *   Each section's prose has one placeholder (MATH_MARK) per equation, whose TeX is in `math`;
 *   the page's text is collected the same way, so the n-th match of a section in the index is
 *   the n-th match of that section on the page.
 * - The query is kept per tab (sessionStorage), so the next page opens highlighted too; Esc
 *   in the box clears it. Marks are removed by unwrapping, so the text (and the comment
 *   anchors, which use text offsets) is unchanged.
 *
 * License: BSD 3-Clause
 */
(() => {
  'use strict';

  //
  // CONSTANTS
  //
  const MIN_CHARS = 2;
  const DEBOUNCE_MS = 150;
  const CONTEXT = 60;
  const MAX_RESULTS = 500;
  const MAX_TEX = 300;       // longer equations show as [equation] in a result's context
  const SHORT_TEX = 90;      // an equation match shows the equation itself up to this length
  const MATH_MARK = '';
  const INDEX_SCRIPT = 'search-index.js';
  const BLOCK_TAGS = new Set([
    'ADDRESS', 'ARTICLE', 'ASIDE', 'BLOCKQUOTE', 'BR', 'DD', 'DETAILS', 'DIV', 'DL', 'DT',
    'FIGCAPTION', 'FIGURE', 'FOOTER', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'HEADER', 'HR', 'LI',
    'MAIN', 'NAV', 'OL', 'P', 'PRE', 'SECTION', 'SUMMARY', 'TABLE', 'TBODY', 'TD', 'TFOOT', 'TH',
    'THEAD', 'TR', 'UL']);
  const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'TEMPLATE', 'SVG', 'BUTTON']);
  const SECTION_TAGS = new Set(['H1', 'H2', 'H3']);

  const input = document.getElementById('find-input');
  const article = document.getElementById('chapter');
  if (!input || !article) return;
  const PAGE = window.DECKBOOK_PAGE || {store: 'deckbook', file: 'index.html'};
  const KEY_QUERY = `${PAGE.store}-search-query`;
  const KEY_PANEL = `${PAGE.store}-search-panel`;
  const KEY_GOTO = `${PAGE.store}-search-goto`;
  const mode = document.body.dataset.searchPanel || 'off';
  const box = input.closest('.find');
  const countEl = document.getElementById('find-count');
  const panel = document.getElementById('search-panel');
  const resultsEl = document.getElementById('search-results');
  const summaryEl = document.getElementById('search-summary');
  const toggleBtn = document.getElementById('toggle-search');
  const toggleCount = document.getElementById('search-count');
  const foldCache = new Map();

  //
  // STATE
  //
  let query = '';            // the active (normalised) query, '' when none
  let pageHits = [];         // [{marks: [Element], section, ordinal}], in page order
  let current = -1;          // index into pageHits
  let index = null;          // window.DECKBOOK_SEARCH, once loaded
  let indexPromise = null;
  let results = [];          // matches in the edition (see searchIndex_)
  let timer = 0;

  //
  // PUBLIC
  //
  window.DeckSearch = Object.freeze({
    /** @return {string} The active query. */
    query: () => query,
    /** @return {number} Matches on this page. */
    count: () => pageHits.length,
    /** @return {number} The current match on this page (-1: none). */
    current: () => current,
    /** @param {string} text Searches for it, as if typed. */
    run: (text) => {
      input.value = text;
      return search_(text, {typed: true});
    },
    clear: () => clear_(),
    next: () => step_(1),
    prev: () => step_(-1),
    /** @return {number} Matches in the edition (after the index loaded). */
    total: () => results.length,
  });

  init_();

  //
  // INTERNAL
  //
  function init_() {
    input.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => search_(input.value, {typed: true}), DEBOUNCE_MS);
    });
    input.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') {
        ev.preventDefault();
        clearTimeout(timer);
        if (normalise_(input.value) !== query) {
          search_(input.value, {typed: true});
        } else {
          step_(ev.shiftKey ? -1 : 1);
        }
      } else if (ev.key === 'Escape') {
        ev.preventDefault();
        if (input.value) clear_();
        else input.blur();
      }
    });
    input.addEventListener('search', () => {  // the clear (×) button of a search field
      if (!input.value) clear_();
    });
    document.getElementById('find-next').addEventListener('click', () => step_(1));
    document.getElementById('find-prev').addEventListener('click', () => step_(-1));
    document.addEventListener('keydown', (ev) => {
      if (ev.key !== '/' || ev.ctrlKey || ev.metaKey || ev.altKey) return;
      const el = document.activeElement;
      if (el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName))) return;
      ev.preventDefault();
      input.focus();
      input.select();
    });
    if (panel) {
      document.getElementById('close-search').addEventListener('click', () => setPanel_(false));
      if (toggleBtn) {
        toggleBtn.addEventListener('click', () =>
          setPanel_(document.body.classList.contains('search-closed')));
      }
      const backdrop = document.getElementById('backdrop');
      if (backdrop) {
        backdrop.addEventListener('click', () => {
          if (window.BOOK_LAYOUT && window.BOOK_LAYOUT.isNarrow()) setPanel_(false);
        });
      }
      resultsEl.addEventListener('click', onResultClick_);
      if (window.setupPanelResizer) {
        window.setupPanelResizer({
          handle: document.getElementById('search-resizer'),
          panel,
          cssVar: '--search-w',
          setting: 'searchW',
          closedClass: 'search-closed',
          maxWidth: () => window.BOOK_LAYOUT.isNarrow() ? window.innerWidth * 0.92 :
              window.innerWidth - window.BOOK_LAYOUT.sidebarWidth() -
              window.BOOK_LAYOUT.mainMinPx(),
        });
      }
    }
    const saved = storageGet_(KEY_QUERY);
    if (saved) {
      input.value = saved;
      search_(saved, {typed: false});
    }
  }

  /**
   * Runs a search: marks the page, then (with the index) fills the results panel.
   * @param {string} raw What is in the box.
   * @param {{typed: boolean}} opts `typed`: the reader typed it (may auto-open the panel).
   * @return {!Promise<void>}
   */
  async function search_(raw, opts) {
    const next = normalise_(raw);
    if (next.length < MIN_CHARS) {
      if (query) clear_({keepInput: true});
      return;
    }
    const started = !query;
    query = next;
    storageSet_(KEY_QUERY, raw.trim());
    markPage_();
    box.classList.add('active');
    if (panel) {
      // auto: open on a new search, except where the panel would be a drawer over the text
      const narrow = window.BOOK_LAYOUT && window.BOOK_LAYOUT.isNarrow();
      if (opts.typed && started && mode === 'auto' && !narrow) setPanel_(true);
      else if (!opts.typed) setPanel_(storageGet_(KEY_PANEL) === 'open' && !narrow, false);
    }
    const goto = readGoto_();
    if (goto) {
      useGoto_(goto);
    } else if (pageHits.length) {
      setCurrent_(firstVisible_(), false);
    }
    showCount_();
    try {
      await loadIndex_();
    } catch (err) {
      if (summaryEl) summaryEl.textContent = 'The search index could not be loaded.';
      return;
    }
    if (query !== next) return;  // a newer search started meanwhile
    results = searchIndex_(next);
    renderResults_();
    showCount_();
  }

  /**
   * Clears the search: marks, count, results, saved query.
   * @param {{keepInput: boolean}=} opts
   */
  function clear_(opts = {}) {
    clearTimeout(timer);
    unmark_();
    query = '';
    results = [];
    current = -1;
    if (!opts.keepInput) input.value = '';
    storageRemove_(KEY_QUERY);
    box.classList.remove('active');
    showCount_();
    if (panel) {
      resultsEl.textContent = '';
      summaryEl.hidden = false;
      summaryEl.innerHTML = 'Type in the search box (<kbd>/</kbd>) to find text in every page ' +
          'of this edition.';
      if (mode === 'auto') setPanel_(false);
    }
  }

  /** @param {string} raw @return {string} Lower case, no accents, single spaces, trimmed. */
  function normalise_(raw) {
    return fold_(raw).replace(/\s+/g, ' ').trim();
  }

  /**
   * Folds text one UTF-16 unit at a time (so offsets stay the same): lower case, accents
   * dropped, whitespace other than newlines made a space.
   * @param {string} text
   * @return {string}
   */
  function fold_(text) {
    let out = '';
    for (let i = 0; i < text.length; i++) {
      const ch = text[i];
      let f = foldCache.get(ch);
      if (f === undefined) {
        if (ch === '\n' || ch === MATH_MARK) f = ch;
        else if (/\s/.test(ch)) f = ' ';
        else if (ch >= '\ud800' && ch <= '\udfff') f = ch;
        else f = (ch.normalize('NFD')[0] || ch).toLowerCase()[0] || ch;
        foldCache.set(ch, f);
      }
      out += f;
    }
    return out;
  }

  /** @param {string} q A normalised query. @return {!RegExp} It, with spaces matching runs. */
  function pattern_(q) {
    const parts = q.split(' ').map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
    return new RegExp(parts.join(' +'), 'g');
  }

  /**
   * The article's visible text, folded, with its text nodes and section starts.
   * @return {{text: string, nodes: !Array<{node: !Text, start: number}>, sections: !Array<number>}}
   */
  function collect_() {
    const nodes = [];
    const sections = [0];
    let text = '';
    const sep = () => {
      if (text && !text.endsWith('\n')) text += '\n';
    };
    const walk = (el) => {
      for (const child of el.childNodes) {
        if (child.nodeType === Node.TEXT_NODE) {
          nodes.push({node: child, start: text.length});
          text += fold_(child.data.replace(/\n/g, ' '));
        } else if (child.nodeType === Node.ELEMENT_NODE) {
          const tag = child.tagName.toUpperCase();
          if (SKIP_TAGS.has(tag) || child.classList.contains('no-annotate')) continue;
          const block = BLOCK_TAGS.has(tag);
          if (SECTION_TAGS.has(tag) && !child.closest('.math')) sections.push(text.length);
          if (block) sep();
          if (child.classList.contains('math')) {
            text += MATH_MARK;
          } else {
            walk(child);
          }
          if (block) sep();
        }
      }
    };
    walk(article);
    // The index drops an empty first section (no text before the first heading).
    if (sections.length > 1 && !text.slice(0, sections[1]).replace(/\s/g, '')) sections.shift();
    else if (sections.length > 1 && sections[1] === 0) sections.shift();
    return {text, nodes, sections};
  }

  /** Marks every match of the query in the article. */
  function markPage_() {
    unmark_();
    const {text, nodes, sections} = collect_();
    const re = pattern_(query);
    const found = [];
    const perSection = new Map();
    for (let m = re.exec(text); m; m = re.exec(text)) {
      if (!m[0].length) {
        re.lastIndex++;
        continue;
      }
      const section = sectionOf_(sections, m.index);
      const ordinal = perSection.get(section) || 0;
      perSection.set(section, ordinal + 1);
      found.push({start: m.index, end: m.index + m[0].length, section, ordinal, marks: []});
    }
    // Pieces of each match, one per text node it touches; wrap them from the end backwards so
    // splitting a node never moves an offset still to be used.
    const pieces = [];
    let n = 0;
    for (const hit of found) {
      while (n < nodes.length - 1 && nodes[n + 1].start <= hit.start) n++;
      for (let k = n; k < nodes.length && nodes[k].start < hit.end; k++) {
        const {node, start} = nodes[k];
        const from = Math.max(hit.start, start) - start;
        const to = Math.min(hit.end, start + node.data.length) - start;
        if (to > from) pieces.push({node, from, to, hit});
      }
    }
    for (let i = pieces.length - 1; i >= 0; i--) {
      const {node, from, to, hit} = pieces[i];
      if (to < node.data.length) node.splitText(to);
      const target = from > 0 ? node.splitText(from) : node;
      const mark = document.createElement('mark');
      mark.className = 'find-hit';
      target.parentNode.insertBefore(mark, target);
      mark.appendChild(target);
      hit.marks.unshift(mark);
    }
    pageHits = found.filter((h) => h.marks.length);
    current = -1;
  }

  /** Removes the marks, merging the text back together. */
  function unmark_() {
    const parents = new Set();
    for (const mark of article.querySelectorAll('mark.find-hit')) {
      const parent = mark.parentNode;
      while (mark.firstChild) parent.insertBefore(mark.firstChild, mark);
      mark.remove();
      parents.add(parent);
    }
    for (const parent of parents) parent.normalize();
    pageHits = [];
    current = -1;
  }

  /** @return {number} The section an offset of the page's text is in. */
  function sectionOf_(starts, offset) {
    let lo = 0;
    let hi = starts.length - 1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (starts[mid] <= offset) lo = mid;
      else hi = mid - 1;
    }
    return lo;
  }

  /** @return {number} The first match at or below the top of the window (else the first). */
  function firstVisible_() {
    const top = (document.querySelector('.topbar') || {offsetHeight: 0}).offsetHeight;
    const i = pageHits.findIndex((h) => h.marks[0].getBoundingClientRect().top >= top);
    return i < 0 ? 0 : i;
  }

  /**
   * Makes a match the current one.
   * @param {number} i Index into pageHits.
   * @param {boolean=} scroll Scroll it into view (default true).
   */
  function setCurrent_(i, scroll = true) {
    for (const el of article.querySelectorAll('mark.find-hit.current')) {
      el.classList.remove('current');
    }
    current = i;
    const hit = pageHits[i];
    if (!hit) return;
    for (const mark of hit.marks) mark.classList.add('current');
    if (scroll) hit.marks[0].scrollIntoView({block: 'center', behavior: 'smooth'});
    showCount_();
    markActiveResult_();
  }

  /**
   * Steps to the next / previous match; past the ends of the page, to the next page with
   * matches (with the index), else around the page.
   * @param {number} dir 1 or -1.
   */
  function step_(dir) {
    if (!query) return;
    const nextIndex = current + dir;
    if (pageHits.length && nextIndex >= 0 && nextIndex < pageHits.length) {
      setCurrent_(nextIndex);
      return;
    }
    const target = otherPage_(dir);
    if (target) {
      writeGoto_({file: target, last: dir < 0});
      location.href = target;
      return;
    }
    if (pageHits.length) setCurrent_((nextIndex + pageHits.length) % pageHits.length);
  }

  /** @return {?string} The next (dir 1) or previous page file with matches, wrapping. */
  function otherPage_(dir) {
    if (!index || !results.length) return null;
    const files = index.pages.map((p) => p.file);
    const withHits = new Set(results.filter((r) => r.kind === 'text').map((r) => r.file));
    const here = files.indexOf(PAGE.file);
    for (let k = 1; k <= files.length; k++) {
      const file = files[(here + dir * k + files.length * k) % files.length];
      if (file === PAGE.file) return null;
      if (withHits.has(file)) return file;
    }
    return null;
  }

  function showCount_() {
    if (!countEl) return;
    if (!query) {
      countEl.textContent = '';
    } else if (!pageHits.length) {
      countEl.textContent = results.length ? 'none here' : (index ? 'no matches' : '0');
    } else {
      countEl.textContent = `${current < 0 ? '–' : current + 1} / ${pageHits.length}`;
    }
    if (toggleCount) toggleCount.textContent = query && index ? String(results.length) : '';
  }

  /** @return {!Promise<void>} Loads search-index.js once. */
  function loadIndex_() {
    if (index) return Promise.resolve();
    if (!indexPromise) {
      indexPromise = new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = INDEX_SCRIPT;
        script.onload = () => {
          index = window.DECKBOOK_SEARCH || {pages: []};
          for (const page of index.pages) {
            for (const section of page.sections) {
              section.folded = fold_(section.text);
              section.foldedMath = section.math.map(fold_);
            }
          }
          resolve();
        };
        script.onerror = () => {
          indexPromise = null;
          reject(new Error('search index not loaded'));
        };
        document.head.appendChild(script);
      });
    }
    return indexPromise;
  }

  /**
   * Matches of a query in the index.
   * @param {string} q
   * @return {!Array<!Object>} {file, page, si, ordinal, kind ('text' | 'math'), start, end,
   *     mi (the equation, for 'math')}
   */
  function searchIndex_(q) {
    const out = [];
    const re = pattern_(q);
    index.pages.forEach((page, pi) => {
      page.sections.forEach((section, si) => {
        re.lastIndex = 0;
        let ordinal = 0;
        for (let m = re.exec(section.folded); m; m = re.exec(section.folded)) {
          if (!m[0].length) {
            re.lastIndex++;
            continue;
          }
          out.push({file: page.file, pi, si, ordinal: ordinal++, kind: 'text', start: m.index,
                    end: m.index + m[0].length});
        }
        section.foldedMath.forEach((tex, mi) => {
          re.lastIndex = 0;
          if (re.test(tex)) out.push({file: page.file, pi, si, ordinal: -1, kind: 'math', mi});
        });
      });
    });
    return out;
  }

  function renderResults_() {
    if (!panel) return;
    resultsEl.textContent = '';
    summaryEl.hidden = false;
    if (!results.length) {
      summaryEl.textContent = `No matches for “${input.value.trim()}”.`;
      return;
    }
    const pages = new Set(results.map((r) => r.file)).size;
    summaryEl.textContent = `${results.length} match${results.length === 1 ? '' : 'es'} in ` +
        `${pages} page${pages === 1 ? '' : 's'}.`;
    const frag = document.createDocumentFragment();
    let group = null;
    let lastPage = -1;
    results.slice(0, MAX_RESULTS).forEach((r, i) => {
      const page = index.pages[r.pi];
      if (r.pi !== lastPage) {
        lastPage = r.pi;
        group = document.createElement('section');
        group.className = 'search-group';
        if (page.file === PAGE.file) group.classList.add('current-page');
        const h = document.createElement('h3');
        const name = document.createElement('span');
        name.textContent = page.name || page.title || page.file;
        const n = document.createElement('span');
        n.className = 'n';
        n.textContent = String(results.filter((x) => x.pi === r.pi).length);
        h.append(name, n);
        group.appendChild(h);
        frag.appendChild(group);
      }
      group.appendChild(resultButton_(r, i));
    });
    if (results.length > MAX_RESULTS) {
      const more = document.createElement('p');
      more.className = 'search-more';
      more.textContent = `${results.length - MAX_RESULTS} more… (refine the search)`;
      frag.appendChild(more);
    }
    resultsEl.appendChild(frag);
    markActiveResult_();
  }

  /** @return {!Element} One result: where it is, and its context. */
  function resultButton_(r, i) {
    const page = index.pages[r.pi];
    const section = page.sections[r.si];
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'search-hit';
    btn.dataset.i = String(i);
    const where = document.createElement('span');
    where.className = 'where';
    where.textContent = section.heading && section.heading !== page.title ? section.heading : '';
    if (r.kind === 'math') {
      const tag = document.createElement('span');
      tag.className = 'tag';
      tag.textContent = 'equation';
      where.appendChild(tag);
    }
    if (where.textContent) btn.appendChild(where);
    const body = document.createElement('span');
    if (r.kind === 'math') {
      body.innerHTML = texContext_(section.math[r.mi], section.foldedMath[r.mi]);
    } else {
      body.innerHTML = context_(section, r.start, r.end);
    }
    btn.appendChild(body);
    return btn;
  }

  /** @return {string} HTML: the match with up to CONTEXT characters each side, in one block. */
  function context_(section, start, end) {
    const text = section.text;
    let from = Math.max(0, start - CONTEXT);
    let to = Math.min(text.length, end + CONTEXT);
    const nlBefore = text.lastIndexOf('\n', start - 1);
    if (nlBefore >= from) from = nlBefore + 1;
    const nlAfter = text.indexOf('\n', end);
    if (nlAfter >= 0 && nlAfter < to) to = nlAfter;
    if (from > 0 && from === start - CONTEXT) from = cutWord_(text, from, 1);
    if (to < text.length && to === end + CONTEXT) to = cutWord_(text, to, -1);
    let mathIndex = 0;
    for (let k = text.indexOf(MATH_MARK); k >= 0 && k < from; k = text.indexOf(MATH_MARK, k + 1)) {
      mathIndex++;
    }
    const piece = (a, b) => {
      let html = '';
      for (const part of text.slice(a, b).split(MATH_MARK).entries()) {
        if (part[0] > 0) html += texElement_(section.math[mathIndex++] || '').outerHTML;
        html += escape_(part[1]);
      }
      return html;
    };
    return (from > 0 && text[from - 1] !== '\n' ? '…' : '') + piece(from, start) +
        `<mark>${piece(start, end)}</mark>` + piece(end, to) +
        (to < text.length && text[to] !== '\n' ? '…' : '');
  }

  /** @return {number} The offset moved to a word boundary (dir 1: forward, -1: back). */
  function cutWord_(text, at, dir) {
    let k = at;
    for (let n = 0; n < 15 && k > 0 && k < text.length && !/\s/.test(text[k]); n++) k += dir;
    return /\s/.test(text[k] || ' ') ? k + (dir > 0 ? 1 : 0) : at;
  }

  /**
   * An equation in a result's context: rendered inline (its \\tag dropped) when short enough,
   * else a placeholder.
   * @param {string} tex
   * @return {!Element}
   */
  function texElement_(tex) {
    const span = document.createElement('span');
    const plain = tex.replace(/\\tag\*?\{[^}]*\}/g, '').trim();
    if (window.katex && plain.length <= MAX_TEX) {
      try {
        window.katex.render(plain, span, {throwOnError: true, displayMode: false});
        return span;
      } catch (err) { /* fall through */ }
    }
    span.className = 'tex-placeholder';
    span.textContent = '[equation]';
    span.title = tex;
    return span;
  }

  /**
   * HTML for a match inside an equation: the equation rendered when it is short, else its TeX
   * around the match, marked.
   * @param {string} tex The source.
   * @param {string} folded Its folded form (same offsets).
   * @return {string}
   */
  function texContext_(tex, folded) {
    const plain = tex.replace(/\\tag\*?\{[^}]*\}/g, '').trim();
    if (plain.length <= SHORT_TEX) return texElement_(tex).outerHTML;
    const re = pattern_(query);
    const m = re.exec(folded);
    if (!m) return `<code class="tex">${escape_(tex.slice(0, 2 * CONTEXT))}…</code>`;
    const from = Math.max(0, m.index - CONTEXT);
    const to = Math.min(tex.length, m.index + m[0].length + CONTEXT);
    return `<code class="tex">${from > 0 ? '…' : ''}${escape_(tex.slice(from, m.index))}` +
        `<mark>${escape_(tex.slice(m.index, m.index + m[0].length))}</mark>` +
        `${escape_(tex.slice(m.index + m[0].length, to))}${to < tex.length ? '…' : ''}</code>`;
  }

  function escape_(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  /** Highlights the result of the current match on this page, and scrolls it into view. */
  function markActiveResult_() {
    if (!panel) return;
    for (const el of resultsEl.querySelectorAll('.search-hit.active')) {
      el.classList.remove('active');
    }
    const hit = pageHits[current];
    if (!hit || !index) return;
    const i = results.findIndex((r) => r.file === PAGE.file && r.kind === 'text' &&
        r.si === hit.section && r.ordinal === hit.ordinal);
    const btn = i >= 0 ? resultsEl.querySelector(`.search-hit[data-i="${i}"]`) : null;
    if (btn) {
      btn.classList.add('active');
      if (!document.body.classList.contains('search-closed')) btn.scrollIntoView({block: 'nearest'});
    }
  }

  function onResultClick_(ev) {
    const btn = ev.target.closest('.search-hit');
    if (!btn) return;
    const r = results[Number(btn.dataset.i)];
    if (!r) return;
    const page = index.pages[r.pi];
    const anchor = page.sections[r.si].anchor;
    if (window.BOOK_LAYOUT && window.BOOK_LAYOUT.isNarrow()) setPanel_(false);
    if (r.file === PAGE.file) {
      useGoto_({file: r.file, si: r.si, ordinal: r.ordinal, anchor});
      return;
    }
    writeGoto_({file: r.file, si: r.si, ordinal: r.ordinal, anchor});
    location.href = r.file + (anchor ? `#${anchor}` : '');
  }

  /** Goes to a match on this page: by section and ordinal, or the first / last. */
  function useGoto_(goto) {
    if (goto.last && pageHits.length) {
      setCurrent_(pageHits.length - 1);
      return;
    }
    const i = pageHits.findIndex((h) => h.section === goto.si && h.ordinal === goto.ordinal);
    if (i >= 0) {
      setCurrent_(i);
    } else if (goto.anchor) {  // an equation, or a match the page lays out differently
      const el = document.getElementById(goto.anchor);
      if (el) el.scrollIntoView({block: 'start', behavior: 'smooth'});
      const after = pageHits.findIndex((h) => h.section >= (goto.si || 0));
      if (after >= 0) setCurrent_(after, false);
    } else if (pageHits.length) {
      setCurrent_(0);
    }
  }

  function writeGoto_(goto) {
    storageSet_(KEY_GOTO, JSON.stringify(goto));
  }

  /** @return {?Object} The jump a previous page asked for, if it is for this page. */
  function readGoto_() {
    const raw = storageGet_(KEY_GOTO);
    if (!raw) return null;
    storageRemove_(KEY_GOTO);
    try {
      const goto = JSON.parse(raw);
      return goto && goto.file === PAGE.file ? goto : null;
    } catch (err) {
      return null;
    }
  }

  /**
   * Opens or closes the results panel.
   * @param {boolean} open
   * @param {boolean=} save Remember it for this tab (default true).
   */
  function setPanel_(open, save = true) {
    if (!panel) return;
    document.body.classList.toggle('search-closed', !open);
    if (toggleBtn) toggleBtn.setAttribute('aria-pressed', String(open));
    if (save) storageSet_(KEY_PANEL, open ? 'open' : 'closed');
    if (open) markActiveResult_();
  }

  function storageGet_(key) {
    try {
      return sessionStorage.getItem(key);
    } catch (err) {
      return null;
    }
  }

  function storageSet_(key, value) {
    try {
      sessionStorage.setItem(key, value);
    } catch (err) { /* storage unavailable: nothing carries to the next page */ }
  }

  function storageRemove_(key) {
    try {
      sessionStorage.removeItem(key);
    } catch (err) { /* see storageSet_ */ }
  }
})();
