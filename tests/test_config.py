"""
Test Config

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path
from typing import Any

import pytest

from deckbook.config import (FEATURES, ConfigError, PageSpec, PartSpec, load_project,
                             parse_project, slugify)


#
# CONSTANTS
#
ROOT: Path = Path('/tmp/project').resolve()


#
# PUBLIC
#
def parse(data: Any) -> Any:
    return parse_project(data, ROOT)


def test_minimal_config_gets_defaults() -> None:
    project = parse({'title': 'My Book', 'editions': [{'id': 'book'}]})
    edition = project.editions[0]
    assert project.storage_key == 'my-book'
    assert project.content == ROOT / 'content' and project.site == ROOT / 'site'
    assert edition.path == '' and edition.source == 'book' and edition.layout == 'book'
    assert edition.label == 'Book' and edition.kicker == 'Chapter {label}'
    assert dict(edition.features) == FEATURES
    assert not project.has_home


def test_several_editions_default_to_their_own_folders() -> None:
    project = parse({'title': 'T', 'editions': [{'id': 'slides', 'layout': 'slides'},
                                                {'id': 'paper', 'layout': 'paper'}]})
    assert [e.path for e in project.editions] == ['slides', 'paper']
    assert project.has_home
    assert project.editions[0].toc_groups == ('Sections', 'Additional material')
    assert project.editions[1].toc_depth == 3


def test_features_merge_project_then_edition() -> None:
    project = parse({'title': 'T', 'features': {'notes': False, 'print': True},
                     'editions': [{'id': 'a'}, {'id': 'b', 'features': {'notes': True}}]})
    a, b = project.editions
    assert not a.on('notes') and a.on('print') and b.on('notes') and b.on('print')


def test_group_of_lists_the_editions_in_a_group() -> None:
    project = parse({'title': 'T', 'editions': [{'id': 'a', 'group': 'g'}, {'id': 'b'},
                                                {'id': 'c', 'group': 'g'}]})
    a, b, c = project.editions
    assert project.group_of(a) == [a, c] and project.group_of(b) == [b]
    assert project.edition('c') is c
    with pytest.raises(KeyError):
        project.edition('zzz')


def test_boxes_and_paths() -> None:
    project = parse({'title': 'T', 'boxes': {'tip': 'Tip'}, 'css': ['theme.css'],
                     'editions': [{'id': 'a', 'pdf': 'out/a.pdf', 'notebooks': 'nb'}]})
    assert project.boxes['tip'] == 'Tip' and project.boxes['key'] == 'Key result'
    assert project.css == (ROOT / 'theme.css',)
    assert project.editions[0].pdf == ROOT / 'out/a.pdf'
    assert project.editions[0].pdf_name == 'a.pdf'
    assert project.editions[0].notebooks == ROOT / 'nb'


@pytest.mark.parametrize('data, message', [
    ({'editions': [{'id': 'a'}]}, 'title is required'),
    ({'title': 'T'}, 'list at least one edition'),
    ({'title': 'T', 'editions': []}, 'list at least one edition'),
    ({'title': 'T', 'editions': [{'id': 'a'}], 'colour': 'red'}, 'unknown key(s) colour'),
    ({'title': 'T', 'editions': [{'id': 'a', 'layot': 'book'}]}, 'editions[0]: unknown key'),
    ({'title': 'T', 'editions': [{'id': 'a', 'layout': 'deck'}]},
     'editions[a].layout: expected one of book, slides, paper, pdf'),
    ({'title': 'T', 'editions': [{'id': 'A b'}]}, 'editions[0].id'),
    ({'title': 'T', 'editions': [{'id': 'a'}, {'id': 'a'}]}, "the id 'a' is used twice"),
    ({'title': 'T', 'editions': [{'id': 'a', 'path': 'x'}, {'id': 'b', 'path': 'x'}]},
     'already used by'),
    ({'title': 'T', 'editions': [{'id': 'a', 'path': 'static'}]}, 'is reserved'),
    ({'title': 'T', 'editions': [{'id': 'a', 'path': 'figures'}]}, 'is reserved'),
    ({'title': 'T', 'editions': [{'id': 'a', 'path': 'a/b'}]}, 'must be one folder name'),
    ({'title': 'T', 'editions': [{'id': 'a', 'source': '../x'}]}, 'inside content/'),
    ({'title': 'T', 'features': {'comment': True}, 'editions': [{'id': 'a'}]},
     "unknown feature 'comment'"),
    ({'title': 'T', 'features': {'notes': 'yes'}, 'editions': [{'id': 'a'}]},
     'features.notes: expected true or false'),
    ({'title': 'T', 'editions': [{'id': 'a', 'toc_groups': ['One']}]}, 'two headings'),
    ({'title': 'T', 'editions': [{'id': 'a', 'toc_depth': 4}]}, 'expected 2 or 3'),
    ({'title': 'T', 'editions': 'book'}, 'expected a list'),
    ({'title': 'T', 'editions': [{'id': 'a'}], 'serve': {'port': 'x'}}, 'serve.port'),
    ({'title': 'T', 'editions': [{'id': 'a'}], 'serve': {'port_tries': 0}}, 'at least 1'),
    ({'title': 'T', 'editions': [{'id': 'a'}], 'serve': {'notes_file': '../x.md'}},
     'plain .md file name'),
    ({'title': 'T', 'editions': [{'id': 'a'}], 'boxes': {'Bad Name': 'x'}}, 'invalid box name'),
    ({'title': 'T', 'editions': [{'id': 'a'}], 'storage_key': 'Bad Key'}, 'storage_key'),
    ({'title': ['T'], 'editions': [{'id': 'a'}]}, 'expected text'),
    ('just text', 'expected a mapping'),
    ({'title': 'T', 'editions': [{'id': 'a', 'layout': 'pdf'}]}, 'a pdf edition needs "source'),
    ({'title': 'T', 'editions': [{'id': 'a', 'layout': 'pdf', 'source': 'papers'}]},
     'is a .pdf file under content/'),
    ({'title': 'T', 'editions': [{'id': 'a', 'layout': 'pdf', 'source': '../x.pdf'}]},
     'inside content/'),
    ({'title': 'T', 'editions': [{'id': 'a', 'layout': 'pdf', 'source': 'x.pdf',
                                  'group': 'g'}]}, 'editions[a].group: not available'),
    ({'title': 'T', 'editions': [{'id': 'a', 'layout': 'pdf', 'source': 'x.pdf',
                                  'pdf': 'auto'}]}, 'editions[a].pdf: not available'),
])
def test_invalid_configs_name_the_key(data: Any, message: str) -> None:
    with pytest.raises(ConfigError) as err:
        parse(data)
    assert message in str(err.value)


def test_pdf_edition() -> None:
    project = parse({'title': 'T', 'editions': [
        {'id': 'book'}, {'id': 'reading', 'layout': 'pdf', 'source': '/papers/Smith 2020.PDF'}]})
    edition = project.edition('reading')
    assert (edition.layout, edition.source, edition.path) == ('pdf', 'papers/Smith 2020.PDF',
                                                               'reading')
    assert edition.toc_groups == ('Outline', 'Pages')
    assert project.source_dir(edition).name == 'Smith 2020.PDF'


def test_edition_notes_file() -> None:
    project = parse({'title': 'T', 'editions': [
        {'id': 'book'}, {'id': 'reading', 'layout': 'pdf', 'source': 'smith.pdf',
                         'notes_file': 'smith-notes.md'}]})
    assert project.edition('book').notes_file == ''
    assert project.edition('reading').notes_file == 'smith-notes.md'
    for bad in ('notes/smith.md', 'smith.txt', '../smith.md'):
        with pytest.raises(ConfigError, match='notes_file'):
            parse({'title': 'T', 'editions': [{'id': 'book', 'notes_file': bad}]})


def test_load_project_reads_a_folder_or_file(tmp_path: Path) -> None:
    (tmp_path / 'deckbook.yaml').write_text('title: T\neditions:\n  - id: a\n')
    assert load_project(tmp_path).root == tmp_path.resolve()
    assert load_project(tmp_path / 'deckbook.yaml').title == 'T'


def test_load_project_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match='deckbook init'):
        load_project(tmp_path)
    (tmp_path / 'deckbook.yaml').write_text('title: [unclosed\n')
    with pytest.raises(ConfigError, match='not valid YAML'):
        load_project(tmp_path)


def test_slugify() -> None:
    assert slugify('Gaussian Processes, Slowly!') == 'gaussian-processes-slowly'
    assert slugify('***') == ''


def test_page_lists(tmp_path: Path) -> None:
    project = parse_project({'title': 'T', 'editions': [{
        'id': 'e', 'pages': ['a.md', {'path': 'sub/b.md', 'label': 7}, {'path': 'c.md',
                                                                       'label': None}],
        'appendix': [{'path': 'f.md', 'pages': ['g.md']}, {'label': 'Z', 'title': 'More',
                                                           'pages': ['h.md']}, 'i.md']}]},
        tmp_path)
    edition = project.editions[0]
    assert edition.listed
    assert edition.pages == (PageSpec('a.md'), PageSpec('sub/b.md', '7'), PageSpec('c.md', ''))
    assert edition.appendix == (PartSpec('f.md', pages=(PageSpec('g.md'),)),
                                PartSpec('', 'Z', 'More', (PageSpec('h.md'),)), PartSpec('i.md'))
    one = parse_project({'title': 'T', 'editions': [{'id': 'e', 'appendix': {'path': 'f.md'}}]},
                        tmp_path)
    assert one.editions[0].appendix == (PartSpec('f.md'),) and one.editions[0].pages == ()
    rooted = parse_project({'title': 'T', 'editions': [{
        'id': 'e', 'pages': ['/shared/x.md', '/index.md'],
        'appendix': {'path': '/more/front.md'}}]}, tmp_path)
    assert rooted.editions[0].pages == (PageSpec('/shared/x.md'), PageSpec('/index.md'))
    assert rooted.editions[0].appendix == (PartSpec('/more/front.md'),)


@pytest.mark.parametrize('edition, message', [
    ({'pages': 'a.md'}, 'expected a list'),
    ({'pages': ['a.txt']}, 'expected a .md file'),
    ({'pages': ['../a.md']}, r'no \.\.'),
    ({'pages': ['/x/../a.md']}, r'no \.\.'),
    ({'pages': ['//a.md']}, 'leading /'),
    ({'pages': ['/']}, 'leading /'),
    ({'pages': ['index.md']}, 'title page'),
    ({'pages': [{'label': '1'}]}, 'needs a path'),
    ({'pages': [{'path': 'a.md', 'colour': 'red'}]}, 'colour'),
    ({'pages': [{'path': 'a.md', 'label': 'a b'}]}, 'label'),
    ({'appendix': [{'title': 'x'}]}, 'path .*pages, or both'),
    ({'appendix': 'a.md'}, 'a part'),
    ({'layout': 'pdf', 'source': 'x.pdf', 'pages': ['a.md']}, "PDF's"),
])
def test_page_list_errors(tmp_path: Path, edition: dict, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_project({'title': 'T', 'editions': [{'id': 'e', **edition}]}, tmp_path)
