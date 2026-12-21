"""
Ingest PDF

Convert a paper given only as a PDF into a :class:`deckbook.ingest.Document`.

- With docling installed (the pixi ``ingest`` environment: ``pixi run -e ingest deckbook ingest
  x.pdf --name bob``), docling reads the layout. Its markdown gives the headings, tables,
  pictures, and formulas as LaTeX.
- Without it, a PyMuPDF fallback splits the text on headings, which it finds by font size,
  boldness and numbering. It also saves the embedded images. It recovers no equations or
  tables, and marks every section for checking.

Either way, headings numbered ``2`` / ``2.1`` become ``#`` / ``##`` without their numbers. A
heading ``Abstract`` gives the abstract, and lettered headings after numbered ones (or an
``Appendix`` heading) start the appendix. Pictures are saved as ``fig1.png``, ``fig2.png``, ...

License: BSD 3-Clause
"""
#
# IMPORTS
#
import re
import shutil
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from deckbook.ingest import (APPENDIX_TOKEN, FIGURES_PLACEHOLDER, Document, IngestError,
                             split_sections)


#
# CONSTANTS
#
DOCLING_METHOD: str = 'PDF (docling)'
FALLBACK_METHOD: str = 'PDF (PyMuPDF fallback: text and images only)'
FALLBACK_NOTE: str = ('docling is not installed, so only text and images were recovered '
                      '(no equations or tables). For a better result: pixi run -e ingest '
                      'deckbook ingest ...')
FALLBACK_CHECK: str = ('<!-- ingest: check PDF fallback: equations, tables and symbols are not '
                       'recovered -->')
MIN_IMAGE_POINTS: float = 50.0
HEADING_MAX_CHARS: int = 120
IMAGE_RE: re.Pattern[str] = re.compile(r'!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)\)')
HEADING_RE: re.Pattern[str] = re.compile(r'^(?P<hashes>#{1,6})\s+(?P<title>.*?)\s*$')
NUMBERED_RE: re.Pattern[str] = re.compile(r'^(?P<num>\d+(?:\.\d+)*)\.?\s+(?P<title>\S.*)$')
LETTERED_RE: re.Pattern[str] = re.compile(r'^(?P<num>[A-Z](?:\.\d+)*)\.?\s+(?P<title>\S.*)$')
APPENDIX_RE: re.Pattern[str] = re.compile(r'^(?:appendix|appendices)\b[\s.:]*(?P<rest>.*)$',
                                          re.IGNORECASE)
FIGURE_CAPTION_RE: re.Pattern[str] = re.compile(r'^(?:Figure|Fig\.)\s*\d+[.:]?\s*', re.I)
TABLE_CAPTION_RE: re.Pattern[str] = re.compile(r'^Table\s*\d+[.:]?\s*', re.I)
NOT_DECODED_RE: re.Pattern[str] = re.compile(r'<!--\s*formula-not-decoded\s*-->')
IMAGE_PLACEHOLDER_RE: re.Pattern[str] = re.compile(r'<!--\s*image\s*-->')
WEB_SUFFIXES: frozenset[str] = frozenset({'.png', '.jpg', '.jpeg', '.gif', '.svg'})
TOP_TITLES: frozenset[str] = frozenset({'abstract', 'references', 'bibliography',
                                        'acknowledgements', 'acknowledgments'})


#
# PUBLIC
#
def convert(pdf: Path, work: Path) -> Document:
    """Convert a PDF, with docling if it is installed, else with the PyMuPDF fallback.

    Args:
        pdf: The PDF.
        work: An empty folder for intermediate files and the figures.

    Returns:
        The document (its figures point into ``work``).

    Raises:
        IngestError: If the PDF cannot be read.
    """
    work.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    try:
        markdown = _docling_markdown(pdf, work / 'docling')
    except Exception as err:  # noqa: BLE001 - docling has many failure modes; fall back
        notes.append(f'docling failed ({type(err).__name__}: {err}); used the PyMuPDF fallback')
        markdown = None
    if markdown is not None:
        document = shape(markdown, work, DOCLING_METHOD, base=work / 'docling')
    else:
        if not notes:
            notes.append(FALLBACK_NOTE)
        document = shape(fallback_markdown(pdf, work / 'images'), work, FALLBACK_METHOD,
                         base=work / 'images', fallback=True)
    document.notes = notes + document.notes
    return document


def docling_available() -> bool:
    """Whether docling can be imported."""
    try:
        import docling  # noqa: F401
    except ImportError:
        return False
    return True


def shape(markdown: str, work: Path, method: str, base: Path,
          fallback: bool = False) -> Document:
    """Turn a PDF's markdown (from docling or the fallback) into a document.

    Args:
        markdown: The markdown, with ``#`` headings and images relative to ``base``.
        work: The working folder (figures are saved in ``work/figures``).
        method: How it was made, for the report.
        base: The folder image paths are relative to.
        fallback: Whether it comes from the fallback (each section is marked for checking).

    Returns:
        The document.
    """
    title, markdown = _title(markdown)
    markdown = _relevel(markdown)
    document = Document(title=title, method=method)
    markdown = _figures(markdown, base, work / 'figures', document)
    markdown = _captions(markdown)
    markdown = _join_paragraphs(markdown)
    markdown = NOT_DECODED_RE.sub('<!-- ingest: check formula not decoded -->', markdown)
    markdown = IMAGE_PLACEHOLDER_RE.sub('<!-- ingest: check picture without an image -->',
                                        markdown)
    front, sections = split_sections(markdown)
    for i, section in enumerate(sections):
        if section.title.strip(' .:').lower() == 'abstract' and not document.abstract:
            document.abstract = section.body.strip()
            sections[i] = None  # type: ignore[call-overload]
    document.sections = [s for s in sections if s is not None]
    if fallback:
        for section in document.sections:
            section.body = FALLBACK_CHECK + '\n\n' + section.body
    match = re.match(r'^\s*\**abstract\**[.:—-]*\**\s*(?P<text>.+?)(?:\n\n|$)', front,
                     re.IGNORECASE | re.S)
    if match and not document.abstract:
        document.abstract = match['text'].strip()
        front = front[match.end():]
    document.front = front.strip()
    return document


def fallback_markdown(pdf: Path, images: Path) -> str:
    """Markdown from a PDF with PyMuPDF alone: headings, paragraphs and embedded images.

    Args:
        pdf: The PDF.
        images: A folder for the images (named ``img1.png``, ... and referenced by name).

    Returns:
        The markdown; the title is its first ``#`` heading.
    """
    try:
        import pymupdf
    except ImportError as err:
        raise IngestError('PDF ingest needs PyMuPDF (pymupdf), or docling') from err
    images.mkdir(parents=True, exist_ok=True)
    try:
        document = pymupdf.open(pdf)
    except Exception as err:  # noqa: BLE001 - pymupdf raises its own error types
        raise IngestError(f'{pdf}: cannot read the PDF: {err}') from err
    with document:
        pages = [page.get_text('dict') for page in document]
        blocks = [[_block(b) for b in page['blocks']] for page in pages]
    body = _body_size(blocks)
    repeated = _repeated_lines(blocks)
    title_block = max((b for b in blocks[0] if b and b['kind'] == 'text'),
                      key=lambda b: b['size'], default=None) if blocks else None
    heading_sizes = sorted({round(b['size']) for page in blocks for b in page
                            if b and _is_heading(b, body) and b is not title_block},
                           reverse=True)
    out: list[str] = []
    if title_block:
        out.append(f'# {title_block["text"]}')
    count = 0
    continues, previous = False, ''
    for page in blocks:
        for block in page:
            if not block or block is title_block or block['text'] in repeated:
                continue
            if block['kind'] == 'image':
                count += 1
                name = f'img{count}.{block["ext"]}'
                (images / name).write_bytes(block['data'])
                out.append(f'![Figure {count}]({name})')
            elif _is_heading(block, body):
                level = 1 + (heading_sizes.index(round(block['size'])) > 0
                             if round(block['size']) in heading_sizes else 0)
                out.append(f'{"#" * (level + 1)} {block["text"]}')
            elif out and continues and _continues(previous, block['text']):
                out[-1] = _join(out[-1], _escape(block['text']))
            else:
                out.append(_escape(block['text']))
            continues = block['kind'] == 'text' and not _is_heading(block, body)
            previous = block['text']
    return '\n\n'.join(out) + '\n'


#
# INTERNAL
#
def _docling_markdown(pdf: Path, out: Path) -> Optional[str]:
    """docling's markdown for a PDF (images saved next to it), or ``None`` without docling."""
    if not docling_available():
        return None
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling_core.types.doc import ImageRefMode
    options = PdfPipelineOptions()
    options.do_formula_enrichment = True
    options.generate_picture_images = True
    options.images_scale = 2.0
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    result = converter.convert(str(pdf))
    out.mkdir(parents=True, exist_ok=True)
    path = out / 'paper.md'
    result.document.save_as_markdown(path, artifacts_dir=out / 'artifacts',
                                     image_mode=ImageRefMode.REFERENCED)
    return path.read_text(encoding='utf-8')


def _title(markdown: str) -> tuple[str, str]:
    """The paper's title, and the markdown without it.

    The title is the first heading if it is ``#`` (docling's title, the fallback's), or if it is
    unnumbered, not a known section name, and has little text under it (authors at most).
    """
    lines = markdown.split('\n')
    heads = [i for i, line in enumerate(lines) if HEADING_RE.match(line)]
    if not heads:
        return '', markdown
    first = HEADING_RE.match(lines[heads[0]])
    assert first is not None
    title = first['title'].strip()
    under = '\n'.join(lines[heads[0] + 1:heads[1] if len(heads) > 1 else len(lines)])
    if len(first['hashes']) == 1 or (
            not NUMBERED_RE.match(title) and title.strip(' .:').lower() not in TOP_TITLES
            and title.strip(' .:').lower() != 'introduction' and len(under.strip()) < 300):
        return title, '\n'.join(lines[:heads[0]] + lines[heads[0] + 1:])
    return '', markdown


def _relevel(markdown: str) -> str:
    """Level headings by their numbers (``2`` -> ``#``, ``2.1`` -> ``##``), dropping them."""
    lines = markdown.split('\n')
    numbered_seen = appendix = False
    out = []
    for line in lines:
        match = HEADING_RE.match(line)
        if not match:
            out.append(line)
            continue
        title = match['title'].strip()
        level = len(match['hashes'])
        numbered = NUMBERED_RE.match(title)
        lettered = LETTERED_RE.match(title) if numbered_seen else None
        named = APPENDIX_RE.match(title)
        if numbered:
            numbered_seen = True
            level, title = numbered['num'].count('.') + 1, numbered['title']
        elif named and not appendix:
            appendix = True
            out.append(APPENDIX_TOKEN)
            rest = LETTERED_RE.match(named['rest']) if named['rest'] else None
            if not named['rest']:
                continue
            level, title = 1, rest['title'] if rest else named['rest']
        elif lettered and (appendix or '.' not in lettered['num']):
            if not appendix:
                appendix = True
                out.append(APPENDIX_TOKEN)
            level, title = lettered['num'].count('.') + 1, lettered['title']
        elif title.strip(' .:').lower() in TOP_TITLES:
            level = 1
        else:
            level = 1 if level <= 2 else level - 1
        out.append(f'{"#" * min(level, 6)} {title}')
    return '\n'.join(out)


def _figures(markdown: str, base: Path, figures: Path, document: Document) -> str:
    """Save every image as ``figN.png`` and point the markdown at it."""
    figures.mkdir(parents=True, exist_ok=True)

    def replace(match: re.Match[str]) -> str:
        source = Path(match['src'])
        path = source if source.is_absolute() else base / source
        if not path.is_file():
            return f'<!-- ingest: check image not found: {match["src"]} -->'
        number = len(document.figures) + 1
        suffix = path.suffix.lower()
        name = f'fig{number}{suffix if suffix in WEB_SUFFIXES else ".png"}'
        if suffix in WEB_SUFFIXES:
            shutil.copyfile(path, figures / name)
        elif not _to_png(path, figures / name):
            return f'<!-- ingest: check image could not be converted: {path.name} -->'
        document.figures[name] = figures / name
        return f'![Figure {number}]({FIGURES_PLACEHOLDER}{name})'
    return IMAGE_RE.sub(replace, markdown)


def _captions(markdown: str) -> str:
    """A "Figure N ..." paragraph next to an image becomes its caption; "Table N ..." one above
    a table becomes a ``Table:`` caption."""
    blocks = markdown.split('\n\n')
    out: list[str] = []
    i = 0
    while i < len(blocks):
        block = blocks[i].strip()
        image = block.startswith('![') and '\n' not in block
        if image:
            before = out[-1] if out else ''
            after = blocks[i + 1].strip() if i + 1 < len(blocks) else ''
            if FIGURE_CAPTION_RE.match(after) and '\n|' not in after:
                out.append(f'{block}\n*{_one_line(FIGURE_CAPTION_RE.sub("", after))}*')
                i += 2
                continue
            if FIGURE_CAPTION_RE.match(before) and before.count('\n') < 3:
                out[-1] = f'{block}\n*{_one_line(FIGURE_CAPTION_RE.sub("", before))}*'
                i += 1
                continue
        if TABLE_CAPTION_RE.match(block) and i + 1 < len(blocks) and \
                blocks[i + 1].lstrip().startswith('|'):
            out.append('Table: ' + _one_line(TABLE_CAPTION_RE.sub('', block)))
            i += 1
            continue
        out.append(blocks[i])
        i += 1
    return '\n\n'.join(out)


def _block(block: dict[str, Any]) -> Optional[dict[str, Any]]:
    """A PyMuPDF block as ``{kind, text, size, bold, lines}`` or ``{kind: image, data, ext}``."""
    x0, y0, x1, y1 = block['bbox']
    if block.get('type') == 1:
        if min(x1 - x0, y1 - y0) < MIN_IMAGE_POINTS or not block.get('image'):
            return None
        ext = str(block.get('ext', 'png')).lower()
        data = block['image']
        if ext not in ('png', 'jpg', 'jpeg'):
            data, ext = _image_to_png(data), 'png'
            if data is None:
                return None
        return {'kind': 'image', 'data': data, 'ext': ext, 'text': ''}
    lines, sizes, bold, chars = [], Counter(), True, 0
    for line in block.get('lines', []):
        text = ''.join(span['text'] for span in line['spans'])
        if not text.strip():
            continue
        lines.append(text.strip())
        for span in line['spans']:
            if span['text'].strip():
                sizes[round(span['size'] * 2) / 2] += len(span['text'])
                chars += len(span['text'])
                bold = bold and (bool(span['flags'] & 16) or 'bold' in span['font'].lower())
    if not lines:
        return None
    text = lines[0]
    for line in lines[1:]:
        if text.endswith('-') and line[:1].islower():
            text = text[:-1] + line
        else:
            text += ' ' + line
    return {'kind': 'text', 'text': ' '.join(text.split()), 'size': sizes.most_common(1)[0][0],
            'bold': bold, 'lines': len(lines), 'sizes': sizes}


def _body_size(pages: list[list[Optional[dict[str, Any]]]]) -> float:
    total: Counter[float] = Counter()
    for page in pages:
        for block in page:
            if block and block['kind'] == 'text':
                total.update(block['sizes'])
    return total.most_common(1)[0][0] if total else 10.0


def _repeated_lines(pages: list[list[Optional[dict[str, Any]]]]) -> set[str]:
    """Running headers, footers and page numbers: short lines repeated on many pages."""
    counts: Counter[str] = Counter()
    for page in pages:
        counts.update({b['text'] for b in page if b and b['kind'] == 'text'
                       and len(b['text']) <= 80})
    repeated = {text for text, n in counts.items() if len(pages) >= 3 and n >= len(pages) / 2}
    numbers = {b['text'] for page in pages for b in page
               if b and b['kind'] == 'text' and re.fullmatch(r'\d{1,4}', b['text'])}
    return repeated | numbers


def _is_heading(block: dict[str, Any], body: float) -> bool:
    if block['kind'] != 'text' or block['lines'] > 2 or len(block['text']) > HEADING_MAX_CHARS:
        return False
    text = block['text']
    if not re.search(r'[A-Za-z]{2}', text) or (text.endswith('.') and
                                               not NUMBERED_RE.match(text)):
        return False
    return block['size'] >= body + 1.0 or (block['bold'] and block['size'] >= body - 0.5)


def _escape(text: str) -> str:
    text = re.sub(r'([\\`*_$<>\[\]])', r'\\\1', text)
    return re.sub(r'^(#|\d+\.|[-+]\s)', r'\\\1', text)


def _join_paragraphs(markdown: str) -> str:
    """Join paragraphs that a page or column break split (``prob-`` + ``lem``)."""
    blocks = markdown.split('\n\n')
    out: list[str] = []
    for block in blocks:
        prose = bool(block) and not re.match(r'^\s*([#|!<$*\-+>`]|\d+\.|Table:)', block)
        if out and prose and out[-1] and not re.match(r'^\s*([#|!<$>`]|Table:)', out[-1]) \
                and _continues(out[-1].rstrip(), block.lstrip()):
            out[-1] = _join(out[-1].rstrip(), block.lstrip())
        else:
            out.append(block)
    return '\n\n'.join(out)


def _continues(previous: str, text: str) -> bool:
    """Whether a text block carries on the paragraph before it (split by a page or column)."""
    return previous.endswith('-') or (not re.search(r'[.!?:)\]"”]$', previous)
                                      and text[:1].islower())


def _join(previous: str, text: str) -> str:
    if previous.endswith('-') and text[:1].islower():
        return previous[:-1] + text
    return f'{previous} {text}'


def _one_line(text: str) -> str:
    return ' '.join(text.split())


def _to_png(path: Path, target: Path) -> bool:
    data = _image_to_png(path.read_bytes())
    if data is None:
        return False
    target.write_bytes(data)
    return True


def _image_to_png(data: bytes) -> Optional[bytes]:
    try:
        import pymupdf
        return pymupdf.Pixmap(data).tobytes('png')
    except Exception:  # noqa: BLE001 - an image PyMuPDF cannot read is skipped
        return None
