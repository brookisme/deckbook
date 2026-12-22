"""
Test Ingest

Synthetic LaTeX papers only: no real paper is used or committed.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import io
import shutil
import tarfile
import zipfile
from pathlib import Path

import pytest

from deckbook import ingest as ingest_module
from deckbook.build import build_project
from deckbook.cli import main
from deckbook.config import load_project
from deckbook.ingest import (APPENDIX_TOKEN, IngestError, add_edition, arxiv_id, ingest,
                             split_sections, unpack)
from deckbook.ingest_latex import _split_rows, find_main_tex


#
# CONSTANTS
#
NEEDS_PANDOC = pytest.mark.skipif(shutil.which('pandoc') is None, reason='pandoc not installed')
CONFIG: str = """# My project
title: Reading
editions:
  # the book
  - id: book
    layout: book
    path: ''   # at the root
    pages: [01_a.md]

# where the site goes
site: site
"""
MAIN_TEX: str = r"""\documentclass{article}
\usepackage{amsmath,graphicx}
\graphicspath{{figs/}}
\newcommand{\R}{\mathbb{R}}
\title{A Synthetic Study}
\author{Ada Example \and Bob Sample}
\begin{document}
\maketitle
\begin{abstract}
We study a made-up thing in $\R^2$.
\end{abstract}
\section{Introduction}\label{intro}
Things matter~\cite{smith2020,doe2021}. See Section~\ref{methods}, Figure~\ref{fig:plot},
\cref{tab:counts} and Lemma~\ref{lem:x}. % a comment that must vanish
\begin{equation}\label{eq:main}
  y = \alpha x + \beta
\end{equation}
By \eqref{eq:main} and Eq.~\ref{eq:b} we are done.
\begin{lemma}\label{lem:x} A lemma. \end{lemma}
\input{sections/methods}
\section*{Acknowledgements}
Thanks.
\appendix
\section{Proofs}\label{proofs}
Trivial, see Table~\ref{tab:counts} and Appendix~\ref{proofs}.
\begin{equation*} z = 1 \end{equation*}
\begin{equation} w = 2 \tag{$\star$} \end{equation}
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""
METHODS_TEX: str = r"""\section{Methods}\label{methods}
\subsection{Data}\label{data}
\begin{figure}[t]
\centering
\includegraphics[width=0.5\textwidth]{plot}
\caption{A plot of $y$ against $x$.\label{fig:plot}}
\end{figure}
\begin{figure}
\includegraphics{a.png}\hfill\includegraphics{missing}
\caption{Two panels.}\label{fig:two}
\end{figure}
\begin{table}[h]
\caption{Counts.}\label{tab:counts}
\begin{tabular}{lr}
\hline
Kind & N \\
\hline
a & 1 \\
b & 2 \\
\hline
\end{tabular}
\end{table}
\begin{align}
a &= b \label{eq:b}\\
c &= \begin{cases} 1 & x \\ 2 & y \end{cases} \nonumber \\
e &= f \label{eq:c}
\end{align}
\subsubsection{Deep}\label{deep}
See \ref{deep}.
"""
BIB: str = """@article{smith2020, title={On Things}, author={Smith, Jane}, journal={J. Things},
  year={2020}}
@book{doe2021, title={More Things}, author={Doe, John}, publisher={Press}, year={2021}}
"""
BBL: str = r"""\begin{thebibliography}{2}
\bibitem{smith2020} J.~Smith. \newblock On things. \newblock {\em J. Things}, 2020.
\bibitem[Doe(2021)]{doe2021} J.~Doe. \newblock {\em More Things}. \newblock Press, 2021.
\end{thebibliography}
"""


#
# PUBLIC
#
def make_source(folder: Path, bib: str = 'bib') -> Path:
    """Write the synthetic paper: ``bib`` is ``bib``, ``bbl`` or ``none``."""
    (folder / 'sections').mkdir(parents=True)
    (folder / 'figs').mkdir()
    (folder / 'main.tex').write_text(MAIN_TEX)
    (folder / 'sections/methods.tex').write_text(METHODS_TEX)
    (folder / 'notes.tex').write_text('\\documentclass{article}\\begin{document}x\n')
    if bib == 'bib':
        (folder / 'refs.bib').write_text(BIB)
    elif bib == 'bbl':
        (folder / 'main.bbl').write_text(BBL)
    pymupdf = pytest.importorskip('pymupdf')
    document = pymupdf.open()
    page = document.new_page(width=200, height=120)
    page.draw_rect(pymupdf.Rect(20, 20, 180, 100), color=(0, 0, 1), fill=(0.6, 0.8, 1))
    document.save(folder / 'figs/plot.pdf')
    (folder / 'figs/a.png').write_bytes(b'\x89PNG\r\n\x1a\nnot really')
    return folder


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / 'project'
    (root / 'content/book').mkdir(parents=True)
    (root / 'content/book/01_a.md').write_text('# A\n')
    (root / 'deckbook.yaml').write_text(CONFIG)
    return root


def read_pages(root: Path, name: str) -> dict[str, str]:
    return {p.name: p.read_text() for p in sorted((root / 'content' / name).glob('*.md'))}


def test_arxiv_ids() -> None:
    assert arxiv_id('2101.01234') == '2101.01234'
    assert arxiv_id('arXiv:2101.01234v2') == '2101.01234v2'
    assert arxiv_id('hep-th/9901001') == 'hep-th/9901001'
    assert arxiv_id('https://arxiv.org/abs/2101.01234v3') == '2101.01234v3'
    assert arxiv_id('https://arxiv.org/pdf/2101.01234.pdf') == '2101.01234'
    assert arxiv_id('paper.zip') is None and arxiv_id('https://example.org/abs/1') is None


def test_split_rows() -> None:
    rows = _split_rows(r'a &= b \\ c &= \begin{cases} 1 \\ 2 \end{cases} \\[4pt] d &= {x \\ y}')
    assert [r.strip() for r in rows] == ['a &= b', r'c &= \begin{cases} 1 \\ 2 \end{cases}',
                                         r'd &= {x \\ y}']


def test_split_sections() -> None:
    text = ('Front.\n\n## Lead\n\nx\n\n### Lead 2\n\n```\n## not a heading\n```\n\n'
            f'## Ack {{.unnumbered}}\n\n{APPENDIX_TOKEN}\n\n## Proof {{#sec:p}}\n\nq\n\n'
            '## References\n')
    front, sections = split_sections(text)
    assert front == 'Front.'
    assert [(s.title, s.anchor, s.appendix, s.unnumbered) for s in sections] == [
        ('Lead', '', False, False), ('Ack', '', False, True), ('Proof', 'sec:p', True, False),
        ('References', '', False, True)]
    assert '## Lead 2' in sections[0].body and '## not a heading' in sections[0].body


def test_find_main_tex(tmp_path: Path) -> None:
    make_source(tmp_path)
    assert find_main_tex(tmp_path).name == 'main.tex'
    with pytest.raises(IngestError, match='no .tex'):
        find_main_tex(tmp_path / 'figs')


@NEEDS_PANDOC
def test_ingest_latex_with_bib(tmp_path: Path, project: Path) -> None:
    source = make_source(tmp_path / 'src')
    report = ingest(str(source), 'synth', project)
    pages = read_pages(project, 'synth')
    assert list(pages) == ['01_introduction.md', '02_methods.md', '03_acknowledgements.md',
                           '04_references.md', 'A1_proofs.md', 'A_appendix.md', 'index.md']
    index = pages['index.md']
    assert index.startswith('# A Synthetic Study\n') and 'Ada Example, Bob Sample' in index
    assert '**Abstract.** We study a made-up thing in $\\mathbb{R}^2$.' in index
    assert 'personal reading' in index and '{{overview}}' in index
    intro = pages['01_introduction.md']
    assert intro.startswith('# Introduction {#sec:intro}\n')
    assert 'See @sec:methods, @fig:plot, @tab:counts and Lemma' in intro
    assert '(Smith 2020; Doe 2021)' in intro and 'comment' not in intro
    assert '$$\ny = \\alpha x + \\beta \\tag{1}\n$$' in intro
    assert 'By (1) and Eq. 2 we are done' in intro.replace('\xa0', ' ')
    assert 'ingest: check reference to lem:x' in intro
    methods = pages['02_methods.md']
    assert '## Data {#sec:data}' in methods and '### Deep\n' in methods
    assert '![A plot of y against x.](figures/synth/plot.png){#fig:plot}\n' \
           '*A plot of $y$ against $x$.*' in methods
    assert '](figures/synth/a.png){#fig:two}' in methods
    assert 'figure file not found: missing' in methods and 'subfigures' in methods
    assert 'Table: Counts. {#tab:counts}\n\n| Kind |' in methods
    assert '\\begin{aligned}' in methods and '\\tag{2–3}' in methods
    assert 'share one number' in methods and '\\label' not in methods
    assert 'Section “Deep”' in methods
    assert pages['03_acknowledgements.md'].startswith('# Acknowledgements\n<!-- unnumbered -->')
    assert 'Smith, Jane. 2020.' in pages['04_references.md'] and '<div' not in \
        pages['04_references.md']
    assert '{{appendix}}' in pages['A_appendix.md']
    proofs = pages['A1_proofs.md']
    assert proofs.startswith('# Proofs {#sec:proofs}')
    assert 'see @tab:counts and @sec:proofs' in proofs and '\\tag{$\\star$}' in proofs
    assert '\\tag' not in proofs.split('z = 1')[1].split('$$')[0]
    assert (project / 'content/figures/synth/plot.png').read_bytes()[:4] == b'\x89PNG'
    assert report.figures == ['plot.png', 'a.png'] and report.edition_added
    assert {c[0] for c in report.checks} == {'01_introduction.md', '02_methods.md'}
    assert 'ingest: check' not in report.text() and '02_methods.md:' in report.text()
    assert 'personal reading' in report.text()
    loaded = load_project(project)
    assert [e.id for e in loaded.editions] == ['book', 'synth']
    assert loaded.edition('synth').layout == 'paper'


@NEEDS_PANDOC
def test_ingested_edition_builds(tmp_path: Path, project: Path) -> None:
    ingest(str(make_source(tmp_path / 'src')), 'synth', project)
    result = build_project(load_project(project))
    page = (project / 'site/synth/01_introduction.html').read_text()
    assert 'href="02_methods.html">Section 2</a>' in page
    assert 'href="02_methods.html#fig-plot">Fig. 1</a>' in page
    assert any(item.edition.id == 'synth' for item in result.editions)
    proofs = (project / 'site/synth/A1_proofs.html').read_text()
    assert '>Appendix A.1</a>' in proofs and '>Table 1</a>' in proofs


@NEEDS_PANDOC
def test_ingest_with_bbl_and_without(tmp_path: Path, project: Path) -> None:
    ingest(str(make_source(tmp_path / 'bbl', 'bbl')), 'withbbl', project)
    pages = read_pages(project, 'withbbl')
    assert 'Things matter [1, 2].' in pages['01_introduction.md'].replace('\xa0', ' ')
    references = pages['04_references.md']
    assert '1.  J. Smith. On things.' in references.replace('\xa0', ' ')
    report = ingest(str(make_source(tmp_path / 'none', 'none')), 'nobib', project)
    intro = read_pages(project, 'nobib')['01_introduction.md']
    assert '[smith2020, doe2021]' in intro and 'citation without a reference list' in intro
    assert any('citations are left as [key]' in n for n in report.notes)


@NEEDS_PANDOC
def test_refuses_to_overwrite(tmp_path: Path, project: Path) -> None:
    source = str(make_source(tmp_path / 'src'))
    ingest(source, 'synth', project)
    marker = project / 'content/synth/extra.md'
    marker.write_text('mine')
    with pytest.raises(IngestError, match='--force'):
        ingest(source, 'synth', project)
    assert marker.exists()
    report = ingest(source, 'synth', project, force=True)
    assert not marker.exists() and not report.edition_added
    assert (project / 'deckbook.yaml').read_text().count('id: synth') == 1
    with pytest.raises(IngestError, match='--force'):
        ingest(source, 'book', project)


@NEEDS_PANDOC
def test_archives_and_arxiv(tmp_path: Path, project: Path,
                            monkeypatch: pytest.MonkeyPatch) -> None:
    source = make_source(tmp_path / 'src')
    tar_bytes = io.BytesIO()
    with tarfile.open(fileobj=tar_bytes, mode='w:gz') as tar:
        tar.add(source, arcname='.')
    (tmp_path / 'paper.tar.gz').write_bytes(tar_bytes.getvalue())
    ingest(str(tmp_path / 'paper.tar.gz'), 'fromtar', project)
    assert (project / 'content/fromtar/02_methods.md').is_file()
    with zipfile.ZipFile(tmp_path / 'paper.zip', 'w') as archive:
        for path in source.rglob('*'):
            archive.write(path, path.relative_to(source))
    ingest(str(tmp_path / 'paper.zip'), 'fromzip', project)
    assert (project / 'content/figures/fromzip/plot.png').is_file()
    urls: list[str] = []

    def fake_fetch(url: str, dest: Path) -> Path:
        urls.append(url)
        dest.write_bytes(tar_bytes.getvalue())
        return dest
    monkeypatch.setattr(ingest_module, 'fetch_url', fake_fetch)
    ingest('https://arxiv.org/abs/2101.01234v2', 'fromarxiv', project)
    assert urls == ['https://arxiv.org/e-print/2101.01234v2']
    assert (project / 'content/fromarxiv/01_introduction.md').is_file()


def test_unsafe_archives(tmp_path: Path) -> None:
    with zipfile.ZipFile(tmp_path / 'bad.zip', 'w') as archive:
        archive.writestr('../evil.tex', 'x')
    with pytest.raises(IngestError, match='outside'):
        unpack(str(tmp_path / 'bad.zip'), tmp_path / 'work')
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w') as tar:
        info = tarfile.TarInfo('../evil.tex')
        info.size = 1
        tar.addfile(info, io.BytesIO(b'x'))
    (tmp_path / 'bad.tar').write_bytes(data.getvalue())
    with pytest.raises(IngestError, match='cannot unpack'):
        unpack(str(tmp_path / 'bad.tar'), tmp_path / 'work2')
    assert not (tmp_path / 'evil.tex').exists()
    (tmp_path / 'junk.bin').write_bytes(b'nothing useful')
    with pytest.raises(IngestError, match='not a zip'):
        unpack(str(tmp_path / 'junk.bin'), tmp_path / 'work3')
    with pytest.raises(IngestError, match='not an arXiv id'):
        unpack(str(tmp_path / 'nope'), tmp_path / 'work4')


def test_add_edition_keeps_comments(tmp_path: Path) -> None:
    config = tmp_path / 'deckbook.yaml'
    config.write_text(CONFIG)
    assert add_edition(config, 'paper-x', 'paper', 'A "Quoted" Title', '2101.01234')
    text = config.read_text()
    assert text.startswith(CONFIG.split('  - id: book')[0])
    assert "    pages: [01_a.md]\n  - id: paper-x\n" in text
    assert text.endswith('# where the site goes\nsite: site\n')
    assert 'title: "A \\"Quoted\\" Title"' in text and 'personal reading' in text
    assert not add_edition(config, 'paper-x', 'paper', 'T', 's')
    (tmp_path / 'content').mkdir()
    assert [e.id for e in load_project(config).editions] == ['book', 'paper-x']
    empty = tmp_path / 'empty.yaml'
    empty.write_text('title: T\neditions: []\n')
    add_edition(empty, 'x', 'paper', 'T', 's')
    assert '\neditions:\n  - id: x\n' in empty.read_text()


def test_bad_names(project: Path) -> None:
    with pytest.raises(IngestError, match='--name'):
        ingest('x', 'Bad Name', project)
    assert main(['ingest', 'nope.zip', '--name', 'ok', '-c', str(project)]) == 1


@NEEDS_PANDOC
def test_cli_ingest(tmp_path: Path, project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = str(make_source(tmp_path / 'src'))
    assert main(['ingest', source, '--name', 'synth', '-c', str(project)]) == 0
    out = capsys.readouterr().out
    assert 'Ingested synth' in out and 'spots to check' in out and 'personal reading' in out
    assert main(['ingest', source, '--name', 'synth', '-c', str(project)]) == 1
    assert '--force' in capsys.readouterr().err


def test_pdfs_are_refused(tmp_path: Path, project: Path,
                          monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = tmp_path / 'paper.pdf'
    pdf.write_bytes(b'%PDF-1.7\n')
    with pytest.raises(IngestError, match='layout: pdf'):
        ingest(str(pdf), 'x', project)
    monkeypatch.setattr(ingest_module, 'fetch_url',
                        lambda url, dest: dest.write_bytes(b'%PDF-1.7\n') and dest)
    with pytest.raises(IngestError, match='only a PDF is available'):
        ingest('2101.01234', 'x', project)
    assert not (project / 'content/x').exists()
