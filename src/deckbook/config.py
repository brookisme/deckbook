"""
Config

Read and check a project's YAML config (``deckbook.yaml``). A project is a ``content/`` folder of
markdown and figures plus this file, which names the project, turns reader features on or off,
and lists the *editions* built from the content: a book, a presentation, a paper, … Each edition
is its own document, from its own folder under ``content/``, with its own layout and features.

A minimal config::

    title: Gaussian Processes, Slowly
    editions:
      - id: book

Everything else has a default; see :data:`FEATURES`, :class:`Edition` and the README for the
whole schema. Unknown keys are errors (they are usually typos), and every message names the key
that is wrong, e.g. ``deckbook.yaml: editions[1].layout: expected one of book, slides, paper``.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import yaml


#
# CONSTANTS
#
CONFIG_NAME: str = 'deckbook.yaml'
LAYOUTS: tuple[str, ...] = ('book', 'slides', 'paper', 'pdf')
FEATURES: dict[str, Any] = {
    'toc': True,
    'comments': True,
    'notes': True,
    'note_files': True,
    'settings': True,
    'text_size': True,
    'shortcuts': True,
    'print': False,
    'home_button': False,
    'figure_zoom': False,
    'password': False,
    'search': True,
    'search_panel': 'auto',
}
"""Reader features and their defaults. ``password`` asks ``deckbook serve`` for a login (when
passwords are configured); the others add or remove parts of the page. ``search_panel`` is
not a switch but a choice (:data:`FEATURE_CHOICES`)."""
FEATURE_CHOICES: dict[str, tuple[str, ...]] = {'search_panel': ('auto', 'manual', 'off')}
"""Features that take one of several values; ``false`` means ``off`` and ``true`` the first."""
DEFAULT_BOXES: dict[str, str] = {
    'note': 'Note',
    'key': 'Key result',
    'aside': 'Aside',
    'warning': 'Careful',
    'index': 'Index form',
    'derivation': 'Derivation',
    'notebook': 'In the notebook',
    'map': '1-d → n-d',
    'method': 'Method',
    'intuition': 'Physical intuition',
    'next': 'Next steps',
}
LAYOUT_DEFAULTS: dict[str, dict[str, Any]] = {
    'book': {'toc_groups': ('Chapters', 'Appendices'), 'toc_depth': 2,
             'kicker': 'Chapter {label}', 'appendix_kicker': 'Appendix {label}',
             'appendix_prefix': 'App. '},
    'slides': {'toc_groups': ('Sections', 'Additional material'), 'toc_depth': 3,
               'kicker': '[{label}] {title}', 'appendix_kicker': '[{label}] {title}',
               'appendix_prefix': ''},
    'paper': {'toc_groups': ('Contents', 'Appendix'), 'toc_depth': 3,
              'kicker': '[{label}] {title}', 'appendix_kicker': '[{label}] {title}',
              'appendix_prefix': ''},
    'pdf': {'toc_groups': ('Outline', 'Pages'), 'toc_depth': 2, 'kicker': '',
            'appendix_kicker': '', 'appendix_prefix': ''},
}
"""Per-layout defaults for the contents sidebar and the labels in the top bar."""
SLUG_RE: re.Pattern[str] = re.compile(r'^[a-z0-9][a-z0-9_-]{0,63}$')
NAME_RE: re.Pattern[str] = re.compile(r'^[a-z][a-z0-9_-]*$')
NOTES_FILE_RE: re.Pattern[str] = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,99}\.md$')
RESERVED_PATHS: frozenset[str] = frozenset({'static', 'api', 'login', 'logout', 'healthz'})
TOP_KEYS: frozenset[str] = frozenset({
    'title', 'description', 'author', 'storage_key', 'content', 'site', 'assets', 'css',
    'boxes', 'home', 'features', 'editions', 'serve', 'switcher'})
EDITION_KEYS: frozenset[str] = frozenset({
    'id', 'title', 'label', 'description', 'source', 'path', 'layout', 'group', 'features',
    'toc_groups', 'toc_depth', 'kicker', 'appendix_kicker', 'appendix_prefix', 'intro',
    'notebooks', 'pdf', 'pdf_name', 'notes_file', 'pages', 'appendix'})
PAGE_KEYS: frozenset[str] = frozenset({'path', 'label'})
PART_KEYS: frozenset[str] = frozenset({'path', 'label', 'title', 'pages'})
LABEL_RE: re.Pattern[str] = re.compile(r'^[A-Za-z0-9][A-Za-z0-9.\-]*$')
HOME_KEYS: frozenset[str] = frozenset({'title', 'intro', 'footer'})
PDF_KEYS: frozenset[str] = frozenset({'engine', 'layout', 'name'})
SWITCHER_KEYS: frozenset[str] = frozenset({'edition', 'group', 'label'})
PDF_ENGINES: tuple[str, ...] = ('typst',)
SERVE_KEYS: frozenset[str] = frozenset({
    'host', 'port', 'port_tries', 'comments', 'notes', 'notes_file', 'settings', 'auth_file'})


#
# PUBLIC
#
class ConfigError(ValueError):
    """A config that cannot be used; the message names the file and the key."""


@dataclass(frozen=True)
class SwitcherEntry:
    """One entry of the project switcher (``switcher:``).

    Attributes:
        label: What it reads.
        editions: The edition ids it stands for, in config order (one, or a whole group).
        group: The group's name, for a group entry.
    """
    label: str
    editions: tuple[str, ...]
    group: str = ''


@dataclass(frozen=True)
class PdfSpec:
    """How to typeset an edition as a PDF (``pdf: auto`` or ``pdf: {engine, layout, name}``).

    Attributes:
        engine: The typesetter (only ``typst`` for now).
        layout: The layout file (``None``: the bundled ``paper.typ``).
        name: The file name the PDF downloads as.
    """
    engine: str = 'typst'
    layout: Optional[Path] = None
    name: str = ''


@dataclass(frozen=True)
class PageSpec:
    """One entry of an edition's ``pages`` (or of an appendix part's ``pages``).

    Attributes:
        path: The markdown file, relative to the edition's folder (may be in a subfolder), or,
            with a leading ``/``, to the content folder.
        label: The label shown instead of the positional one (``''``: no number); ``None``:
            the positional label.
    """
    path: str
    label: Optional[str] = None


@dataclass(frozen=True)
class PartSpec:
    """One part of an edition's ``appendix`` (lettered A, B, C… in order).

    Attributes:
        path: The part's own front page, like :attr:`PageSpec.path` (``''``: none; the part
            starts at its first subsection).
        label: The letter shown instead of the positional one; ``None``: positional.
        title: The part's heading in the contents when it has no front page (``''``: none).
        pages: The part's subsections, labelled ``<letter>.1``, ``<letter>.2``…
    """
    path: str = ''
    label: Optional[str] = None
    title: str = ''
    pages: tuple[PageSpec, ...] = ()


@dataclass(frozen=True)
class Edition:
    """One edition of the project: a document built from one folder of the content.

    Attributes:
        id: Short name (letters, digits, ``_``, ``-``), unique in the project.
        title: Shown in the sidebar and page titles (default: ``index.md``'s title, else the
            project's).
        label: Shown in the edition switch and on the home page (default: the id, capitalised).
        description: One line for the home page.
        source: Folder under ``content/`` holding the edition's markdown (``.``: ``content/``
            itself); for a ``pdf`` edition, its PDF file under ``content/``.
        path: Folder under the site where it is written (``''``: the site root).
        layout: ``book``, ``slides``, ``paper``, or ``pdf`` (an existing PDF, annotated in the
            browser).
        group: Editions sharing a group get a switch in the top bar that links each page to its
            match in the others (``''``: none).
        features: Reader features, after merging the project's defaults (see :data:`FEATURES`).
        toc_groups: Headings of the contents sidebar's two groups (main pages, appendix).
        toc_depth: Headings of the current page listed in the sidebar (2: ``##``; 3: also
            ``###``).
        kicker: Top-bar label of a numbered page (``{label}``, ``{title}``, ``{nav}``).
        appendix_kicker: The same for appendix pages.
        appendix_prefix: Put before an appendix label in page titles and the pager (``App. ``).
        intro: Markdown under the title on a generated title page (no ``index.md``).
        notebooks: Folder of companion notebooks (relative to the project), linked from the page
            whose stem they start with; ``None``: no links.
        pdf: An existing PDF (relative to the project) offered by a "Download PDF" button;
            ``None``: none.
        pdf_name: File name the PDF downloads as (default: its file name, or a typeset PDF's
            ``name``).
        pdf_build: How to typeset the edition as a PDF (``pdf: auto`` or a mapping); ``None``:
            not typeset.
        notes_file: The note file (in the server's ``notes`` folder) the edition opens by
            default, with its own remembered choice; ``''``: the site-wide ``notes_file``.
        pages: The main pages, in order, numbered 1, 2, 3… by position.
        appendix: The appendix parts, in order, lettered A, B, C… by position.
    """
    id: str
    title: str = ''
    label: str = ''
    description: str = ''
    source: str = ''
    path: str = ''
    layout: str = 'book'
    group: str = ''
    features: Mapping[str, Any] = field(default_factory=lambda: dict(FEATURES))
    toc_groups: tuple[str, str] = ('Chapters', 'Appendices')
    toc_depth: int = 2
    kicker: str = 'Chapter {label}'
    appendix_kicker: str = 'Appendix {label}'
    appendix_prefix: str = 'App. '
    intro: str = ''
    notebooks: Optional[Path] = None
    pdf: Optional[Path] = None
    pdf_name: str = ''
    pdf_build: Optional[PdfSpec] = None
    notes_file: str = ''
    pages: tuple[PageSpec, ...] = ()
    appendix: tuple[PartSpec, ...] = ()

    @property
    def listed(self) -> bool:
        """Whether the edition lists any page (``pages`` or ``appendix``)."""
        return bool(self.pages or self.appendix)

    def on(self, feature: str) -> bool:
        """Whether a reader feature is on for this edition.

        Args:
            feature: A key of :data:`FEATURES`.

        Returns:
            The merged setting.
        """
        value = self.features.get(feature, FEATURES[feature])
        if feature in FEATURE_CHOICES:
            return value != 'off'
        return bool(value)

    def choice(self, feature: str) -> str:
        """The value of a choice feature (a key of :data:`FEATURE_CHOICES`), e.g. ``'auto'``."""
        return str(self.features.get(feature, FEATURES[feature]))

    @property
    def root(self) -> str:
        """Path from the edition's pages back to the site root (``''`` or ``'../'``)."""
        return '../' if self.path else ''


@dataclass(frozen=True)
class ServeSettings:
    """Where ``deckbook serve`` listens and keeps what readers write.

    Attributes:
        host: Interface to bind.
        port: First port to try.
        port_tries: How many ports to try, counting up from ``port``.
        comments: Folder of comment files.
        notes: Folder of note files.
        notes_file: Default note file in ``notes``.
        settings: The display-settings JSON file.
        auth_file: YAML file with the passwords (kept out of git).
    """
    host: str = '127.0.0.1'
    port: int = 8000
    port_tries: int = 5
    comments: Path = Path('comments')
    notes: Path = Path('notes')
    notes_file: str = 'notes.md'
    settings: Path = Path('settings.json')
    auth_file: Path = Path('auth.yaml')


@dataclass(frozen=True)
class Project:
    """A whole deckbook project.

    Attributes:
        root: Folder of the config file; relative paths in the config are relative to it.
        title: The project's title (home page, default edition title).
        description: One paragraph for the home page.
        author: Shown on the home page.
        storage_key: Prefix of the reader's browser storage (one per project).
        content: The content folder.
        site: The output folder.
        assets: Folders under ``content/`` copied to the site root (e.g. ``figures``).
        css: Extra stylesheets (relative to the project) added to every page.
        boxes: Box names (``::: key``) and their default titles.
        home_title: Title of the site's home page.
        home_intro: Markdown under the home page's title.
        home_footer: Markdown at the foot of the home page.
        editions: The editions, in order.
        serve: Settings for ``deckbook serve``.
        switcher: The project switcher's entries, shown in the top bar of every edition they
            name (empty: no switcher).
    """
    root: Path
    title: str
    description: str = ''
    author: str = ''
    storage_key: str = 'deckbook'
    content: Path = Path('content')
    site: Path = Path('site')
    assets: tuple[str, ...] = ('figures',)
    css: tuple[Path, ...] = ()
    boxes: Mapping[str, str] = field(default_factory=lambda: dict(DEFAULT_BOXES))
    home_title: str = ''
    home_intro: str = ''
    home_footer: str = ''
    editions: tuple[Edition, ...] = ()
    serve: ServeSettings = field(default_factory=ServeSettings)
    switcher: tuple[SwitcherEntry, ...] = ()

    @property
    def has_home(self) -> bool:
        """Whether the site gets a generated home page (no edition is at the site root)."""
        return all(e.path for e in self.editions)

    def edition(self, edition_id: str) -> Edition:
        """The edition with this id.

        Raises:
            KeyError: If there is none.
        """
        for edition in self.editions:
            if edition.id == edition_id:
                return edition
        raise KeyError(edition_id)

    def source_dir(self, edition: Edition) -> Path:
        """The folder of an edition's markdown sources (a PDF edition's PDF file)."""
        return (self.content / edition.source).resolve()

    def group_of(self, edition: Edition) -> list[Edition]:
        """The editions in an edition's group (itself included), in config order."""
        if not edition.group:
            return [edition]
        return [e for e in self.editions if e.group == edition.group]


def load_project(path: Path) -> Project:
    """Read and check a project's config file.

    Args:
        path: The YAML file, or a folder holding ``deckbook.yaml``.

    Returns:
        The project, with paths made absolute.

    Raises:
        FileNotFoundError: If the file is missing.
        ConfigError: If it is not valid YAML or does not follow the schema.
    """
    path = Path(path)
    if path.is_dir():
        path = path / CONFIG_NAME
    if not path.is_file():
        raise FileNotFoundError(f'config not found: {path} (run `deckbook init` to make one)')
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except yaml.YAMLError as err:
        raise ConfigError(f'{path.name} is not valid YAML: {err}') from err
    return parse_project(data, path.resolve().parent, path.name)


def parse_project(data: Any, root: Path, where: str = CONFIG_NAME) -> Project:
    """Check a decoded config and turn it into a :class:`Project`.

    Args:
        data: The decoded YAML.
        root: The project folder (relative paths are relative to it).
        where: Name used in messages.

    Returns:
        The project.

    Raises:
        ConfigError: If ``data`` does not follow the schema.
    """
    top = _mapping(data, where, TOP_KEYS)
    title = _text(top, 'title', where, required=True)
    features = _features(top.get('features', {}), f'{where}: features', dict(FEATURES))
    boxes = dict(DEFAULT_BOXES)
    for name, box_title in _mapping(top.get('boxes', {}), f'{where}: boxes').items():
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ConfigError(f'{where}: boxes: invalid box name {name!r} (lower-case letters, '
                              'digits, _ and -)')
        boxes[name] = _as_text(box_title, f'{where}: boxes.{name}')
    assets = tuple(_folder_name(a, f'{where}: assets')
                   for a in _list(top.get('assets', ['figures']), f'{where}: assets'))
    raw_editions = _list(top.get('editions'), f'{where}: editions')
    if not raw_editions:
        raise ConfigError(f'{where}: editions: list at least one edition, e.g. "- id: book"')
    editions = tuple(_edition(item, i, len(raw_editions), features, root, where)
                     for i, item in enumerate(raw_editions))
    _check_editions(editions, assets, where)
    home = _mapping(top.get('home', {}), f'{where}: home', HOME_KEYS)
    storage_key = _text(top, 'storage_key', where) or slugify(title) or 'deckbook'
    if not SLUG_RE.match(storage_key):
        raise ConfigError(f'{where}: storage_key: use lower-case letters, digits, _ and -')
    return Project(
        root=root, title=title, description=_text(top, 'description', where),
        author=_text(top, 'author', where), storage_key=storage_key,
        content=_path(root, top.get('content', 'content'), f'{where}: content'),
        site=_path(root, top.get('site', 'site'), f'{where}: site'),
        assets=assets,
        css=tuple(_path(root, c, f'{where}: css') for c in _list(top.get('css', []),
                                                                  f'{where}: css')),
        boxes=boxes, home_title=_text(home, 'title', f'{where}: home') or title,
        home_intro=_text(home, 'intro', f'{where}: home'),
        home_footer=_text(home, 'footer', f'{where}: home'),
        editions=editions, serve=_serve(top.get('serve', {}), root, where),
        switcher=_switcher(top.get('switcher'), editions, f'{where}: switcher'))


def slugify(text: str) -> str:
    """A lower-case, dash-separated slug of a text (for ids and storage keys).

    Args:
        text: Any text.

    Returns:
        Letters and digits joined by single dashes (may be empty).
    """
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')[:64]


#
# INTERNAL
#
def _edition(item: Any, index: int, count: int, features: dict[str, Any], root: Path,
             where: str) -> Edition:
    """Check one entry of ``editions`` and merge the defaults into it."""
    here = f'{where}: editions[{index}]'
    data = _mapping(item, here, EDITION_KEYS)
    edition_id = _text(data, 'id', here, required=True)
    if not SLUG_RE.match(edition_id):
        raise ConfigError(f'{here}.id: {edition_id!r} must be lower-case letters, digits, '
                          '_ and - (starting with a letter or digit)')
    here = f'{where}: editions[{edition_id}]'
    layout = _text(data, 'layout', here) or 'book'
    if layout not in LAYOUTS:
        raise ConfigError(f'{here}.layout: expected one of {", ".join(LAYOUTS)}, got {layout!r}')
    defaults = LAYOUT_DEFAULTS[layout]
    path = data.get('path', '' if count == 1 else edition_id)
    path = '' if path is None else _as_text(path, f'{here}.path').strip('/')
    if path and not SLUG_RE.match(path):
        raise ConfigError(f'{here}.path: {path!r} must be one folder name (lower-case letters, '
                          "digits, _ and -), or '' for the site root")
    toc_groups = data.get('toc_groups', defaults['toc_groups'])
    if not (isinstance(toc_groups, (list, tuple)) and len(toc_groups) == 2
            and all(isinstance(g, str) for g in toc_groups)):
        raise ConfigError(f'{here}.toc_groups: expected two headings, e.g. [Chapters, Appendices]')
    toc_depth = data.get('toc_depth', defaults['toc_depth'])
    if toc_depth not in (2, 3):
        raise ConfigError(f'{here}.toc_depth: expected 2 or 3, got {toc_depth!r}')
    if layout == 'pdf' and 'source' not in data:
        raise ConfigError(f'{here}.source: a pdf edition needs "source: <file>.pdf" (a PDF '
                          'under content/)')
    source = _as_text(data.get('source', edition_id), f'{here}.source').strip('/') or '.'
    if Path(source).is_absolute() or '..' in Path(source).parts:
        raise ConfigError(f'{here}.source: must be a folder inside content/, got {source!r}')
    if layout == 'pdf':
        if not source.lower().endswith('.pdf'):
            raise ConfigError(f'{here}.source: a pdf edition\'s source is a .pdf file under '
                              f'content/, got {source!r}')
        for key in ('group', 'pdf', 'pdf_name', 'pages', 'appendix'):
            if key in data:
                raise ConfigError(f'{here}.{key}: not available in a pdf edition'
                                  + (' (it offers its PDF already)' if key.startswith('pdf')
                                     else ' (its pages cannot be matched with other editions)'
                                     if key == 'group' else ' (its pages are the PDF\'s)'))
    notebooks = data.get('notebooks')
    pdf = data.get('pdf')
    pdf_build = _pdf_spec(pdf, root, edition_id, f'{here}.pdf')
    if pdf_build is not None:
        pdf = None
    notes_file = _text(data, 'notes_file', here)
    if notes_file and (not NOTES_FILE_RE.match(notes_file) or '..' in notes_file):
        raise ConfigError(f'{here}.notes_file: {notes_file!r} must be a plain .md file name')
    group = _text(data, 'group', here)
    if group and not SLUG_RE.match(group):
        raise ConfigError(f'{here}.group: use lower-case letters, digits, _ and -')
    return Edition(
        id=edition_id, title=_text(data, 'title', here),
        label=_text(data, 'label', here) or edition_id.replace('-', ' ').capitalize(),
        description=_text(data, 'description', here), source=source, path=path, layout=layout,
        group=group,
        features=_features(data.get('features', {}), f'{here}.features', dict(features)),
        toc_groups=(toc_groups[0], toc_groups[1]), toc_depth=int(toc_depth),
        kicker=_text(data, 'kicker', here) or defaults['kicker'],
        appendix_kicker=_text(data, 'appendix_kicker', here) or defaults['appendix_kicker'],
        appendix_prefix=_as_text(data.get('appendix_prefix', defaults['appendix_prefix']),
                                 f'{here}.appendix_prefix'),
        intro=_text(data, 'intro', here),
        notebooks=_path(root, notebooks, f'{here}.notebooks') if notebooks else None,
        pdf=_path(root, pdf, f'{here}.pdf') if pdf else None,
        pdf_name=_text(data, 'pdf_name', here) or (Path(str(pdf)).name if pdf else ''),
        pdf_build=pdf_build, notes_file=notes_file,
        pages=_page_list(data.get('pages'), f'{here}.pages'),
        appendix=_appendix(data.get('appendix'), f'{here}.appendix'))


def _page_list(value: Any, where: str) -> tuple[PageSpec, ...]:
    """``pages``: a list of files, or ``{path, label}`` mappings."""
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ConfigError(f'{where}: expected a list of files (or {{path, label}} entries)')
    return tuple(_page_spec(item, f'{where}[{i}]') for i, item in enumerate(value))


def _page_spec(item: Any, where: str) -> PageSpec:
    if isinstance(item, str):
        return PageSpec(_page_path(item, where))
    data = _mapping(item, where, PAGE_KEYS)
    if 'path' not in data:
        raise ConfigError(f'{where}: needs a path')
    return PageSpec(_page_path(data['path'], f'{where}.path'),
                    _label(data, where) if 'label' in data else None)


def _appendix(value: Any, where: str) -> tuple[PartSpec, ...]:
    """``appendix``: one part (a mapping), or a list of parts (mappings, or plain files)."""
    if value is None:
        return ()
    items = [value] if isinstance(value, dict) else value
    if not isinstance(items, list):
        raise ConfigError(f'{where}: expected a part ({{path, pages, label, title}}) or a list '
                          'of parts')
    parts = []
    for i, item in enumerate(items):
        here = where if isinstance(value, dict) else f'{where}[{i}]'
        if isinstance(item, str):
            parts.append(PartSpec(_page_path(item, here)))
            continue
        data = _mapping(item, here, PART_KEYS)
        if 'path' not in data and not data.get('pages'):
            raise ConfigError(f'{here}: a part needs a path (its front page), pages, or both')
        parts.append(PartSpec(
            _page_path(data['path'], f'{here}.path') if 'path' in data else '',
            _label(data, here) if 'label' in data else None, _text(data, 'title', here),
            _page_list(data.get('pages'), f'{here}.pages')))
    return tuple(parts)


def _page_path(value: Any, where: str) -> str:
    """A page file ending in ``.md``: relative to the edition's folder, or, with a leading ``/``,
    to the content folder (``/shared/intro.md``); ``..`` is refused, so it stays inside
    ``content/``."""
    text = _as_text(value, where).strip()
    rooted = text.startswith('/')
    path = Path(text.lstrip('/'))
    if not path.parts or text.startswith('//') or '..' in path.parts:
        raise ConfigError(f'{where}: expected a .md file relative to the edition\'s folder, or '
                          f'from content/ with a leading / (no ..), got {text!r}')
    if path.suffix != '.md':
        raise ConfigError(f'{where}: expected a .md file, got {text!r}')
    if path.stem == 'index' and len(path.parts) == 1 and not rooted:
        raise ConfigError(f'{where}: index.md is the title page; leave it out of the list')
    return ('/' if rooted else '') + path.as_posix()


def _label(data: dict[str, Any], where: str) -> str:
    label = data.get('label')
    label = '' if label is None else str(label).strip()
    if label and not LABEL_RE.match(label):
        raise ConfigError(f'{where}.label: use letters, digits, . and - (or \'\' for no '
                          f'number), got {label!r}')
    return label


def _pdf_spec(value: Any, root: Path, edition_id: str, where: str) -> Optional[PdfSpec]:
    """``pdf: auto`` or ``pdf: {engine, layout, name}`` as a :class:`PdfSpec` (``None`` for a
    path to an existing PDF, or no PDF)."""
    if value == 'auto':
        return PdfSpec(name=f'{edition_id}.pdf')
    if not isinstance(value, dict):
        return None
    data = _mapping(value, where, PDF_KEYS)
    engine = _text(data, 'engine', where) or 'typst'
    if engine not in PDF_ENGINES:
        raise ConfigError(f'{where}.engine: expected one of {", ".join(PDF_ENGINES)}, '
                          f'got {engine!r}')
    layout = data.get('layout')
    name = _text(data, 'name', where) or f'{edition_id}.pdf'
    if '/' in name or not name.endswith('.pdf'):
        raise ConfigError(f'{where}.name: expected a file name ending in .pdf, got {name!r}')
    return PdfSpec(engine, _path(root, layout, f'{where}.layout') if layout else None, name)


def _check_editions(editions: tuple[Edition, ...], assets: tuple[str, ...], where: str) -> None:
    """Ids and output paths must be unique, and paths must not clash with the site's own."""
    seen_ids: set[str] = set()
    seen_paths: dict[str, str] = {}
    for edition in editions:
        if edition.id in seen_ids:
            raise ConfigError(f'{where}: editions: the id {edition.id!r} is used twice')
        seen_ids.add(edition.id)
        if edition.path in seen_paths:
            shown = edition.path or "'' (the site root)"
            raise ConfigError(f'{where}: editions[{edition.id}].path: {shown} is already used by '
                              f'{seen_paths[edition.path]!r}')
        seen_paths[edition.path] = edition.id
        if edition.path in RESERVED_PATHS or edition.path in assets:
            raise ConfigError(f'{where}: editions[{edition.id}].path: {edition.path!r} is '
                              'reserved (static files, the API, logins or an assets folder)')


def _switcher(value: Any, editions: Sequence[Edition], where: str) -> tuple[SwitcherEntry, ...]:
    """``switcher:``: ``auto`` (every edition, a group once) or a list of entries.

    An entry is an edition id or a group name (an edition id wins), or a mapping
    ``{edition: id, label: ...}`` / ``{group: name, label: ...}``.
    """
    if value is None or value is False:
        return ()
    groups: dict[str, list[Edition]] = {}
    for edition in editions:
        if edition.group:
            groups.setdefault(edition.group, []).append(edition)
    by_id = {e.id: e for e in editions}
    if value == 'auto':
        items: list[Any] = []
        for edition in editions:
            if not edition.group:
                items.append({'edition': edition.id})
            elif groups[edition.group][0] is edition:
                items.append({'group': edition.group})
    else:
        items = _list(value, where)
    entries: list[SwitcherEntry] = []
    seen: dict[str, str] = {}
    for i, item in enumerate(items):
        here = f'{where}[{i}]'
        if isinstance(item, str):
            item = {'edition': item} if item in by_id else {'group': item}
        item = _mapping(item, here, SWITCHER_KEYS)
        if ('edition' in item) == ('group' in item):
            raise ConfigError(f'{here}: give either edition or group')
        label = _text(item, 'label', here)
        if 'edition' in item:
            edition_id = _as_text(item['edition'], f'{here}.edition')
            if edition_id not in by_id:
                raise ConfigError(f'{here}: no edition or group called {edition_id!r}')
            members = [by_id[edition_id]]
            entry = SwitcherEntry(label or by_id[edition_id].label, (edition_id,))
        else:
            group = _as_text(item['group'], f'{here}.group')
            if group not in groups:
                raise ConfigError(f'{here}: no edition or group called {group!r}')
            members = groups[group]
            entry = SwitcherEntry(label or members[0].label, tuple(e.id for e in members), group)
        for member in members:
            if member.id in seen:
                raise ConfigError(f'{here}: edition {member.id!r} is already in the switcher '
                                  f'({seen[member.id]})')
            seen[member.id] = entry.label
        entries.append(entry)
    return tuple(entries)


def _serve(value: Any, root: Path, where: str) -> ServeSettings:
    here = f'{where}: serve'
    data = _mapping(value, here, SERVE_KEYS)
    defaults = ServeSettings()
    port = data.get('port', defaults.port)
    tries = data.get('port_tries', defaults.port_tries)
    for key, number in (('port', port), ('port_tries', tries)):
        if not isinstance(number, int) or isinstance(number, bool) or number < 0:
            raise ConfigError(f'{here}.{key}: expected a whole number, got {number!r}')
    if tries < 1:
        raise ConfigError(f'{here}.port_tries: must be at least 1')
    notes_file = _text(data, 'notes_file', here) or defaults.notes_file
    if not NOTES_FILE_RE.match(notes_file) or '..' in notes_file:
        raise ConfigError(f'{here}.notes_file: {notes_file!r} must be a plain .md file name')
    return ServeSettings(
        host=_text(data, 'host', here) or defaults.host, port=port, port_tries=tries,
        comments=_path(root, data.get('comments', 'comments'), f'{here}.comments'),
        notes=_path(root, data.get('notes', 'notes'), f'{here}.notes'),
        notes_file=notes_file,
        settings=_path(root, data.get('settings', 'settings.json'), f'{here}.settings'),
        auth_file=_path(root, data.get('auth_file', 'auth.yaml'), f'{here}.auth_file'))


def _features(value: Any, where: str, base: dict[str, Any]) -> dict[str, Any]:
    """Merge a ``features`` mapping into ``base``, refusing unknown names and bad values
    (switches take true or false; choices one of their values, or false / true)."""
    data = _mapping(value, where)
    for name, on in data.items():
        if name not in FEATURES:
            raise ConfigError(f'{where}: unknown feature {name!r} (known: '
                              f'{", ".join(sorted(FEATURES))})')
        if name in FEATURE_CHOICES:
            choices = FEATURE_CHOICES[name]
            if isinstance(on, bool):
                on = choices[0] if on else 'off'
            if on not in choices:
                raise ConfigError(f'{where}.{name}: expected one of '
                                  f'{", ".join(c for c in choices if c != "off")} or false, '
                                  f'got {on!r}')
            base[name] = on
            continue
        if not isinstance(on, bool):
            raise ConfigError(f'{where}.{name}: expected true or false, got {on!r}')
        base[name] = on
    return base


def _mapping(value: Any, where: str, keys: Optional[frozenset[str]] = None) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f'{where}: expected a mapping (key: value lines)')
    if keys is not None:
        unknown = sorted(str(k) for k in value if k not in keys)
        if unknown:
            raise ConfigError(f'{where}: unknown key(s) {", ".join(unknown)} (known: '
                              f'{", ".join(sorted(keys))})')
    return value


def _list(value: Any, where: str) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ConfigError(f'{where}: expected a list (lines starting with "- ")')
    return value


def _text(data: Mapping[str, Any], key: str, where: str, required: bool = False) -> str:
    value = data.get(key)
    if value is None:
        if required:
            raise ConfigError(f'{where}: {key} is required')
        return ''
    return _as_text(value, f'{where}.{key}' if not where.endswith(key) else where).strip()


def _as_text(value: Any, where: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ConfigError(f'{where}: expected text, got {value!r}')
    return str(value)


def _folder_name(value: Any, where: str) -> str:
    name = _as_text(value, where).strip('/')
    if not name or '/' in name or name in ('.', '..') or name in RESERVED_PATHS:
        raise ConfigError(f'{where}: {value!r} must be one folder name under content/')
    return name


def _path(root: Path, value: Any, where: str) -> Path:
    path = Path(_as_text(value, where)).expanduser()
    return path if path.is_absolute() else (root / path).resolve()
