"""
Search

The search index of an edition (``search-index.js``): each page's text, cut into sections at
its ``#``, ``##`` and ``###`` headings, so the reader's search box can list matches with some
context and jump to them (``static/js/search.js``).

Each section keeps ``text``, the prose a reader sees (headings, paragraphs, lists, tables, box
titles, captions, code), and ``math``, the TeX source of its equations in order. Each equation
leaves one placeholder character (:data:`MATH_MARK`) in ``text``, where the reader shows it
rendered in a result's context. The prose is what the page highlights; the maths can only be
found through the results panel. Image alt text is left out: it is not on the page. Blocks are
separated by a newline, and other runs of whitespace become one space, so that the counts of
matches agree with the ones the reader finds in the page.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import json
import re
from html.parser import HTMLParser
from typing import Any, Callable, Optional, Sequence

#
# CONSTANTS
#
SEARCH_SCRIPT: str = 'search-index.js'
SECTION_TAGS: frozenset[str] = frozenset({'h1', 'h2', 'h3'})
BLOCK_TAGS: frozenset[str] = frozenset({
    'address', 'article', 'aside', 'blockquote', 'br', 'dd', 'details', 'div', 'dl', 'dt',
    'figcaption', 'figure', 'footer', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hr', 'li',
    'main', 'nav', 'ol', 'p', 'pre', 'section', 'summary', 'table', 'tbody', 'td', 'tfoot', 'th',
    'thead', 'tr', 'ul'})
SKIP_TAGS: frozenset[str] = frozenset({'script', 'style', 'template', 'svg', 'button'})
SKIP_CLASSES: frozenset[str] = frozenset({'no-annotate'})
MATH_CLASS: str = 'math'
VOID_TAGS: frozenset[str] = frozenset({
    'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'source',
    'track', 'wbr'})
MATH_MARK: str = '\ue000'
SPACE_RE: re.Pattern[str] = re.compile(r'[ \t\r\f\v ]+')
BLANK_LINES_RE: re.Pattern[str] = re.compile(r' *\n[ \n]*')


#
# PUBLIC
#
def page_sections(body_html: str) -> list[dict[str, Any]]:
    """Cut a page's article HTML into sections at its ``h1``-``h3`` headings.

    Args:
        body_html: The rendered article.

    Returns:
        One ``{"anchor", "heading", "text", "math"}`` per section, in page order (``math``:
        a list of TeX strings, one per :data:`MATH_MARK` in ``text``). The first is
        the text before the first heading (dropped when empty); ``anchor`` is the heading's id
        (``''`` if it has none).
    """
    parser = _SectionParser()
    parser.feed(body_html)
    parser.close()
    sections = parser.finish()
    if sections and not sections[0]['heading'] and not (sections[0]['text']
                                                        or sections[0]['math']):
        sections = sections[1:]
    return sections


def search_index(pages: Sequence[Any], name: Callable[[Any], str]) -> dict[str, Any]:
    """The search index of an edition's pages.

    Args:
        pages: Rendered pages (with ``filename``, ``label``, ``title`` and ``body_html``), in
            reading order.
        name: Gives a page's display name (its label and title, as the contents show it).

    Returns:
        ``{"pages": [{"file", "label", "title", "name", "sections": [...]}]}``.
    """
    return {'pages': [{'file': page.filename, 'label': page.label, 'title': page.title,
                       'name': name(page), 'sections': page_sections(page.body_html)}
                      for page in pages]}


def search_script(index: dict[str, Any]) -> str:
    """The ``search-index.js`` text for an index: it sets ``window.DECKBOOK_SEARCH``."""
    text = json.dumps(index, ensure_ascii=False, separators=(',', ':'))
    return f'window.DECKBOOK_SEARCH = {text.replace("</", "<" + chr(92) + "/")};\n'


#
# INTERNAL
#
class _SectionParser(HTMLParser):
    """Collects prose and maths per section (see :func:`page_sections`)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool, bool]] = []   # (tag, skipped, maths)
        self.sections: list[dict[str, Any]] = [self._section('', '')]
        self.in_heading: Optional[str] = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        attr = dict(attrs)
        classes = set((attr.get('class') or '').split())
        skipped = self._skipped() or tag in SKIP_TAGS or bool(classes & SKIP_CLASSES)
        maths = self._maths() or MATH_CLASS in classes
        if tag in SECTION_TAGS and not skipped and not maths:
            self.sections.append(self._section(attr.get('id') or '', tag))
            self.in_heading = tag
        if tag in BLOCK_TAGS and not skipped:
            self._block()
        if maths and not self._maths() and not skipped:   # an equation: one mark in the prose
            self.sections[-1]['text'].append(MATH_MARK)
            self.sections[-1]['math'].append('')
        if tag not in VOID_TAGS:
            self.stack.append((tag, skipped, maths))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS and self.stack and self.stack[-1][0] == tag:
            self.stack.pop()

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                skipped = self.stack[i][1]
                del self.stack[i:]
                break
        else:
            return
        if tag in BLOCK_TAGS and not skipped:
            self._block()
        if tag == self.in_heading:
            self.in_heading = None

    def handle_data(self, data: str) -> None:
        if self._skipped():
            return
        self._add(data, maths=self._maths())

    def finish(self) -> list[dict[str, Any]]:
        out = []
        for s in self.sections:
            text = BLANK_LINES_RE.sub('\n', SPACE_RE.sub(' ', ''.join(s['text']))).strip()
            math = [m.strip() for m in s['math']]
            heading = SPACE_RE.sub(' ', ''.join(s['heading'])).strip()
            out.append({'anchor': s['anchor'], 'heading': heading, 'text': text, 'math': math})
        return out

    @staticmethod
    def _section(anchor: str, tag: str) -> dict[str, Any]:
        return {'anchor': anchor, 'tag': tag, 'heading': [], 'text': [], 'math': []}

    def _skipped(self) -> bool:
        return bool(self.stack) and self.stack[-1][1]

    def _maths(self) -> bool:
        return bool(self.stack) and self.stack[-1][2]

    def _block(self) -> None:
        self.sections[-1]['text'].append('\n')

    def _add(self, data: str, maths: bool) -> None:
        section = self.sections[-1]
        if self.in_heading:
            section['heading'].append(data)
        if maths:
            section['math'][-1] += data
        else:
            section['text'].append(data.replace('\n', ' '))
