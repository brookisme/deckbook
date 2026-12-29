"""
Tests for deckbook.search and the search feature in builds.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import json
from pathlib import Path
from typing import Callable

import pytest
from conftest import TALK_CONFIG

from deckbook.build import build_project
from deckbook.config import ConfigError, load_project, parse_project
from deckbook.search import MATH_MARK, page_sections, search_script


#
# CONSTANTS
#
BODY: str = """<h1>Gaussians</h1>
<p>A <em>Gaussian</em> with mean <span class="math math-inline">\\mu</span> is
nice.</p>
<h2 id="2-1-the-1-d-gaussian">2.1 The 1-d case</h2>
<div class="math math-display" id="eq2.1">p(x) = \\mathcal{N}(x\\mid\\mu,\\sigma^2)</div>
<p>Matérn&nbsp;kernels.</p>
<figure><img src="a.png" alt="not on the page"><figcaption>A caption.</figcaption></figure>
<div class="no-annotate">Panel text</div>
<h3 id="sub">Sub</h3>
<ul><li>one</li><li>two</li></ul>
<script>var x = "hidden";</script>
"""


#
# PUBLIC
#
def test_page_sections_cuts_at_headings() -> None:
    sections = page_sections(BODY)
    assert [s['anchor'] for s in sections] == ['', '2-1-the-1-d-gaussian', 'sub']
    assert [s['heading'] for s in sections] == ['Gaussians', '2.1 The 1-d case', 'Sub']
    first, second, third = sections
    assert first['text'] == f'Gaussians\nA Gaussian with mean {MATH_MARK} is nice.'
    assert first['math'] == ['\\mu']
    assert second['text'] == (f'2.1 The 1-d case\n{MATH_MARK}\nMatérn kernels.\nA caption.')
    assert second['math'] == ['p(x) = \\mathcal{N}(x\\mid\\mu,\\sigma^2)']
    assert third['text'] == 'Sub\none\ntwo'
    joined = json.dumps(sections)
    assert 'Panel text' not in joined and 'hidden' not in joined and 'not on the page' not in joined


def test_empty_text_before_the_first_heading_is_dropped() -> None:
    assert [s['anchor'] for s in page_sections('<h2 id="a">A</h2><p>x</p>')] == ['a']
    assert page_sections('<p>intro</p><h2 id="a">A</h2>')[0]['text'] == 'intro'


def test_search_script_cannot_close_its_tag() -> None:
    script = search_script({'pages': [{'title': '</script><b>'}]})
    assert script.startswith('window.DECKBOOK_SEARCH = {') and '</script>' not in script


def test_build_writes_an_index_per_edition(make_project: Callable[..., Path]) -> None:
    root = make_project()
    build_project(load_project(root))
    site = root / 'site'
    text = (site / 'slides/search-index.js').read_text()
    index = json.loads(text.removeprefix('window.DECKBOOK_SEARCH = ').rstrip().rstrip(';'))
    files = [p['file'] for p in index['pages']]
    assert files == ['01_intro.html', '02_more.html', 'A_extra.html', 'A1_detail.html']
    intro = index['pages'][0]
    assert intro['name'].endswith('Intro') and intro['sections'][1]['anchor'] == 'part-one'
    assert (site / 'paper/search-index.js').is_file() and (site / 'notes/search-index.js').is_file()
    page = (site / 'slides/01_intro.html').read_text()
    assert 'id="find-input"' in page and 'id="search-panel"' in page
    assert 'data-search-panel="auto"' in page and 'static/js/search.js' in page
    assert '<kbd>/</kbd></td><td>search this edition' in page


@pytest.mark.parametrize('setting, panel, box', [
    ('search: false', 'off', False),
    ('search_panel: false', 'off', True),
    ('search_panel: manual', 'manual', True),
    ('search_panel: true', 'auto', True),
])
def test_search_settings(make_project: Callable[..., Path], setting: str, panel: str,
                         box: bool) -> None:
    config = TALK_CONFIG.replace('  figure_zoom: true\n', f'  figure_zoom: true\n  {setting}\n')
    root = make_project(config=config)
    build_project(load_project(root))
    page = (root / 'site/slides/01_intro.html').read_text()
    assert f'data-search-panel="{panel}"' in page
    assert ('id="find-input"' in page) is box
    assert ('id="search-panel"' in page) is (panel != 'off')
    assert ('search-closed' in page) is (panel != 'off')
    assert (root / 'site/slides/search-index.js').is_file() is box


def test_search_settings_per_edition(tmp_path: Path) -> None:
    (tmp_path / 'content').mkdir()
    (tmp_path / 'content/01_a.md').write_text('# A\n')
    project = parse_project({'title': 'T', 'features': {'search_panel': 'manual'}, 'editions': [
        {'id': 'b', 'source': '.', 'pages': ['01_a.md'],
         'features': {'search_panel': False}}]}, tmp_path)
    assert project.editions[0].choice('search_panel') == 'off'
    assert project.editions[0].on('search') and not project.editions[0].on('search_panel')


@pytest.mark.parametrize('value, message', [
    ('sometimes', 'search_panel: expected one of auto, manual or false'),
    (3, 'search_panel: expected one of auto, manual or false'),
])
def test_bad_search_panel(tmp_path: Path, value: object, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_project({'title': 'T', 'features': {'search_panel': value},
                       'editions': [{'id': 'a'}]}, tmp_path)
