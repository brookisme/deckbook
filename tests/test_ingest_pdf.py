"""
Test Ingest PDF

The PDFs are generated in the tests (PyMuPDF); docling is replaced by a fake.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import os
from pathlib import Path

import pytest

from deckbook import ingest_pdf
from deckbook.build import build_project
from deckbook.config import load_project
from deckbook.ingest import _unpack_file, ingest, unpack


#
# CONSTANTS
#
pymupdf = pytest.importorskip('pymupdf')
BODY: str = ('Cover crops protect the soil between seasons and their establishment speed matters '
             'because bare soil erodes quickly when it rains and the wind blows over the field.')
CONFIG: str = 'title: Reading\neditions:\n  - id: book\n    path: \'\'\n'
DOCLING_MARKDOWN: str = """## A Docling Paper

Ada Example, Bob Sample

## Abstract

We study things with $x$.

## 1 Introduction

Text before a prob-

lem that continues.

$$y = a x + b$$

<!-- formula-not-decoded -->

## 2 Methods

## 2.1 Data

Table 1: Counts per plot.

| Plot | N |
|------|---|
| a    | 1 |

![Image](artifacts/image_000000_abc.png)

Figure 1: A blue box.

<!-- image -->

## A Proofs

Trivial.
"""


#
# PUBLIC
#
def make_pdf(path: Path) -> Path:
    """A three-page synthetic paper: title, abstract, numbered headings, an image, a caption,
    a running header and page numbers, references and an appendix."""
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 120, 80), 0)
    pix.set_rect(pix.irect, (90, 140, 220))
    png = pix.tobytes('png')
    pages = [
        [('A Synthetic Paper on Clover', 20, 'hebo'), ('Abstract', 12, 'hebo'),
         ('We study clover. ' + BODY, 10, 'helv'), ('1 Introduction', 14, 'hebo'),
         (BODY + ' It is a well-known prob-', 10, 'helv'), ('lem in farming.', 10, 'helv')],
        [('2 Methods', 14, 'hebo'), (BODY, 10, 'helv'), ('2.1 Data', 12, 'hebo'),
         ('IMAGE', 0, ''), ('Figure 1: A blue box of $5.', 9, 'helv'), (BODY, 10, 'helv')],
        [('References', 14, 'hebo'), ('[1] J. Smith. On things. 2020.', 10, 'helv'),
         ('A Proofs', 14, 'hebo'), ('Trivial.', 10, 'helv')],
    ]
    for n, items in enumerate(pages, start=1):
        page = doc.new_page(width=420, height=595)
        page.insert_text((40, 30), 'Synthetic Journal 2026', fontsize=8, fontname='helv')
        page.insert_text((200, 580), str(n), fontsize=8, fontname='helv')
        y = 60
        for text, size, font in items:
            if text == 'IMAGE':
                page.insert_image(pymupdf.Rect(40, y, 220, y + 120), stream=png)
                y += 130
                continue
            rect = pymupdf.Rect(40, y, 380, y + 200)
            used = page.insert_textbox(rect, text, fontsize=size, fontname=font)
            y += 200 - used + 8
    doc.save(path)
    return path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / 'project'
    (root / 'content/book').mkdir(parents=True)
    (root / 'content/book/01_a.md').write_text('# A\n')
    (root / 'deckbook.yaml').write_text(CONFIG)
    return root


@pytest.fixture
def no_docling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ingest_pdf, 'docling_available', lambda: False)


def pages(root: Path, name: str) -> dict[str, str]:
    return {p.name: p.read_text() for p in sorted((root / 'content' / name).glob('*.md'))}


def test_fallback(tmp_path: Path, project: Path, no_docling: None) -> None:
    report = ingest(str(make_pdf(tmp_path / 'paper.pdf')), 'clover', project)
    found = pages(project, 'clover')
    assert list(found) == ['01_introduction.md', '02_methods.md', '03_references.md',
                           'A1_proofs.md', 'A_appendix.md', 'index.md']
    index = found['index.md']
    assert index.startswith('# A Synthetic Paper on Clover\n')
    assert '**Abstract.** We study clover.' in index and 'Synthetic Journal' not in index
    intro = found['01_introduction.md']
    assert 'a well-known problem in farming.' in intro and 'Synthetic Journal' not in intro
    methods = found['02_methods.md']
    assert '## Data' in methods
    assert '![Figure 1](figures/clover/fig1.png)\n*A blue box of \\$5.*' in methods
    assert found['03_references.md'].startswith('# References\n<!-- unnumbered -->')
    assert 'Trivial.' in found['A1_proofs.md']
    assert (project / 'content/figures/clover/fig1.png').read_bytes()[:4] == b'\x89PNG'
    assert 'PyMuPDF fallback' in report.method and report.figures == ['fig1.png']
    assert any('docling is not installed' in n for n in report.notes)
    assert len(report.checks) == 4 and 'PyMuPDF fallback' in report.text()
    build_project(load_project(project))
    assert (project / 'site/clover/02_methods.html').is_file()


def test_docling_mocked(tmp_path: Path, project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_docling(pdf: Path, out: Path) -> str:
        (out / 'artifacts').mkdir(parents=True)
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), 0)
        (out / 'artifacts/image_000000_abc.png').write_bytes(pixmap.tobytes('png'))
        return DOCLING_MARKDOWN
    monkeypatch.setattr(ingest_pdf, '_docling_markdown', fake_docling)
    report = ingest(str(make_pdf(tmp_path / 'paper.pdf')), 'docl', project)
    found = pages(project, 'docl')
    assert report.method == 'PDF (docling)' and report.notes == []
    assert found['index.md'].startswith('# A Docling Paper\n')
    assert '**Abstract.** We study things with $x$.' in found['index.md']
    intro = found['01_introduction.md']
    assert 'Ada Example, Bob Sample' in found['index.md']
    assert 'Text before a problem that continues.' in intro
    assert '$$y = a x + b$$' in intro and 'ingest: check formula not decoded' in intro
    methods = found['02_methods.md']
    assert methods.startswith('# Methods\n') and '## Data' in methods
    assert 'Table: Counts per plot.\n\n| Plot | N |' in methods
    assert '![Figure 1](figures/docl/fig1.png)\n*A blue box.*' in methods
    assert 'ingest: check picture without an image' in methods
    assert 'Trivial.' in found['A1_proofs.md']
    assert {c[0] for c in report.checks} == {'01_introduction.md', '02_methods.md'}


def test_docling_failure_falls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(pdf: Path, out: Path) -> str:
        raise RuntimeError('no models')
    monkeypatch.setattr(ingest_pdf, '_docling_markdown', broken)
    document = ingest_pdf.convert(make_pdf(tmp_path / 'paper.pdf'), tmp_path / 'work')
    assert 'fallback' in document.method
    assert document.notes[0].startswith('docling failed (RuntimeError: no models)')


def test_arxiv_pdf_only(tmp_path: Path) -> None:
    pdf = make_pdf(tmp_path / 'paper.pdf')
    found = unpack(str(pdf), tmp_path / 'work')
    assert found.suffix == '.pdf' and found.read_bytes() == pdf.read_bytes()
    (tmp_path / 'download').write_bytes(pdf.read_bytes())
    assert _unpack_file(tmp_path / 'download', tmp_path / 'w2', '2101.01234').suffix == '.pdf'


def test_relevel() -> None:
    text = ingest_pdf._relevel('## 1 Intro\n## 1.1 Part\n### Odd\n## Appendix\n## A.1 Proof\n')
    assert text.split('\n') == ['# Intro', '## Part', '## Odd', 'DBAPPENDIXX', '## Proof', '']


@pytest.mark.skipif(not ingest_pdf.docling_available()
                    or not os.environ.get('DECKBOOK_TEST_DOCLING'),
                    reason='needs docling (pixi -e ingest) and DECKBOOK_TEST_DOCLING=1 '
                           '(it downloads models)')
def test_real_docling(tmp_path: Path, project: Path) -> None:
    report = ingest(str(make_pdf(tmp_path / 'paper.pdf')), 'docl', project)
    found = pages(project, 'docl')
    assert report.method == 'PDF (docling)'
    assert found['index.md'].startswith('# A Synthetic Paper on Clover\n')
    assert 'well-known problem in farming' in found['01_introduction.md']
    assert '## Data' in found['02_methods.md'] and 'A1_proofs.md' in found
