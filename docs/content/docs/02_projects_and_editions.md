# Projects and editions
<!-- result: one content folder, several documents -->

## A project

A project is a folder with a `deckbook.yaml` and a `content/` folder:

```text
my-talk/
  deckbook.yaml
  content/
    slides/       index.md, intro.md, results.md, methods.md
    paper/        index.md, introduction.md, …
    shared/       snippets inserted into pages of any edition
    figures/      images, copied to the site as they are
  site/           the built site (made by deckbook build)
```

## Editions

An *edition* is one document built from one folder of `content/`. A project can have any
number: a book, a presentation of it, a paper, a short version. Each has its own

- **source** folder under `content/` (default: its id);
- **path** in the built site (`''` for the site root; with several editions the default is its
  id);
- **layout**: `book`, `slides` or `paper`, or `pdf` for an existing PDF read and annotated as
  it is (see [PDF edition](10_pdf_edition.html));
- **pages** and **appendix**: its pages, in order (see
  [Writing content](03_writing_content.html#pages));
- **title**, **label** and **features**.

```yaml
editions:
  - id: slides
    label: Presentation
    layout: slides
    group: talk
    pages: [intro.md, results.md]
    appendix: {path: methods.md}
  - id: paper
    layout: paper
    group: talk
    pages: [introduction.md, methods.md, results.md]
  - id: notes
    label: Lecture notes
    layout: book
    pages: [start.md]
```

## Layouts

::::: cols
:::: col
### book

A reading column of serif text, chapters numbered `Chapter 3`, appendices `Appendix B`. The
contents sidebar lists the current chapter's sections.
::::
:::: col
### slides

Wide pages with compact sans-serif type for a presentation: columns, stat tiles, boxes, and
click-to-enlarge figures. Pages are labelled `[3] Title`.
::::
:::::

### paper

The same markdown set as a journal article: columns flow into one, boxes become paragraphs with
a run-in heading, and sections, figures and tables are numbered, with cross-references (see
[Writing content](03_writing_content.html#paper-numbering)).

## Linked and unlinked editions

Editions with the same `group` are versions of one document. Their pages get a switch in the top
bar (*Presentation | Paper*) that leads to the matching page of the other edition. A page names
its matches with a comment line:

```markdown
<!-- match: 04_plot_models, 05_patchiness -->
```

The match works both ways: a slide with no line of its own leads to the first paper page that
names it. With no match, the switch leads to the other edition's title page.

Editions in no group stand alone. When no edition is at the site root, the site gets a home page
that lists every edition with its label, title and description (this site's root is the docs
edition, so it has none).

## The project switcher

To move between editions that are not versions of one document, such as these docs, the
example book and the example presentation, give the project a `switcher`. Its entries form a
second control in the top bar (*Docs | Example book | Example presentation*):

```yaml
switcher:
  - edition: docs
    label: Docs
  - example-book                               # an edition id (its label is used)
  - {group: talk, label: Example presentation} # a whole group, as one entry
```

How it works:

- Each entry is an edition id or a group name, given plain or as a mapping with an optional
  `label`.
- A group entry stands for all of the group's editions. Its label defaults to the label of the
  group's first edition.
- `switcher: auto` lists every edition, with each group counted once.
- Without `switcher`, there is no switcher.
- The switcher appears on every page of the editions it names, with the reader's entry
  highlighted.
- An entry leads to its edition's title page. A group entry leads to the group's first edition,
  or to the reader's own edition if they are already in that group.
- An edition can appear in the switcher only once.
- On a page in a group, both controls show: the project switcher, then the group's
  *Presentation | Paper* toggle. Matching pages (`<!-- match -->`) still apply only within a
  group.
- On narrow screens the switcher becomes a drop-down.
