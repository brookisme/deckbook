"""
Test Build

License: BSD 3-Clause
"""
#
# IMPORTS
#
import hashlib
import json
import re
from pathlib import Path
from typing import Callable

import pytest
import yaml

from deckbook import build
from deckbook.build import BuildError, apply_features, build_project, kicker, page_name
from deckbook.config import ConfigError, load_project, parse_project
from deckbook.render import Page
from deckbook.snippets import SnippetError

from conftest import add_lists


#
# PUBLIC
#
def test_builds_every_edition_and_the_home_page(make_project: Callable[..., Path]) -> None:
    root = make_project()
    result = build_project(load_project(root))
    site = root / 'site'
    assert [len(e.pages) for e in result.editions] == [4, 2, 1]
    for path in ('index.html', 'slides/index.html', 'slides/01_intro.html', 'paper/02_refs.html',
                 'notes/01_start.html', 'figures/plot.png', 'static/js/deckbook.js',
                 'slides/sections.js'):
        assert (site / path).is_file(), path
    home = (site / 'index.html').read_text()
    assert '<a href="slides/index.html"><p class="kind">Presentation</p><b>Presentation</b>' in home
    assert 'A book that is not in the group.' in home
    assert 'test-talk' in (site / 'slides/01_intro.html').read_text()
    assert 'slides: 4 pages' in result.summary().replace(' (slides)', '')


def test_site_has_nojekyll(make_project: Callable[..., Path], tmp_path: Path) -> None:
    root = make_project()
    build_project(load_project(root), tmp_path / 'out')
    assert (tmp_path / 'out/.nojekyll').read_text() == ''


def test_page_fields(make_project: Callable[..., Path]) -> None:
    root = make_project()
    build_project(load_project(root))
    page = (root / 'site/slides/01_intro.html').read_text()
    assert '<title>1. Intro — The Talk</title>' in page
    assert 'data-page="slides/01_intro" data-file="01_intro.html"' in page
    assert 'data-root="../" data-store="test-talk" data-edition="slides" data-zoom="on"' in page
    assert 'class="layout-slides edition-slides search-closed"' in page
    assert '../static/css/slides.css' in page and 'paper.css' not in page
    assert '<span class="kicker">[1] Intro</span>' in page
    assert 'src="../figures/plot.png"' in page
    assert '{{' not in page and '<!--if:' not in page
    assert 'href="../index.html" title="Home"' in page
    assert '<a class="prev" href="index.html">← Title</a>' in page


def test_edition_switch_links_matching_pages(make_project: Callable[..., Path]) -> None:
    root = make_project()
    build_project(load_project(root))
    site = root / 'site'
    slides = (site / 'slides/01_intro.html').read_text()
    assert ('<nav class="view-switch" aria-label="Edition"><a href="01_intro.html" '
            'class="current" aria-current="page" data-edition="slides">Presentation</a>'
            '<a href="../paper/01_intro.html" data-edition="paper">Paper</a></nav>') in slides
    assert 'href="../paper/index.html"' in (site / 'slides/02_more.html').read_text()
    assert 'href="../slides/01_intro.html"' in (site / 'paper/01_intro.html').read_text()
    assert 'view-switch' not in (site / 'notes/01_start.html').read_text()


def test_features_remove_parts_of_the_page(make_project: Callable[..., Path]) -> None:
    root = make_project()
    build_project(load_project(root))
    notes_page = (root / 'site/notes/01_start.html').read_text()
    assert 'id="notes-panel"' in notes_page and 'id="settings"' in notes_page
    assert 'id="print-page"' not in notes_page
    config = (root / 'deckbook.yaml').read_text().replace(
        'figure_zoom: true', 'figure_zoom: true\n  notes: false\n  comments: false\n'
        '  toc: false\n  settings: false\n  shortcuts: false\n  text_size: false\n  print: true')
    (root / 'deckbook.yaml').write_text(config)
    build_project(load_project(root))
    page = (root / 'site/notes/01_start.html').read_text()
    for gone in ('id="notes-panel"', 'id="comments-panel"', 'id="sidebar"', 'id="settings"',
                 'id="shortcuts"', 'data-text-size', 'notes.js', 'settings.js', 'add-comment'):
        assert gone not in page, gone
    assert 'id="print-page"' in page and 'annotate.js' in page


def test_book_layout_titles_and_sections(tmp_path: Path) -> None:
    content = tmp_path / 'content'
    content.mkdir()
    (content / '01_one.md').write_text('# One\n\n## First\n\n$$\nx \\tag{1.1}\n$$\n')
    (content / 'A_app.md').write_text('# App\n')
    nb = tmp_path / 'nb'
    nb.mkdir()
    (nb / '01_one.ipynb').write_text('{}')
    (nb / '01_one_extra.ipynb').write_text('{}')
    (nb / '01_onex.ipynb').write_text('{}')
    project = parse_project({'title': 'Book', 'editions': [
        {'id': 'b', 'source': '.', 'intro': 'Hello *there*.', 'notebooks': 'nb',
         'pages': ['01_one.md'], 'appendix': {'path': 'A_app.md'}}]}, tmp_path)
    build_project(project)
    site = tmp_path / 'site'
    one = (site / '01_one.html').read_text()
    assert '<span class="kicker">Chapter 1</span>' in one
    assert 'Companion notebooks: <code>nb/01_one.ipynb</code> <code>nb/01_one_extra.ipynb</code>' \
        in one and '01_onex' not in one
    app = (site / 'A_app.html').read_text()
    assert '<title>App. A. App — Book</title>' in app and 'Appendix A' in app
    index = (site / 'index.html').read_text()
    assert '<p>Hello <em>there</em>.</p>' in index and '<h2>Appendices</h2>' in index
    assert 'title="Back to the title page"' not in index  # home button is off by default
    sections = (site / 'sections.js').read_text()
    assert sections.startswith('window.BOOK_SECTIONS = ')
    data = json.loads(sections[len('window.BOOK_SECTIONS = '):-2])
    assert data['order'] == ['1', '1.1', 'A'] and 'eq1.1' in data['items']


def test_pdf_and_css(tmp_path: Path) -> None:
    (tmp_path / 'content').mkdir()
    (tmp_path / 'content/01_a.md').write_text('# A\n')
    (tmp_path / 'theme.css').write_text('.x {}')
    (tmp_path / 'out.pdf').write_bytes(b'%PDF')
    project = parse_project({'title': 'T', 'css': ['theme.css'], 'editions': [
        {'id': 'p', 'source': '.', 'layout': 'paper', 'pdf': 'out.pdf', 'pdf_name': 'x.pdf',
         'pages': ['01_a.md']}]},
        tmp_path)
    build_project(project)
    page = (tmp_path / 'site/01_a.html').read_text()
    assert 'href="out.pdf" download="x.pdf"' in page
    assert 'static/project/theme.css' in page and 'static/css/paper.css' in page
    assert (tmp_path / 'site/out.pdf').is_file()
    assert (tmp_path / 'site/static/project/theme.css').is_file()


def test_missing_pdf_is_a_warning(tmp_path: Path) -> None:
    (tmp_path / 'content').mkdir()
    (tmp_path / 'content/01_a.md').write_text('# A\n')
    project = parse_project({'title': 'T', 'editions': [{'id': 'p', 'source': '.',
                                                          'pdf': 'gone.pdf',
                                                          'pages': ['01_a.md']}]}, tmp_path)
    result = build_project(project)
    assert 'pdf not found' in result.warnings[0]
    assert 'download-pdf' not in (tmp_path / 'site/01_a.html').read_text()


@pytest.mark.parametrize('pages, message', [
    ({'01_a.md': '# A\n\n[x](02_b.html)\n'}, "e/01_a: link to missing page '02_b.html'"),
    ({'01_a.md': '# A\n\n[x](#nope)\n'}, "e/01_a: link to missing anchor '#nope'"),
    ({'01_a.md': '# A\n\n![x](figures/none.png)\n'}, "missing image 'figures/none.png'"),
    ({'index.md': '# I\n'}, 'no pages listed'),
])
def test_problems_stop_the_build(tmp_path: Path, pages: dict[str, str], message: str) -> None:
    for name, text in pages.items():
        (tmp_path / 'content' / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / 'content' / name).write_text(text)
    listed = [name for name in pages if name != 'index.md']
    project = parse_project({'title': 'T', 'editions': [{'id': 'e', 'source': '.',
                                                         'pages': listed or None}]}, tmp_path)
    with pytest.raises(BuildError, match=message.replace('(', r'\(').replace(')', r'\)')):
        build_project(project)
    assert not (tmp_path / 'site').exists()


def test_links_into_other_editions_are_not_checked(tmp_path: Path) -> None:
    (tmp_path / 'content/a').mkdir(parents=True)
    (tmp_path / 'content/b').mkdir()
    (tmp_path / 'content/a/01_x.md').write_text('# X\n\n[b](b/01_y.html)\n')
    (tmp_path / 'content/b/01_y.md').write_text('# Y\n\n[a](../01_x.html)\n')
    project = parse_project({'title': 'T', 'editions': [
        {'id': 'a', 'path': '', 'pages': ['01_x.md']}, {'id': 'b', 'pages': ['01_y.md']}]},
        tmp_path)
    assert len(build_project(project).editions) == 2


def test_missing_snippet_stops_the_build(tmp_path: Path) -> None:
    (tmp_path / 'content').mkdir()
    (tmp_path / 'content/01_a.md').write_text('# A\n[[include: shared/x.md]]\n')
    project = parse_project({'title': 'T', 'editions': [{'id': 'e', 'source': '.',
                                                         'pages': ['01_a.md']}]}, tmp_path)
    with pytest.raises(SnippetError, match='01_a.md:2'):
        build_project(project)


def test_refuses_to_build_into_the_content(tmp_path: Path) -> None:
    (tmp_path / 'content').mkdir()
    (tmp_path / 'content/01_a.md').write_text('# A\n')
    project = parse_project({'title': 'T', 'site': 'content/site',
                             'editions': [{'id': 'e', 'source': '.', 'pages': ['01_a.md']}]},
                            tmp_path)
    with pytest.raises(BuildError, match='refusing'):
        build_project(project)


def test_apply_features() -> None:
    template = 'a<!--if:x-->X<!--if:y-->Y<!--endif:y--><!--endif:x-->b<!--if:z-->Z<!--endif:z-->'
    assert apply_features(template, {'x': True, 'y': False}) == 'aXb'
    assert apply_features(template, {'x': True, 'y': True, 'z': True}) == 'aXYbZ'


def test_names_and_kickers() -> None:
    project = parse_project({'title': 'T', 'editions': [{'id': 'b'}, {'id': 's', 'layout':
                                                                      'slides'}]}, Path('/x'))
    book, slides = project.editions
    chapter = Page('03_x', '3', 'Three', Path('a'))
    appendix = Page('B_y', 'B', 'Bee', Path('b'), in_appendix=True)
    unnumbered = Page('09_z', '9', 'Refs', Path('c'), numbered=False)
    assert page_name(chapter, book) == '3. Three' and page_name(appendix, book) == 'App. B. Bee'
    assert page_name(unnumbered, book) == 'Refs' and page_name(appendix, slides) == 'B. Bee'
    assert kicker(chapter, book) == 'Chapter 3' and kicker(appendix, book) == 'Appendix B'
    assert kicker(chapter, slides) == '[3] Three' and kicker(unnumbered, slides) == 'Refs'


def test_switch_targets() -> None:
    mine = [Page('01_a', '1', 'A', Path('a'), matches=['01_x', '02_y']),
            Page('02_b', '2', 'B', Path('b')), Page('03_c', '3', 'C', Path('c'))]
    theirs = [Page('02_y', '2', 'Y', Path('y')), Page('05_z', '5', 'Z', Path('z'),
                                                     matches=['02_b'])]
    assert build.switch_targets(mine, theirs) == {'index': 'index', '01_a': '02_y',
                                                  '02_b': '05_z', '03_c': 'index'}


def make_pdf(path: Path, pages: int = 3, title: str = 'A Synthetic Paper') -> Path:
    """A small PDF with text on every page (written with PyMuPDF)."""
    pymupdf = pytest.importorskip('pymupdf')
    document = pymupdf.open()
    for n in range(1, pages + 1):
        document.new_page().insert_text((72, 72), f'Page {n} says something about soil.')
    document.set_metadata({'title': title})
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)
    return path


def test_pdf_edition_build(tmp_path: Path) -> None:
    (tmp_path / 'content/book').mkdir(parents=True)
    (tmp_path / 'content/book/01_a.md').write_text('# A\n')
    make_pdf(tmp_path / 'content/papers/smith 2020.pdf')
    project = parse_project({'title': 'T', 'features': {'print': True}, 'editions': [
        {'id': 'book', 'source': 'book', 'path': '', 'pages': ['01_a.md']},
        {'id': 'reading', 'layout': 'pdf', 'source': 'papers/smith 2020.pdf',
         'notes_file': 'smith-notes.md'}]}, tmp_path)
    result = build_project(project)
    assert 'reading (pdf): 3 PDF pages' in result.summary()
    site = tmp_path / 'site'
    page = (site / 'reading/index.html').read_text()
    assert '<title>A Synthetic Paper' in page
    assert 'data-comments="reading/smith-2020"' in page and 'class="layout-pdf' in page
    assert 'static/js/pdfview.mjs' in page and 'static/vendor/pdfjs/pdf_viewer.css' in page
    assert 'id="pdf-container"' in page and 'data-src="smith 2020.pdf"' in page
    assert 'id="pdf-outline"' in page and 'id="pdf-page-list"' in page
    assert 'id="pdf-export"' in page and 'id="pdf-page-comment"' in page
    assert 'id="pdf-width"' in page and '<option value="1" selected>100% (fit)</option>' in page
    assert 'id="download-pdf"' in page and 'id="print-page"' not in page
    assert (site / 'reading/smith 2020.pdf').read_bytes() == \
        (tmp_path / 'content/papers/smith 2020.pdf').read_bytes()
    sections = (site / 'reading/sections.js').read_text()
    index = json.loads(sections.removeprefix('window.BOOK_SECTIONS = ').rstrip().rstrip(';'))
    assert list(index['items']) == ['p1', 'p2', 'p3']
    assert index['items']['p2'] == {'page': 'index.html', 'anchor': 'page=2', 'title': 'p. 2',
                                    'kind': 'page'}
    for name in ('pdfjs/pdf.min.mjs', 'pdfjs/pdf.worker.min.mjs', 'pdfjs/pdf_viewer.mjs',
                 'pdfjs/LICENSE', 'pdfjs/cmaps', 'pdfjs/standard_fonts', 'pdf-lib/pdf-lib.min.js',
                 'pdf-lib/LICENSE.md'):
        assert (site / 'static/vendor' / name).exists(), name
    book = (site / '01_a.html').read_text()
    assert 'data-pdfs="{&quot;reading&quot;: &quot;reading/&quot;}"' in book
    assert 'id="print-page"' in book
    assert 'data-notes-file="smith-notes.md"' in page and 'data-notes-file=""' in book
    assert not (site / 'reading/search-index.js').exists() and 'id="find-input"' not in page
    assert 'data-search-panel="off"' in page and (site / 'search-index.js').is_file()


def test_pdf_edition_title_and_errors(tmp_path: Path) -> None:
    (tmp_path / 'content').mkdir()
    make_pdf(tmp_path / 'content/x.pdf', pages=1, title='')
    project = parse_project({'title': 'T', 'editions': [
        {'id': 'r', 'layout': 'pdf', 'source': 'x.pdf'}]}, tmp_path)
    build_project(project)
    assert '<title>x' in (tmp_path / 'site/index.html').read_text()
    project = parse_project({'title': 'T', 'editions': [
        {'id': 'r', 'layout': 'pdf', 'source': 'gone.pdf', 'title': 'Named'}]}, tmp_path)
    with pytest.raises(BuildError, match='r: PDF not found'):
        build_project(project)


def test_pdf_vendors_only_with_a_pdf_edition(make_project: Callable[..., Path]) -> None:
    root = make_project()
    build_project(load_project(root))
    vendor = root / 'site/static/vendor'
    assert (vendor / 'katex').is_dir()
    assert not (vendor / 'pdfjs').exists() and not (vendor / 'pdf-lib').exists()
    assert 'data-pdfs="{}"' in (root / 'site/slides/01_intro.html').read_text()


def test_pdf_page_id() -> None:
    assert build.pdf_page_id(Path('a/Smith et al. (2020).pdf')) == 'Smith-et-al-2020'
    assert build.pdf_page_id(Path('x/....pdf')) == 'pdf'


def switcher_project(tmp_path: Path, switcher: object) -> Path:
    root = tmp_path / 'sw'
    for folder in ('docs', 'book', 'talk', 'paper'):
        (root / 'content' / folder).mkdir(parents=True, exist_ok=True)
        (root / 'content' / folder / '01_a.md').write_text(f'# {folder} A\n')
    (root / 'content/paper/02_b.md').write_text('# Paper B\n<!-- match: 01_a -->\n')
    (root / 'deckbook.yaml').write_text(yaml.safe_dump({
        'title': 'S', 'switcher': switcher, 'editions': [
            {'id': 'docs', 'path': '', 'label': 'Documentation'},
            {'id': 'book', 'label': 'A book'},
            {'id': 'talk', 'label': 'Talk', 'layout': 'slides', 'group': 'pres'},
            {'id': 'paper', 'label': 'Paper', 'layout': 'paper', 'group': 'pres'}]},
        sort_keys=False))
    add_lists(root)
    return root


def test_switcher_config(tmp_path: Path) -> None:
    def entries(value: object) -> list[tuple[str, tuple[str, ...], str]]:
        project = load_project(switcher_project(tmp_path, value))
        return [(e.label, e.editions, e.group) for e in project.switcher]
    assert entries(None) == []
    assert entries('auto') == [('Documentation', ('docs',), ''), ('A book', ('book',), ''),
                               ('Talk', ('talk', 'paper'), 'pres')]
    assert entries(['docs', {'edition': 'book', 'label': 'Book'},
                    {'group': 'pres', 'label': 'Presentation'}]) == [
        ('Documentation', ('docs',), ''), ('Book', ('book',), ''),
        ('Presentation', ('talk', 'paper'), 'pres')]
    assert entries(['pres', 'book']) == [
        ('Talk', ('talk', 'paper'), 'pres'), ('A book', ('book',), '')]
    for bad, message in ((['nope'], 'no edition or group'), (['pres', 'talk'], 'already'),
                         ([{'edition': 'docs', 'group': 'pres'}], 'either'),
                         ([{'edition': 'docs', 'colour': 'red'}], 'colour'), ('all', 'list')):
        with pytest.raises(ConfigError, match=message):
            entries(bad)


def test_switcher_renders(tmp_path: Path) -> None:
    root = switcher_project(tmp_path, ['docs', 'book', {'group': 'pres', 'label': 'Pres'}])
    build_project(load_project(root))
    site = root / 'site'
    docs = (site / '01_a.html').read_text()
    assert '<a href="index.html" class="current" aria-current="true" data-editions="docs">' \
           'Documentation</a>' in docs
    assert '<a href="book/index.html" data-editions="book">A book</a>' in docs
    assert '<a href="talk/index.html" data-editions="talk paper">Pres</a>' in docs
    assert '<option value="book/index.html">A book</option>' in docs
    assert 'view-switch' not in docs  # not in a group
    paper = (site / 'paper/02_b.html').read_text()
    assert '<a href="../paper/index.html" class="current" aria-current="true"' in paper
    assert '<a href="../index.html" data-editions="docs">' in paper
    assert 'class="view-switch"' in paper and 'href="../talk/01_a.html"' in paper
    for page in (site / 'book/index.html', site / 'talk/01_a.html'):
        for href in re.findall(r'<a href="([^"]+)"[^>]*data-editions', page.read_text()):
            assert (page.parent / href).resolve().is_file(), (page, href)
    root = switcher_project(tmp_path / 'b', ['book', 'pres'])
    build_project(load_project(root))
    assert 'project-switch' not in (root / 'site/01_a.html').read_text()  # docs not listed
    assert 'project-switch' in (root / 'site/book/01_a.html').read_text()


def test_listed_pages_parts_and_unlisted_warning(tmp_path: Path) -> None:
    content = tmp_path / 'content'
    for name, text in {
            'gp.md': '# GP\n', 'internal/gp.md': '# GP preview\n', 'intro.md': '# Intro\n',
            'stray.md': '# Stray\n', 'a_front.md': '# Front\n\n{{appendix}}\n',
            'a_one.md': '# One\n\n![P.](figures/p.png){#fig:p}\n*Cap.*\n\nSee @fig:q.\n',
            'b_one.md': '# B one\n\n![Q.](figures/q.png){#fig:q}\n*Cap.*\n',
            'figures/p.png': '', 'figures/q.png': ''}.items():
        (content / name).parent.mkdir(parents=True, exist_ok=True)
        (content / name).write_text(text)
    project = parse_project({'title': 'T', 'editions': [{
        'id': 'p', 'source': '.', 'layout': 'paper',
        'pages': ['internal/gp.md', 'intro.md'],
        'appendix': [{'path': 'a_front.md', 'pages': ['a_one.md']},
                     {'title': 'More', 'pages': ['b_one.md']}]}]}, tmp_path)
    result = build_project(project)
    # gp.md is in the folder but not listed; internal/gp.md is listed from a subfolder
    assert [w.split(':')[1].split()[0] for w in result.warnings] == ['gp.md', 'stray.md']
    site = tmp_path / 'site'
    assert 'GP preview' in (site / 'gp.html').read_text() and not (site / 'stray.html').exists()
    intro = (site / 'intro.html').read_text()
    assert '<li class="toc-part"><span class="toc-num">B</span> More</li>' in intro
    one = (site / 'a_one.html').read_text()
    assert 'Fig. A.1.' in one and '>Fig. B.1</a>' in one
    front = (site / 'a_front.html').read_text()
    assert '<tr data-href="a_one.html">' in front and 'b_one.html">' not in front.split(
        'class="overview')[1].split('</table>')[0]


def test_asset_urls_carry_content_hashes(make_project: Callable[..., Path]) -> None:
    root = make_project()
    build_project(load_project(root))
    page = (root / 'site/slides/01_intro.html').read_text()
    js = re.search(r'src="\.\./static/js/deckbook\.js\?v=(\w+)"', page)[1]
    sections = re.search(r'src="sections\.js\?v=(\w+)"', page)[1]
    assert js == hashlib.sha256((root / 'site/static/js/deckbook.js').read_bytes()).hexdigest()[:10]
    assert 'href="../static/vendor/katex/katex.min.css?v=' in page
    (root / 'content/slides/02_more.md').write_text('# More, renamed\n')
    build_project(load_project(root))
    page = (root / 'site/slides/01_intro.html').read_text()
    assert f'deckbook.js?v={js}"' in page and f'sections.js?v={sections}"' not in page
