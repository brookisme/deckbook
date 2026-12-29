/**
 * @fileoverview The ⚙ settings panel: book font, text size, line spacing and column width;
 * note and editor fonts and note text size; widths of the contents, comments and notes panels.
 * Changes apply as you make them and are stored by SETTINGS (deckbook.js): in settings.json when
 * the server runs, else in this browser. Each row has ↺ to go back to its default.
 *
 * License: BSD 3-Clause
 */
(() => {
  //
  // CONSTANTS
  //
  const S = window.SETTINGS;
  const STEPS = window.TEXT_SIZE ? window.TEXT_SIZE.STEPS : [1];
  /** Rows of the panel, by group. kind: font | scale | range | width. */
  const FIELDS = [
    ['Book', [
      {name: 'bookFont', label: 'Font', kind: 'font'},
      {name: 'bookScale', label: 'Text size', kind: 'scale'},
      {name: 'bookLeading', label: 'Line spacing', kind: 'range', min: 1.3, max: 2.2,
        step: 0.05, format: (v) => v.toFixed(2)},
      {name: 'measure', label: 'Column width', kind: 'range', min: 30, max: 80, step: 1,
        format: (v) => `${v} rem`},
    ]],
    ['Notes', [
      {name: 'notesFont', label: 'Rendered font', kind: 'font', needs: '#notes-panel'},
      {name: 'editorFont', label: 'Editor font', kind: 'font', needs: '#notes-panel'},
      {name: 'notesScale', label: 'Text size', kind: 'scale', needs: '#notes-panel'},
    ]],
    ['Panels', [
      {name: 'sidebarW', label: 'Contents width', kind: 'width', min: 160, max: 520,
        needs: '#sidebar'},
      {name: 'panelW', label: 'Comments width', kind: 'width', min: 240, max: 1000,
        needs: '#comments-panel'},
      {name: 'notesW', label: 'Notes width', kind: 'width', min: 240, max: 1800,
        needs: '#notes-panel'},
      {name: 'searchW', label: 'Search results width', kind: 'width', min: 240, max: 1000,
        needs: '#search-panel'},
    ]],
  ];
  /** Elements whose width a width setting sets (to show the current width when unset). */
  const WIDTH_PROBE = {sidebarW: '--sidebar-w', panelW: '--panel-w', notesW: '--notes-w',
                       searchW: '--search-w'};

  const panel = document.getElementById('settings');
  const button = document.getElementById('show-settings');
  const rows = {};

  //
  // PUBLIC (none: the panel is driven by its button)
  //

  //
  // INTERNAL
  //
  function init_() {
    if (!S || !panel || !button) return;
    const fields = document.getElementById('settings-fields');
    for (const [title, all] of FIELDS) {
      // Rows for parts of the page this edition does not have (e.g. no notes) are left out.
      const list = all.filter((f) => !f.needs || document.querySelector(f.needs));
      if (!list.length) continue;
      const group = document.createElement('fieldset');
      group.className = 'settings-group';
      const legend = document.createElement('legend');
      legend.textContent = title;
      group.appendChild(legend);
      for (const field of list) group.appendChild(makeRow_(field));
      fields.appendChild(group);
    }
    button.addEventListener('click', () => show_(panel.hidden));
    document.getElementById('close-settings').addEventListener('click', () => show_(false));
    document.getElementById('settings-reset-all').addEventListener('click', () => S.resetAll());
    document.addEventListener('pointerdown', (ev) => {
      if (!panel.hidden && !ev.target.closest('#settings, #show-settings')) show_(false);
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key !== 'Escape' || panel.hidden) return;
      ev.stopImmediatePropagation();
      show_(false);
      button.focus();
    }, true);
    S.onChange(refresh_);
    window.addEventListener('resize', () => {
      if (!panel.hidden) refresh_();
    });
    refresh_();
  }

  /** Builds one labelled row: control, value, ↺. */
  function makeRow_(field) {
    const row = document.createElement('div');
    row.className = 'settings-row';
    row.dataset.setting = field.name;
    const id = `setting-${field.name}`;
    const label = document.createElement('label');
    label.htmlFor = id;
    label.textContent = field.label;
    let control;
    if (field.kind === 'font' || field.kind === 'scale') {
      control = document.createElement('select');
      const options = field.kind === 'font' ? S.fontChoices(field.name) :
          STEPS.map((s) => [String(s), `${Math.round(s * 100)}%`]);
      for (const [value, text] of options) control.add(new Option(text, value));
      control.addEventListener('change', () => S.set(field.name, control.value));
    } else {
      control = document.createElement('input');
      control.type = 'range';
      control.min = String(field.min);
      control.max = String(field.max);
      control.step = String(field.step || 10);
      control.addEventListener('input', () => S.set(field.name, Number(control.value)));
    }
    control.id = id;
    const value = document.createElement('output');
    value.className = 'settings-value';
    value.htmlFor = id;
    const reset = document.createElement('button');
    reset.type = 'button';
    reset.className = 'settings-reset';
    reset.textContent = '↺';
    reset.title = `${field.label}: back to the default`;
    reset.setAttribute('aria-label', reset.title);
    reset.addEventListener('click', () => S.set(field.name, null));
    row.append(label, control, value, reset);
    rows[field.name] = {field, control, value, reset};
    return row;
  }

  /** Shows the current values in every row and where they are saved. */
  function refresh_() {
    for (const {field, control, value, reset} of Object.values(rows)) {
      const v = S.get(field.name);
      const set = S.isSet(field.name);
      reset.disabled = !set;
      if (field.kind === 'font') {
        control.value = v;
        value.textContent = '';
      } else if (field.kind === 'scale') {
        if (![...control.options].some((o) => Number(o.value) === v)) {
          control.add(new Option(`${Math.round(v * 100)}%`, String(v)));
        }
        control.value = [...control.options].find((o) => Number(o.value) === v).value;
        value.textContent = '';
      } else if (field.kind === 'range') {
        control.value = String(v);
        value.textContent = field.format(v);
      } else {
        const px = set ? v : probeWidth_(WIDTH_PROBE[field.name]);
        if (document.activeElement !== control) control.value = String(px);
        value.textContent = set ? `${v} px` : `default (${px} px)`;
      }
      control.closest('.settings-row').classList.toggle('changed', set);
    }
    document.getElementById('settings-storage').textContent = S.storage() === 'server' ?
        'Saved to settings.json' : 'Saved in this browser only';
  }

  /** @return {number} The width in px a CSS length variable resolves to now. */
  function probeWidth_(cssVar) {
    const probe = document.createElement('div');
    probe.style.cssText = `position:absolute;visibility:hidden;width:var(${cssVar})`;
    document.body.appendChild(probe);
    const px = probe.offsetWidth;
    probe.remove();
    return px;
  }

  function show_(open) {
    panel.hidden = !open;
    button.setAttribute('aria-expanded', String(open));
    if (open) {
      refresh_();
      const first = panel.querySelector('select, input');
      if (first) first.focus();
    }
  }

  init_();
})();
