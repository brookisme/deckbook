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

An edition with `pdf:` offers a PDF with a *Download PDF* button: one deckbook typesets
(`pdf: auto`, see [PDF](08_pdf.html)) or one made elsewhere (`pdf: out/paper.pdf`).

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
| ? | the list of shortcuts |

In a [PDF edition](10_pdf_edition.html), ← → go to the previous / next page, ↑ ↓ to the previous
/ next outline entry, and the text-size keys zoom the PDF.
