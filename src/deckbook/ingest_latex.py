"""
Ingest LaTeX

Convert a paper's LaTeX source into a :class:`deckbook.ingest.Document`.

A LaTeX pass runs first:

- ``\\input``/``\\include`` files are inlined and comments dropped;
- every ``\\label`` gets a kind (section, figure, table, equation);
- numbered equations become ``\\[ ... \\tag{n} \\]`` (KaTeX numbers nothing by itself), so
  ``\\eqref`` becomes ``(n)``;
- figures and tables are cut out with their captions and labels, to come back as deckbook's
  ``![...](...){#fig:x}`` + caption and ``Table: caption {#tab:x}``;
- ``\\ref``, ``\\autoref`` and ``\\cref`` to sections, figures and tables become deckbook
  references (``@sec:x``, ``@fig:x``, ``@tab:x``);
- citations: with a ``.bib``, pandoc's citeproc formats them and adds a reference list; with
  only ``\\bibitem``s (a ``.bbl``), they become ``[1]``, ``[2, 3]`` and a numbered list; with
  neither, the keys stay as ``[key]`` and are marked for checking.

Then pandoc converts the rest to markdown, and the result is split into sections. Figures are
copied, PDF figures rendered to PNG (PyMuPDF, else ``pdftocairo``) and EPS ones converted with
Ghostscript if it is installed.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

from deckbook.ingest import (APPENDIX_TOKEN, FIGURES_PLACEHOLDER, Document, IngestError,
                             split_sections)


#
# CONSTANTS
#
PANDOC_TO: str = ('markdown-grid_tables-multiline_tables-simple_tables-raw_attribute-fenced_divs'
                  '-native_divs-native_spans-bracketed_spans-link_attributes-subscript'
                  '-superscript-smart-fancy_lists-startnum-example_lists-definition_lists'
                  '-line_blocks-inline_code_attributes-fenced_code_attributes')
TOOL_TIMEOUT_SECONDS: int = 300
MAX_INPUT_DEPTH: int = 10
MAIN_NAMES: tuple[str, ...] = ('main', 'ms', 'paper', 'article', 'manuscript')
IMAGE_SUFFIXES: tuple[str, ...] = ('.png', '.jpg', '.jpeg', '.gif', '.svg', '.pdf', '.eps', '.ps')
WEB_SUFFIXES: frozenset[str] = frozenset({'.png', '.jpg', '.jpeg', '.gif', '.svg'})
RENDER_ZOOM: float = 2.0
FIGURE_ENVS: tuple[str, ...] = ('figure', 'figure*', 'wrapfigure', 'SCfigure', 'subfigure')
TABLE_ENVS: tuple[str, ...] = ('table', 'table*', 'wraptable')
MATH_ENVS: tuple[str, ...] = ('equation', 'align', 'gather', 'multline', 'eqnarray', 'flalign',
                              'alignat')
MULTI_ROW: dict[str, str] = {'align': 'aligned', 'flalign': 'aligned', 'eqnarray': 'aligned',
                             'gather': 'gathered', 'multline': 'gathered', 'alignat': 'alignedat'}
SECTION_CMDS: str = r'(?:part|chapter|section|subsection|subsubsection|paragraph)'
COMMENT_RE: re.Pattern[str] = re.compile(r'(?<!\\)%.*$', re.M)
COMMENT_ENV_RE: re.Pattern[str] = re.compile(r'\\begin\{comment\}.*?\\end\{comment\}', re.S)
INPUT_RE: re.Pattern[str] = re.compile(r'\\(?:input|include)\s*\{(?P<path>[^}]+)\}')
DOCUMENT_RE: re.Pattern[str] = re.compile(
    r'\\begin\{document\}(?P<body>.*?)(?:\\end\{document\}|$)', re.S)
SCAN_RE: re.Pattern[str] = re.compile(
    r'\\begin\{(?P<begin>[^}]+)\}|\\end\{(?P<end>[^}]+)\}|\\label\{(?P<label>[^}]+)\}'
    rf'|\\(?P<section>{SECTION_CMDS})\*?\s*[\[{{]|(?P<blank>\n[ \t]*\n)')
LABEL_RE: re.Pattern[str] = re.compile(r'\\label\{(?P<key>[^}]+)\}')
NOTAG_RE: re.Pattern[str] = re.compile(r'\\(?:nonumber|notag)\b')
TAG_RE: re.Pattern[str] = re.compile(r'\\tag\*?\{(?P<tag>[^}]*)\}')
MATH_RE: re.Pattern[str] = re.compile(
    r'\\begin\{(?P<env>' + '|'.join(MATH_ENVS) + r')(?P<star>\*?)\}(?P<arg>\{\d+\})?'
    r'(?P<body>.*?)\\end\{(?P=env)(?P=star)\}', re.S)
FLOAT_RE: re.Pattern[str] = re.compile(
    r'\\begin\{(?P<env>' + '|'.join(re.escape(e) for e in FIGURE_ENVS + TABLE_ENVS) + r')\}'
    r'(?:\[[^\]]*\])?(?:\{[^}]*\})?(?P<body>.*?)\\end\{(?P=env)\}', re.S)
GRAPHICS_RE: re.Pattern[str] = re.compile(
    r'\\includegraphics\*?\s*(?:\[[^\]]*\])?\s*\{(?P<src>[^}]+)\}')
GRAPHICSPATH_RE: re.Pattern[str] = re.compile(
    r'\\graphicspath\s*\{(?P<paths>(?:\s*\{[^}]*\})+)\s*\}')
REF_WORDS: str = (r'(?:Figures?|Figs?\.|Tables?|Tabs?\.|Sections?|Secs?\.|Appendix|Appendices|'
                  r'Chapters?|Ch\.|§|Equations?|Eqs?\.|Eqns?\.)')
REF_RE: re.Pattern[str] = re.compile(
    rf'(?:(?P<word>{REF_WORDS})(?:\s|~)*)?\\(?P<cmd>eqref|ref|autoref|cref|Cref|cpageref|'
    r'pageref|nameref|vref|Vref|subref)\*?\{(?P<keys>[^}]*)\}')
CITE_RE: re.Pattern[str] = re.compile(
    r'\\(?:cite|citep|citet|citealp|citealt|citenum|parencite|textcite|autocite|footcite|'
    r'supercite|nocite)\*?\s*(?:\[[^\]]*\]\s*){0,2}\{(?P<keys>[^}]*)\}')
BIBLIOGRAPHY_RE: re.Pattern[str] = re.compile(r'\\bibliography\s*\{(?P<names>[^}]*)\}')
BIBRESOURCE_RE: re.Pattern[str] = re.compile(
    r'\\addbibresource\s*(?:\[[^\]]*\])?\{(?P<name>[^}]*)\}')
THEBIB_RE: re.Pattern[str] = re.compile(
    r'\\begin\{thebibliography\}\{[^}]*\}(?P<body>.*?)\\end\{thebibliography\}', re.S)
BIBITEM_RE: re.Pattern[str] = re.compile(r'\\bibitem\s*(?:\[[^\]]*\])?\s*\{(?P<key>[^}]+)\}')
BIB_COMMANDS_RE: re.Pattern[str] = re.compile(
    r'\\(?:bibliographystyle\{[^}]*\}|printbibliography(?:\[[^\]]*\])?)')
TOKEN_RE: re.Pattern[str] = re.compile(r'DB(?P<kind>REF|CITE|CHECK)(?P<n>\d+)X')
FIGURE_BLOCK_RE: re.Pattern[str] = re.compile(
    r'DBFIG(?P<n>\d+)X\n\n(?:(?P<caption>.*?)\n\n)?DBFIGEND(?P=n)X', re.S)
TABLE_BLOCK_RE: re.Pattern[str] = re.compile(
    r'DBTAB(?P<n>\d+)X\n\n(?:(?P<caption>.*?)\n\n)?DBTABEND(?P=n)X(?P<after>\n\n\s*<table)?',
    re.S)
IMAGE_RE: re.Pattern[str] = re.compile(r'!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)\)(?:\{[^}]*\})?')
LOCAL_LINK_RE: re.Pattern[str] = re.compile(r'(?<!!)\[(?P<text>[^\]]+)\]\(#[^)]*\)')
DISPLAY_MATH_RE: re.Pattern[str] = re.compile(r'[ \t]*\$\$(?P<math>.+?)\$\$[ \t]*', re.S)
HEADING_ATTRS_RE: re.Pattern[str] = re.compile(
    r'^(?P<head>#{1,6}[ \t]+.*?)[ \t]*\{(?P<attrs>[^{}\n]*)\}[ \t]*$', re.M)
KEY_CHARS_RE: re.Pattern[str] = re.compile(r'[^A-Za-z0-9_-]+')
KIND_WORDS: dict[str, str] = {'sec': 'Section', 'fig': 'Fig.', 'tab': 'Table', 'eq': 'Eq.'}


#
# PUBLIC
#
def convert(folder: Path, work: Path) -> Document:
    """Convert a LaTeX source folder.

    Args:
        folder: The unpacked source.
        work: An empty folder for intermediate files and the converted figures.

    Returns:
        The document (its figures point into ``work``).

    Raises:
        IngestError: If there is no main ``.tex`` file, or pandoc is missing or fails.
    """
    main = find_main_tex(folder)
    work.mkdir(parents=True, exist_ok=True)
    latex = _Latex(main, folder, work)
    tex = latex.prepare()
    (work / 'main.tex').write_text(tex, encoding='utf-8')
    command = ['pandoc', str(work / 'main.tex'), '-f', 'latex', '-t', PANDOC_TO, '-s',
               '--markdown-headings=atx', '--wrap=none', '--sandbox',
               f'--resource-path={main.parent}']
    if latex.bib_files:
        command += ['--citeproc', '-M', 'reference-section-title=References']
        command += [f'--bibliography={path}' for path in latex.bib_files]
    markdown = _run(command)
    meta, markdown = _front_matter(markdown)
    markdown = latex.finish(markdown)
    front, sections = split_sections(markdown)
    document = Document(
        title=_plain(meta.get('title', '')), authors=_authors(meta.get('author')),
        abstract=str(meta.get('abstract', '') or ''), front=front, sections=sections,
        figures=latex.figure_files, method=f'LaTeX ({main.name}, pandoc)', notes=latex.notes)
    return document


def find_main_tex(folder: Path) -> Path:
    """The main ``.tex`` file of a source folder.

    It has ``\\documentclass`` and ``\\begin{document}``; among several, ``main.tex`` (or
    ``ms.tex``, ``paper.tex``, ...) wins, then the largest.

    Raises:
        IngestError: If there is none.
    """
    candidates = []
    for path in sorted(folder.rglob('*.tex')):
        text = COMMENT_RE.sub('', path.read_text(encoding='utf-8', errors='replace'))
        if '\\documentclass' in text and '\\begin{document}' in text:
            candidates.append(path)
    if not candidates:
        raise IngestError(f'{folder}: no .tex file with \\documentclass and \\begin{{document}}')
    named = [p for p in candidates if p.stem.lower() in MAIN_NAMES]
    return (named or sorted(candidates, key=lambda p: -p.stat().st_size))[0]


#
# INTERNAL
#
@dataclass
class _Float:
    kind: str
    key: str = ''
    sources: list[str] = field(default_factory=list)


class _Latex:
    """The LaTeX pass before pandoc, and the markdown pass after it."""

    def __init__(self, main: Path, folder: Path, work: Path) -> None:
        self.main, self.folder, self.work = main, folder.resolve(), work
        self.notes: list[str] = []
        self.kinds: dict[str, str] = {}
        self.keys: dict[str, str] = {}
        self.equations: dict[str, str] = {}
        self.tokens: list[str] = []
        self.floats: list[_Float] = []
        self.figure_files: dict[str, Path] = {}
        self.converted: dict[Path, Optional[str]] = {}
        self.bib_files: list[Path] = []
        self.bibitems: dict[str, int] = {}
        self.graphics_dirs: list[Path] = [main.parent]
        self.deep_titles: dict[str, str] = {}
        self.equation_count = 0

    def prepare(self) -> str:
        """The LaTeX to give pandoc."""
        text = self._inline(self.main.read_text(encoding='utf-8', errors='replace'),
                            self.main.parent, 0)
        match = DOCUMENT_RE.search(text)
        if not match:
            raise IngestError(f'{self.main}: no \\begin{{document}}')
        preamble, body = text[:match.start()], match['body']
        for paths in GRAPHICSPATH_RE.finditer(preamble):
            for path in re.findall(r'\{([^}]*)\}', paths['paths']):
                self.graphics_dirs.append(self.main.parent / path)
        self._scan_labels(body)
        body = self._bibliography(body)
        body = MATH_RE.sub(self._equation, body)
        body = FLOAT_RE.sub(self._float, body)
        body = REF_RE.sub(self._ref, body)
        body = re.sub(r'\\appendix\b', f'\n\n{APPENDIX_TOKEN}\n\n', body)
        body = LABEL_RE.sub(self._label, body)
        return preamble + '\\begin{document}' + body + '\\end{document}\n'

    def finish(self, markdown: str) -> str:
        """Put the figures, tables, references and marks into pandoc's markdown."""
        markdown = HEADING_ATTRS_RE.sub(self._heading, markdown)
        sections = set(re.findall(r'^#{1,2}[ \t]+.*\{#(sec:[^}\s]+)\}[ \t]*$', markdown,
                                  re.M))
        markdown = FIGURE_BLOCK_RE.sub(self._figure_block, markdown)
        markdown = TABLE_BLOCK_RE.sub(self._table_block, markdown)
        markdown = IMAGE_RE.sub(self._image, markdown)
        markdown = LOCAL_LINK_RE.sub(lambda m: m['text'], markdown)
        markdown = re.sub(r'<span id="[^"]*"(?: data-label="[^"]*")?></span>\s?', '', markdown)
        markdown = TOKEN_RE.sub(lambda m: self._token_value(m, sections), markdown)
        markdown = DISPLAY_MATH_RE.sub(
            lambda m: '\n\n$$\n' + m['math'].strip() + '\n$$\n\n', markdown)
        markdown = re.sub(r'^[ \t]*</?div\b[^>]*>[ \t]*$', '', markdown, flags=re.M)
        markdown = re.sub(r'^[ \t]+(?=\n)', '', markdown, flags=re.M)
        return re.sub(r'\n{3,}', '\n\n', markdown).strip() + '\n'

    # The LaTeX pass

    def _inline(self, text: str, base: Path, depth: int) -> str:
        text = COMMENT_ENV_RE.sub('', COMMENT_RE.sub('', text))
        if depth >= MAX_INPUT_DEPTH:
            return text

        def replace(match: re.Match[str]) -> str:
            name = match['path'].strip()
            for path in (base / name, base / f'{name}.tex', self.main.parent / name,
                         self.main.parent / f'{name}.tex'):
                resolved = path.resolve()
                if resolved.is_relative_to(self.folder) and resolved.is_file():
                    inner = resolved.read_text(encoding='utf-8', errors='replace')
                    return self._inline(inner, resolved.parent, depth + 1)
            return self._check(f'\\input{{{name}}}: file not found')
        return INPUT_RE.sub(replace, text)

    def _scan_labels(self, body: str) -> None:
        stack: list[str] = []
        after_section = False
        for match in SCAN_RE.finditer(body):
            if match['begin']:
                stack.append(match['begin'])
            elif match['end']:
                if match['end'] in stack:
                    del stack[len(stack) - 1 - stack[::-1].index(match['end']):]
            elif match['section']:
                after_section = True
            elif match['blank']:
                after_section = False
            elif match['label']:
                key = match['label'].strip()
                envs = [e.rstrip('*') for e in stack]
                if any(e in ('figure', 'wrapfigure', 'SCfigure', 'subfigure') for e in envs):
                    kind = 'fig'
                elif any(e in ('table', 'wraptable') for e in envs):
                    kind = 'tab'
                elif any(e in MATH_ENVS or e in MULTI_ROW.values() or e == 'split'
                         for e in envs):
                    kind = 'eq'
                elif after_section and all(e == 'document' for e in envs):
                    kind = 'sec'
                else:
                    kind = 'other'
                self.kinds.setdefault(key, kind)
                if kind in ('sec', 'fig', 'tab'):
                    self.keys.setdefault(key, self._new_key(kind, key))

    def _new_key(self, kind: str, key: str) -> str:
        base = key.split(':', 1)[1] if ':' in key else key
        slug = KEY_CHARS_RE.sub('-', base).strip('-') or 'x'
        new, n = f'{kind}:{slug}', 2
        while new in self.keys.values():
            new, n = f'{kind}:{slug}-{n}', n + 1
        return new

    def _bibliography(self, body: str) -> str:
        names = [n.strip() for m in BIBLIOGRAPHY_RE.finditer(body) for n in m['names'].split(',')]
        names += [m['name'].strip() for m in BIBRESOURCE_RE.finditer(body)]
        bibs = [p for n in names for p in (self.main.parent / (n if n.endswith('.bib')
                                                                else f'{n}.bib'),)
                if p.resolve().is_file() and p.resolve().is_relative_to(self.folder)]
        if bibs:
            self.bib_files = [p.resolve() for p in bibs]
            return BIB_COMMANDS_RE.sub('', BIBRESOURCE_RE.sub('', body))
        items = THEBIB_RE.search(body)
        bbl = self.main.with_suffix('.bbl')
        if not items and not bbl.is_file():
            others = sorted(self.main.parent.glob('*.bbl'))
            bbl = others[0] if len(others) == 1 else bbl
        entries = items['body'] if items else (
            bbl.read_text(encoding='utf-8', errors='replace') if bbl.is_file() else '')
        parts = BIBITEM_RE.split(entries)
        if len(parts) > 1:
            listing = []
            for i in range(1, len(parts), 2):
                key, text = parts[i].strip(), parts[i + 1]
                text = THEBIB_RE.sub('', text).replace('\\end{thebibliography}', '')
                text = re.sub(r'\\newblock\b', ' ', text).strip()
                self.bibitems[key] = len(self.bibitems) + 1
                listing.append(f'\\item {text}')
            references = ('\n\\section*{References}\n\\begin{enumerate}\n'
                          + '\n'.join(listing) + '\n\\end{enumerate}\n')
            body = THEBIB_RE.sub(lambda _: references, body) if items else \
                BIBLIOGRAPHY_RE.sub(lambda _: references, body, count=1)
        elif names or '\\cite' in body:
            self.notes.append('no .bib or .bbl found: citations are left as [key]')
        body = BIB_COMMANDS_RE.sub('', BIBLIOGRAPHY_RE.sub('', body))
        return CITE_RE.sub(self._cite, body)

    def _cite(self, match: re.Match[str]) -> str:
        keys = [k.strip() for k in match['keys'].split(',') if k.strip()]
        if match.group(0).startswith('\\nocite'):
            return ''
        if self.bibitems:
            numbers = [str(self.bibitems[k]) if k in self.bibitems else f'{k}?' for k in keys]
            missing = [k for k in keys if k not in self.bibitems]
            text = '[' + ', '.join(numbers) + ']'
            if missing:
                return self._token(text) + self._check(f'citation not found: {", ".join(missing)}')
            return self._token(text)
        return self._token('[' + ', '.join(keys) + ']') + self._check('citation without a '
                                                                      'reference list')

    def _equation(self, match: re.Match[str]) -> str:
        env, star, body = match['env'], match['star'], match['body']
        if env == 'equation':
            labels = LABEL_RE.findall(body)
            tag = TAG_RE.search(body)
            clean = LABEL_RE.sub('', body).strip()
            if tag:
                number = tag['tag']
            elif star or NOTAG_RE.search(body):
                number = ''
            else:
                number = self._next_equation()
                clean += f' \\tag{{{number}}}'
            for label in labels:
                self.equations[label.strip()] = number
            return f'\\[ {NOTAG_RE.sub("", clean)} \\]'
        rows = _split_rows(body)
        numbers: list[str] = []
        clean_rows = []
        for i, row in enumerate(rows):
            labels = LABEL_RE.findall(row)
            tag = TAG_RE.search(row)
            numbered = not star and not NOTAG_RE.search(row) and (
                env != 'multline' or i == len(rows) - 1)
            number = tag['tag'] if tag else (self._next_equation() if numbered else '')
            if number:
                numbers.append(number)
            for label in labels:
                self.equations[label.strip()] = number
            clean_rows.append(TAG_RE.sub('', NOTAG_RE.sub('', LABEL_RE.sub('', row))).strip())
        inner = MULTI_ROW[env]
        arg = match['arg'] or ''
        text = (f'\\begin{{{inner}}}{arg}\n' + ' \\\\\n'.join(r for r in clean_rows if r)
                + f'\n\\end{{{inner}}}')
        mark = ''
        if len(numbers) == 1:
            text += f' \\tag{{{numbers[0]}}}'
        elif numbers:
            text += f' \\tag{{{numbers[0]}–{numbers[-1]}}}'
            mark = self._check(f'equations ({numbers[0]})–({numbers[-1]}) share one number '
                               'on the web')
        if env in ('eqnarray', 'multline'):
            mark += self._check(f'{env} converted to {inner}')
        return f'\\[ {text} \\]{mark}'

    def _next_equation(self) -> str:
        self.equation_count += 1
        return str(self.equation_count)

    def _float(self, match: re.Match[str]) -> str:
        env, body = match['env'], match['body']
        kind = 'fig' if env in FIGURE_ENVS else 'tab'
        caption, body = _take_command(body, 'caption')
        labels = LABEL_RE.findall(body) + LABEL_RE.findall(caption)
        caption = LABEL_RE.sub('', caption).strip()
        body = LABEL_RE.sub('', body)
        item = _Float(kind, self.keys.get(labels[0].strip(), '') if labels else '')
        n = len(self.floats)
        self.floats.append(item)
        if kind == 'fig':
            item.sources = [m['src'].strip() for m in GRAPHICS_RE.finditer(body)]
            nested = FLOAT_RE.sub(lambda m: m['body'], body)
            other = GRAPHICS_RE.sub('', re.sub(r'\\(?:centering|hfill|vspace\*?\{[^}]*\}|'
                                               r'hspace\*?\{[^}]*\}|caption\{[^}]*\})', '',
                                               nested))
            extra = self._check('figure drawn in LaTeX (not an image): kept as text') \
                if not item.sources else ''
            rest = other.strip() if not item.sources else ''
            return f'\n\nDBFIG{n}X\n\n{caption}\n\nDBFIGEND{n}X\n\n{extra}{rest}\n\n'
        body = re.sub(r'\\centering\b', '', body)
        return f'\n\nDBTAB{n}X\n\n{caption}\n\nDBTABEND{n}X\n\n{body.strip()}\n\n'

    def _ref(self, match: re.Match[str]) -> str:
        word, cmd = match['word'] or '', match['cmd']
        out = []
        for key in (k.strip() for k in match['keys'].split(',') if k.strip()):
            kind = self.kinds.get(key, '')
            if cmd in ('pageref', 'cpageref'):
                out.append(self._check(f'page reference to {key} dropped'))
            elif kind == 'eq' and key in self.equations:
                number = self.equations[key]
                shown = number if cmd == 'ref' else f'({number})'
                prefix = f'{word}~' if word else ('Eq.~' if cmd in ('autoref', 'cref', 'Cref')
                                                  else '')
                out.append(prefix + shown)
                word = ''
            elif key in self.keys:
                out.append(self._token(f'@{self.keys[key]}', ref=key))
            else:
                out.append(f'{word}{"~" if word else ""}??'
                           + self._check(f'reference to {key} ({kind or "unknown label"})'))
                word = ''
        if not out:
            return match.group(0)
        if word and match['word'] and all('DBREF' in o for o in out):
            word = ''  # deckbook writes "Fig. 1", "Section 2" itself
        return (word + ' ' if word else '') + ', '.join(out)

    def _label(self, match: re.Match[str]) -> str:
        key = match['key'].strip()
        if self.kinds.get(key) == 'sec':
            return f'\\label{{{self.keys[key]}}}'
        return ''

    def _token(self, text: str, ref: str = '') -> str:
        self.tokens.append(text if not ref else f'{text}\0{ref}')
        kind = 'REF' if ref else 'CITE'
        return f'DB{kind}{len(self.tokens) - 1}X'

    def _check(self, what: str) -> str:
        self.tokens.append(f'<!-- ingest: check {what.replace("--", "–")} -->')
        return f' DBCHECK{len(self.tokens) - 1}X '

    # The markdown pass

    def _heading(self, match: re.Match[str]) -> str:
        attrs = match['attrs'].split()
        keep = [a for a in attrs if a.startswith('#sec:') or a == '.unnumbered']
        level = len(match['head']) - len(match['head'].lstrip('#'))
        if level > 2:
            for attr in keep:
                if attr.startswith('#sec:'):
                    self.deep_titles[attr[1:]] = match['head'].lstrip('#').strip()
            keep = [a for a in keep if not a.startswith('#sec:')]
        return match['head'] + (' {' + ' '.join(keep) + '}' if keep else '')

    def _figure_block(self, match: re.Match[str]) -> str:
        item = self.floats[int(match['n'])]
        caption = ' '.join((match['caption'] or '').split())
        if not item.sources:
            return f'*{caption}*' if caption else ''
        lines = []
        for i, source in enumerate(item.sources):
            path, mark = self._figure_file(source)
            if path is None:
                lines.append(mark)
                continue
            label = f'{{#{item.key}}}' if item.key and i == 0 else ''
            lines.append(f'![{_alt(caption) or "Figure"}]({path}){label}{mark}')
        if len(item.sources) > 1:
            lines.append(f'<!-- ingest: check one figure with {len(item.sources)} images '
                         '(subfigures) -->')
        if caption:
            lines.append(f'*{caption}*')
        return '\n'.join(lines)

    def _table_block(self, match: re.Match[str]) -> str:
        item = self.floats[int(match['n'])]
        caption = ' '.join((match['caption'] or '').split()) or 'Table.'
        label = f' {{#{item.key}}}' if item.key else ''
        text = f'Table: {caption}{label}'
        if match['after']:
            text += '\n\n<!-- ingest: check complex table kept as HTML -->\n\n<table'
        return text

    def _image(self, match: re.Match[str]) -> str:
        src = match['src']
        if src.startswith(('http://', 'https://', 'figures/')):
            return match.group(0)
        path, mark = self._figure_file(src)
        return mark if path is None else f'![{match["alt"]}]({path}){mark}'

    def _figure_file(self, source: str) -> tuple[Optional[str], str]:
        """The figure's path under content/, and a check mark if it needs one."""
        found = self._find_graphic(source)
        if found is None:
            return None, f'<!-- ingest: check figure file not found: {source} -->'
        if found not in self.converted:
            self.converted[found] = self._convert_graphic(found)
        name = self.converted[found]
        if name is None:
            return None, f'<!-- ingest: check figure could not be converted: {source} -->'
        mark = '' if Path(name).suffix in WEB_SUFFIXES else \
            f' <!-- ingest: check figure left as {Path(name).suffix} -->'
        return f'{FIGURES_PLACEHOLDER}{name}', mark

    def _find_graphic(self, source: str) -> Optional[Path]:
        for base in self.graphics_dirs:
            path = base / source
            options = [path] if path.suffix.lower() in IMAGE_SUFFIXES else []
            options += [path.with_name(path.name + s) for s in IMAGE_SUFFIXES]
            for option in options:
                resolved = option.resolve()
                if resolved.is_file() and resolved.is_relative_to(self.folder):
                    return resolved
        return None

    def _convert_graphic(self, path: Path) -> Optional[str]:
        out = self.work / 'figures'
        out.mkdir(exist_ok=True)
        stem = KEY_CHARS_RE.sub('-', path.stem).strip('-').lower() or 'figure'
        suffix = path.suffix.lower()
        target_suffix = suffix if suffix in WEB_SUFFIXES else '.png'
        name, n = f'{stem}{target_suffix}', 2
        while name in self.figure_files:
            name, n = f'{stem}-{n}{target_suffix}', n + 1
        target = out / name
        if suffix in WEB_SUFFIXES:
            shutil.copyfile(path, target)
        elif suffix == '.pdf':
            if not _pdf_to_png(path, target):
                name = name[:-4] + '.pdf'
                target = out / name
                shutil.copyfile(path, target)
        elif not _eps_to_png(path, target):
            self.notes.append(f'{path.name}: EPS needs Ghostscript (gs) to be converted')
            name = f'{stem}{suffix}'
            target = out / name
            shutil.copyfile(path, target)
        self.figure_files[name] = target
        return name

    def _token_value(self, match: re.Match[str], sections: set[str]) -> str:
        text = self.tokens[int(match['n'])]
        if match['kind'] != 'REF':
            return text
        ref, original = text.split('\0')
        if ref.startswith('@sec:') and ref[1:] not in sections:
            title = self.deep_titles.get(ref[1:], original)
            return f'{KIND_WORDS["sec"]} “{title}” <!-- ingest: check reference to a ' \
                   'subsubsection -->'
        return ref


def _split_rows(body: str) -> list[str]:
    """Split a multi-row math body on ``\\\\`` outside braces and inner environments."""
    rows, depth, envs, start, i = [], 0, 0, 0, 0
    while i < len(body):
        if body.startswith('\\begin{', i):
            envs += 1
        elif body.startswith('\\end{', i):
            envs -= 1
        elif body[i] == '{':
            depth += 1
        elif body[i] == '}':
            depth -= 1
        elif body.startswith('\\\\', i) and depth == 0 and envs == 0:
            rows.append(body[start:i])
            i += 2
            while i < len(body) and body[i] == '[':  # \\[4pt]
                close = body.find(']', i)
                i = close + 1 if close > 0 else i + 1
            start = i
            continue
        elif body[i] == '\\':
            i += 2
            continue
        i += 1
    rows.append(body[start:])
    return [r for r in rows if r.strip() or len(rows) == 1]


def _take_command(text: str, name: str) -> tuple[str, str]:
    """Cut ``\\name[opt]{arg}`` out of a text; return ``(arg, rest)``."""
    match = re.search(rf'\\{name}\*?\s*(?:\[[^\]]*\])?\s*\{{', text)
    if not match:
        return '', text
    depth, i = 1, match.end()
    while i < len(text) and depth:
        if text[i] == '\\':
            i += 2
            continue
        depth += {'{': 1, '}': -1}.get(text[i], 0)
        i += 1
    return text[match.end():i - 1], text[:match.start()] + text[i:]


def _pdf_to_png(path: Path, target: Path) -> bool:
    try:
        import pymupdf
        with pymupdf.open(path) as document:
            pixmap = document[0].get_pixmap(matrix=pymupdf.Matrix(RENDER_ZOOM, RENDER_ZOOM),
                                            alpha=False)
            pixmap.save(target)
        return True
    except Exception:  # noqa: BLE001 - any failure falls back to pdftocairo
        pass
    if shutil.which('pdftocairo'):
        result = subprocess.run(['pdftocairo', '-png', '-singlefile', '-r', '150', str(path),
                                 str(target.with_suffix(''))], capture_output=True,
                                timeout=TOOL_TIMEOUT_SECONDS)
        return result.returncode == 0 and target.is_file()
    return False


def _eps_to_png(path: Path, target: Path) -> bool:
    if not shutil.which('gs'):
        return False
    result = subprocess.run(['gs', '-dSAFER', '-dBATCH', '-dNOPAUSE', '-dEPSCrop',
                             '-sDEVICE=png16m', '-r150', f'-sOutputFile={target}', str(path)],
                            capture_output=True, timeout=TOOL_TIMEOUT_SECONDS)
    return result.returncode == 0 and target.is_file()


def _run(command: list[str]) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True,
                                timeout=TOOL_TIMEOUT_SECONDS)
    except FileNotFoundError as err:
        raise IngestError(f'{command[0]} not found (it is in deckbook\'s pixi environment)') \
            from err
    except subprocess.TimeoutExpired as err:
        raise IngestError(f'{command[0]} took longer than {TOOL_TIMEOUT_SECONDS} s') from err
    if result.returncode != 0:
        raise IngestError(f'{command[0]} failed:\n{result.stderr.strip()}')
    return result.stdout


def _front_matter(markdown: str) -> tuple[dict[str, object], str]:
    match = re.match(r'^---\n(?P<yaml>.*?)\n(?:---|\.\.\.)\n', markdown, re.S)
    if not match:
        return {}, markdown
    try:
        meta = yaml.safe_load(match['yaml']) or {}
    except yaml.YAMLError:
        meta = {}
    return (meta if isinstance(meta, dict) else {}), markdown[match.end():]


def _authors(value: object) -> list[str]:
    if not value:
        return []
    items = value if isinstance(value, list) else [value]
    return [_plain(str(item if not isinstance(item, dict) else item.get('name', item)))
            for item in items]


def _plain(text: object) -> str:
    return ' '.join(re.sub(r'\\\\|\\$|[*_`]', ' ', str(text)).split())


def _alt(caption: str) -> str:
    text = re.sub(r'\$(?P<math>[^$]*)\$', lambda m: re.sub(r'\\[A-Za-z]+|[{}^_]', '', m['math']),
                  caption)
    text = re.sub(r'[*_`\[\]<>]', '', text)
    text = ' '.join(text.split())
    return text if len(text) <= 80 else text[:77].rstrip() + '...'
