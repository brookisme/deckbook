"""
Test Page lists

``deckbook pages``: lists that keep the numbers deckbook 0.2 gave a folder's files.

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path

import pytest
import yaml

from deckbook.cli import main
from deckbook.config import load_project, parse_project
from deckbook.pagelist import legacy_lists, lists_yaml
from deckbook.render import edition_pages


#
# PUBLIC
#
def write(folder: Path, *names: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_text(f'# {name}\n')


def test_legacy_lists_keep_the_old_labels(tmp_path: Path) -> None:
    write(tmp_path, '01_a.md', '02_b.md', '04_d.md', 'A_app.md', 'A1_x.md', 'A4_3_y.md',
          'C_more.md', 'notes.md', 'index.md')
    (tmp_path / '03_refs.md').write_text('# Refs\n<!-- unnumbered -->\n')
    lines = lists_yaml(*legacy_lists(tmp_path))
    assert yaml.safe_load('\n'.join(lines)) == {
        'pages': ['01_a.md', '02_b.md', '03_refs.md', {'path': '04_d.md', 'label': '4'}],
        'appendix': [{'path': 'A_app.md', 'pages': ['A1_x.md',
                                                    {'path': 'A4_3_y.md', 'label': 'A.4.3'}]},
                     {'path': 'C_more.md', 'label': 'C'}]}
    project = parse_project({'title': 'T', 'content': tmp_path.name, 'editions': [
        {'id': 'e', 'source': '.', **yaml.safe_load('\n'.join(lines))}]}, tmp_path.parent)
    labels = [p.label for p in edition_pages(project, project.editions[0])]
    assert labels == ['1', '2', '', '4', 'A', 'A.1', 'A.4.3', 'C']


def test_one_part_is_a_mapping(tmp_path: Path) -> None:
    write(tmp_path, '01_a.md', 'A_app.md')
    assert lists_yaml(*legacy_lists(tmp_path), indent='    ') == [
        '    pages:', '      - 01_a.md', '    appendix:', '      path: A_app.md']


def test_cli_pages(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write(tmp_path / 'content/book', '01_a.md', '02_b.md')
    (tmp_path / 'deckbook.yaml').write_text('title: T\neditions:\n  - id: book\n')
    assert main(['pages', '-c', str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out == '# editions[book] (content/book/)\npages:\n  - 01_a.md\n  - 02_b.md\n'
    assert main(['pages', 'nope', '-c', str(tmp_path)]) == 1
    assert main(['build', '-c', str(tmp_path)]) == 1
    assert 'deckbook pages' in capsys.readouterr().err
    assert load_project(tmp_path).editions[0].listed is False
