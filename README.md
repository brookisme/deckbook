# deckbook

Build books, presentations and papers from one folder of markdown.

A deckbook project is a `content/` folder and a `deckbook.yaml`. Each document built from it is an
**edition**: a book, a slide-style presentation, a journal-style paper, or all three. An edition
can also be an existing PDF, read and annotated as it is. Every edition gets the same reader:

- a contents sidebar;
- highlights and comments on any selected text;
- a notes panel (one markdown + LaTeX note for the whole site, with links into the text);
- a settings panel, A−/A+ text size, and keyboard shortcuts;
- optionally a print button, a home button, click-to-enlarge figures, a typeset PDF, and a
  *Presentation | Paper* switch between related editions.

`deckbook serve` keeps what readers write in plain files (`comments/`, `notes/`, `settings.json`)
and rebuilds as you edit. With two simple passwords it can host a draft for others to read and
comment on. The built site is static, so it also works from disk or on GitHub Pages; there the
reader keeps comments and notes in the browser.

The documentation is itself a deckbook project: [`docs/`](docs/), built by `pixi run docs` and
published by [`.github/workflows/pages.yml`](.github/workflows/pages.yml). It has five
editions: the docs, an example book, an example presentation with its paper (and the paper's
typeset PDF), and that PDF as a PDF edition.

## Install

Python 3.11 or later:

```bash
pip install deckbook          # adds the `deckbook` command
pip install 'deckbook[s3]'    # also boto3, to keep hosted comments in S3
pip install 'deckbook[pdf]'   # also PyMuPDF, for PDF figures in `ingest`
```

In a [pixi](https://pixi.sh) project: `pixi add --pypi deckbook`. To use a local clone instead
(e.g. while changing deckbook itself): `pixi add --pypi deckbook --path ../deckbook --editable`. The Python
dependencies are `markdown-it-py`, `mdit-py-plugins` and `pyyaml`. KaTeX and marked are bundled,
so sites work offline.

Some commands need more tools:

- `pdf`: `pandoc` and `typst`.
- `ingest`: `pandoc` and `pymupdf`.

The pixi environment has pandoc, Typst and PyMuPDF (all from conda-forge).

## Quick start

```bash
deckbook init my-book --title "My Book"               # one book edition
deckbook init my-talk --title "My Talk" --kind talk   # a presentation and a paper
cd my-book
deckbook serve      # build, serve at http://127.0.0.1:8000/, rebuild on every change
deckbook build      # just build, into site/
```

`init` writes a config, example pages, a shared snippet and a `.gitignore`, and never overwrites
existing files.

## Content

```text
my-talk/
  deckbook.yaml
  content/
    slides/     index.md  intro.md  results.md  methods.md  details.md
    paper/      index.md  introduction.md  …
    shared/     input_groups.md   (snippets, inserted into any page)
    figures/    plot.png          (copied to the site as is)
```

Each edition lists its pages in the config; nothing is found by file name.

```yaml
editions:
  - id: slides
    layout: slides
    pages:                          # numbered 1, 2, 3… in this order
      - intro.md
      - internal/results.md         # a path relative to the edition's folder
      - /shared/summary.md          # a leading / starts from content/
      - {path: refs.md, label: ''}  # no number (like <!-- unnumbered -->)
    appendix:                       # one part (a mapping), or a list of parts: A, B, C…
      path: methods.md              # the part's own front page (optional)
      pages:                        # its subsections: A.1, A.2…
        - details.md
        - {path: more.md, label: A.4.3}   # shows A.4.3; the next page is still A.3
```

| Rule | |
|------|---|
| order | the list order: main pages, then each appendix part's front page and subsections |
| labels | by position: main pages 1, 2, 3…; parts A, B, C…; a part's pages `A.1`, `A.2`… |
| `label` | replaces the label shown, without moving the page or renumbering the rest (on a part, its letter, which its subsections follow) |
| hidden | `label: ''` or an `<!-- unnumbered -->` line: no number, and the page takes none |
| paths | relative to the edition's folder, or from `content/` with a leading `/`; `..` is refused |
| address | the file name: `results.md` is `results.html` wherever it is listed, so reordering or relabelling keeps comments and links |
| parts | each needs `path`, `pages` or both; one without a front page shows its letter (and `title:`, if given) as a plain heading in the contents |
| checks | a listed file that is missing, two pages with the same file name or label, or a path with `..` stop the build; a `.md` file directly in the edition's folder that no list names is a warning (files in subfolders never are) |

`index.md` is the title page (optional: without it one is generated from the edition's `intro`).
Moving from deckbook 0.2, which numbered pages from names like `01_intro.md` and `A4_3_x.md`:
`deckbook pages` prints the lists that keep the old numbers, to paste into the config.

A page's title is its first `#` heading. Comment lines deckbook reads:
`<!-- result: … -->` (the page's key result, shown on the title page),
`<!-- unnumbered -->`, and `<!-- match: stem, … -->` (its pages in the related editions; the
older `<!-- slides: … -->` also works). A line `{{overview}}` on a title page becomes a linked
table of the pages and their results; `{{appendix}}` on a part's front page lists that part's
subsections.

The markdown is CommonMark with tables, footnotes, heading anchors and maths (`$…$`, `$$…$$`,
rendered by KaTeX; `\tag{2.3}` gives an equation the id `eq2.3`), plus boxes and columns:

```markdown
::: key Takeaway            <- note, key, aside, warning, derivation, index, notebook, map,
The main result.               method, intuition, next, or your own (config `boxes`)
:::

::::: cols 3 2              <- relative widths (default: equal)
:::: col                    <- `col fill`: an image fills it; `col eqleft`: left-aligned maths
Left
::::
:::: col
Right
::::
:::::
```

In the **paper** layout the same markdown reads as an article: columns flow into one, boxes
become run-in paragraphs, and subsections, figures and tables are numbered. Labels
(`{#sec:x}`, `{#fig:x}`, `{#tab:x}`) at the end of a heading, figure line or `Table:` caption are
referenced with `@sec:x`, `@fig:x` and `@tab:x`.

Before writing anything, a build checks for links to missing pages or anchors, missing images,
broken snippets and bad paper labels. Any problem stops the build and leaves the last good site in
place.

## Shared snippets

Write something once in `content/shared/` and insert it in any edition with a line holding only
an include directive:

```markdown
Plot-level models use these inputs:

[[include: shared/input_groups.md]]
```

- The path is relative to `content/` and must stay inside it.
- `[[include:shared/x.md]]` (no space) and `[[insert: shared/x.md]]` work too.
- The directive must stand alone on its line. Its indentation is kept on every included line, so
  a snippet can sit inside a list item.
- Snippets may insert snippets. A cycle is an error that shows the chain
  (`paper/04.md -> shared/a.md -> shared/b.md -> shared/a.md`).
- A missing file is an error naming the page and line (`paper/04.md:12: snippet not found: …`).
- Directives inside fenced code blocks or inline code are left alone.

## Editions

Each edition is one document from one folder of `content/`, with its own path in the site,
layout, title and features:

- **book**: a serif reading column, with `Chapter 3` and `Appendix B`;
- **slides**: wide, compact pages for a presentation, labelled `[3] Title`;
- **paper**: the article layout described above.

Editions with the same `group` are versions of one document. Each page gets a switch in the top
bar to its match in the others (from `<!-- match: … -->` lines, read both ways; otherwise the
other edition's title page). Editions in no group stand alone. When no edition sits at the site
root, the site gets a home page listing every edition.

To move between editions that are not versions of one document, add a project switcher. It is
a second control in the top bar of every edition it lists; on narrow screens it becomes a
drop-down:

```yaml
switcher:                    # or: switcher: auto (every edition, a group once)
  - {edition: docs, label: Docs}
  - example-book             # an edition id
  - {group: talk, label: Example presentation}   # a whole group as one entry
```

A group entry leads to the group's first edition, or keeps a reader who is already in the group
where they are. The group's own *Presentation | Paper* toggle still shows next to it.

## Features

Set for the whole project under `features:`, and changed per edition under `editions[].features:`.

| Feature | Default | |
|---------|---------|---|
| `toc` | on | contents sidebar |
| `comments` | on | highlights and comments, with export and import |
| `notes` | on | the notes panel |
| `note_files` | on | the notes' file menu: open or start other note files (served) |
| `settings` | on | the ⚙ panel: fonts, sizes, spacing, panel widths |
| `text_size` | on | A− / A+ buttons |
| `shortcuts` | on | keyboard shortcuts and their `?` list |
| `print` | off | a Print button (print, or save as PDF) |
| `home_button` | off | ⌂: the site's home page, or the edition's title page |
| `figure_zoom` | off | click a figure to enlarge it |
| `password` | off | `deckbook serve` asks for a login for this edition |
| `search` | on | a search box: highlights matches on the page, ▲ ▼ / Enter step through them |
| `search_panel` | `auto` | the search results panel, by page with context: `auto` opens it when a search starts, `manual` leaves it to its button, `false` leaves it out |

**Search.** The box (`/` focuses it) finds a phrase, ignoring case and accents. It highlights
every match on the page; ▲ ▼ (or Enter and Shift+Enter) step through them and, past the last,
go on to the next page with matches. The results panel lists every match in the edition, grouped
by page with some context, and equations found through their TeX source; click one to go there.
The query stays as you move between pages, until Esc clears it. The index (`search-index.js`,
one per edition) is built with the site and loaded on the first search, so search works on a
static host, from disk and behind logins alike. PDF editions have no search box (the PDF viewer
has its own find).

## Config reference

```yaml
title: Surface fuels from public remote sensing   # required
description: One paragraph for the home page.
storage_key: fuels         # browser storage prefix (default: slug of the title)
content: content           # content folder          (paths are relative to this file)
site: site                 # output folder, emptied on each build
assets: [figures]          # content folders copied to the site root
css: [theme.css]           # your own stylesheets, added to every page
boxes: {tip: Tip}          # extra box names and their default titles
home: {title: …, intro: …, footer: …}    # the generated home page
features: {home_button: true, figure_zoom: true, search_panel: manual}
editions:
  - id: presentation       # required: lower-case letters, digits, _ and -
    title: …               # default: index.md's title, else the project's
    label: Presentation    # in the switch and on the home page (default: the id)
    description: …         # one line for the home page
    source: presentation   # folder under content/ (default: the id; `.` for content/ itself)
    path: ''               # folder in the site ('' = root; default: '' alone, else the id)
    layout: slides         # book | slides | paper | pdf (an existing PDF, see PDF edition)
    group: talk            # editions in one group get the switch
    features: {notes: false}
    toc_groups: [Sections, Additional material]   # sidebar headings (default per layout)
    toc_depth: 3           # 2: list ## under the current page; 3: also ###
    kicker: '[{label}] {title}'      # top-bar label ({label}, {title}, {nav})
    appendix_kicker: '[{label}] {title}'
    appendix_prefix: ''    # before appendix numbers in titles ('App. ' for books)
    intro: …               # markdown for a generated title page (no index.md)
    notebooks: notebooks   # companion notebooks, named on the page whose stem they start with
    pdf: auto              # typeset with pandoc + Typst (see PDF), or
                           # {engine: typst, layout: my.typ, name: talk.pdf}, or
                           # the path of a PDF made elsewhere
    pdf_name: paper.pdf    # download name of the PDF (default: its file name)
    pages: [intro.md, results.md]      # the pages, in order (see Content)
    appendix: {path: methods.md, pages: [details.md]}   # or a list of parts
  - id: paper
    layout: paper
    group: talk
switcher: auto             # optional project switcher (or a list, see Editions)
serve:
  host: 127.0.0.1
  port: 8000               # tries the next port up if it is taken
  port_tries: 5
  comments: comments       # comments/<edition id>/<page>.json
  notes: notes             # notes/notes.md and any other note files
  notes_file: notes.md
  settings: settings.json
  auth_file: auth.yaml     # passwords (keep it out of git)
```

Unknown keys and bad values are errors that name the key, for example
`deckbook.yaml: editions[paper].layout: expected one of book, slides, paper, pdf, got 'deck'`.

## PDF

An edition with `pdf: auto` (or `pdf: {engine: typst, layout: my.typ, name: x.pdf}`) gets a
typeset PDF and a *Download PDF* button. The pipeline:

- The pages, with includes, become one pandoc markdown document. Columns are flattened, boxes
  become run-in paragraphs, and a paper's sections, figures and tables are numbered as on the
  web.
- Pandoc converts it to Typst.
- Typst lays it out with the bundled `web/pdf/paper.typ`, or your layout, which reads
  `title.txt` and includes `body.typ`.

Both tools come from conda-forge in the pixi environment.

PDFs are cached in `.deckbook/pdf/` (git-ignored) with a fingerprint of the pages after includes,
the images they show, the layout, the edition's config and deckbook's version. A build typesets
an edition again only when the fingerprint changes.

```bash
deckbook pdf [EDITION ...] [--force]     # typeset what changed (or everything, with --force)
deckbook build --force-pdf               # build the site, typesetting every PDF
deckbook build --require-pdf             # fail instead of warning if a PDF can't be made
```

Without pandoc or Typst the build keeps the last PDF and warns that it is out of date.
`--require-pdf` (used by the Pages workflow) makes that an error.

## PDF edition

```yaml
editions:
  - id: reading
    layout: pdf
    source: papers/smith-2020.pdf     # a PDF under content/
```

A `pdf` edition shows an existing PDF with PDF.js, unchanged, in the same reader:

- **Pages** are drawn lazily, with a text layer and the PDF's own annotations (read-only).
- **The sidebar** lists the PDF's outline and its pages.
- **Keys and zoom**: ←/→ go to the previous or next page; ↑/↓ go to the previous or next outline
  entry (or 10 pages); A−/A+ zoom; *Fit width*; `#page=N` opens page N.
- **Comments and highlights** on selected text, and *+ Page comment* for a whole page (the only
  kind on scanned pages, which have no text). They are kept in
  `comments/reading/smith-2020.json`, anchored by page and text, and found again when a page is
  drawn.
- **Notes**: *→ Note* inserts the selected text. *Link → Note* inserts `[p. 12](#reading:p12)`,
  which opens the PDF at that page from the rendered note on any edition.
- **Download PDF** (instead of Print) downloads the original.
- **Export annotated PDF** downloads a copy with the comments and highlights as standard PDF
  annotations (pdf-lib). The original is never changed.

The title is `title:`, else the PDF's metadata title, else the file name. `group` and `pdf:` are
not allowed. PDF.js and pdf-lib are copied into the site only when there is a PDF edition. The
viewer needs a web server (static hosting is fine); it does not run from `file://`.

## Ingest

> **Personal reading only.** An ingested paper is someone else's work. Do not publish it, or
> commit it to a public repository, unless its licence allows that.

`deckbook ingest SOURCE --name NAME [--layout paper] [--force]` turns a paper into a new
edition. SOURCE is an arXiv id or URL, or a LaTeX `.zip`/`.tar.gz`/folder. The command
writes:

- one page per top-level section in `content/NAME/`;
- the figures in `content/figures/NAME/`;
- an edition in `deckbook.yaml`, added as text so its comments stay.

It refuses to overwrite without `--force`. It prints a report of the pages, the figures and every
spot marked `<!-- ingest: check ... -->`.

From LaTeX, deckbook inlines `\input`s and then makes deckbook's paper syntax:

- `\ref`, `\autoref` and `\cref` become `@sec:`/`@fig:`/`@tab:` references;
- equations become `$$ … \tag{n} $$` with the paper's numbers, and `\eqref` becomes `(n)`;
- figures become `![…](…){#fig:x}` plus a caption, and tables get `Table:` captions;
- citations go through pandoc's citeproc (with a `.bib`) or become `[n]` (with a `.bbl`).

Pandoc converts the rest. PDF figures are rendered to PNG with PyMuPDF. See the docs' *Ingest*
page for details.

PDFs are not ingested: `deckbook ingest x.pdf` says so. To read and annotate a PDF as it is, use
a `layout: pdf` edition.

## Serving and passwords

`deckbook serve` builds, serves, rebuilds before a page whenever the content or config changed
(a failed build shows its error in the browser), and saves comments, notes and settings to files.

Pages and the API are never cached. Scripts and stylesheets are linked with `?v=<content
hash>` by the build, so browsers keep them for a year and fetch a file again only when it changes;
deckbook's bundled libraries are kept for a day; other files (figures, PDFs) are checked with the
server before each use. Moving between pages keeps the old page on screen until the next is
ready, with a short fade, in browsers with cross-document view transitions (Chrome, Edge, Safari
18+, Vivaldi).

To let others read and comment, mark editions `password: true` and set two passwords, in
`auth.yaml` or the environment (`DECKBOOK_VIEW_PASSWORD`, `DECKBOOK_COMMENT_PASSWORD`,
`DECKBOOK_SESSION_SECRET`; `DECKBOOK_AUTH_FILE` points at another file):

```yaml
view_password: …        # read only
comment_password: …     # with a name: read and comment, signed with that name
session_secret: …       # any long random string (keeps sessions across restarts)
```

Protected editions and the assets need a login; unprotected editions stay open, read-only.
Commenters edit and delete only their own comments, and notes and settings stay in each browser.
Wrong passwords are rate-limited. `--comments-s3 s3://bucket/prefix` keeps comments in S3
(`<prefix>/<edition id>/<page>/<id>.json`) for hosts without a lasting disk.

Comments are kept per edition id, the root edition included. Comments saved by older versions
are moved to that layout:

- the root edition's `comments/<page>.json`, and other editions' comments kept under their
  `path`, are moved by `deckbook serve` at startup;
- `deckbook migrate-comments [--dry-run]` does the same without serving;
- `deckbook migrate-comments --comments-s3 URL` moves comments in S3.

A comment whose new place is taken is left where it is, with a warning.

API: `GET|POST /api/comments/<page>`, `PATCH|DELETE /api/comments/<page>/<id>` (`<page>` is
`<edition id>/<page stem>`, e.g. `paper/01_intro`), `GET|PUT /api/notes[?file=x.md]` (revision check,
409 on conflict), `GET /api/notes/files`, `GET|PUT /api/settings`, `GET /api/session`.

## CLI

```text
deckbook init [FOLDER] [--title TITLE] [--kind book|talk]
deckbook build [-c CONFIG] [-o OUT] [--force-pdf] [--require-pdf]
deckbook pdf [EDITION ...] [-c CONFIG] [--force] [--require-pdf]
deckbook pages [EDITION ...] [-c CONFIG]
deckbook ingest SOURCE --name NAME [-c CONFIG] [--layout paper|book|slides] [--force]
deckbook migrate-comments [-c CONFIG] [--comments-s3 URL] [--dry-run]
deckbook serve [-c CONFIG] [--host H] [--port P] [--tries N] [--no-rebuild] [--comments-s3 URL]
deckbook --version
```

`-c` takes the config file or its folder (default: `./deckbook.yaml`). `python -m deckbook` is the
same. Errors print one line and exit with status 1.

## Development

```bash
pixi run test     # the tests
pixi run docs     # build docs/ into docs/site
pixi run serve    # serve the docs, rebuilding as you edit
pixi run package  # build the sdist and wheel into dist/ and check them
```

### Releasing

```bash
pixi run release              # 0.2.0 -> 0.2.1 (or: minor, major, an explicit X.Y.Z)
pixi run release --dry-run    # every check, the tests and the build; changes nothing
```

`release` checks that `main` is clean and up to date, runs the tests, bumps `__version__` in
`src/deckbook/__init__.py`, builds and checks the package, then commits, tags `vX.Y.Z` and
pushes. The tag runs `.github/workflows/publish.yml`, which tests and builds again and publishes to
PyPI with Trusted Publishing, so there is no API token to keep. One-time setup on pypi.org
(Account > Publishing > Add a new pending publisher): project `deckbook`, owner `brookisme`,
repository `deckbook`, workflow `publish.yml`, environment `pypi`.

## How this was made

deckbook was built with Claude (Claude Code). It is adapted from features first developed in
earlier Claude sessions on the author's own book and presentation projects, then pulled together
into one configurable builder.

## License

BSD 3-Clause; see [LICENSE](LICENSE). Bundled: KaTeX (MIT), marked (MIT), PDF.js (Apache-2.0)
and pdf-lib (MIT), with their licenses in `src/deckbook/web/static/vendor/`.
