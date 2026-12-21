"""
Test Snippets

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path

import pytest

from deckbook.snippets import SnippetError, expand, find_directives, read_markdown


#
# PUBLIC
#
def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_insert_replaces_the_marker_line(tmp_path: Path) -> None:
    write(tmp_path, {'shared/input_groups.md': '| a |\n|---|\n| 1 |\n'})
    text = 'Before.\n\n[[include: shared/input_groups.md]]\n\nAfter.\n'
    assert expand(text, tmp_path) == 'Before.\n\n| a |\n|---|\n| 1 |\n\nAfter.\n'


def test_same_snippet_in_two_editions(tmp_path: Path) -> None:
    write(tmp_path, {'shared/t.md': 'TABLE\n',
                     'presentation/04_plot_models.md': '# P\n[[include: shared/t.md]]\n',
                     'paper/04_plot_models.md': '# Q\n\n  [[insert:shared/t.md ]]\n'})
    assert read_markdown(tmp_path / 'presentation/04_plot_models.md', tmp_path) == '# P\nTABLE\n'
    assert read_markdown(tmp_path / 'paper/04_plot_models.md', tmp_path) == '# Q\n\n  TABLE\n'


def test_indentation_is_kept_on_every_line(tmp_path: Path) -> None:
    write(tmp_path, {'shared/list.md': 'one\n\ntwo\n'})
    assert expand('- item\n    [[include: shared/list.md]]\n', tmp_path) == \
        '- item\n    one\n\n    two\n'


def test_nested_snippets(tmp_path: Path) -> None:
    write(tmp_path, {'shared/a.md': 'A\n[[include: shared/b.md]]\n', 'shared/b.md': 'B\n'})
    assert expand('[[include: shared/a.md]]\n', tmp_path) == 'A\nB\n'


def test_cycles_are_reported_with_the_chain(tmp_path: Path) -> None:
    write(tmp_path, {'shared/a.md': '[[include: shared/b.md]]\n',
                     'shared/b.md': '[[include: shared/a.md]]\n'})
    with pytest.raises(SnippetError) as err:
        expand('[[include: shared/a.md]]\n', tmp_path, 'page.md')
    assert 'page.md -> shared/a.md -> shared/b.md -> shared/a.md' in str(err.value)


def test_a_file_inserting_itself(tmp_path: Path) -> None:
    write(tmp_path, {'shared/a.md': 'x\n[[include: shared/a.md]]\n'})
    with pytest.raises(SnippetError, match='loop'):
        read_markdown(tmp_path / 'shared/a.md', tmp_path)


def test_missing_file_names_the_page_and_line(tmp_path: Path) -> None:
    with pytest.raises(SnippetError) as err:
        expand('# T\n\n[[include: shared/nope.md]]\n', tmp_path, 'paper/04.md')
    assert 'paper/04.md:3: snippet not found: shared/nope.md' in str(err.value)


def test_paths_outside_the_content_folder_are_refused(tmp_path: Path) -> None:
    (tmp_path / 'secret.md').write_text('x')
    content = tmp_path / 'content'
    content.mkdir()
    with pytest.raises(SnippetError, match='outside the content folder'):
        expand('[[include: ../secret.md]]\n', content)


def test_markers_in_code_blocks_are_left_alone(tmp_path: Path) -> None:
    text = '```\n[[include: shared/missing.md]]\n```\n~~~md\n[[include: x.md]]\n~~~\n'
    assert expand(text, tmp_path) == text
    assert find_directives(text) == []


def test_markers_must_be_alone_on_their_line(tmp_path: Path) -> None:
    text = 'See [[include: shared/x.md]] here.\n'
    assert expand(text, tmp_path) == text


def test_directive_spellings(tmp_path: Path) -> None:
    write(tmp_path, {'shared/x.md': 'X\n'})
    for line in ('[[include: shared/x.md]]', '[[include:shared/x.md]]', '[[insert: shared/x.md]]',
                 '  [[insert:shared/x.md]]  '):
        assert expand(line + '\n', tmp_path).strip() == 'X', line
    for line in ('<<INSERT shared/x.md>>', '`[[include: shared/x.md]]`', '[[import: shared/x.md]]',
                 '[[include shared/x.md]]', 'Use `[[include: shared/x.md]]` here.'):
        assert expand(line + '\n', tmp_path) == line + '\n', line


def test_find_directives() -> None:
    assert find_directives('[[include: a.md]]\ntext\n  [[include: b/c.md]]\n') == ['a.md', 'b/c.md']


def test_too_deep(tmp_path: Path) -> None:
    files = {f'shared/{i}.md': f'[[include: shared/{i + 1}.md]]\n' for i in range(25)}
    write(tmp_path, files)
    with pytest.raises(SnippetError, match='nested more than'):
        expand('[[include: shared/0.md]]\n', tmp_path)
