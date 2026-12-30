# Configuration
<!-- result: every key of deckbook.yaml -->

## An example

```yaml
title: Surface fuels from public remote sensing   # required
description: One paragraph for the home page.
storage_key: fuels            # browser storage prefix (default: from the title)
content: content              # the content folder
site: site                    # the output folder
assets: [figures]             # folders of content/ copied to the site root
css: [theme.css]              # extra stylesheets for every page
boxes:                        # extra box names and their default titles
  tip: Tip
home:                         # the generated home page (several editions, none at the root)
  title: Surface fuels
  intro: Markdown under the title.
  footer: Markdown at the bottom.
switcher:                     # optional: a project switcher in the top bar (or: auto)
  - paper
  - {group: talk, label: Talk}
features:                     # project-wide feature defaults
  home_button: true
  figure_zoom: true
editions:
  - id: presentation
    path: ''                  # at the site root
    layout: slides
    group: talk
  - id: paper
    layout: paper
    group: talk
    pdf: {engine: typst, name: surface-fuels-paper.pdf}   # or auto, or a PDF's path
    features:
      print: true
serve:
  port: 8000
  port_tries: 5
  comments: comments
  notes: notes
  notes_file: notes.md
  settings: settings.json
  auth_file: auth.yaml
```

Paths are relative to the config file. Unknown keys are errors, since they are usually typos.
Every message names the key, for example
`deckbook.yaml: editions[paper].layout: expected one of book, slides, paper, pdf, got 'deck'`.

## Edition keys

| Key | Default | Meaning |
|-----|---------|---------|
| `id` | required | short name: lower-case letters, digits, `_`, `-` |
| `title` | `index.md`'s title, else the project's | shown in the sidebar and page titles |
| `label` | the id, capitalised | shown in the edition switch and on the home page |
| `description` | | one line for the home page |
| `source` | the id | folder under `content/` (`.` for `content/` itself); for `layout: pdf`, the PDF file under `content/` |
| `path` | `''` with one edition, else the id | folder in the site (`''`: the root) |
| `layout` | `book` | `book`, `slides`, `paper`, or `pdf` (an existing PDF, see [PDF edition](10_pdf_edition.html)) |
| `group` | | editions in one group get the edition switch (not for `pdf`) |
| `features` | the project's | per-edition feature changes |
| `toc_groups` | per layout | the two sidebar headings, e.g. `[Chapters, Appendices]` |
| `toc_depth` | 2 (book), 3 | headings listed under the current page: 2 for `##`, 3 adds `###` |
| `kicker` | `Chapter {label}` (book), `[{label}] {title}` | top-bar label of a page |
| `appendix_kicker` | `Appendix {label}` (book) | the same for appendix pages |
| `appendix_prefix` | `App. ` (book), none | before appendix numbers in titles and the pager |
| `intro` | | markdown for a generated title page (no `index.md`) |
| `notebooks` | | folder of companion notebooks, named on the page whose file stem they start with |
| `pdf` | | `auto`, `{engine: typst, layout: x.typ, name: y.pdf}` (typeset, see [PDF](08_pdf.html)), or the path of an existing PDF |
| `pdf_name` | the file's name | download name of the PDF (an existing one, or a typeset one whose file is `name`) |
| `notes_file` | `serve.notes_file` | the note file this edition opens, e.g. `smith-notes.md`; its file choice is remembered apart from the other editions' |
