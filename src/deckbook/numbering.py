"""
Numbering

Numbers for the paper layout: subsections, figures and tables, and cross-references to them
(used by :mod:`deckbook.render`).

In a paper source:

- a figure is an image alone on its line, optionally labelled, with its caption on the next
  lines: ``![Plots](figures/map.png) {#fig:map}`` then ``*Caption.*``;
- a table caption is a paragraph starting ``Table:`` just above the table, optionally labelled:
  ``Table: Plot-level targets. {#tab:targets}``;
- a page title or subsection can be labelled too: ``## Plot means {#sec:means}``;
- ``@fig:map``, ``@tab:targets`` and ``@sec:means`` in the text become links reading "Fig. 3",
  "Table 1" and "Section 4.2" (or "Appendix A.1"): to the figure or table itself (anchor
  ``fig-map``, ``tab-targets``), to the subsection's heading, or to the page.

Subsections (``##``) are numbered ``<page>.<n>`` on numbered pages. Figures and tables are
numbered through the main text (1, 2, …) and separately through each appendix part (A.1,
A.2, …; B.1, …).

License: BSD 3-Clause
"""
#
# IMPORTS
#
import re
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence


#
# CONSTANTS
#
KEY_PATTERN: str = r'(?:fig|tab|sec):[A-Za-z0-9_-]+'
LABEL_RE: re.Pattern[str] = re.compile(r'\s*\{#(?P<key>' + KEY_PATTERN + r')\}\s*$')
FIGURE_LINE_RE: re.Pattern[str] = re.compile(r'^!\[[^\]]*\]\([^)\s]+\)\s*(\{#[^}]*\})?\s*$')
TABLE_CAPTION_RE: re.Pattern[str] = re.compile(r'^Table:\s+\S')
HEADING_RE: re.Pattern[str] = re.compile(r'^(?P<hashes>#{1,2})\s+\S')
CODE_FENCE_RE: re.Pattern[str] = re.compile(r'^\s*(```|~~~)')
REF_RE: re.Pattern[str] = re.compile(r'@(?P<key>' + KEY_PATTERN + r')')
APPENDIX_PREFIX: str = 'A'
FIGURE_WORD: str = 'Fig.'
TABLE_WORD: str = 'Table'


#
# PUBLIC
#
@dataclass
class NumberedPage:
    """One page after numbering.

    Attributes:
        text: The source with labels removed and references written out.
        sections: The number of each ``##`` heading, in order (``''``: not numbered).
        figures: The number of each figure, in order (``'3'``, ``'A.1'``).
        tables: The number of each table caption, in order.
        figure_ids: The anchor id of each figure, in order (``''``: not labelled).
        table_ids: The anchor id of each table caption, in order (``''``: not labelled).
    """
    text: str
    sections: list[str] = field(default_factory=list)
    figures: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    figure_ids: list[str] = field(default_factory=list)
    table_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PageSource:
    """What numbering needs to know about one page.

    Attributes:
        stem: The page id, for messages.
        label: Its section label (``'4'``, ``'A.1'``, ``'A'`` for an appendix part's front page,
            ``''`` for the title page or an unnumbered page).
        numbered: Whether its title and subsections carry numbers.
        text: Its markdown source.
        appendix: Whether it is in the appendix (figures and tables there are numbered
            ``<part>.1``, ``<part>.2``…, and references to it say "Appendix").
        divider: Whether it is a part's front page with subsections (its ``##`` headings get no
            numbers).
        part: Its appendix part's label.
    """
    stem: str
    label: str
    numbered: bool
    text: str
    appendix: bool = False
    divider: bool = False
    part: str = ''


def strip_label(text: str) -> str:
    """Remove a trailing ``{#fig:…}`` / ``{#tab:…}`` / ``{#sec:…}`` label from a line.

    Args:
        text: A heading, image or caption line.

    Returns:
        The line without its label.
    """
    return LABEL_RE.sub('', text)


def anchor_id(key: str) -> str:
    """The anchor id of a labelled figure or table: ``fig:map`` -> ``fig-map``.

    Args:
        key: The label.

    Returns:
        The id.
    """
    return key.replace(':', '-')


def number_pages(pages: Sequence[PageSource], slug: Optional[Callable[[str], str]] = None,
                 where: str = 'paper') -> tuple[list[NumberedPage], list[str]]:
    """Number the subsections, figures and tables of a paper, and resolve its references.

    Args:
        pages: The paper's pages in reading order (title page first, appendix last).
        slug: Heading text -> its anchor id (the build's); without it a reference to a
            subsection links to its page.
        where: Name of the edition, put before page stems in messages.

    Returns:
        The numbered pages, in the same order, and one message per problem (a label used twice,
        or a reference to a label that doesn't exist; such a reference is left as written).
    """
    numbered: list[NumberedPage] = []
    refs: dict[str, tuple[str, str]] = {}
    problems: list[str] = []
    counters = {'figure': 0, 'table': 0, 'appendix figure': 0, 'appendix table': 0}
    for page in pages:
        result = _number_page(page, counters, refs, problems, slug, where)
        numbered.append(result)
    for page, result in zip(pages, numbered):
        result.text = _resolve(result.text, f'{where}/{page.stem}', refs, problems)
    return numbered, problems


#
# INTERNAL
#
def _number_page(page: PageSource, counters: dict[str, int],
                 refs: dict[str, tuple[str, str]], problems: list[str],
                 slug: Optional[Callable[[str], str]], where: str) -> NumberedPage:
    """Number one page; labels found go into ``refs`` and counters carry on across pages."""
    appendix = (page.part or APPENDIX_PREFIX) if page.appendix else ''
    section_ok = page.numbered and bool(page.label) and not page.divider
    result = NumberedPage('')
    out: list[str] = []
    subsection = 0
    in_code = False
    lines = page.text.splitlines()
    stem = f'{where}/{page.stem}'
    for i, line in enumerate(lines):
        if CODE_FENCE_RE.match(line):
            in_code = not in_code
        label = None if in_code else LABEL_RE.search(line)
        key = label['key'] if label else ''
        if in_code:
            out.append(line)
            continue
        heading = HEADING_RE.match(line)
        if heading:
            number = page.label if len(heading['hashes']) == 1 and section_ok else ''
            if len(heading['hashes']) == 2:
                subsection += 1
                number = f'{page.label}.{subsection}' if section_ok else ''
                result.sections.append(number)
            title = strip_label(line).lstrip('#').strip()
            fragment = slug(title) if slug and len(heading['hashes']) == 2 else ''
            _add_ref(refs, key, _section_ref(number, bool(appendix)),
                     _target(page.stem, fragment),
                     stem, problems)
            out.append(strip_label(line))
        elif FIGURE_LINE_RE.match(line):
            number = _next(counters, 'figure', appendix)
            result.figures.append(number)
            result.figure_ids.append(anchor_id(key) if key else '')
            _add_ref(refs, key, f'{FIGURE_WORD} {number}',
                     _target(page.stem, anchor_id(key) if key else ''), stem, problems)
            out += _padded(out, strip_label(line).rstrip())
        elif TABLE_CAPTION_RE.match(line):
            number = _next(counters, 'table', appendix)
            result.tables.append(number)
            result.table_ids.append(anchor_id(key) if key else '')
            _add_ref(refs, key, f'{TABLE_WORD} {number}',
                     _target(page.stem, anchor_id(key) if key else ''), stem, problems)
            out += _padded(out, strip_label(line).rstrip())
            if i + 1 < len(lines) and lines[i + 1].strip():
                out.append('')
        else:
            out.append(line)
    result.text = '\n'.join(out) + ('\n' if page.text.endswith('\n') else '')
    return result


def _next(counters: dict[str, int], kind: str, appendix: str) -> str:
    """The next figure or table number: ``'3'`` in the main text, ``'B.1'`` in appendix part
    ``B`` (``appendix``: the part's label, ``''`` in the main text)."""
    name = f'appendix {appendix} {kind}' if appendix else kind
    counters[name] = counters.get(name, 0) + 1
    return f'{appendix}.{counters[name]}' if appendix else str(counters[name])


def _padded(out: list[str], line: str) -> list[str]:
    """The line, after a blank line if needed, so it starts its own paragraph."""
    return [line] if not out or not out[-1].strip() else ['', line]


def _section_ref(number: str, appendix: bool) -> str:
    if not number:
        return ''
    word = 'Appendix' if appendix else 'Section'
    return f'{word} {number}'


def _target(stem: str, fragment: str) -> str:
    """Link target of a label: its page, and the anchor on it if any."""
    return f'{stem}.html#{fragment}' if fragment else f'{stem}.html'


def _add_ref(refs: dict[str, tuple[str, str]], key: str, text: str, target: str, stem: str,
             problems: list[str]) -> None:
    if not key:
        return
    if key in refs:
        problems.append(f'{stem}: label {key!r} is used twice')
    elif not text:
        problems.append(f'{stem}: label {key!r} is on an unnumbered heading')
    else:
        refs[key] = (text, target)


def _resolve(text: str, stem: str, refs: dict[str, tuple[str, str]],
             problems: list[str]) -> str:
    """Write out every ``@key`` reference outside code blocks, as a link to its target."""
    out: list[str] = []
    in_code = False
    for line in text.split('\n'):
        if CODE_FENCE_RE.match(line):
            in_code = not in_code
        if not in_code:
            for match in REF_RE.finditer(line):
                if match['key'] not in refs:
                    problems.append(f'{stem}: reference to unknown label {match["key"]!r}')
            line = REF_RE.sub(lambda m: _link(refs, m), line)
        out.append(line)
    return '\n'.join(out)


def _link(refs: dict[str, tuple[str, str]], match: re.Match[str]) -> str:
    """A known reference as a markdown link; an unknown one left as written."""
    if match['key'] not in refs:
        return match.group(0)
    text, target = refs[match['key']]
    return f'[{text}]({target})'
