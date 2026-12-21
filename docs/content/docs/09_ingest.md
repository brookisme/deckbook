# Ingest
<!-- result: a paper from arXiv or its LaTeX source as a new edition, for personal reading -->

::: warning Personal reading only
An ingested paper is someone else's work. Keep it for your own reading. Do not publish it, or
commit it to a public repository, unless its licence allows that. Many arXiv papers allow
redistribution only under the licence they were posted with, and some allow none.
:::

## Usage

```bash
deckbook ingest 2101.01234 --name gp-review              # an arXiv id (or arxiv.org URL)
deckbook ingest paper-src.tar.gz --name gp-review        # a LaTeX .zip, .tar.gz or folder
```

PDFs are not ingested: `deckbook ingest x.pdf` stops with a message, as does an arXiv paper
whose only source is its PDF. To read and annotate a PDF as it is, use a
[PDF edition](10_pdf_edition.html).

Options:

- `--layout paper` (the default), `book` or `slides` sets the new edition's layout;
- `-c` names the project;
- `--force` replaces an edition that was ingested before.

The paper lands in:

- `content/NAME/`: one page per top-level section;
- `content/figures/NAME/`: its figures;
- `deckbook.yaml`: a new edition.

The config is edited as text, so its comments and layout stay as they were. Without `--force`,
nothing is overwritten.

At the end, a report lists:

- the pages and figures written;
- every spot marked `<!-- ingest: check ... -->`, for example a reference that could not be
  resolved, a figure that could not be converted, or a table kept as HTML.

Search the pages for `ingest: check` to go through them.

## From LaTeX

An arXiv id downloads the paper's source from `arxiv.org/e-print/`. Archives are unpacked
safely: a file that would land outside the folder is refused. The main `.tex` file is the one
with `\documentclass` and `\begin{document}`; `main.tex` wins if there are several.

Before pandoc converts the LaTeX, deckbook goes through it:

| LaTeX | Becomes |
|-------|---------|
| `\input`, `\include` | inlined (only files inside the source) |
| `\section`, `\subsection` | `#` pages, `##` subsections; `\section*` is unnumbered |
| `\appendix` | `A_appendix.md` with `A1_…`, `A2_…` under it (paper layout) |
| `figure` with `\includegraphics` | `![…](figures/NAME/x.png){#fig:x}` and an italic caption |
| `table` with `\caption` | `Table: caption {#tab:x}` above the table |
| `equation`, `align`, `gather`… | `$$ … \tag{n} $$`, numbered as in the paper |
| `\ref`, `\autoref`, `\cref` to a section, figure or table | `@sec:x`, `@fig:x`, `@tab:x` |
| `\eqref{eq:x}` | `(n)` |
| `\cite` with a `.bib` | pandoc's citeproc (author–date) and a References page |
| `\cite` with only a `.bbl` | `[1, 2]` and a numbered References page |
| `\cite` with neither | `[key]`, marked for checking |

The equation numbers are written into `\tag{}`, because KaTeX numbers nothing by itself.

- A multi-row `align` with several numbers gets one tag (`\tag{2–3}`) and a check mark.
- A `\tag` the author wrote is kept.

Figures are converted for the web:

- PDF figures become PNG (PyMuPDF, else `pdftocairo`);
- EPS figures become PNG if Ghostscript (`gs`) is installed. If it isn't, they are copied as
  they are and marked.

Macros defined with `\newcommand` are expanded by pandoc.

What is not converted: TikZ and other figures drawn in LaTeX (their caption is kept and they are
marked), page references, and references to theorems and other labelled environments (marked).
