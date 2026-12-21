"""
PDF

Typeset an edition as one PDF: its title page, every page and the appendix, from the same
sources as its web pages (``editions[].pdf: auto`` or ``{engine: typst, layout, name}``).

The pages become one pandoc markdown document: columns are flattened, boxes become prose with a
run-in heading, and links between pages become links inside the PDF. A ``paper`` edition's
sections, figures and tables are numbered by :mod:`deckbook.numbering` exactly as on the web.
Pandoc turns that into Typst, and Typst lays it out with the layout file (the bundled
``web/pdf/paper.typ``, or the edition's own).

PDFs are cached in ``<project>/.deckbook/pdf/`` with a fingerprint of everything that goes into
them (the pages after snippets, the images they show, the layout file, the edition's config and
deckbook's version). A build typesets an edition again only when its fingerprint changes.
Needs ``pandoc`` and ``typst`` on the ``PATH`` (both are in deckbook's pixi environment).

License: BSD 3-Clause
"""
#
# IMPORTS
#
import hashlib
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Optional, Sequence, Union

from deckbook import __version__, numbering, render
from deckbook.config import Edition, Project
from deckbook.numbering import NumberedPage, PageSource
from deckbook.render import Page
from deckbook.snippets import read_markdown


#
# CONSTANTS
#
TOOLS: tuple[str, ...] = ('pandoc', 'typst')
DEFAULT_LAYOUT: Path = Path(__file__).parent / 'web' / 'pdf' / 'paper.typ'
CACHE_DIR: str = '.deckbook/pdf'
PANDOC_FROM: str = ('markdown-subscript-superscript-raw_tex-yaml_metadata_block-smart'
                    '-citations-example_lists')
TOOL_TIMEOUT_SECONDS: int = 300
LAYOUT_CONTAINERS: tuple[str, ...] = ('cols', 'col')
CONTAINER_FENCE_RE: re.Pattern[str] = re.compile(r'^ {0,3}(?P<marks>:{3,})\s*(?P<info>.*?)\s*$')
HEADING_RE: re.Pattern[str] = re.compile(r'^(?P<hashes>#{1,6})\s+(?P<text>.+?)\s*$')
IMAGE_LINE_RE: re.Pattern[str] = re.compile(r'^!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)\)\s*$')
IMAGE_RE: re.Pattern[str] = re.compile(
    r'!\[[^\]]*\]\((?P<src>[^)\s]+)\)|<img[^>]*\ssrc="(?P<html>[^"]+)"')
LINK_TARGET_RE: re.Pattern[str] = re.compile(r'\]\((?P<target>[^)\s]+)\)')
PAGE_LINK_RE: re.Pattern[str] = re.compile(r'^(?P<stem>[A-Za-z0-9_]+)\.html(?:#(?P<frag>.+))?$')
COMMENT_RE: re.Pattern[str] = re.compile(r'<!--.*?-->', re.S)
HTML_PARA_RE: re.Pattern[str] = re.compile(r'<p class="(?P<cls>[\w -]+)">(?P<inner>.*?)</p>', re.S)
FENCE_CODE_RE: re.Pattern[str] = re.compile(r'^\s*(```|~~~)')
BLOCK_START_RE: re.Pattern[str] = re.compile(r'^\s*([-*+]\s|\d+[.)]\s|\||#|!\[|<|\$\$|>)')
TABLE_CAPTION_RE: re.Pattern[str] = re.compile(r'^Table:\s+(?P<text>.*)$')
SCHEME_RE: re.Pattern[str] = re.compile(r'^[a-z][a-z0-9+.-]*:', re.I)
MAX_FIGURE_HEIGHT_IN: float = 5.6
TEXT_WIDTH_IN: float = 6.6
MAX_FIGURE_WIDTH: float = 0.92


#
# PUBLIC
#
class PdfError(RuntimeError):
    """The PDF could not be made (a tool is missing or failed)."""


@dataclass
class Container:
    """A fenced container (``::: key``, ``::::: cols`` …) and what it holds.

    Attributes:
        name: Container name.
        info: Everything after the colons, e.g. ``key Takeaways``.
        marks: Number of colons in the opening fence.
        children: Lines and nested containers, in order.
    """
    name: str
    info: str
    marks: int
    children: list[Union[str, 'Container']] = field(default_factory=list)

    @property
    def title(self) -> str:
        """Text after the name on the opening fence (a box's own title), or ``''``."""
        return self.info[len(self.name):].strip()


@dataclass
class PdfResult:
    """What :func:`ensure_pdf` produced for one edition.

    Attributes:
        path: The PDF to publish (in the cache), or ``None``.
        status: ``built``, ``cached``, ``stale`` (tools missing, an older PDF kept) or ``none``.
        message: A warning to show, or ``''``.
    """
    path: Optional[Path]
    status: str
    message: str = ''


def missing_tools() -> list[str]:
    """The typesetting tools not found on the ``PATH``.

    Returns:
        Names from ``TOOLS`` that are missing.
    """
    return [tool for tool in TOOLS if shutil.which(tool) is None]


def parse_blocks(text: str, names: Sequence[str]) -> list[Union[str, Container]]:
    """Split markdown into lines and fenced containers.

    A container opens with ``:::`` (or more colons) and a known name, and closes at the first
    bare fence at least as long as its own; one still open when its parent closes closes with
    it.

    Args:
        text: Markdown source.
        names: Container names (boxes, ``cols``, ``col``).

    Returns:
        Top-level lines and :class:`Container` trees.
    """
    root = Container('', '', 0)
    stack = [root]
    for line in text.splitlines():
        match = CONTAINER_FENCE_RE.match(line)
        if match is None:
            stack[-1].children.append(line)
            continue
        marks, info = len(match['marks']), match['info']
        name = info.split()[0] if info else ''
        if name in names:
            container = Container(name, info, marks)
            stack[-1].children.append(container)
            stack.append(container)
            continue
        index = next((i for i, c in enumerate(stack[1:], start=1) if c.marks <= marks), None) \
            if not info else None
        if index is None:
            stack[-1].children.append(line)
        else:
            del stack[index:]
    return root.children


def edition_markdown(project: Project, edition: Edition) -> tuple[str, str]:
    """Assemble an edition as one pandoc markdown document.

    Args:
        project: The project.
        edition: The edition.

    Returns:
        ``(title, markdown)``.

    Raises:
        FileNotFoundError: If the edition's folder is missing.
        ValueError: If a page has no title, or a paper label is repeated or unknown.
    """
    folder = project.source_dir(edition)
    pages = render.discover_pages(folder, project.content)
    index_path = folder / 'index.md'
    index_text = read_markdown(index_path, project.content) if index_path.is_file() else ''
    title = edition.title or render.title_of(index_text) or project.title
    if edition.layout == 'paper':
        found, problems = numbering.number_pages(
            [PageSource('index', '', False, index_text)] +
            [PageSource(p.stem, p.shown_label, p.numbered, p.text) for p in pages],
            slug=render.slugify, where=edition.id)
        if problems:
            raise ValueError('\n  '.join(['broken labels:', *problems]))
    else:
        found = [NumberedPage(index_text)] + [NumberedPage(p.text) for p in pages]
    writer = _Writer(project, {p.stem for p in pages})
    parts = [writer.front_matter(found[0].text, pages)] if index_text else []
    appendix = _overview_table([p for p in pages if p.appendix and not p.top_level],
                               ('Page', 'Contents'))
    for page, numbers in zip(pages, found[1:]):
        label = page.shown_label
        body = writer.page(numbers.text, page.stem, label, numbers)
        parts.append(body.replace('{{appendix}}', appendix))
    return title, '\n\n'.join(p for p in parts if p.strip()) + '\n'


def to_typst(markdown: str) -> str:
    """Pandoc markdown to Typst, with tables sized to their content and left-aligned.

    Args:
        markdown: Pandoc markdown.

    Returns:
        Typst markup.

    Raises:
        PdfError: If pandoc is missing or fails.
    """
    out = _run(['pandoc', '-f', PANDOC_FROM, '-t', 'typst', '--wrap=preserve'], markdown)
    out = re.sub(r'columns: \(([^)]*)\)', lambda m: f"columns: {m.group(1).count('%')}", out)
    return re.sub(r'align: \(([^)]*)\)',
                  lambda m: 'align: (' + m.group(1).replace('auto', 'left') + ')', out)


def typeset(project: Project, edition: Edition, out: Path) -> Path:
    """Typeset an edition into ``out``.

    Args:
        project: The project.
        edition: An edition with ``pdf_build``.
        out: The PDF to write (its folder is created).

    Returns:
        ``out``.

    Raises:
        PdfError: If a tool is missing or fails, or the layout file is missing.
    """
    missing = missing_tools()
    if missing:
        raise PdfError(f'{" and ".join(missing)} not found (run deckbook inside its pixi '
                       'environment, or install them)')
    layout = layout_file(edition)
    if not layout.is_file():
        raise PdfError(f'{edition.id}: PDF layout not found: {layout}')
    title, markdown = edition_markdown(project, edition)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy(layout, work / 'main.typ')
        for asset in project.assets:
            if (project.content / asset).is_dir():
                shutil.copytree(project.content / asset, work / asset)
        (work / 'title.txt').write_text(title, encoding='utf-8')
        (work / 'body.typ').write_text(to_typst(markdown), encoding='utf-8')
        out.parent.mkdir(parents=True, exist_ok=True)
        _run(['typst', 'compile', '--root', str(work), '--ignore-system-fonts',
              str(work / 'main.typ'), str(out.resolve())])
    return out


def layout_file(edition: Edition) -> Path:
    """The Typst layout an edition's PDF uses.

    Args:
        edition: An edition with ``pdf_build``.

    Returns:
        Its own layout, or the bundled one.
    """
    spec = edition.pdf_build
    return spec.layout if spec is not None and spec.layout is not None else DEFAULT_LAYOUT


def fingerprint(project: Project, edition: Edition) -> str:
    """A hash of everything an edition's PDF is made from.

    Args:
        project: The project.
        edition: The edition.

    Returns:
        A hex digest; it changes when the pages (after snippets), the images they show, the
        layout, the edition's config, the engine or deckbook's version change.
    """
    digest = hashlib.sha256()

    def add(label: str, data: bytes) -> None:
        digest.update(f'{label}\0{len(data)}\0'.encode())
        digest.update(data)

    add('version', __version__.encode())
    add('edition', repr(edition).encode())
    add('boxes', repr(sorted(project.boxes.items())).encode())
    layout = layout_file(edition)
    add('layout', layout.read_bytes() if layout.is_file() else b'')
    folder = project.source_dir(edition)
    texts: list[tuple[str, str]] = []
    if (folder / 'index.md').is_file():
        texts.append(('index', read_markdown(folder / 'index.md', project.content)))
    texts += [(p.stem, p.text) for p in render.discover_pages(folder, project.content)]
    for stem, text in texts:
        add(f'page:{stem}', text.encode())
        for match in IMAGE_RE.finditer(text):
            src = match['src'] or match['html']
            path = project.content / src
            if not SCHEME_RE.match(src) and path.is_file():
                add(f'image:{src}', path.read_bytes())
    return digest.hexdigest()


def cache_paths(project: Project, edition: Edition) -> tuple[Path, Path]:
    """Where an edition's PDF and its fingerprint are cached.

    Args:
        project: The project.
        edition: The edition.

    Returns:
        ``(pdf, fingerprint file)`` under ``<project>/.deckbook/pdf/``.
    """
    folder = project.root / CACHE_DIR
    return folder / f'{edition.id}.pdf', folder / f'{edition.id}.fingerprint'


def ensure_pdf(project: Project, edition: Edition, force: bool = False,
               require: bool = False) -> PdfResult:
    """Make an edition's PDF if its inputs changed, else reuse the cached one.

    Args:
        project: The project.
        edition: An edition with ``pdf_build``.
        force: Typeset even if the fingerprint is unchanged.
        require: Raise instead of warning when the PDF cannot be made.

    Returns:
        The PDF to publish and what happened.

    Raises:
        PdfError: If ``require`` is set and the PDF cannot be made (or is stale).
    """
    pdf, stamp = cache_paths(project, edition)
    current = fingerprint(project, edition)
    cached = stamp.read_text().strip() if stamp.is_file() and pdf.is_file() else ''
    if cached == current and not force:
        return PdfResult(pdf, 'cached')
    try:
        typeset(project, edition, pdf.with_suffix('.tmp.pdf'))
    except PdfError as err:
        tools_missing = bool(missing_tools())
        if require or not tools_missing:
            raise PdfError(f'{edition.id}: {err}') from err
        if pdf.is_file():
            return PdfResult(pdf, 'stale', f'{edition.id}: PDF not remade ({err}); publishing '
                                           'the last one, which is out of date')
        return PdfResult(None, 'none', f'{edition.id}: no PDF ({err})')
    pdf.with_suffix('.tmp.pdf').replace(pdf)
    stamp.write_text(current + '\n')
    return PdfResult(pdf, 'built')


#
# INTERNAL
#
def _run(command: list[str], stdin: Optional[str] = None) -> str:
    try:
        result = subprocess.run(command, input=stdin, capture_output=True, text=True,
                                timeout=TOOL_TIMEOUT_SECONDS)
    except FileNotFoundError as err:
        raise PdfError(f'{command[0]} not found') from err
    except subprocess.TimeoutExpired as err:
        raise PdfError(f'{command[0]} took longer than {TOOL_TIMEOUT_SECONDS} s') from err
    if result.returncode != 0:
        raise PdfError(f'{command[0]} failed:\n{result.stderr.strip()}')
    return result.stdout


def _overview_table(pages: Sequence[Page], headers: tuple[str, str]) -> str:
    rows = [f'| # | {headers[0]} | {headers[1]} |', '|---|---|---|']
    for page in pages:
        result = page.result.replace('|', '\\|').replace('\n', ' ')
        rows.append(f'| {page.shown_label} | [{page.title}](#sec-{page.stem}) | {result} |')
    return '\n'.join(rows)


def _clean_html(text: str) -> str:
    """Drop comments; ``<p class="...">`` paragraphs become markdown ones (a lede in italics)."""
    def paragraph(match: re.Match[str]) -> str:
        inner = ' '.join(match['inner'].split())
        return f'\n\n*{inner}*\n\n' if 'lede' in match['cls'].split() else f'\n\n{inner}\n\n'
    return HTML_PARA_RE.sub(paragraph, COMMENT_RE.sub('', text))


def _image_width(path: Path) -> Optional[str]:
    """A width (``"55%"``) that keeps a tall PNG within ``MAX_FIGURE_HEIGHT_IN``, or ``None``."""
    try:
        with path.open('rb') as handle:
            header = handle.read(24)
    except OSError:
        return None
    if len(header) < 24 or header[:8] != b'\x89PNG\r\n\x1a\n':
        return None
    width, height = int.from_bytes(header[16:20], 'big'), int.from_bytes(header[20:24], 'big')
    if not width or not height:
        return None
    fraction = min(MAX_FIGURE_WIDTH, MAX_FIGURE_HEIGHT_IN * width / height / TEXT_WIDTH_IN)
    return f'{round(fraction * 100)}%' if fraction < MAX_FIGURE_WIDTH else None


class _Writer:
    """Turns pages into pandoc markdown for one edition."""
    def __init__(self, project: Project, stems: set[str]) -> None:
        self.project = project
        self.stems = stems
        self.boxes: Mapping[str, str] = project.boxes
        self.names = (*project.boxes, *LAYOUT_CONTAINERS)

    def front_matter(self, text: str, pages: Sequence[Page]) -> str:
        """The title page without its ``#`` title (it is on the PDF's title block)."""
        lines = self._flatten(parse_blocks(_clean_html(text), self.names))
        for i, line in enumerate(lines):
            if line.startswith('# '):
                del lines[i]
                break
        lines = self._headings(lines, 'index', '', [])
        body = self._links('\n'.join(self._figures(lines, None, '')), 'index')
        body = body.replace('{{overview}}', _overview_table([p for p in pages if p.top_level],
                                                            ('Section', 'Key result')))
        return re.sub(r'\n{3,}', '\n\n', body).strip() + '\n'

    def page(self, text: str, stem: str, label: str, numbers: NumberedPage) -> str:
        """One page as pandoc markdown."""
        lines = self._flatten(parse_blocks(_clean_html(text), self.names))
        lines = self._headings(lines, stem, label, numbers.sections)
        out = self._links('\n'.join(self._figures(lines, numbers, stem)), stem)
        return re.sub(r'\n{3,}', '\n\n', out).strip() + '\n'

    def _links(self, text: str, stem: str) -> str:
        return LINK_TARGET_RE.sub(lambda m: f']({self._link_target(m["target"], stem)})', text)

    def _flatten(self, nodes: list[Union[str, Container]]) -> list[str]:
        """Containers to plain markdown lines: columns unwrapped, boxes as prose."""
        lines: list[str] = []
        for node in nodes:
            if isinstance(node, str):
                lines.append(node)
            elif node.name in self.boxes:
                lines += ['', *self._box(node), '']
            else:
                lines += ['', *self._flatten(node.children), '']
        return lines

    def _box(self, box: Container) -> list[str]:
        default = render.RUNIN_TITLES.get(box.name, self.boxes[box.name])
        title = (box.title or default).rstrip('.')
        lines = self._flatten(box.children)
        first = next((i for i, line in enumerate(lines) if line.strip()), None)
        runin = f'**{title}.**'
        if first is None:
            lines = [runin]
        elif BLOCK_START_RE.match(lines[first]):
            lines[first:first] = [runin, '']
        else:
            lines[first] = f'{runin} {lines[first].lstrip()}'
        return lines

    def _headings(self, lines: list[str], stem: str, label: str,
                  sections: Sequence[str]) -> list[str]:
        """Number the page title and its subsections; give every heading a unique id."""
        out: list[str] = []
        numbers = list(sections)
        in_code = False
        for line in lines:
            if FENCE_CODE_RE.match(line):
                in_code = not in_code
            match = None if in_code else HEADING_RE.match(line)
            if match is None:
                out.append(line)
                continue
            level, text = len(match['hashes']), numbering.strip_label(match['text']).strip()
            if level == 1:
                number = f'{label} ' if label else ''
                out.append(f'# {number}{text} {{#sec-{stem}}}')
                continue
            number = numbers.pop(0) if level == 2 and numbers else ''
            shown = f'{number} {text}' if number else text
            out.append(f'{match["hashes"]} {shown} {{#{stem}--{render.slugify(text)}}}')
        return out

    def _figures(self, lines: list[str], numbers: Optional[NumberedPage],
                 stem: str) -> list[str]:
        """An image on its own line, with the caption lines after it, becomes one figure
        (numbered in a paper); a ``Table:`` caption gets its number."""
        figures = list(numbers.figures) if numbers is not None else []
        tables = list(numbers.tables) if numbers is not None else []
        figure_ids = list(numbers.figure_ids) if numbers is not None else []
        table_ids = list(numbers.table_ids) if numbers is not None else []
        out: list[str] = []
        i = 0
        while i < len(lines):
            caption_match = TABLE_CAPTION_RE.match(lines[i])
            if caption_match:
                text = caption_match['text']
                if tables:
                    anchor = table_ids.pop(0) if table_ids else ''
                    label = f' {{#{stem}--{anchor}}}' if anchor else ''
                    text = f'**{numbering.TABLE_WORD} {tables.pop(0)}.** {text}{label}'
                out.append(f'Table: {text}')
                i += 1
                continue
            match = IMAGE_LINE_RE.match(lines[i])
            if match is None:
                out.append(lines[i])
                i += 1
                continue
            caption_lines: list[str] = []
            i += 1
            while i < len(lines) and lines[i].strip():
                caption_lines.append(lines[i].strip())
                i += 1
            caption = ' '.join(caption_lines)
            if len(caption) > 1 and caption.startswith('*') and caption.endswith('*') \
                    and not caption.startswith('**'):
                caption = caption[1:-1]
            caption = caption or match['alt']
            anchor = ''
            if figures:
                caption = f'**{numbering.FIGURE_WORD} {figures.pop(0)}.** {caption}'
                anchor = figure_ids.pop(0) if figure_ids else ''
            width = _image_width(self.project.content / match['src'])
            attrs = ([f'#{stem}--{anchor}'] if anchor else []) + \
                ([f'width={width}'] if width else [])
            size = f'{{{" ".join(attrs)}}}' if attrs else ''
            out += ['', f'![{caption}]({match["src"]}){size}', '']
        return out

    def _link_target(self, target: str, stem: str) -> str:
        """A link inside the edition becomes a link inside the PDF; others are left alone."""
        if target.startswith('#'):
            return f'#{stem}--{target[1:]}'
        match = PAGE_LINK_RE.match(target)
        if match is None or (match['stem'] not in self.stems and match['stem'] != 'index'):
            return target
        if match['stem'] == 'index':
            return '#'
        return f'#{match["stem"]}--{match["frag"]}' if match['frag'] \
            else f'#sec-{match["stem"]}'
