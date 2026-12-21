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
from deckbook.render import Heading, Page


#
# PUBLIC
#
def page(stem: str, label: str, title: str = 'T', body: str = '',
         headings: list[Heading] | None = None) -> Page:
    return Page(stem, label, title, Path(f'{stem}.md'), body_html=body, headings=headings or [])


def test_discover_pages_orders_sections_then_appendix(tmp_path: Path) -> None:
    for name in ('B_more', 'A4_3_results', '02_two', '00_zero', 'A_first', 'notes', 'index'):
        (tmp_path / f'{name}.md').write_text(f'# {name}\n<!-- match: x.md, y -->\n')
    (tmp_path / '10_ten.md').write_text('# Ten\n<!-- unnumbered -->\n<!-- result: R -->\n')
    pages = render.discover_pages(tmp_path, tmp_path)
    assert [p.label for p in pages] == ['0', '2', '10', 'A', 'A.4.3', 'B']
    assert pages[0].matches == ['x', 'y']
    ten = pages[2]
    assert not ten.numbered and ten.shown_label == '' and ten.result == 'R'
    assert [p.top_level for p in pages] == [True, True, True, True, False, True]


def test_markers_in_code_are_not_read(tmp_path: Path) -> None:
    (tmp_path / '01_a.md').write_text('# A\n\nWrite `<!-- unnumbered -->` or\n\n```\n'
                                      '<!-- match: 02_x -->\n<!-- result: no -->\n```\n')
    page = render.discover_pages(tmp_path, tmp_path)[0]
    assert page.numbered and page.matches == [] and page.result == ''
    assert render.without_code('a `x` b\n~~~\ny\n~~~\nc') == 'a  b\n\nc'


def test_discover_pages_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        render.discover_pages(tmp_path / 'missing', tmp_path)
    (tmp_path / '01_a.md').write_text('no title\n')
    with pytest.raises(ValueError, match='no "# title"'):
        render.discover_pages(tmp_path, tmp_path)
    (tmp_path / '01_a.md').write_text('# A\n')
    (tmp_path / '1_b.md').write_text('# B\n')
    (tmp_path / '01_b.md').write_text('# B\n')
    with pytest.raises(ValueError, match='share a number'):
        render.discover_pages(tmp_path, tmp_path)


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
             Page('A_x', 'A', 'X', Path('b'), text='# X\n\n{{appendix}}\n'),
             Page('A1_y', 'A.1', 'Y', Path('c'), text='# Y\n')]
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
             page('A_c', 'A', 'C')]
    index = render.sections_index(pages)
    assert index['order'] == ['1', '1.1', '1.2', '2', '2.4', 'A']
    assert index['items']['1.2'] == {'page': '01_a.html', 'anchor': 'second', 'title': 'Second',
                                     'kind': 'section'}
    assert index['items']['2.4']['title'] == 'Written'
    assert index['items']['eq1.1']['kind'] == 'equation'
    assert index['items']['A']['kind'] == 'appendix'
