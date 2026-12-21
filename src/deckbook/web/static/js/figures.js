/**
 * @fileoverview Figures and the title page: click a figure to view it full-screen (click or Esc
 * closes), and each row of a title page's overview table links to its page.
 *
 * License: BSD 3-Clause
 */
(() => {
  'use strict';

  //
  // CONSTANTS
  //
  /** Class of the full-screen overlay. */
  const OVERLAY_CLASS = 'zoom-overlay';

  //
  // PUBLIC
  //
  /** Makes every figure in the article open full-screen on click (`zoom` on <body>). */
  function setupZoom() {
    if (document.body.dataset.zoom !== 'on') return;
    const overlay = document.createElement('div');
    overlay.className = `${OVERLAY_CLASS} no-annotate`;
    overlay.hidden = true;
    const big = document.createElement('img');
    overlay.appendChild(big);
    document.body.appendChild(overlay);
    overlay.addEventListener('click', () => {
      overlay.hidden = true;
    });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && !overlay.hidden) overlay.hidden = true;
    });
    for (const img of document.querySelectorAll('.chapter img')) {
      img.classList.add('zoomable');
      img.title = img.title || 'Click to enlarge';
      img.addEventListener('click', () => {
        big.src = img.src;
        big.alt = img.alt;
        overlay.hidden = false;
      });
    }
  }

  /** Makes each row of a title page's overview table a link to its page. */
  function setupOverview() {
    for (const row of document.querySelectorAll('.overview tr[data-href]')) {
      row.addEventListener('click', (event) => {
        const selecting = String(window.getSelection()).length > 0;
        if (!event.target.closest('a') && !selecting) window.location.href = row.dataset.href;
      });
    }
  }

  //
  // INTERNAL
  //
  setupZoom();
  setupOverview();
})();
