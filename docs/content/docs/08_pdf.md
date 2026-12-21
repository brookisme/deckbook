# PDF
<!-- result: a typeset PDF of any edition, remade only when it changes -->

## Turning it on

```yaml
editions:
  - id: paper
    layout: paper
    pdf: auto                         # bundled layout, downloads as paper.pdf
  - id: notes
    pdf: {engine: typst, layout: my-layout.typ, name: lecture-notes.pdf}
  - id: slides
    pdf: handouts/slides.pdf          # a PDF made elsewhere, offered as it is
```

An edition with `pdf:` gets a **Download PDF** button in its top bar. Editions without one get no
PDF. The [example paper](example-paper/index.html) on this site has one.

## How it is made

The edition's pages, with their includes, become one pandoc markdown document:

- columns are flattened into one;
- boxes become paragraphs with a run-in heading;
- links between pages become links inside the PDF;
- in a `paper` edition, sections, figures and tables are numbered exactly as on the web.

Pandoc turns this into Typst, and Typst lays it out with the bundled `paper.typ` or your own
layout. The title page comes from `index.md`, with an `{{overview}}` table if it has one. Both
tools are in deckbook's pixi environment (from conda-forge); elsewhere, install `pandoc` and
`typst` yourself.

A layout of your own is a Typst file that reads `title.txt` and includes `body.typ`. Start from
`src/deckbook/web/pdf/paper.typ`. Asset folders such as `figures/` sit next to it when it is
compiled.

## Caching

PDFs are kept in `.deckbook/pdf/` (git-ignored), each with a fingerprint of everything it is
made from:

- the pages after includes;
- the images they show;
- the layout file;
- the edition's config;
- deckbook's version.

`deckbook build` typesets an edition again only when its fingerprint changes. Otherwise it copies
the cached PDF into the site.

| Command | Does |
|---------|------|
| `deckbook pdf` | typeset every edition with `pdf: auto` (or a mapping) that changed |
| `deckbook pdf paper --force` | typeset the `paper` edition even if it did not change |
| `deckbook build --force-pdf` | build the site, typesetting every PDF |
| `deckbook build --require-pdf` | fail if a PDF cannot be made, or would be out of date |

If pandoc or Typst is missing, the build keeps the last PDF and warns that it is out of date
(or warns that there is none). `--require-pdf` makes that an error. The GitHub Pages workflow
uses it.
