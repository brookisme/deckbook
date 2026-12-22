"""
Ingest

Turn a paper into a deckbook edition (``deckbook ingest SOURCE --name NAME``): one markdown page
per top-level section in ``content/NAME/``, its figures in ``content/figures/NAME/``, and a new
edition in ``deckbook.yaml``.

SOURCE may be:

- an arXiv id (``2101.01234``, ``hep-th/9901001``, with or without ``vN``) or arXiv URL: its
  source (the e-print) is downloaded;
- a LaTeX source as a ``.zip``, ``.tar.gz``/``.tgz``/``.tar``, a gzipped ``.tex``, a ``.tex``
  file or a folder (converted by :mod:`deckbook.ingest_latex`).

PDFs are not ingested: annotate one as it is with a ``layout: pdf`` edition instead.

Spots that need a human look are marked ``<!-- ingest: check ... -->`` and listed in the report.
Ingested papers are for personal reading: do not publish them unless their licence allows.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import gzip
import io
import json
import re
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

from deckbook import __version__
from deckbook.config import CONFIG_NAME, SLUG_RE, ConfigError, load_project
from deckbook.pagelist import legacy_lists, lists_yaml
from deckbook.render import slugify


#
# CONSTANTS
#
ARXIV_ID: str = r'(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?'
ARXIV_ID_RE: re.Pattern[str] = re.compile(rf'^(?:arxiv:)?(?P<id>{ARXIV_ID})$', re.IGNORECASE)
ARXIV_URL_RE: re.Pattern[str] = re.compile(
    rf'^https?://(?:www\.|export\.)?arxiv\.org/(?:abs|pdf|e-print|src)/(?P<id>{ARXIV_ID})'
    r'(?:\.pdf)?/?(?:[?#].*)?$', re.IGNORECASE)
ARXIV_EPRINT_URL: str = 'https://arxiv.org/e-print/{id}'
FETCH_TIMEOUT_SECONDS: int = 120
MAX_DOWNLOAD_BYTES: int = 200 * 1024 * 1024
CHECK_RE: re.Pattern[str] = re.compile(r'<!--\s*ingest:\s*check\b\s*(?P<what>.*?)\s*-->', re.S)
APPENDIX_TOKEN: str = 'DBAPPENDIXX'
FIGURES_PLACEHOLDER: str = 'figures/DBFIGURESX/'
REFERENCE_TITLES: frozenset[str] = frozenset({'references', 'bibliography', 'works cited'})
HEADING_RE: re.Pattern[str] = re.compile(r'^(?P<hashes>#{1,6})\s+(?P<title>.*?)\s*$')
FENCE_RE: re.Pattern[str] = re.compile(r'^\s*(```|~~~)')
SLUG_LENGTH: int = 40
PDF_MESSAGE: str = ('PDFs are not ingested. To read and annotate the PDF as it is, add an '
                    'edition with "layout: pdf" and "source: <file>.pdf"; to convert the paper, '
                    'pass its arXiv id or its LaTeX source (.zip, .tar.gz or folder)')
LICENCE_NOTE: str = ('Ingested with deckbook for personal reading: do not publish it unless the '
                     "paper's licence allows.")


#
# PUBLIC
#
class IngestError(RuntimeError):
    """A source that cannot be ingested, or an edition that would be overwritten."""


@dataclass
class Section:
    """One top-level section of an ingested paper.

    Attributes:
        title: The heading, without ``#``.
        body: The markdown under the heading (its own ``##`` subsections included).
        anchor: A ``sec:`` label for the heading, or ``''``.
        appendix: Whether it comes after ``\\appendix``.
        unnumbered: Whether it is unnumbered (acknowledgements, references).
    """
    title: str
    body: str
    anchor: str = ''
    appendix: bool = False
    unnumbered: bool = False


@dataclass
class Document:
    """A converted paper, ready to be written as an edition.

    Attributes:
        title: The paper's title.
        authors: Its authors.
        abstract: Its abstract (markdown).
        front: Markdown before the first section (goes on the title page).
        sections: Its top-level sections.
        figures: The figure files to copy, by their name in ``content/figures/NAME/``.
        method: How it was converted, e.g. ``LaTeX (pandoc)``.
        notes: Remarks for the report.
    """
    title: str = ''
    authors: list[str] = field(default_factory=list)
    abstract: str = ''
    front: str = ''
    sections: list[Section] = field(default_factory=list)
    figures: dict[str, Path] = field(default_factory=dict)
    method: str = ''
    notes: list[str] = field(default_factory=list)


@dataclass
class IngestReport:
    """What ``deckbook ingest`` wrote.

    Attributes:
        name: The edition id (and folder name).
        method: How the source was converted.
        pages: ``(file name, title)`` of every page written.
        figures: The figure files written.
        checks: ``(file name, line, what)`` of every ``<!-- ingest: check -->`` mark.
        notes: Remarks (fallbacks used, tools missing, config changes).
        edition_added: Whether an edition was added to the config.
    """
    name: str
    method: str
    pages: list[tuple[str, str]] = field(default_factory=list)
    figures: list[str] = field(default_factory=list)
    checks: list[tuple[str, int, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    edition_added: bool = False

    def text(self) -> str:
        """The report as text, for the terminal."""
        lines = [f'Ingested {self.name} ({self.method}):',
                 f'  {len(self.pages)} pages in content/{self.name}/:']
        lines += [f'    {name}  {title}' for name, title in self.pages]
        lines.append(f'  {len(self.figures)} figures in content/figures/{self.name}/'
                     + (': ' + ', '.join(self.figures) if self.figures else ''))
        lines.append(f'  edition {self.name}: '
                     + ('added to the config' if self.edition_added else 'already in the config'))
        if self.checks:
            lines.append(f'  {len(self.checks)} spots to check:')
            lines += [f'    {name}:{line}: {what or "check"}' for name, line, what in self.checks]
        else:
            lines.append('  nothing marked for checking')
        lines += [f'  note: {note}' for note in self.notes]
        lines.append(f'  {LICENCE_NOTE}')
        return '\n'.join(lines)


def ingest(source: str, name: str, config: Path = Path(CONFIG_NAME), layout: str = 'paper',
           force: bool = False) -> IngestReport:
    """Ingest a paper as a new edition of a project.

    Args:
        source: An arXiv id or URL, or a LaTeX archive, ``.tex`` file or folder.
        name: The new edition's id, also its folder under ``content/``.
        config: The project's ``deckbook.yaml`` (or its folder).
        layout: The edition's layout.
        force: Replace the edition's folders if they exist.

    Returns:
        What was written.

    Raises:
        IngestError: If the source cannot be read, or the edition exists and ``force`` is off.
        ConfigError: If the project's config is invalid.
    """
    project = load_project(config)
    config_path = config / CONFIG_NAME if config.is_dir() else config
    if not SLUG_RE.match(name):
        raise IngestError(f'--name {name!r} must be lower-case letters, digits, - and _')
    if layout not in ('book', 'slides', 'paper'):
        raise IngestError(f'--layout must be book, slides or paper, got {layout!r}')
    folder, figures = project.content / name, project.content / 'figures' / name
    exists = [e.id for e in project.editions if e.id == name] + \
        [str(p.relative_to(project.root)) for p in (folder, figures) if p.exists()]
    if exists and not force:
        raise IngestError(f'{name} exists ({", ".join(exists)}); use --force to replace it')
    with tempfile.TemporaryDirectory(prefix='deckbook-ingest-') as tmp:
        work = Path(tmp)
        unpacked = unpack(source, work)
        from deckbook import ingest_latex
        document = ingest_latex.convert(unpacked, work / 'out')
        report = write_document(document, project.content, name, force, layout)
    report.edition_added = add_edition(config_path, name, layout, document.title or name,
                                       source, lists_yaml(*legacy_lists(folder)))
    if report.edition_added and len(project.editions) == 1 and not _has_path(config_path):
        report.notes.append(f'{project.editions[0].id} now builds into its own folder '
                            f'({project.editions[0].id}/); give it "path: \'\'" to keep it at '
                            'the root')
    try:
        load_project(config_path)
    except ConfigError as err:
        report.notes.append(f'the config no longer loads, fix it by hand: {err}')
    return report


def arxiv_id(source: str) -> Optional[str]:
    """The arXiv id in an id or URL, or ``None``.

    Args:
        source: ``2101.01234``, ``arXiv:2101.01234v2``, ``https://arxiv.org/abs/2101.01234``, ...

    Returns:
        The id (with its version, if given).
    """
    for regex in (ARXIV_ID_RE, ARXIV_URL_RE):
        match = regex.match(source.strip())
        if match:
            return match['id']
    return None


def fetch_url(url: str, dest: Path) -> Path:
    """Download a URL into a file (at most :data:`MAX_DOWNLOAD_BYTES`)."""
    request = urllib.request.Request(url, headers={'User-Agent': f'deckbook/{__version__}'})
    with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT_SECONDS) as response:
        data = response.read(MAX_DOWNLOAD_BYTES + 1)
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise IngestError(f'{url}: larger than {MAX_DOWNLOAD_BYTES // 2 ** 20} MB')
    dest.write_bytes(data)
    return dest


def unpack(source: str, work: Path) -> Path:
    """Get a source ready to convert: a folder of LaTeX.

    Args:
        source: An arXiv id or URL, an archive, a ``.tex`` file or a folder.
        work: An empty working folder.

    Returns:
        The folder holding the LaTeX source.

    Raises:
        IngestError: If the source is missing, a PDF (also an arXiv paper whose only source is
            its PDF), or not a known kind.
    """
    found = arxiv_id(source)
    if found:
        url = ARXIV_EPRINT_URL.format(id=found)
        try:
            path = fetch_url(url, work / 'download')
        except OSError as err:
            raise IngestError(f'could not download {url}: {err}') from err
        return _unpack_file(path, work / 'src', name=found.replace('/', '_'))
    path = Path(source).expanduser()
    if path.suffix.lower() == '.pdf':
        raise IngestError(f'{source}: {PDF_MESSAGE}')
    if path.is_dir():
        return path
    if not path.is_file():
        raise IngestError(f'{source}: not an arXiv id, a file or a folder')
    if path.suffix.lower() == '.tex':
        (work / 'src').mkdir(parents=True)
        shutil.copyfile(path, work / 'src' / path.name)
        for other in path.parent.iterdir():  # a lone .tex keeps its neighbours (figures, .bib)
            if other.is_file() and other != path and other.stat().st_size < MAX_DOWNLOAD_BYTES:
                shutil.copyfile(other, work / 'src' / other.name)
        return work / 'src'
    return _unpack_file(path, work / 'src', name=path.stem)


def split_sections(markdown: str) -> tuple[str, list[Section]]:
    """Split markdown on its ``#`` headings.

    Headings are first shifted so the shallowest is ``#``. A line holding only
    :data:`APPENDIX_TOKEN` starts the appendix. A heading ``{.unnumbered}`` or titled like a
    reference list is unnumbered; a ``{#sec:x}`` label is kept.

    Args:
        markdown: The whole paper.

    Returns:
        The text before the first heading, and the sections.
    """
    lines = markdown.split('\n')
    levels = [len(m['hashes']) for m in _headings(lines)]
    shift = min(levels) - 1 if levels else 0
    front: list[str] = []
    sections: list[Section] = []
    appendix, fence = False, False
    for line in lines:
        if FENCE_RE.match(line):
            fence = not fence
        match = None if fence else HEADING_RE.match(line)
        if match and shift:
            line = line[shift:]
            match = HEADING_RE.match(line)
        if line.strip() == APPENDIX_TOKEN and not fence:
            appendix = True
            continue
        if match and len(match['hashes']) == 1:
            title, anchor, unnumbered = _heading_parts(match['title'])
            unnumbered = unnumbered or title.lower().strip(' .') in REFERENCE_TITLES
            sections.append(Section(title, '', anchor, appendix and not unnumbered, unnumbered))
            continue
        if sections:
            sections[-1].body += line + '\n'
        else:
            front.append(line)
    for section in sections:
        section.body = section.body.strip('\n') + '\n'
    return '\n'.join(front).strip('\n'), sections


def write_document(document: Document, content: Path, name: str, force: bool,
                   layout: str = 'paper') -> IngestReport:
    """Write a converted paper into ``content/NAME/`` and ``content/figures/NAME/``.

    Main sections are ``01_slug.md``, ``02_slug.md``, ...; unnumbered ones (references) come
    after them. In a paper, the appendix is ``A_appendix.md`` (a table of its sections) with
    ``A1_slug.md``, ``A2_slug.md``, ... under it (labelled A.1, A.2); otherwise appendix sections
    are ``A_slug.md``, ``B_slug.md``, ...

    Args:
        document: The converted paper.
        content: The project's content folder.
        name: The edition id.
        force: Replace the folders if they exist.
        layout: The edition's layout.

    Returns:
        The report (its ``edition_added`` is left ``False``).
    """
    folder, figures = content / name, content / 'figures' / name
    for path in (folder, figures):
        if path.exists():
            if not force:
                raise IngestError(f'{path} exists; use --force to replace it')
            shutil.rmtree(path)
    folder.mkdir(parents=True)
    report = IngestReport(name=name, method=document.method, notes=list(document.notes))
    if document.figures:
        figures.mkdir(parents=True)
        for fig_name, path in document.figures.items():
            shutil.copyfile(path, figures / fig_name)
            report.figures.append(fig_name)
    pages = [('index.md', _index_text(document, name))]
    main = [s for s in document.sections if not s.appendix and not s.unnumbered]
    tail = [s for s in document.sections if s.unnumbered]
    appendix = [s for s in document.sections if s.appendix and not s.unnumbered]
    used: set[str] = set()
    for i, section in enumerate(main + tail, start=1):
        pages.append((_page_name(f'{i:02d}', section.title, used), _page_text(section)))
    if appendix and layout == 'paper':
        pages.append(('A_appendix.md', '# Appendix\n\n{{appendix}}\n'))
    for i, section in enumerate(appendix):
        prefix = f'A{i + 1}' if layout == 'paper' else (chr(ord('A') + i) if i < 26 else
                                                         f'Z{i}')
        pages.append((_page_name(prefix, section.title, used), _page_text(section)))
    for page_name, text in pages:
        text = text.replace(FIGURES_PLACEHOLDER, f'figures/{name}/')
        (folder / page_name).write_text(text, encoding='utf-8')
        title = text.split('\n', 1)[0].lstrip('#').strip()
        report.pages.append((page_name, re.sub(r'\s*\{#[^}]*\}$', '', title)))
        for number, line in enumerate(text.split('\n'), start=1):
            for match in CHECK_RE.finditer(line):
                report.checks.append((page_name, number, match['what']))
    return report


def add_edition(config: Path, name: str, layout: str, title: str, source: str,
                lists: Sequence[str] = ()) -> bool:
    """Add an edition to ``deckbook.yaml`` as text, keeping its comments and layout.

    Args:
        config: The config file.
        name: The edition id.
        layout: Its layout.
        title: The paper's title (the edition's title and, shortened, its label).
        source: Where it came from (written in a comment).
        lists: Its ``pages:`` / ``appendix:`` lines (see :func:`deckbook.pagelist.lists_yaml`).

    Returns:
        ``False`` if the config already has an edition with that id.
    """
    text = config.read_text(encoding='utf-8')
    lines = text.split('\n')
    start = next((i for i, line in enumerate(lines) if re.match(r'^editions\s*:', line)), None)
    if start is not None and re.search(rf'^\s*-\s*id\s*:\s*["\']?{re.escape(name)}["\']?\s*$',
                                       '\n'.join(lines[start:]), re.M):
        return False
    label = title if len(title) <= 40 else title[:37].rstrip() + '...'
    entry = [f'- id: {name}', f'  title: {json.dumps(title, ensure_ascii=False)}',
             f'  label: {json.dumps(label, ensure_ascii=False)}', f'  layout: {layout}',
             f'  # ingested from {source.replace(chr(10), " ")}, for personal reading: do not',
             "  # publish it unless the paper's licence allows"] + [f'  {line}' for line in lists]
    if start is None:
        block = ['editions:'] + ['  ' + line for line in entry]
        new = text.rstrip('\n') + '\n\n' + '\n'.join(block) + '\n'
    elif re.match(r'^editions\s*:\s*\[\s*\]\s*(#.*)?$', lines[start]):
        lines[start:start + 1] = ['editions:'] + ['  ' + line for line in entry]
        new = '\n'.join(lines)
    else:
        end = start + 1
        last = start
        indent = '  '
        while end < len(lines):
            line = lines[end]
            if line.strip() and not line.startswith((' ', '\t', '#', '-')):
                break
            if line.strip() and not line.lstrip().startswith('#'):
                last = end
            item = re.match(r'^(\s*)-\s', line)
            if item and end == next(j for j in range(start + 1, len(lines))
                                    if re.match(r'^(\s*)-\s', lines[j])):
                indent = item[1]
            end += 1
        lines[last + 1:last + 1] = [indent + line for line in entry]
        new = '\n'.join(lines)
    config.write_text(new, encoding='utf-8')
    return True


#
# INTERNAL
#
def _unpack_file(path: Path, dest: Path, name: str) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    data = path.read_bytes()
    if data[:2] == b'\x1f\x8b':
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError) as err:
            raise IngestError(f'{path}: a broken gzip file: {err}') from err
    if data[:4] == b'%PDF':
        raise IngestError(f'{name}: only a PDF is available. {PDF_MESSAGE}')
    if data[:4] == b'PK\x03\x04':
        _extract_zip(data, dest, path)
    elif len(data) > 262 and data[257:262] == b'ustar':
        try:
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                tar.extractall(dest, filter='data')
        except (tarfile.TarError, OSError) as err:
            raise IngestError(f'{path}: cannot unpack: {err}') from err
    elif b'\\documentclass' in data[:20000] or b'\\begin{document}' in data:
        (dest / f'{name}.tex').write_bytes(data)
    else:
        raise IngestError(f'{path}: not a zip or tar archive, or a LaTeX file')
    return dest


def _extract_zip(data: bytes, dest: Path, path: Path) -> None:
    root = dest.resolve()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                target = (dest / info.filename).resolve()
                if not target.is_relative_to(root):
                    raise IngestError(f'{path}: {info.filename!r} would land outside the folder')
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(info))
    except zipfile.BadZipFile as err:
        raise IngestError(f'{path}: a broken zip file: {err}') from err


def _headings(lines: Sequence[str]) -> list[re.Match[str]]:
    found, fence = [], False
    for line in lines:
        if FENCE_RE.match(line):
            fence = not fence
        match = None if fence else HEADING_RE.match(line)
        if match:
            found.append(match)
    return found


def _heading_parts(title: str) -> tuple[str, str, bool]:
    """``Title {#sec:x .unnumbered}`` -> ``('Title', 'sec:x', True)``."""
    match = re.match(r'^(?P<title>.*?)\s*\{(?P<attrs>[^{}]*)\}\s*$', title)
    if not match:
        return title, '', False
    attrs = match['attrs'].split()
    anchor = next((a[1:] for a in attrs if a.startswith('#sec:')), '')
    return match['title'], anchor, '.unnumbered' in attrs or '-' in attrs


def _page_name(prefix: str, title: str, used: set[str]) -> str:
    slug = slugify(title).replace('-', '_')[:SLUG_LENGTH].strip('_') or 'section'
    name = f'{prefix}_{slug}.md'
    while name in used:
        name = f'{prefix}_{slug}_{len(used)}.md'
    used.add(name)
    return name


def _page_text(section: Section) -> str:
    anchor = f' {{#{section.anchor}}}' if section.anchor else ''
    head = f'# {section.title}{anchor}\n'
    if section.unnumbered:
        head += '<!-- unnumbered -->\n'
    return head + '\n' + section.body.strip('\n') + '\n'


def _index_text(document: Document, name: str) -> str:
    parts = [f'# {document.title or name}', f'<!-- {LICENCE_NOTE} -->']
    if document.authors:
        authors = ', '.join(a.replace('<', '&lt;') for a in document.authors)
        parts.append(f'<p class="authors">{authors}</p>')
    if document.abstract.strip():
        parts.append('**Abstract.** ' + document.abstract.strip())
    if document.front.strip():
        parts.append(document.front.strip())
    parts.append('{{overview}}')
    return '\n\n'.join(parts) + '\n'


def _has_path(config: Path) -> bool:
    return bool(re.search(r'^\s+path\s*:', config.read_text(encoding='utf-8'), re.M))
