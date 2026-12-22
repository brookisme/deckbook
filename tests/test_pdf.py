"""
Test PDF

License: BSD 3-Clause
"""
#
# IMPORTS
#
import shutil
from pathlib import Path

import pytest

from deckbook import pdf
from deckbook.build import BuildError, build_project
from deckbook.cli import main
from deckbook.config import ConfigError, Project, load_project, parse_project
from deckbook.pdf import PdfError, ensure_pdf

from conftest import add_lists


#
# CONSTANTS
#
PAPER_CONFIG: str = """title: Test Paper
editions:
  - id: paper
    layout: paper
    pdf: auto
  - id: slides
    layout: slides
"""
PAGES: dict[str, str] = {
    'shared/table.md': '| a | b |\n|---|---|\n| 1 | 2 |\n',
    'figures/plot.png': 'not really a png',
    'paper/index.md': '# The Paper\n\n**Abstract.** Short.\n\n{{overview}}\n',
    'paper/01_intro.md': (
        '# Introduction {#sec:intro}\n<!-- result: R1 -->\n\n## Background {#sec:bg}\n\n'
        '![The plot.](figures/plot.png){#fig:plot}\n*A caption.*\n\n'
        'See @fig:plot, @tab:n and [the methods](02_methods.html).\n\n'
        'Table: Numbers. {#tab:n}\n\n[[include: shared/table.md]]\n\n'
        '::: key\nThe result.\n:::\n\n::::: cols\n:::: col\nLeft.\n::::\n:::: col\n'
        '- right\n::::\n:::::\n'),
    'paper/02_methods.md': '# Methods\n\n::: method How\n- counted\n:::\n',
    'slides/01_a.md': '# A\n',
}


#
# PUBLIC
#
@pytest.fixture
def project(tmp_path: Path) -> Project:
    root = tmp_path / 'project'
    (root / 'content').mkdir(parents=True)
    (root / 'deckbook.yaml').write_text(PAPER_CONFIG)
    for name, text in PAGES.items():
        path = root / 'content' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    add_lists(root)
    return load_project(root)


@pytest.fixture
def fake_typeset(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace Typst with a function that writes a small file; return the editions typeset."""
    calls: list[str] = []

    def typeset(project: Project, edition: object, out: Path) -> Path:
        calls.append(edition.id)  # type: ignore[attr-defined]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b'%PDF-fake ' + str(len(calls)).encode())
        return out

    monkeypatch.setattr(pdf, 'typeset', typeset)
    return calls


def no_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    def typeset(*_: object) -> Path:
        raise PdfError('pandoc and typst not found')
    monkeypatch.setattr(pdf, 'typeset', typeset)
    monkeypatch.setattr(pdf, 'missing_tools', lambda: ['pandoc', 'typst'])


def test_pdf_config_forms(tmp_path: Path) -> None:
    def edition(value: object) -> object:
        return parse_project({'title': 'T', 'editions': [{'id': 'p', 'pdf': value}]},
                             tmp_path).editions[0]
    auto = edition('auto')
    assert auto.pdf is None and auto.pdf_build.name == 'p.pdf'  # type: ignore[attr-defined]
    assert auto.pdf_build.layout is None  # type: ignore[attr-defined]
    spec = edition({'engine': 'typst', 'layout': 'my.typ', 'name': 'x.pdf'}).pdf_build
    assert spec.layout == tmp_path.resolve() / 'my.typ' and spec.name == 'x.pdf'  # type: ignore
    existing = edition('out/made.pdf')
    assert existing.pdf_build is None and existing.pdf.name == 'made.pdf'  # type: ignore
    for bad, message in (({'engine': 'latex'}, 'engine'), ({'name': 'a/b.pdf'}, 'name'),
                         ({'size': 'a4'}, 'unknown key')):
        with pytest.raises(ConfigError, match=message):
            edition(bad)


def test_parse_blocks() -> None:
    nodes = pdf.parse_blocks('a\n::::: cols\n:::: col\n::: key T\nx\n:::\n::::\n:::::\nb\n',
                             ('key', 'cols', 'col'))
    assert nodes[0] == 'a' and nodes[2] == 'b'
    cols = nodes[1]
    assert cols.name == 'cols' and cols.children[0].children[0].title == 'T'  # type: ignore


def test_edition_markdown(project: Project) -> None:
    title, markdown = pdf.edition_markdown(project, project.edition('paper'))
    assert title == 'The Paper'
    assert '# The Paper' not in markdown and '**Abstract.** Short.' in markdown
    assert '| 1 | [Introduction](#sec-01_intro) | R1 |' in markdown
    assert '# 1 Introduction {#sec-01_intro}' in markdown
    assert '## 1.1 Background {#01_intro--background}' in markdown
    assert '![**Fig. 1.** A caption.](figures/plot.png){#01_intro--fig-plot}' in markdown
    assert '[Fig. 1](#01_intro--fig-plot)' in markdown
    assert 'Table: **Table 1.** Numbers. {#01_intro--tab-n}' in markdown
    assert '| 1 | 2 |' in markdown  # the include was expanded
    assert '**Takeaways.** The result.' in markdown and ':::' not in markdown
    assert '[the methods](#sec-02_methods)' in markdown
    assert '**How.**\n\n- counted' in markdown
    assert '<!--' not in markdown


def test_fingerprint_follows_the_inputs(project: Project) -> None:
    edition = project.edition('paper')
    first = pdf.fingerprint(project, edition)
    assert pdf.fingerprint(project, edition) == first
    (project.content / 'slides/01_a.md').write_text('# Changed\n')  # another edition
    assert pdf.fingerprint(project, edition) == first
    (project.content / 'shared/table.md').write_text('| a |\n|---|\n| 9 |\n')  # an include
    second = pdf.fingerprint(project, edition)
    assert second != first
    (project.content / 'figures/plot.png').write_text('another picture')
    assert pdf.fingerprint(project, edition) != second


def test_ensure_pdf_caches(project: Project, fake_typeset: list[str]) -> None:
    edition = project.edition('paper')
    first = ensure_pdf(project, edition)
    assert first.status == 'built' and first.path == project.root / '.deckbook/pdf/paper.pdf'
    assert ensure_pdf(project, edition).status == 'cached' and fake_typeset == ['paper']
    assert ensure_pdf(project, edition, force=True).status == 'built'
    (project.content / 'paper/02_methods.md').write_text('# Methods\n\nNew text.\n')
    assert ensure_pdf(project, edition).status == 'built' and len(fake_typeset) == 3


def test_missing_tools_keep_the_last_pdf(project: Project, fake_typeset: list[str],
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    edition = project.edition('paper')
    ensure_pdf(project, edition)
    (project.content / 'paper/02_methods.md').write_text('# Methods\n\nChanged.\n')
    no_tools(monkeypatch)
    stale = ensure_pdf(project, edition)
    assert stale.status == 'stale' and 'out of date' in stale.message and stale.path
    with pytest.raises(PdfError, match='not found'):
        ensure_pdf(project, edition, require=True)
    shutil.rmtree(project.root / '.deckbook')
    none = ensure_pdf(project, edition)
    assert none.status == 'none' and none.path is None


def test_build_offers_the_pdf(project: Project, fake_typeset: list[str]) -> None:
    result = build_project(project)
    site = project.site
    assert (site / 'paper/paper.pdf').read_bytes().startswith(b'%PDF-fake')
    page = (site / 'paper/01_intro.html').read_text()
    assert 'id="download-pdf" href="paper.pdf" download="paper.pdf"' in page
    assert 'download-pdf' not in (site / 'slides/01_a.html').read_text()
    assert 'PDF built' in result.summary()
    assert 'PDF cached' in build_project(project).summary()
    assert 'PDF built' in build_project(project, force_pdf=True).summary()


def test_typeset_pdf_with_its_own_download_name(project: Project,
                                               fake_typeset: list[str]) -> None:
    config = project.root / 'deckbook.yaml'
    config.write_text(config.read_text().replace(
        'pdf: auto', 'pdf: {engine: typst, name: paper.pdf}\n    pdf_name: long-name.pdf'))
    build_project(load_project(project.root))
    page = (project.site / 'paper/01_intro.html').read_text()
    assert 'href="paper.pdf" download="long-name.pdf"' in page
    assert (project.site / 'paper/paper.pdf').is_file()


def test_build_without_tools(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    no_tools(monkeypatch)
    result = build_project(project)
    assert any('no PDF' in w for w in result.warnings)
    assert 'download-pdf' not in (project.site / 'paper/01_intro.html').read_text()
    with pytest.raises(BuildError, match='PDF'):
        build_project(project, require_pdf=True)


def test_cli_pdf(project: Project, fake_typeset: list[str],
                 capsys: pytest.CaptureFixture[str]) -> None:
    config = str(project.root)
    assert main(['pdf', '-c', config]) == 0
    assert 'paper: built' in capsys.readouterr().out
    assert main(['pdf', '-c', config, 'paper']) == 0
    assert 'paper: cached' in capsys.readouterr().out
    assert main(['pdf', '-c', config, '--force']) == 0
    assert main(['pdf', '-c', config, 'slides']) == 1
    assert 'no edition with a typeset PDF' in capsys.readouterr().err
    assert main(['build', '-c', config, '--force-pdf']) == 0 and len(fake_typeset) == 3


@pytest.mark.skipif(pdf.missing_tools() != [], reason='pandoc and typst are not installed')
def test_real_pdf(project: Project) -> None:
    (project.content / 'figures/plot.png').unlink()
    (project.content / 'paper/01_intro.md').write_text(
        PAGES['paper/01_intro.md'].replace('![The plot.](figures/plot.png){#fig:plot}\n'
                                           '*A caption.*\n\n', '').replace('@fig:plot, ', '')
        + '\n$$\ny = x^2 \\tag{1.1}\n$$\n')
    result = ensure_pdf(project, project.edition('paper'), force=True, require=True)
    assert result.status == 'built' and result.path is not None
    assert result.path.read_bytes()[:5] == b'%PDF-' and result.path.stat().st_size > 5000
