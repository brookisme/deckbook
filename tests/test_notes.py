"""
Test Notes

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path

import pytest

from deckbook import notes


#
# PUBLIC
#
def test_notes_revisions_and_conflicts(tmp_path: Path) -> None:
    assert notes.read_notes(tmp_path) == ('', '')
    revision = notes.write_notes(tmp_path, '# 2\nhello', '')
    assert notes.read_notes(tmp_path) == ('# 2\nhello', revision)
    with pytest.raises(notes.NotesConflict) as err:
        notes.write_notes(tmp_path, 'mine', '')
    assert err.value.text == '# 2\nhello' and err.value.revision == revision
    assert notes.write_notes(tmp_path, '# 2\nhello', revision) == revision
    notes.write_notes(tmp_path, '', '', 'empty.md')
    assert (tmp_path / 'empty.md').read_text() == ''
    assert [f['name'] for f in notes.list_notes(tmp_path)] == ['empty.md', 'notes.md']
    assert notes.list_notes(tmp_path / 'missing') == []


def test_note_file_names() -> None:
    assert notes.validate_notes_file('notes.v2.md') == 'notes.v2.md'
    for bad in ('../x.md', 'x.txt', '.hidden.md', 'a/b.md', 'a..md'):
        with pytest.raises(ValueError):
            notes.validate_notes_file(bad)


def test_settings(tmp_path: Path) -> None:
    path = tmp_path / 'sub' / 'settings.json'
    assert notes.read_settings(path) is None
    assert notes.write_settings(path, {'bookFont': 'Georgia', 'scale': 1.2, 'x': None}) == 3
    assert notes.read_settings(path) == {'bookFont': 'Georgia', 'scale': 1.2, 'x': None}
    for bad in ([], {'bad name': 1}, {'a': [1]}, {'a': 'x' * 501}):
        with pytest.raises(ValueError):
            notes.validate_settings(bad)
    path.write_text('{broken')
    assert notes.read_settings(path) == {}
