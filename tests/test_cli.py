"""
Test CLI

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path

import pytest

from deckbook import __version__
from deckbook.cli import main
from deckbook.config import load_project
from deckbook.scaffold import init_project


#
# PUBLIC
#
@pytest.mark.parametrize('kind, editions', [('book', ['book']), ('talk', ['slides', 'paper'])])
def test_init_then_build(tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str,
                         editions: list[str]) -> None:
    folder = tmp_path / 'new'
    assert main(['init', str(folder), '--title', 'A Title: With Colon', '--kind', kind]) == 0
    project = load_project(folder)
    assert project.title == 'A Title: With Colon'
    assert [e.id for e in project.editions] == editions
    assert main(['build', '-c', str(folder)]) == 0
    out = capsys.readouterr().out
    assert 'wrote' in out and 'pages ->' in out
    assert (folder / 'site' / 'index.html').is_file()
    assert 'site/' in (folder / '.gitignore').read_text()


def test_init_keeps_existing_files(tmp_path: Path) -> None:
    (tmp_path / 'deckbook.yaml').write_text('mine')
    written = init_project(tmp_path)
    assert tmp_path / 'deckbook.yaml' not in written
    assert (tmp_path / 'deckbook.yaml').read_text() == 'mine'
    assert init_project(tmp_path) == []
    with pytest.raises(ValueError):
        init_project(tmp_path, kind='poster')


def test_errors_are_one_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(['build', '-c', str(tmp_path)]) == 1
    assert 'config not found' in capsys.readouterr().err
    (tmp_path / 'deckbook.yaml').write_text('title: T\neditions:\n  - id: a\n    layout: deck\n')
    assert main(['build', '-c', str(tmp_path)]) == 1
    assert 'editions[a].layout' in capsys.readouterr().err


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(['--version'])
    assert f'deckbook {__version__}' in capsys.readouterr().out
