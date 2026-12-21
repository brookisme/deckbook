# Writing content
<!-- result: page names, markdown, boxes, columns, maths -->

## Pages

| File | Becomes |
|------|---------|
| `index.md` | the title page (optional; otherwise one is generated from the edition's `intro`) |
| `01_intro.md` | section or chapter 1 (`00_` is allowed) |
| `A_methods.md` | appendix A |
| `A4_3_results.md` | appendix page *A.4.3*, material for section 4.3 |

A page's title is its first `#` heading. Other markdown files in the folder are ignored, so
drafts can sit next to the pages.

Comment lines that deckbook reads:

- `<!-- result: one line -->`: the page's key result, shown next to it on the title page;
- `<!-- unnumbered -->`: no number in titles, contents and the pager (references, declarations);
- `<!-- match: stem, stem -->`: the matching pages in the other editions of the group (the
  older `<!-- slides: … -->` also works).

Marker lines that deckbook replaces:

- `{{overview}}` on the title page: a table of the top-level pages and their results, each row
  a link;
- `{{appendix}}` on an appendix page: a table of the appendix pages under it.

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
