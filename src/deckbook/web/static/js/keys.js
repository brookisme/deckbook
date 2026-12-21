/**
 * @fileoverview Keyboard shortcuts and moving around the book.
 *
 * - ⌃⇧N / ⌃⇧C: show / hide the notes / comments panel; ⌃⇧E: notes Edit ⇄ Rendered (all three
 *   also work while typing).
 * - When the book has focus: ← / → previous / next section, ↑ / ↓ previous / next chapter, and
 *   with Shift the note also scrolls to its matching heading (DeckNotes.syncTo). `?` lists the
 *   shortcuts.
 * - The book "has focus" unless the keyboard focus is in a text field, a panel (notes or
 *   comments) or a resize handle, or the last click was inside an open panel. There the arrows
 *   keep their normal job.
 * - In a PDF edition (window.DeckPdf): ← / → previous / next page, ↑ / ↓ previous / next outline
 *   entry (or 10 pages), and ⌃⇧− / ⌃⇧+ / ⌃⇧0 zoom the PDF.
 * - `DeckNav.goTo(num)` moves the book to a chapter, section or equation (from BOOK_SECTIONS),
 *   loading another page if needed (after saving the note).
 *
 * License: BSD 3-Clause
 */
(() => {
  'use strict';

  //
  // CONSTANTS
  //
  const SECTIONS = window.BOOK_SECTIONS || {order: [], items: {}};
  const PAGE_FILE = window.DECKBOOK_PAGE.file;
  /** Where the arrows keep their normal job. */
  const PANEL_SELECTOR = '.notes-panel, .comments-panel, .settings-panel';
  const OWN_KEYS_SELECTOR = 'input, textarea, select, [contenteditable=""], ' +
      '[contenteditable="true"], .panel-resizer';
  /** Longest wait for the note to save before following a link to another page. */
  const FLUSH_TIMEOUT_MS = 2000;
  /** Slack, in px, when deciding whether a heading has reached the top of the window. */
  const TOP_SLACK_PX = 6;

  const overlay = document.getElementById('shortcuts');
  /** The element of the last click (or tap). */
  let lastPointerTarget = null;
  /** The stop the keys last moved to on this page, and the scroll position it left. */
  let lastMove = null;

  //
  // PUBLIC
  //
  /**
   * Moves the book to a chapter, section or equation.
   * @param {string} num A key of BOOK_SECTIONS.items, e.g. "3", "3.4", "B.2", "eq2.3".
   * @param {{flash: (boolean|undefined)}=} opts `flash` briefly outlines the target.
   * @return {!Promise<boolean>} Whether `num` exists.
   */
  async function goTo(num, opts = {}) {
    const item = SECTIONS.items[num];
    if (!item) return false;
    if (item.kind === 'page' && item.page === PAGE_FILE && window.DeckPdf) {
      window.DeckPdf.goToPage(Number(item.anchor.split('=')[1]));
      return true;
    }
    if (item.page !== PAGE_FILE) {
      if (window.DeckNotes) {
        await Promise.race([window.DeckNotes.flush(),
          new Promise((resolve) => setTimeout(resolve, FLUSH_TIMEOUT_MS))]);
      }
      location.href = item.anchor ? `${item.page}#${item.anchor}` : item.page;
      return true;
    }
    const el = item.anchor ? document.getElementById(item.anchor) : null;
    if (el) {
      el.scrollIntoView({block: item.kind === 'equation' ? 'center' : 'start'});
      history.replaceState(null, '', `#${item.anchor}`);
      if (opts.flash) flash_(el);
    } else {
      window.scrollTo({top: 0});
      history.replaceState(null, '', location.pathname + location.search);
    }
    return true;
  }

  //
  // INTERNAL — moving through the book
  //
  /**
   * Index in BOOK_SECTIONS.order of where the reader is: the last stop on this page whose
   * heading is at or above the top of the reading area. If the keys moved the book and nothing
   * has scrolled since, that stop (a short last section may never reach the top).
   * @return {?number} null on pages outside the book (the index).
   */
  function currentStop_() {
    if (lastMove && Math.abs(window.scrollY - lastMove.scrollY) < 2) return lastMove.index;
    const top = scrollPaddingTop_() + TOP_SLACK_PX;
    let current = null;
    SECTIONS.order.forEach((num, i) => {
      const item = SECTIONS.items[num];
      if (item.page !== PAGE_FILE) return;
      if (!item.anchor) {
        if (current === null) current = i;
        return;
      }
      const el = document.getElementById(item.anchor);
      if (el && el.getBoundingClientRect().top <= top) current = i;
    });
    return current;
  }

  /**
   * Where an arrow key goes from stop `from`.
   * @param {string} key ArrowLeft / ArrowRight / ArrowUp / ArrowDown.
   * @param {?number} from Current stop index (null: not in the book yet).
   * @return {?number} Target stop index, or null at the ends of the book.
   */
  function targetStop_(key, from) {
    const order = SECTIONS.order;
    if (!order.length) return null;
    if (from === null) return key === 'ArrowRight' || key === 'ArrowDown' ? 0 : null;
    const isChapter = (i) => SECTIONS.items[order[i]].kind !== 'section';
    if (key === 'ArrowRight') return from + 1 < order.length ? from + 1 : null;
    if (key === 'ArrowLeft') return from > 0 ? from - 1 : null;
    if (key === 'ArrowDown') {
      for (let i = from + 1; i < order.length; i++) if (isChapter(i)) return i;
      return null;
    }
    // ArrowUp: straight to the previous chapter (from anywhere in chapter 3, to chapter 2).
    let chapter = from;
    while (chapter > 0 && !isChapter(chapter)) chapter--;
    for (let i = chapter - 1; i >= 0; i--) if (isChapter(i)) return i;
    return null;
  }

  /**
   * Handles an arrow key for the book.
   * @param {string} key
   * @param {boolean} withNote Also scroll the note to the matching heading.
   */
  function move_(key, withNote) {
    const target = targetStop_(key, currentStop_());
    if (target === null) return;
    const num = SECTIONS.order[target];
    const item = SECTIONS.items[num];
    if (withNote && window.DeckNotes) {
      if (item.page === PAGE_FILE) window.DeckNotes.syncTo(num);
      else window.DeckNotes.syncAfterNavigation(num);
    }
    goTo(num);
    if (item.page === PAGE_FILE) lastMove = {index: target, scrollY: window.scrollY};
  }

  //
  // INTERNAL — keys
  //
  function onKeyDown_(ev) {
    if (ev.ctrlKey && ev.shiftKey && !ev.metaKey && !ev.altKey &&
        ['Equal', 'Minus', 'Digit0', 'NumpadAdd', 'NumpadSubtract'].includes(ev.code)) {
      ev.preventDefault();
      if (!window.TEXT_SIZE) return;
      const dir = {Equal: 1, NumpadAdd: 1, Minus: -1, NumpadSubtract: -1, Digit0: 0}[ev.code];
      if (window.DeckPdf && !notesHaveFocus_()) window.DeckPdf.zoom(dir);
      else window.TEXT_SIZE.change(notesHaveFocus_() ? 'notes' : 'book', dir);
      return;
    }
    if (ev.ctrlKey && ev.shiftKey && !ev.metaKey && !ev.altKey &&
        ['KeyN', 'KeyC', 'KeyE'].includes(ev.code)) {
      ev.preventDefault();
      if (ev.code === 'KeyN') {
        if (window.DeckNotes) window.DeckNotes.toggle();
      } else if (ev.code === 'KeyE') {
        if (window.DeckNotes) window.DeckNotes.toggleMode();
      } else {
        const toggle = document.getElementById('toggle-panel');
        if (toggle) toggle.click();
      }
      return;
    }
    if (ev.defaultPrevented || ev.isComposing || ev.metaKey || ev.ctrlKey || ev.altKey) return;
    if (ev.key === 'Escape' && overlay && !overlay.hidden) {
      showOverlay_(false);
      return;
    }
    if (!bookHasFocus_() || document.querySelector('.zoom-overlay:not([hidden])')) return;
    if (ev.key === '?') {
      ev.preventDefault();
      showOverlay_(overlay.hidden);
      return;
    }
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(ev.key)) return;
    ev.preventDefault();
    if (overlay && !overlay.hidden) showOverlay_(false);
    if (window.DeckPdf) window.DeckPdf.key(ev.key);
    else move_(ev.key, ev.shiftKey);
  }

  /** @return {boolean} Whether the arrows should move the book (see the file overview). */
  function bookHasFocus_() {
    const active = document.activeElement;
    if (active && active !== document.body && active.closest &&
        (active.closest(PANEL_SELECTOR) || active.matches(OWN_KEYS_SELECTOR))) {
      return false;
    }
    const panel = lastPointerTarget && lastPointerTarget.isConnected &&
        lastPointerTarget.closest(PANEL_SELECTOR);
    return !(panel && getComputedStyle(panel).visibility !== 'hidden' && panel.offsetWidth > 0);
  }

  /** @return {boolean} Whether the notes panel has focus (or was last clicked, and is open). */
  function notesHaveFocus_() {
    const active = document.activeElement;
    if (active && active.closest && active.closest('.notes-panel')) return true;
    const panel = lastPointerTarget && lastPointerTarget.isConnected &&
        lastPointerTarget.closest('.notes-panel');
    return Boolean(panel && !document.body.classList.contains('notes-closed'));
  }

  function showOverlay_(show) {
    if (!overlay) return;
    overlay.hidden = !show;
    const button = document.getElementById('show-shortcuts');
    if (button) button.setAttribute('aria-pressed', String(show));
  }

  //
  // INTERNAL — helpers
  //
  /** @return {number} The page's scroll-padding-top in px (room for the sticky top bar). */
  function scrollPaddingTop_() {
    return parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
  }

  function flash_(el) {
    el.classList.remove('flash');
    void el.offsetWidth;  // restart the animation
    el.classList.add('flash');
    setTimeout(() => el.classList.remove('flash'), 1500);
  }

  function wire_() {
    document.addEventListener('keydown', onKeyDown_);
    document.addEventListener('pointerdown', (ev) => {
      lastPointerTarget = ev.target instanceof Element ? ev.target : null;
    }, true);
    window.addEventListener('scroll', () => {
      if (lastMove && Math.abs(window.scrollY - lastMove.scrollY) >= 2) lastMove = null;
    }, {passive: true});
    const button = document.getElementById('show-shortcuts');
    if (button) button.addEventListener('click', () => showOverlay_(overlay.hidden));
    if (overlay) {
      overlay.addEventListener('click', (ev) => {
        if (ev.target === overlay) showOverlay_(false);
      });
    }
  }

  window.DeckNav = {goTo, targetStop: targetStop_, currentStop: currentStop_};
  wire_();
})();
