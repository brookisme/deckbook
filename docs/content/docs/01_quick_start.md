# Quick start
<!-- result: install, `deckbook init`, `deckbook serve` -->

## Install

deckbook needs Python 3.11 or later. From a clone of the repository:

```bash
pip install .            # or: pixi install, then prefix commands with `pixi run`
```

It depends only on `markdown-it-py`, `mdit-py-plugins` and `pyyaml`. KaTeX (for maths) and
marked (for markdown in comments and notes) are bundled, so built sites work offline. So are
PDF.js and pdf-lib, for [PDF editions](10_pdf_edition.html).

## Start a project

```bash
deckbook init my-book --title "My Book"          # one book edition
deckbook init my-talk --title "My Talk" --kind talk   # a presentation and a paper
```

`init` writes a `deckbook.yaml`, a `content/` folder with example pages and a shared snippet,
and a `.gitignore`. Existing files are never overwritten.

## Build and serve

```bash
cd my-book
deckbook serve            # build, serve at http://127.0.0.1:8000/, rebuild on changes
deckbook build            # just build, into site/
```

`deckbook serve` rebuilds before sending a page whenever the content or the config changed, so
editing a file and reloading the browser is enough. A broken build shows its error in the
browser in place of the page. If port 8000 is taken, the next free port is used.

The built `site/` folder is static: it can be opened from disk or put on any web host. Without
the server, comments and notes are kept in the reader's browser.
