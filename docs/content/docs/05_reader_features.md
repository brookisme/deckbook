# Reader features
<!-- result: turn each part of the reader on or off -->

Each feature is on or off for the whole project (`features:`) and can be changed per edition
(`editions[].features:`).

| Feature | Default | What the reader gets |
|---------|---------|----------------------|
| `toc` | on | the contents sidebar (☰ Contents) |
| `comments` | on | highlights and comments on selected text, a comments panel, export and import |
| `notes` | on | a notes panel: one markdown + LaTeX note for the whole site, with links into the text |
| `note_files` | on | a menu to open or start other note files (with `deckbook serve`) |
| `settings` | on | the ⚙ panel: fonts, sizes, line spacing and panel widths |
| `text_size` | on | A− / A+ buttons for the page and the notes |
| `shortcuts` | on | keyboard shortcuts and the `?` list of them |
| `print` | off | a Print button (print the page, or save it as a PDF) |
| `home_button` | off | a ⌂ button to the site's home page, or the edition's title page |
| `figure_zoom` | off | click an image to see it full-window |
| `password` | off | `deckbook serve` asks for a login for this edition (see [Serving](07_serving_and_hosting.html)) |
| `search` | on | a search box that highlights matches on the page and steps through them |
| `search_panel` | `auto` | a results panel listing every match in the edition, by page: `auto` opens it when a search starts, `manual` waits for its *Results* button, `false` leaves it out |

An edition with `pdf:` offers a PDF with a *Download PDF* button: one deckbook typesets
(`pdf: auto`, see [PDF](08_pdf.html)) or one made elsewhere (`pdf: out/paper.pdf`).

`search_panel` is the one feature that is not on or off: it takes `auto`, `manual` or `false`.

## Search

Type in the search box (or press `/`) and every match on the page is highlighted. The count
shows which match you are on; ▲ ▼, or Enter and Shift+Enter in the box, step through them, and
past the last match they go on to the next page that has one (and back). Matching is by phrase
and ignores case and accents: `matern` finds *Matérn*.

The results panel lists every match in the edition, grouped by page in reading order, each with
its section and some text around it. Equations are searched through their TeX source, so
`\Sigma_{ab}` finds them; those results are marked *equation*. Click a result to go to it, on
this page or another. The search stays on as you move between pages, until Esc in the box clears
it. On a narrow screen the panel is a drawer and opens only from its *Results* button.

The index is a file per edition (`search-index.js`) built with the site and loaded the first time
you search, so search works on a static host, from disk and behind logins alike.

## Where things are kept

With `deckbook serve` and no passwords, comments go to `comments/<edition id>/<page>.json`, the
notes to `notes/notes.md` (or the file picked in the notes menu), and the settings to
`settings.json`. These are plain files you can edit, diff and commit.

Opened from disk, from a static host, or on a password-protected server, the reader keeps
comments, notes and settings in the browser's local storage instead. They stay separate per
project (`storage_key`).

## Keyboard

| Keys | Action |
|------|--------|
| ← → | previous / next section |
| ↑ ↓ | previous / next page |
| Ctrl Shift N / C / E | notes, comments, notes edit ⇄ rendered |
| Ctrl Shift + − 0 | text size |
| / | search (in the box: Enter / Shift Enter next / previous match, Esc clears) |
| ? | the list of shortcuts |

In a [PDF edition](10_pdf_edition.html), ← → go to the previous / next page, ↑ ↓ to the previous
/ next outline entry, and the text-size keys step the page width (a share of the column).
