# Writing content
<!-- result: page lists, markdown, boxes, columns, maths -->

## Pages

Each edition lists its pages in `deckbook.yaml`, in order. Nothing is picked up by file name, so
drafts and alternative versions can sit next to the pages.

```yaml
editions:
  - id: slides
    layout: slides
    pages:                            # numbered 1, 2, 3… in this order
      - intro.md
      - preview/results.md            # paths are relative to the edition's folder
      - /shared/summary.md            # a leading / starts from content/
      - {path: refs.md, label: ''}    # no number
    appendix:
      - path: methods.md              # A: the part's own front page
        pages:
          - details.md                # A.1
          - {path: more.md, label: A.4.3}   # shown as A.4.3; the next page stays A.3
      - title: Data                   # B: no front page, a plain heading in the contents
        pages: [sites.md]             # B.1
```

- **Order** is the list order: the main pages, then each appendix part's front page and its
  subsections.
- **Labels** come from position: main pages 1, 2, 3…; appendix parts A, B, C… (`appendix:`
  can be one part, a mapping, or a list of them); a part's pages `A.1`, `A.2`….
- **`label`** replaces the label shown and nothing else: the page stays where it is listed and
  the pages after it keep their positions. On a part it replaces the letter, which its
  subsections follow. `label: ''` hides the number, like an `<!-- unnumbered -->` line; a hidden
  page takes no number.
- **The file name is the page's address**: `results.md` becomes `results.html` wherever it is
  listed, so moving or relabelling a page keeps its comments, notes and links.
- **Paths** are relative to the edition's folder, or start from `content/` with a leading
  `/` (`/shared/summary.md`), so editions can share a page. `..` is refused.
- A part needs `path`, `pages` or both.
- `index.md` is the title page (optional; otherwise one is generated from the edition's
  `intro`).

The build stops if a listed file is missing, two pages have the same file name or label, or a
path uses `..`. It warns about a `.md` file directly in the edition's folder that no list
names (files in subfolders never warn). Coming from deckbook 0.2, which numbered pages from
names like `01_intro.md` and `A4_3_results.md`, run `deckbook pages`: it prints the lists that
keep the old numbers.

A page's title is its first `#` heading.

Comment lines that deckbook reads:

- `<!-- result: one line -->`: the page's key result, shown next to it on the title page;
- `<!-- unnumbered -->`: no number in titles, contents and the pager (references, declarations);
- `<!-- match: stem, stem -->`: the matching pages in the other editions of the group (the
  older `<!-- slides: … -->` also works).

Marker lines that deckbook replaces:

- `{{overview}}` on the title page: a table of the top-level pages and their results, each row
  a link;
- `{{appendix}}` on an appendix part's front page: a table of that part's subsections.

## Markdown

CommonMark, plus tables, footnotes, heading anchors and maths. Inline maths is `$x^2$` and
display maths is `$$ … $$`. KaTeX renders it in the browser. A `\tag{2.3}` gives the equation
the id `eq2.3`, so notes and links can point at it.

## Boxes

```markdown
::: key Takeaway
The main result, in a sentence.
:::
```

The word after `:::` picks the box: `note`, `key`, `aside`, `warning`, `derivation`, `index`,
`notebook`, `map`, `method`, `intuition` or `next`. The rest of the line is the title (each box
has a default). Add your own in the config with `boxes: {tip: Tip}`, and style them in your
project's css.

::: note An example box
This is a `note`.
:::

## Columns

```markdown
::::: cols 3 2
:::: col
Left, three fifths of the width.
::::
:::: col fill
![a figure that fills the column](figures/map.png)
::::
:::::
```

Numbers after `cols` are relative widths (default: equal). `col fill` makes an image fill the
height set by the other columns; `col eqleft` left-aligns display maths. On narrow screens the
columns stack.

## Figures

Write images with paths relative to `content/` (`figures/plot.png`). Asset folders (`assets` in
the config, default `figures`) are copied to the site root, and paths are rewritten for editions
below it. The build stops if an image is missing. With the `figure_zoom` feature, clicking an
image enlarges it.

## Paper numbering

In the `paper` layout, labels go at the end of a heading, a figure line or a table caption, and
`@` references become numbered links:

```markdown
## Background {#sec:background}

![Plot locations.](figures/map.png){#fig:map}
*Plot locations.*

Table: Plot summary. {#tab:plots}

As @fig:map and @tab:plots show (see also @sec:background), …
```

A reference to a label that doesn't exist, or a label used twice, stops the build.

## Checks

Before writing anything, the build checks every page for links to missing pages or anchors, and
for missing images. Problems stop the build, with one line per problem, and the last good site
stays in place. Matches naming unknown pages are warnings.
