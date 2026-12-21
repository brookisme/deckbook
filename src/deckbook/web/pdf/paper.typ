// The default PDF layout of deckbook (deckbook.pdf). Before compiling, deckbook writes title.txt
// and body.typ (pandoc's Typst for the edition) next to this file and copies the asset folders.
// A layout of your own (pdf: {layout: my.typ}) must #include "body.typ".
// License: BSD 3-Clause
#let title = read("title.txt").trim()
#let accent = rgb("#2f5d8a")

#set document(title: title)
#set page(
  paper: "us-letter",
  margin: (x: 0.95in, top: 0.95in, bottom: 0.9in),
  numbering: "1",
  header: context {
    if counter(page).get().first() > 1 [
      #set text(8pt, fill: luma(110), style: "italic")
      #title
      #v(-4pt) #line(length: 100%, stroke: 0.4pt + luma(180))
    ]
  },
)
#set text(font: "New Computer Modern", size: 10.5pt, lang: "en")
#set par(justify: true, leading: 0.62em, spacing: 0.95em)
#show raw: set text(font: "DejaVu Sans Mono", size: 0.85em)
#show link: set text(fill: accent)

// Section titles start a new page; their numbers are part of the heading text.
#show heading: set text(fill: accent)
#show heading.where(level: 1): it => {
  pagebreak(weak: true)
  set text(16pt)
  block(above: 0.4em, below: 1em, it.body)
}
#show heading.where(level: 2): it => {
  set text(12.5pt, weight: "bold")
  block(above: 1.5em, below: 0.7em, it.body)
}
#show heading.where(level: 3): it => {
  set text(10.5pt, weight: "bold", style: "italic")
  block(above: 1.2em, below: 0.55em, it.body)
}

#set list(indent: 0.8em, body-indent: 0.5em, spacing: 0.6em)
#set enum(indent: 0.8em, body-indent: 0.5em, spacing: 0.7em)

// Asides (method, note, physical intuition, ...): indented, a thin rule on the left.
#show quote.where(block: true): it => block(
  inset: (left: 0.9em, y: 0.2em), stroke: (left: 1.2pt + luma(200)), width: 100%,
  text(size: 0.95em, it.body),
)

// Tables: booktabs look, small type, no vertical rules.
#set table(
  stroke: (x, y) => (
    top: if y == 0 { 0.9pt } else if y == 1 { 0.5pt } else { 0pt },
    bottom: 0.9pt,
  ),
  inset: (x: 3.5pt, y: 3pt),
  fill: (x, y) => if y > 0 and calc.even(y) { luma(246) },
)
#show table: set text(size: 7.8pt)
#show table: set par(justify: false, leading: 0.42em)
#show table.cell.where(y: 0): set text(weight: "bold")

// Figures and tables: numbered in the caption text ("Fig. 3.", "Table 2."), so Typst's own
// numbering is off. Table captions go above the table, figure captions below.
#set figure(numbering: none)
#show figure: set block(breakable: true, above: 1em, below: 1.2em)
#show figure.where(kind: table): set figure.caption(position: top)
#show figure.caption: it => align(left, text(size: 9pt, it.body))
#set image(width: 92%)

// Title block
#align(center)[
  #v(0.3in)
  #text(19pt, weight: "bold", fill: accent, title)
  #v(0.6em)
]

#include "body.typ"
