"""
Test Render

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path

import pytest

from deckbook import render
from deckbook.config import PageSpec, PartSpec
from deckbook.render import Heading, Page


#
# PUBLIC
#
def page(stem: str, label: str, title: str = 'T', body: str = '',
         headings: list[Heading] | None = None) -> Page:
    return Page(stem, label, title, Path(f'{stem}.md'), body_html=body, headings=headings or [])


def write(folder: Path, names: str, extra: str = '') -> None:
    for name in names.split():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'# {path.stem}\n{extra}')


def test_list_pages_labels_by_position(tmp_path: Path) -> None:
    write(tmp_path, 'intro.md old/gp.md refs.md x.md front.md y.md z.md w.md')
    (tmp_path / 'refs.md').write_text('# Refs\n<!-- unnumbered -->\n<!-- result: R -->\n')
    (tmp_path / 'intro.md').write_text('# Intro\n<!-- match: x.md, y -->\n')
    pages = render.list_pages(
        tmp_path, tmp_path,
        [PageSpec('old/gp.md'), PageSpec('intro.md'), PageSpec('refs.md'), PageSpec('x.md', '7')],
        [PartSpec('front.md', pages=(PageSpec('y.md'), PageSpec('z.md', 'A.4.3'),
                                     PageSpec('w.md')))])
    assert [(p.stem, p.label) for p in pages] == [
        ('gp', '1'), ('intro', '2'), ('refs', ''), ('x', '7'), ('front', 'A'), ('y', 'A.1'),
        ('z', 'A.4.3'), ('w', 'A.3')]
    assert pages[0].source == tmp_path / 'old/gp.md' and pages[1].matches == ['x', 'y']
    assert not pages[2].numbered and pages[2].result == 'R'
    assert [(p.top, p.part, p.divider) for p in pages[4:6]] == [(True, 'A', True),
                                                                (False, 'A', False)]


def test_list_pages_parts(tmp_path: Path) -> None:
    write(tmp_path, 'a.md b.md c.md d.md e.md')
    pages = render.list_pages(tmp_path, tmp_path, [PageSpec('a.md')], [
        PartSpec('b.md'), PartSpec(pages=(PageSpec('c.md'), PageSpec('d.md', 'B.9'))),
        PartSpec(label='Z', pages=(PageSpec('e.md'),))])
    assert [p.label for p in pages] == ['1', 'A', 'B.1', 'B.9', 'Z.1']
    assert not pages[1].divider and pages[1].in_appendix and not pages[0].in_appendix
    assert pages[2].part_heading == ('B', '') and pages[3].part_heading == ('', '')
    assert render.unlisted_files(tmp_path, pages) == []
    write(tmp_path, 'stray.md index.md sub/skip.md')
    assert render.unlisted_files(tmp_path, pages) == ['stray.md']


def test_list_pages_from_the_content_root(tmp_path: Path) -> None:
    content = tmp_path / 'content'
    write(content, 'talk/intro.md talk/stray.md shared/gp.md')
    pages = render.list_pages(content / 'talk', content,
                              [PageSpec('intro.md'), PageSpec('/shared/gp.md')])
    assert [(p.stem, p.label, p.source) for p in pages] == [
        ('intro', '1', content / 'talk/intro.md'), ('gp', '2', content / 'shared/gp.md')]
    assert render.unlisted_files(content / 'talk', pages) == ['stray.md']
    with pytest.raises(FileNotFoundError, match='content/shared/nope.md'):
        render.list_pages(content / 'talk', content, [PageSpec('/shared/nope.md')])


def test_list_pages_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        render.list_pages(tmp_path / 'missing', tmp_path, [PageSpec('a.md')])
    with pytest.raises(FileNotFoundError, match='not found'):
        render.list_pages(tmp_path, tmp_path, [PageSpec('a.md')])
    (tmp_path / 'a.md').write_text('no title\n')
    with pytest.raises(ValueError, match='no "# title"'):
        render.list_pages(tmp_path, tmp_path, [PageSpec('a.md')])
    write(tmp_path, 'a.md b.md sub/a.md sub/index.md bad.name.md')
    with pytest.raises(ValueError, match='same address'):
        render.list_pages(tmp_path, tmp_path, [PageSpec('a.md'), PageSpec('sub/a.md')])
    with pytest.raises(ValueError, match='same address'):
        render.list_pages(tmp_path, tmp_path, [PageSpec('sub/index.md')])
    with pytest.raises(ValueError, match='share a label'):
        render.list_pages(tmp_path, tmp_path, [PageSpec('a.md'), PageSpec('b.md', '1')])
    with pytest.raises(ValueError, match='letters, digits'):
        render.list_pages(tmp_path, tmp_path, [PageSpec('bad.name.md')])


def test_markers_in_code_are_not_read(tmp_path: Path) -> None:
    (tmp_path / '01_a.md').write_text('# A\n\nWrite `<!-- unnumbered -->` or\n\n```\n'
                                      '<!-- match: 02_x -->\n<!-- result: no -->\n```\n')
    page = render.list_pages(tmp_path, tmp_path, [PageSpec('01_a.md')])[0]
    assert page.numbered and page.matches == [] and page.result == ''
    assert render.without_code('a `x` b\n~~~\ny\n~~~\nc') == 'a  b\n\nc'


def test_title_slug_and_title_html() -> None:
    assert render.title_of('text\n# The title {#sec:x}\n# Other') == 'The title'
    assert render.slugify('2.3 Results & More') == '2-3-results-more'
    assert render.title_html('Fit $x<1$ & go') == \
        'Fit <span class="math math-inline">x&lt;1</span> &amp; go'


def test_markdown_boxes_columns_math_and_anchors() -> None:
    md = render.make_markdown('slides')
    out, headings = render.render_markdown(
        '## A heading\n\n::: key\nText\n:::\n\n::: aside My $x$ title\nMore\n:::\n\n'
        '::::: cols 3 2\n:::: col fill\nleft\n::::\n:::: col\nright\n::::\n:::::\n\n'
        '$$\ny = x \\tag{2.3}\n$$\n\nInline $a<b$.\n', md)
    assert '<h2 id="a-heading">' in out
    assert '<div class="box box-key"><div class="box-title">Key result</div>' in out
    assert 'box-title">My <span class="math math-inline">x</span> title' in out
    assert 'style="grid-template-columns: minmax(0, 3fr) minmax(0, 2fr)"' in out
    assert '<div class="col col-fill">' in out
    assert '<div class="math math-display" id="eq2.3">' in out
    assert '<span class="math math-inline">a&lt;b</span>' in out
    assert headings == [Heading(2, 'a-heading', 'A heading')]


def test_custom_boxes() -> None:
    md = render.make_markdown('book', {'tip': 'Tip'})
    assert 'box box-tip' in render.render_markdown('::: tip\nx\n:::\n', md)[0]


def test_paper_layout_numbers_and_flows() -> None:
    pages = [Page('01_intro', '1', 'Intro', Path('a'), text=(
        '# Intro\n\n## Background {#sec:bg}\n\n![Alt](figures/p.png){#fig:p}\n*Caption.*\n\n'
        'See @fig:p, @tab:t and @sec:bg.\n\nTable: Numbers. {#tab:t}\n\n| a |\n|---|\n| 1 |\n\n'
        '::: key\nA takeaway.\n:::\n\n::::: cols\n:::: col\nx\n::::\n:::::\n'))]
    md = render.make_markdown('paper', root='../', assets=('figures',))
    index_html, problems = render.render_pages(pages, '', md, 'paper', 'paper')
    out = pages[0].body_html
    assert problems == [] and index_html == ''
    assert '<h1><span class="sec-num">1</span> Intro</h1>' in out
    assert '<span class="sec-num">1.1</span> Background' in out
    assert '<figure class="paper-figure" id="fig-p"><img src="../figures/p.png"' in out
    assert '<span class="fig-num">Fig. 1.</span> Caption.</figcaption>' in out
    assert '<p class="table-caption" id="tab-t"><span class="tab-num">Table 1.</span>' in out
    assert '<strong class="runin">Takeaways.</strong> A takeaway.' in out
    assert '<div class="flow">' in out and 'class="cols"' not in out
    assert ('See <a href="01_intro.html#fig-p">Fig. 1</a>, <a href="01_intro.html#tab-t">Table 1'
            '</a> and <a href="01_intro.html#background">Section 1.1</a>.') in out
    assert pages[0].headings[0].text == '1.1 Background'


def test_paper_problems_are_reported() -> None:
    pages = [Page('01_a', '1', 'A', Path('a'), text='# A\n\nSee @fig:nope.\n')]
    _, problems = render.render_pages(pages, '', render.make_markdown('paper'), 'paper', 'pp')
    assert problems == ["pp/01_a: reference to unknown label 'fig:nope'"]


def test_asset_paths_get_the_root_below_the_site_root() -> None:
    md = render.make_markdown('book', root='../', assets=('figures',))
    out, _ = render.render_markdown(
        '![x](figures/a.png) [f](figures/b.pdf) [p](02_x.html) [w](https://x.org) '
        '<img src="figures/c.png">\n', md)
    assert 'src="../figures/a.png"' in out and 'href="../figures/b.pdf"' in out
    assert 'href="02_x.html"' in out and 'href="https://x.org"' in out
    assert '<img src="../figures/c.png">' in out


def test_overview_and_appendix_tables() -> None:
    pages = [Page('01_a', '1', 'A', Path('a'), text='# A\n<!-- result: R1 -->\n', result='R1'),
             Page('A_x', 'A', 'X', Path('b'), text='# X\n\n{{appendix}}\n', in_appendix=True,
                  part='A', divider=True),
             Page('A1_y', 'A.1', 'Y', Path('c'), text='# Y\n', in_appendix=True, top=False,
                  part='A')]
    md = render.make_markdown('slides')
    index_html, _ = render.render_pages(pages, '# Deck\n\n{{overview}}\n', md, 'slides')
    assert '<tr data-href="01_a.html"><td class="num">1</td>' in index_html
    assert 'A1_y.html' not in index_html and '<td>R1</td>' in index_html
    assert '<tr data-href="A1_y.html">' in pages[1].body_html


def test_sections_index_numbers_h2_when_not_written() -> None:
    pages = [page('01_a', '1', 'A', '<div class="math math-display" id="eq1.1">x</div>',
                  [Heading(2, 'first', 'First'), Heading(3, 'sub', 'Sub'),
                   Heading(2, 'second', 'Second')]),
             page('02_b', '2', 'B', '', [Heading(2, 'x', '2.4 Written'), Heading(2, 'y', 'Other')]),
             page('A_c', 'A', 'C'), page('refs', '', 'Refs')]
    pages[-2].in_appendix = True
    index = render.sections_index(pages)
    assert index['order'] == ['1', '1.1', '1.2', '2', '2.4', 'A', 'page:refs']
    assert index['items']['1.2'] == {'page': '01_a.html', 'anchor': 'second', 'title': 'Second',
                                     'kind': 'section'}
    assert index['items']['2.4']['title'] == 'Written'
    assert index['items']['eq1.1']['kind'] == 'equation'
    assert index['items']['A']['kind'] == 'appendix'
