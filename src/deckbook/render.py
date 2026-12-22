"""
Render

Markdown to HTML for one edition: reading its pages, parsing them with the edition's layout, and
the indexes the reader's scripts use.

Pages are the files the edition's ``pages`` and ``appendix`` list (paths relative to its folder;
see :func:`list_pages` for the labels). In an edition's folder:

- ``index.md`` (optional): the title page. A line ``{{overview}}`` becomes a linked table of the
  top-level pages, with each page's ``<!-- result: ... -->`` text in a second column.
- A file's name is its page's address (``results.md`` is ``results.html``).
- An appendix part's front page's ``{{appendix}}`` line becomes a linked table of the part's
  subsections.
- A page with an ``<!-- unnumbered -->`` line shows no number (references, declarations).
- ``<!-- match: stem, other_stem -->`` (or ``<!-- slides: ... -->``) names the pages of the
  other editions in its group that this page corresponds to (the edition switch).

Each page's title is its first ``#`` heading. Shared snippets (``[[include: shared/x.md]]``) are
expanded first (:mod:`deckbook.snippets`).

Markdown: CommonMark with tables, footnotes, ``$``/``$$`` math (KaTeX in the browser; a
``\\tag{2.3}`` gives the equation the id ``eq2.3``), heading anchors, boxes and columns::

    ::: key Takeaways          (a box: note, key, aside, warning, method, … or your own)
    ...
    :::

    ::::: cols 3 2             (a row of columns, 3fr and 2fr; no numbers: equal widths)
    :::: col                   (:::: col fill: an image fills it; :::: col eqleft)
    ...
    ::::
    :::::

The ``paper`` layout sets the same markdown as a journal article: columns flow into one, boxes
become prose with a run-in heading, and subsections, figures and tables are numbered, with
``@fig:x`` / ``@tab:x`` / ``@sec:x`` references (:mod:`deckbook.numbering`).

License: BSD 3-Clause
"""
#
# IMPORTS
#
import html
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from markdown_it import MarkdownIt
from markdown_it.rules_core import StateCore
from markdown_it.token import Token
from mdit_py_plugins.anchors import anchors_plugin
from mdit_py_plugins.container import container_plugin
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.footnote import footnote_plugin

from deckbook import numbering
from deckbook.config import DEFAULT_BOXES, Edition, PageSpec, PartSpec, Project
from deckbook.numbering import NumberedPage, PageSource
from deckbook.snippets import read_markdown


#
# CONSTANTS
#
STEM_RE: re.Pattern[str] = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
MAX_PARTS: int = 26
INDEX_STEM: str = 'index'
TITLE_MATH_RE: re.Pattern[str] = re.compile(r'\$([^$]+)\$')
RESULT_RE: re.Pattern[str] = re.compile(r'<!--\s*result:\s*(?P<text>.*?)\s*-->', re.S)
UNNUMBERED_RE: re.Pattern[str] = re.compile(r'<!--\s*unnumbered\s*-->')
MATCH_RE: re.Pattern[str] = re.compile(r'<!--\s*(?:match|slides):\s*(?P<stems>.*?)\s*-->', re.S)
EQUATION_TAG_RE: re.Pattern[str] = re.compile(r'\\tag\*?\{\s*([A-Za-z0-9.\-]+)\s*\}')
EQUATION_ID_RE: re.Pattern[str] = re.compile(r'<div class="math math-display" id="(eq[^"]+)"')
NUMBERED_HEADING_RE: re.Pattern[str] = re.compile(
    r'^(?P<num>(?:\d+|[A-Z])(?:\.\d+)+)\s+(?P<title>.*)$')
FENCED_CODE_RE: re.Pattern[str] = re.compile(
    r'^[ \t]*(?P<fence>`{3,}|~{3,}).*?^[ \t]*(?P=fence)[ \t]*$', re.M | re.S)
INLINE_CODE_RE: re.Pattern[str] = re.compile(r'(`+)(?!`).*?(?<!`)\1(?!`)', re.S)
OVERVIEW_MARKER: str = '<p>{{overview}}</p>'
APPENDIX_MARKER: str = '<p>{{appendix}}</p>'
COLS_RE: re.Pattern[str] = re.compile(r'^\d+(\.\d+)?$')
COL_CLASS_RE: re.Pattern[str] = re.compile(r'^[a-z][a-z0-9-]*$')
RUNIN_TITLES: dict[str, str] = {'key': 'Takeaways', 'next': 'Next steps'}
TABLE_CAPTION_PREFIX: str = 'Table:'
EXTERNAL_RE: re.Pattern[str] = re.compile(r'^([a-z][a-z0-9+.-]*:|/|#|\.\./)', re.I)


#
# PUBLIC
#
@dataclass
class Heading:
    """A heading inside a page.

    Attributes:
        level: Heading level (2 or 3).
        anchor: The ``id`` given to the heading element.
        text: The heading's plain text (with its number in the paper layout).
    """
    level: int
    anchor: str
    text: str


@dataclass
class Page:
    """One page of an edition.

    Attributes:
        stem: File stem, also the output file stem and the page's address (``plot_models``).
        label: Its number: ``'4'`` for the fourth main page, ``'B'`` for appendix part B,
            ``'B.2'`` for its second subsection, or the label the config gave (``''``: none).
        title: Text of the page's first ``#`` heading.
        source: Path to the markdown source.
        text: The source with snippets expanded.
        result: The page's key result (markdown), from ``<!-- result: ... -->``.
        matches: Pages of other editions it corresponds to, from ``<!-- match: ... -->``.
        numbered: ``False`` if the page has an ``<!-- unnumbered -->`` line.
        body_html: Rendered article HTML.
        headings: ``##`` / ``###`` headings of the page.
        in_appendix: Whether the page is in the appendix.
        top: Whether it is a main page or an appendix part's front page (not a subsection).
        part: The label of its appendix part (``''`` for main pages).
        divider: Whether it is the front page of a part with subsections (its ``##`` headings
            are not numbered, since the subsections take ``<part>.1``, ``<part>.2``…).
        part_heading: For the first subsection of a part with no front page: the part's label
            and title, shown as a heading in the contents.
    """
    stem: str
    label: str
    title: str
    source: Path
    text: str = ''
    result: str = ''
    matches: list[str] = field(default_factory=list)
    numbered: bool = True
    body_html: str = ''
    headings: list[Heading] = field(default_factory=list)
    in_appendix: bool = False
    top: bool = True
    part: str = ''
    divider: bool = False
    part_heading: tuple[str, str] = ('', '')

    @property
    def shown_label(self) -> str:
        """The number shown for the page: its label, or ``''`` if it is unnumbered."""
        return self.label if self.numbered else ''

    @property
    def filename(self) -> str:
        """Name of the page's output HTML file."""
        return f'{self.stem}.html'

    @property
    def appendix(self) -> bool:
        """Whether the page is in the appendix."""
        return self.in_appendix

    @property
    def top_level(self) -> bool:
        """Whether the page is a main page or an appendix part's front page."""
        return self.top


def edition_pages(project: Project, edition: Edition) -> list[Page]:
    """An edition's pages, read and labelled as its ``pages`` and ``appendix`` list them.

    Args:
        project: The project.
        edition: A ``book``, ``slides`` or ``paper`` edition.

    Returns:
        The pages, in reading order.

    Raises:
        ValueError: If the edition lists no pages, a page has no title, or two pages share an
            address or a label.
        FileNotFoundError: If its folder or a listed file is missing.
    """
    if not edition.listed:
        raise ValueError(no_pages_message(edition))
    return list_pages(project.source_dir(edition), project.content, edition.pages,
                      edition.appendix)


def no_pages_message(edition: Edition) -> str:
    """The error for an edition that lists no pages.

    Args:
        edition: The edition.

    Returns:
        The message, pointing at ``deckbook pages``.
    """
    return (f'{edition.id}: no pages listed: add "pages:" (and "appendix:") to the edition in '
            'the config (`deckbook pages` prints them for the files there now)')


def list_pages(folder: Path, content_dir: Path, pages: Sequence[PageSpec],
               appendix: Sequence[PartSpec] = ()) -> list[Page]:
    """Read an edition's pages, as its config lists them, and label them by position.

    Main pages are numbered 1, 2, 3… in order; appendix parts are lettered A, B, C…, and a
    part's subsections ``<letter>.1``, ``<letter>.2``…. A ``label`` in the config replaces the
    label shown (the pages after it keep their positions); ``label: ''``, or an
    ``<!-- unnumbered -->`` line, hides the number, and such a page takes no number.

    Args:
        folder: The edition's folder; the listed paths are relative to it, or, with a leading
            ``/``, to ``content_dir``.
        content_dir: The content folder (for snippets and ``/`` paths).
        pages: The main pages, in order.
        appendix: The appendix parts, in order.

    Returns:
        Pages in reading order: the main pages, then each part's front page and subsections.

    Raises:
        FileNotFoundError: If ``folder`` or a listed file does not exist.
        ValueError: If a page has no ``#`` title, two pages share an address or a label, a
            file name is not usable as an address, or there are more than 26 parts.
        deckbook.snippets.SnippetError: If a snippet cannot be inserted.
    """
    if not folder.is_dir():
        raise FileNotFoundError(f'content folder not found: {folder}')
    result: list[Page] = []
    count = 0
    for spec in pages:
        page = _read_page(folder, spec.path, content_dir)
        count = _set_label(page, spec.label, count, lambda n: str(n))
        result.append(page)
    letters = 0
    for part in appendix:
        if part.label == '':
            letter = ''
        else:
            letters += 1
            if letters > MAX_PARTS:
                raise ValueError(f'{folder}: more than {MAX_PARTS} appendix parts')
            letter = part.label or chr(ord('A') + letters - 1)
        if part.path:
            page = _read_page(folder, part.path, content_dir)
            page.in_appendix, page.part, page.divider = True, letter, bool(part.pages)
            if page.numbered and letter:
                page.label = letter
            else:
                page.label, page.numbered = '', False
            result.append(page)
        sub = 0
        for i, spec in enumerate(part.pages):
            page = _read_page(folder, spec.path, content_dir)
            page.in_appendix, page.top, page.part = True, False, letter
            sub = _set_label(page, spec.label, sub,
                             lambda n, letter=letter: f'{letter}.{n}' if letter else str(n))
            if i == 0 and not part.path:
                page.part_heading = (letter, part.title)
            result.append(page)
    _check_unique(result, folder)
    return result


def unlisted_files(folder: Path, pages: Sequence[Page]) -> list[str]:
    """Markdown files directly in an edition's folder that its lists leave out.

    Args:
        folder: The edition's folder.
        pages: The listed pages.

    Returns:
        Their names, sorted (``index.md`` and files in subfolders are never reported).
    """
    listed = {p.source.resolve() for p in pages}
    return sorted(path.name for path in folder.glob('*.md')
                  if path.name != 'index.md' and path.resolve() not in listed)


def read_matches(text: str) -> list[str]:
    """The pages of other editions a page corresponds to, from its ``<!-- match: … -->`` lines.

    Args:
        text: The page's markdown.

    Returns:
        Stems in the order written, without repeats (``.md`` / ``.html`` endings dropped).
    """
    stems: list[str] = []
    for match in MATCH_RE.finditer(text):
        for stem in re.split(r'[,\s]+', match['stems']):
            stem = re.sub(r'\.(md|html)$', '', stem.strip())
            if stem and stem not in stems:
                stems.append(stem)
    return stems


def without_code(text: str) -> str:
    """A page's text without fenced code blocks and inline code, so that marker comments shown
    as examples are not read as markers.

    Args:
        text: Markdown source.

    Returns:
        The text with code removed.
    """
    return INLINE_CODE_RE.sub('', FENCED_CODE_RE.sub('', text))


def title_of(text: str) -> str:
    """The first ``# `` heading of a page (a ``{#sec:…}`` label removed), or ``''``.

    Args:
        text: Markdown source.

    Returns:
        The title.
    """
    for line in text.splitlines():
        if line.startswith('# '):
            return numbering.strip_label(line[2:]).strip()
    return ''


def slugify(text: str) -> str:
    """Turn heading text into an anchor id; dots become dashes (``'2.3 Results'`` →
    ``'2-3-results'``).

    Args:
        text: Heading text.

    Returns:
        Lower-case id made of letters, digits and dashes.
    """
    text = text.lower().replace('.', '-')
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[\s_]+', '-', text)
    return re.sub(r'-{2,}', '-', text).strip('-')


def make_markdown(layout: str = 'book', boxes: Optional[Mapping[str, str]] = None,
                  root: str = '', assets: Sequence[str] = ()) -> MarkdownIt:
    """Create the markdown parser for one edition.

    Args:
        layout: ``book``, ``slides`` or ``paper`` (see the module docs).
        boxes: Box names and their default titles (default: :data:`deckbook.config.DEFAULT_BOXES`).
        root: Path from the edition's pages to the site root; relative image paths and links to
            ``static/`` or an assets folder get it in front.
        assets: Asset folder names (e.g. ``figures``).

    Returns:
        The parser.
    """
    boxes = dict(boxes or DEFAULT_BOXES)
    paper = layout == 'paper'
    md = MarkdownIt('commonmark', {'html': True, 'typographer': False})
    md.enable('table')
    md.use(dollarmath_plugin, allow_space=True, allow_digits=True, double_inline=True,
           renderer=_render_math)
    md.use(anchors_plugin, min_level=2, max_level=3, slug_func=slugify)
    md.use(footnote_plugin)
    for name, title in boxes.items():
        render = _runin_renderer(name) if paper else _box_renderer(name, title)
        md.use(container_plugin, name=name, render=render)
    md.use(container_plugin, name='cols', render=_render_flow if paper else _render_cols)
    md.use(container_plugin, name='col', render=_render_flow if paper else _render_col)
    md.options['deckbook_boxes'] = boxes
    if paper:
        md.core.ruler.push('paper_layout', _paper_core_rule)
    if root:
        prefixes = tuple(f'{a}/' for a in (*assets, 'static'))
        md.options['deckbook_root'] = (root, prefixes)
        md.core.ruler.push('asset_paths', _asset_paths_rule)
    return md


def render_markdown(text: str, md: MarkdownIt, label: str = '',
                    numbers: Optional[NumberedPage] = None) -> tuple[str, list[Heading]]:
    """Render markdown to HTML and collect its headings.

    Args:
        text: Markdown source.
        md: Parser from :func:`make_markdown`.
        label: Paper layout: the number shown before the page's title (``'4'``, ``'A.1'``).
        numbers: Paper layout: the page's numbering; its ``text`` replaces ``text``.

    Returns:
        The HTML and the ``##`` / ``###`` headings.
    """
    source = numbers.text if numbers is not None else text
    tokens = md.parse(source, {'label': label, 'numbers': numbers})
    return md.renderer.render(tokens, md.options, {}), _collect_headings(tokens)


def render_pages(pages: Sequence[Page], index_text: str, md: MarkdownIt, layout: str,
                 where: str = '') -> tuple[str, list[str]]:
    """Render every page of an edition (in place) and its title page.

    Args:
        pages: The edition's pages, in order; ``body_html`` and ``headings`` are filled in.
        index_text: The title page's markdown (``''``: none).
        md: The edition's parser.
        layout: The edition's layout (``paper`` numbers figures, tables and subsections).
        where: The edition's id, for messages.

    Returns:
        The title page's HTML (``''`` if there is none) and numbering problems (unknown or
        repeated labels).
    """
    numbered: list[Optional[NumberedPage]] = [None] * (len(pages) + 1)
    problems: list[str] = []
    if layout == 'paper':
        sources = [PageSource(INDEX_STEM, '', False, index_text)] + [
            page_source(p) for p in pages]
        found, problems = numbering.number_pages(sources, slug=slugify, where=where or 'paper')
        numbered = list(found)
    for page, numbers in zip(pages, numbered[1:]):
        label = page.shown_label if layout == 'paper' else ''
        page.body_html, page.headings = render_markdown(page.text, md, label, numbers)
        if APPENDIX_MARKER in page.body_html:
            page.body_html = page.body_html.replace(APPENDIX_MARKER, overview_html(
                appendix_contents(pages, page), md, ('Page', 'Contents')))
    index_html = ''
    if index_text:
        index_html = render_markdown(index_text, md, '', numbered[0])[0]
        index_html = index_html.replace(OVERVIEW_MARKER, overview_html(
            [p for p in pages if p.top_level], md))
    return index_html, problems


def page_source(page: Page) -> PageSource:
    """What numbering needs to know about a page.

    Args:
        page: A listed page.

    Returns:
        Its :class:`~deckbook.numbering.PageSource`.
    """
    return PageSource(page.stem, page.shown_label, page.numbered, page.text,
                      appendix=page.in_appendix, divider=page.divider, part=page.part)


def appendix_contents(pages: Sequence[Page], page: Page) -> list[Page]:
    """The pages a ``{{appendix}}`` line on ``page`` lists: its part's subsections when it is
    a part's front page, else every appendix subsection.

    Args:
        pages: The edition's pages.
        page: The page holding the line.

    Returns:
        The pages, in order.
    """
    subsections = [p for p in pages if p.in_appendix and not p.top]
    if page.in_appendix and page.top:
        return [p for p in subsections if p.part == page.part]
    return subsections


def overview_html(pages: Sequence[Page], md: MarkdownIt,
                  headers: Sequence[str] = ('Section', 'Key result')) -> str:
    """A table with one linked row per page and its ``<!-- result: … -->`` text.

    Args:
        pages: Pages to list, in order.
        md: Parser for the results.
        headers: Titles of the page and result columns.

    Returns:
        An HTML table (class ``overview``); each row links to its page.
    """
    rows = ['<table class="overview no-annotate">',
            f'<thead><tr><th>#</th><th>{html.escape(headers[0])}</th>'
            f'<th>{html.escape(headers[1])}</th></tr></thead>', '<tbody>']
    for page in pages:
        href = html.escape(page.filename)
        rows.append(f'<tr data-href="{href}"><td class="num">{html.escape(page.shown_label)}'
                    f'</td><td><a href="{href}">{title_html(page.title)}</a></td>'
                    f'<td>{md.renderInline(page.result)}</td></tr>')
    rows.append('</tbody></table>')
    return '\n'.join(rows)


def sections_index(pages: Sequence[Page]) -> dict[str, Any]:
    """Map page, section and equation numbers to where they are in the edition.

    The notes use it to turn ``# 2``, ``## 3.4`` and ``[](#eq2.3)`` into links, and the keyboard
    uses ``order`` to step through the edition. A ``##`` heading written with its number
    (``## 2.3 Conditioning``) counts as that section; on a page with no numbered ``##`` headings,
    they are numbered in order (``3.1``, ``3.2``, …).

    Args:
        pages: Rendered pages, in reading order.

    Returns:
        ``{"order": [...], "items": {...}}``: ``order`` lists page and section numbers in
        reading order; ``items`` maps each of them, and each equation as ``eq<tag>``, to
        ``{"page", "anchor", "title", "kind"}`` (``kind``: ``chapter``, ``appendix``,
        ``section`` or ``equation``; ``anchor`` is ``''`` for the top of a page).
    """
    order: list[str] = []
    items: dict[str, dict[str, str]] = {}
    for page in pages:
        # an unnumbered page still is a stop for the keyboard, under its address
        key = page.label or f'page:{page.stem}'
        if key in items:
            continue
        order.append(key)
        items[key] = {'page': page.filename, 'anchor': '', 'title': page.title,
                      'kind': 'appendix' if page.appendix else 'chapter'}
        level2 = [h for h in page.headings if h.level == 2]
        explicit = [NUMBERED_HEADING_RE.match(h.text.strip()) for h in level2]
        for i, heading in enumerate(level2, start=1):
            if any(explicit):
                found = explicit[i - 1]
                if not found:
                    continue
                num, title = found['num'], found['title'].strip()
            else:
                num, title = f'{key}.{i}', heading.text.strip()
            if num in items:
                continue
            order.append(num)
            items[num] = {'page': page.filename, 'anchor': heading.anchor, 'title': title,
                          'kind': 'section'}
        for anchor in EQUATION_ID_RE.findall(page.body_html):
            items.setdefault(anchor, {'page': page.filename, 'anchor': anchor,
                                      'title': f'({anchor[2:]})', 'kind': 'equation'})
    return {'order': order, 'items': items}


def title_html(title: str) -> str:
    """A title as HTML, with ``$...$`` parts left for KaTeX.

    Args:
        title: Plain text, possibly with inline math.

    Returns:
        Escaped HTML.
    """
    parts = TITLE_MATH_RE.split(title)
    return ''.join(html.escape(part) if i % 2 == 0
                   else f'<span class="math math-inline">{html.escape(part)}</span>'
                   for i, part in enumerate(parts))


#
# INTERNAL
#
def _result(text: str) -> str:
    match = RESULT_RE.search(text)
    return match['text'] if match else ''


def _render_math(content: str, config: dict[str, Any]) -> str:
    escaped = html.escape(content.strip())
    if config.get('display_mode'):
        tag = EQUATION_TAG_RE.search(content)
        id_attr = f' id="eq{html.escape(tag[1])}"' if tag else ''
        return f'<div class="math math-display"{id_attr}>{escaped}</div>\n'
    return f'<span class="math math-inline">{escaped}</span>'


def _box_renderer(name: str, default_title: str) -> Any:
    def render(self: Any, tokens: list[Token], idx: int, _options: Any, _env: Any) -> str:
        token = tokens[idx]
        if token.nesting != 1:
            return '</div></div>\n'
        title = token.info.strip()[len(name):].strip() or default_title
        return (f'<div class="box box-{name}"><div class="box-title">{title_html(title)}</div>'
                f'<div class="box-body">\n')
    return render


def _render_cols(self: Any, tokens: list[Token], idx: int, _options: Any, _env: Any) -> str:
    token = tokens[idx]
    if token.nesting != 1:
        return '</div>\n'
    widths = [w for w in token.info.strip()[len('cols'):].split() if COLS_RE.match(w)]
    style = f' style="grid-template-columns: {" ".join(f"minmax(0, {w}fr)" for w in widths)}"' \
        if widths else ''
    return f'<div class="cols"{style}>\n'


def _render_col(self: Any, tokens: list[Token], idx: int, _options: Any, _env: Any) -> str:
    token = tokens[idx]
    if token.nesting != 1:
        return '</div>\n'
    extra = [f'col-{html.escape(w)}' for w in token.info.split()[1:] if COL_CLASS_RE.match(w)]
    return f'<div class="{" ".join(["col", *extra])}">\n'


def _runin_renderer(name: str) -> Any:
    """Paper layout: a box is plain prose (its run-in heading is added by
    :func:`_paper_core_rule`)."""
    def render(self: Any, tokens: list[Token], idx: int, _options: Any, _env: Any) -> str:
        if tokens[idx].nesting != 1:
            return '</div>\n'
        return f'<div class="runin-box runin-{name}">\n'
    return render


def _render_flow(self: Any, tokens: list[Token], idx: int, _options: Any, _env: Any) -> str:
    """Paper layout: ``cols`` and ``col`` become one column of text, in order."""
    return '<div class="flow">\n' if tokens[idx].nesting == 1 else '</div>\n'


def _paper_core_rule(state: StateCore) -> None:
    """Paper layout: run-in headings for boxes; the section number before the page title and its
    subsections; numbered figures and table captions."""
    env = state.env if isinstance(state.env, dict) else {}
    label = str(env.get('label', ''))
    numbers = env.get('numbers')
    found = numbers if isinstance(numbers, NumberedPage) else NumberedPage('')
    sections, figures, tables = list(found.sections), list(found.figures), list(found.tables)
    figure_ids, table_ids = list(found.figure_ids), list(found.table_ids)
    boxes: Mapping[str, str] = state.md.options.get('deckbook_boxes', DEFAULT_BOXES)
    tokens = state.tokens
    out: list[Token] = []
    for i, token in enumerate(tokens):
        out.append(token)
        name = token.type[len('container_'):-len('_open')] \
            if token.type.startswith('container_') and token.type.endswith('_open') else ''
        if name in boxes:
            out += _runin(tokens, i, name, boxes[name])
        elif token.type == 'heading_open' and token.tag == 'h2' and sections:
            number = sections.pop(0)
            if number and i + 1 < len(tokens) and tokens[i + 1].children is not None:
                token.meta['number'] = number
                tokens[i + 1].children.insert(0, _html_token(
                    f'<span class="sec-num">{html.escape(number)}</span> '))
        elif token.type == 'inline' and token.children and i > 0:
            before = tokens[i - 1]
            if label and before.type == 'heading_open' and before.tag == 'h1':
                token.children.insert(0, _html_token(
                    f'<span class="sec-num">{html.escape(label)}</span> '))
            elif before.type == 'paragraph_open' and _is_figure(token.children) and figures \
                    and i + 1 < len(tokens):
                _make_figure(before, token, tokens[i + 1], figures.pop(0),
                             figure_ids.pop(0) if figure_ids else '')
            elif before.type == 'paragraph_open' and _is_table_caption(token.children) \
                    and tables:
                _make_table_caption(before, token, tables.pop(0),
                                    table_ids.pop(0) if table_ids else '')
    state.tokens = out


def _asset_paths_rule(state: StateCore) -> None:
    """Editions below the site root: point relative image paths, and links into ``static/`` or
    an assets folder, back at the root (``figures/x.png`` → ``../figures/x.png``)."""
    root, prefixes = state.md.options['deckbook_root']
    pattern = re.compile(r'((?:src|href)=")((?:' + '|'.join(re.escape(p) for p in prefixes)
                         + '))')
    for token in state.tokens:
        if token.type in ('html_block', 'html_inline'):
            token.content = pattern.sub(lambda m: m[1] + root + m[2], token.content)
        for child in token.children or []:
            if child.type == 'html_inline':
                child.content = pattern.sub(lambda m: m[1] + root + m[2], child.content)
                continue
            attr = 'src' if child.type == 'image' else 'href' if child.type == 'link_open' else ''
            value = str(child.attrGet(attr) or '') if attr else ''
            if not value or EXTERNAL_RE.match(value):
                continue
            if attr == 'src' or value.startswith(prefixes):
                child.attrSet(attr, root + value)


def _runin(tokens: list[Token], i: int, name: str, default_title: str) -> list[Token]:
    """Start a box's first paragraph with its run-in heading, or return a heading paragraph to
    put before its content (a list, a table, …)."""
    title = tokens[i].info.strip()[len(name):].strip() or RUNIN_TITLES.get(name, default_title)
    runin = f'<strong class="runin">{title_html(title.rstrip("."))}.</strong>'
    if i + 2 < len(tokens) and tokens[i + 1].type == 'paragraph_open' \
            and tokens[i + 2].type == 'inline':
        tokens[i + 2].children = [_html_token(runin + ' ')] + list(tokens[i + 2].children or [])
        return []
    return [_html_token(f'<p class="runin-head">{runin}</p>\n', block=True)]


def _is_figure(children: list[Token]) -> bool:
    """Whether a paragraph starts with an image alone on its line (as numbering counts them)."""
    return children[0].type == 'image' and (
        len(children) == 1 or children[1].type in ('softbreak', 'hardbreak'))


def _is_table_caption(children: list[Token]) -> bool:
    return children[0].type == 'text' and children[0].content.startswith(TABLE_CAPTION_PREFIX)


def _make_table_caption(para_open: Token, inline: Token, number: str, anchor: str = '') -> None:
    """``Table: text`` becomes a caption paragraph: "Table 2. text" (id ``anchor`` if given)."""
    first = inline.children[0] if inline.children else None
    if first is None:
        return
    first.content = first.content[len(TABLE_CAPTION_PREFIX):].lstrip()
    para_open.attrSet('class', 'table-caption')
    if anchor:
        para_open.attrSet('id', anchor)
    inline.children.insert(0, _html_token(f'<span class="tab-num">{numbering.TABLE_WORD} '
                                          f'{html.escape(number)}.</span> '))


def _html_token(content: str, block: bool = False) -> Token:
    token = Token('html_block' if block else 'html_inline', '', 0)
    token.content = content
    return token


def _make_figure(para_open: Token, inline: Token, para_close: Token, number: str,
                 anchor: str = '') -> None:
    """Turn a paragraph that starts with an image into a ``<figure>``; the text after the image
    (usually an italic caption line) becomes a numbered ``<figcaption>``."""
    children = list(inline.children or [])
    image, rest = children[0], children[1:]
    while rest and (rest[0].type in ('softbreak', 'hardbreak') or
                    (rest[0].type == 'text' and not rest[0].content.strip())):
        rest.pop(0)
    if len(rest) >= 2 and rest[0].type == 'em_open' and rest[-1].type == 'em_close' \
            and _matching_close(rest, 0) == len(rest) - 1:
        rest = rest[1:-1]
    caption = rest or [_html_token(html.escape(image.content))]
    para_open.tag = para_close.tag = 'figure'
    para_open.attrSet('class', 'paper-figure')
    if anchor:
        para_open.attrSet('id', anchor)
    label = f'{numbering.FIGURE_WORD} {html.escape(number)}.'
    inline.children = [image, _html_token(f'<figcaption><span class="fig-num">{label}</span> '),
                       *caption, _html_token('</figcaption>')]


def _matching_close(tokens: list[Token], start: int) -> int:
    depth = 0
    for i in range(start, len(tokens)):
        depth += tokens[i].nesting
        if depth == 0:
            return i
    return -1


def _collect_headings(tokens: list[Token]) -> list[Heading]:
    headings: list[Heading] = []
    for i, token in enumerate(tokens):
        if token.type == 'heading_open' and token.tag in ('h2', 'h3'):
            anchor = str(token.attrGet('id') or '')
            inline = tokens[i + 1]
            text = ''.join(c.content for c in (inline.children or []) if c.type in
                           ('text', 'code_inline', 'math_inline')) or inline.content
            number = token.meta.get('number', '') if token.meta else ''
            headings.append(Heading(int(token.tag[1]), anchor,
                                    f'{number} {text}' if number else text))
    return headings


def _read_page(folder: Path, relative: str, content_dir: Path) -> Page:
    """Read one listed page (its label is set by the caller): ``relative`` is from the edition's
    folder, or, with a leading ``/``, from the content folder."""
    if relative.startswith('/'):
        path, shown = content_dir / relative[1:], f'content{relative}'
    else:
        path, shown = folder / relative, f'{folder.name}/{relative}'
    if not path.is_file():
        raise FileNotFoundError(f'{shown}: listed in the config but not found')
    if not STEM_RE.match(path.stem):
        raise ValueError(f'{relative}: the file name (its page address) may use only letters, '
                         'digits, _ and -')
    text = read_markdown(path, content_dir)
    title = title_of(text)
    if not title:
        raise ValueError(f'{relative} has no "# title" line')
    prose = without_code(text)
    return Page(path.stem, '', title, path, text, _result(prose), read_matches(prose),
                not UNNUMBERED_RE.search(prose))


def _set_label(page: Page, label: Optional[str], count: int,
               positional: Callable[[int], str]) -> int:
    """Give a page its label; return the position counter after it."""
    if label == '' or not page.numbered:
        page.label, page.numbered = '', False
        return count
    count += 1
    page.label = label or positional(count)
    return count


def _check_unique(pages: Sequence[Page], folder: Path) -> None:
    stems = [p.stem for p in pages]
    repeated = sorted({s for s in stems if stems.count(s) > 1} | ({INDEX_STEM} & set(stems)))
    if repeated:
        raise ValueError(f'{folder}: two pages would have the same address (file name): '
                         f'{repeated}' + (' (index is the title page)' if INDEX_STEM in repeated
                                          else ''))
    labels = [p.label for p in pages if p.label]
    repeated = sorted({lab for lab in labels if labels.count(lab) > 1})
    if repeated:
        raise ValueError(f'{folder}: two pages share a label: {repeated}')
