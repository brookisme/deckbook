# Shared snippets
<!-- result: write a table once, use it in every edition -->

## Inserting a file

A line holding only an include directive is replaced by the file it names:

```markdown
Plot-level models use these inputs:

[[include: shared/input_groups.md]]

The first group is the strongest predictor.
```

The path is relative to `content/`. Keep snippets in `content/shared/` (any folder works, but a
snippet must be inside `content/`). The same snippet can go into the presentation and the paper,
so a table or a definition is written once and never drifts apart.

## Rules

- The space after the colon is optional, and `insert` works as well as `include`:
  `[[include:shared/x.md]]` and `[[insert: shared/x.md]]` are the same directive.
- The directive must be alone on its line. Its indentation is kept on every included line, so a
  snippet can go inside a list item.
- Snippets can insert other snippets. A snippet that ends up inserting itself is an error that
  shows the chain: `paper/04.md -> shared/a.md -> shared/b.md -> shared/a.md`.
- A missing file is an error naming the page and line: `paper/04.md:12: snippet not found:
  shared/input_groups.md`.
- Directives inside fenced code blocks or inline code are left as written (this page relies on
  that).
- Snippets are inserted before anything else, so they can hold any markdown: boxes, columns,
  maths, `{#fig:…}` labels.

## In this site

The example book and the example presentation both show this table, inserted from
`docs/content/shared/plots.md`:

[[include: shared/plots.md]]
