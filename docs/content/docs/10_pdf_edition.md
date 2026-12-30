# PDF edition
<!-- result: an existing PDF, read and annotated in the browser like any other edition -->

## Turning it on

```yaml
editions:
  - id: reading
    label: Smith (2020)
    layout: pdf
    source: papers/smith-2020.pdf     # a PDF under content/
```

The PDF is shown as it is, page by page. Nothing is converted, and the original file is never
changed. The [example PDF](example-pdf/index.html) on this site is the example paper's typeset
PDF, set up this way.

A PDF edition takes the usual `id`, `label`, `title`, `description`, `path` and `features`. Its
title is `title:`, else the PDF's own title, else the file name. It has no `group` (its pages
can't be matched with markdown pages) and no `pdf:` (it is a PDF already).

## Reading

- **Pages** are drawn as you scroll to them, the visible ones and their neighbours, so long PDFs
  open quickly.
- **The contents sidebar** lists the PDF's outline (its bookmarks), if it has one, and every
  page.
- **Keys**: ← / → go to the previous or next page. ↑ / ↓ go to the previous or next outline entry,
  or 10 pages if the PDF has no outline.
- **Width**: the page fits the column's width, and keeps fitting as panels open and close or
  the window changes. The **Width** menu sets it to a share of the column instead (50% to
  300%); A− / A+ (or ⌃⇧− / ⌃⇧+) step through the same values, and the middle button goes back to
  the fit. The width is remembered per edition.
- **Links**: `#page=7` at the end of the address opens page 7. Links inside the PDF work.
- **The PDF's own annotations** (notes, highlights, links) are shown, read-only.
- **Download PDF** in the top bar downloads the original. It replaces Print here: print the PDF
  from your PDF reader.

## Comments, highlights and notes

Select text on a page, then use the same toolbar as on other pages: **+ Comment**,
**Highlight**, **→ Note** and **Link → Note**.

- A selection stays within one page. If it runs on, it is cut at the end of the page it starts
  on.
- **+ Page comment** in the toolbar comments on the page you are on as a whole.
- Comments are kept like any others, in `comments/<edition id>/<pdf name>.json`, for example
  `comments/reading/smith-2020.json`. They are found again each time a page is drawn, by their
  text and its surroundings. A comment whose text is gone, for example after the PDF was
  replaced, is shown as orphaned and is kept.
- **→ Note** inserts the selected text into your note.
- **Its own note.** Give the edition `notes_file: smith-2020-notes.md` and its notes panel opens
  that file in the notes folder, while the other editions keep theirs. Any edition can take
  this key.
- **Link → Note** inserts a link to the page, `[p. 12](#reading:p12)`. In the rendered note, on
  any edition, the link opens the PDF edition at that page, or scrolls to it if you are there.

## Export annotated PDF

**Export annotated PDF** downloads a copy of the PDF with the comments and highlights written
into it as standard PDF annotations, so they show in any PDF reader:

- each comment or highlight becomes a highlight annotation over its text, holding the comment's
  text (markdown, as plain text) and its author;
- a page comment becomes a note icon in the page's top-left corner.

Comments whose text can no longer be found are left out, and you are told how many.

## Scanned PDFs

A scanned page has no text, only a picture, so there is nothing to select. Such pages take
**page comments only**. The toolbar says so when you are on one. To comment on a scan's text, run
it through OCR first (for example `ocrmypdf`), which adds a text layer.

## Hosting

The viewer is plain files: PDF.js and pdf-lib are bundled (Apache-2.0 and MIT; their licences are
in `static/vendor/`), and they are copied into the site only if a PDF edition exists. Any static
host works, like GitHub Pages. The page needs a web server, not a file opened from disk, because
browsers don't run its JavaScript modules from `file://`. `deckbook serve` and
`python -m http.server` both work.
