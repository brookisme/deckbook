"""
Build

Build a project's site: every edition into its folder, the site's home page when no edition is
at the root, the reader's static files, and the project's assets.

The site, for a book at the root and a presentation/paper pair below it::

    site/
      index.html, intro.html, …, sections.js,       (an edition at the root)
      search-index.js                                (with the search feature on)
      slides/index.html, slides/intro.html, …        (an edition with path: slides)
      paper/…, paper/paper.pdf
      figures/…                                       (assets, copied from content/)
      static/{css,js,vendor}/…, static/project/…     (the reader, and the project's css)

Nothing is written until every edition has rendered and passed the checks
(:mod:`deckbook.checks`), so a broken link or a missing figure leaves the last good site in place.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import hashlib
import html
import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

from markdown_it import MarkdownIt

from deckbook import checks, pdf, render, search
from deckbook.config import FEATURES, Edition, Project
from deckbook.render import Page
from deckbook.snippets import read_markdown


#
# CONSTANTS
#
PDF_WIDTHS: tuple[float, ...] = (0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5,
                                 3)
"""Page widths a PDF edition offers, as shares of its column (1: fit the width)."""
WEB_DIR: Path = Path(__file__).parent / 'web'
TEMPLATE_PATH: Path = WEB_DIR / 'template.html'
STATIC_DIR: Path = WEB_DIR / 'static'
SECTIONS_SCRIPT: str = 'sections.js'
ASSET_URL_RE: re.Pattern[str] = re.compile(
    r'(?P<attr>\b(?:src|href))="(?P<url>[^":?#]+\.(?:css|js|mjs))"')
VERSION_LENGTH: int = 10
INDEX: str = 'index'
PROJECT_CSS_DIR: str = 'static/project'
LAYOUT_CSS: dict[str, tuple[str, ...]] = {
    'book': ('deckbook.css',),
    'slides': ('deckbook.css', 'slides.css'),
    'paper': ('deckbook.css', 'slides.css', 'paper.css'),
    'pdf': ('deckbook.css', 'pdfview.css'),
}
PDF_VENDORS: tuple[str, ...] = ('pdfjs', 'pdf-lib')
"""Vendored folders under ``static/vendor/`` that only sites with a PDF edition get."""
FEATURE_BLOCK_RE: re.Pattern[str] = re.compile(
    r'<!--if:(?P<name>[a-z_]+)-->\n?(?P<body>.*?)<!--endif:(?P=name)-->\n?', re.S)
LAYOUT_LABELS: dict[str, str] = {'book': 'Book', 'slides': 'Presentation', 'paper': 'Paper',
                                 'pdf': 'PDF'}


#
# PUBLIC
#
class BuildError(ValueError):
    """Content that cannot be built: missing pages, broken links or figures, bad labels."""


@dataclass
class RenderedEdition:
    """One edition, rendered and checked but not yet written.

    Attributes:
        edition: Its config.
        title: Its title (config, else ``index.md``'s, else the project's).
        pages: Its pages, rendered, in reading order.
        index_html: Its title page's article (from ``index.md``, or generated).
        problems: Broken links, missing images and bad labels found.
        warnings: Markdown files in its folder that its lists leave out (not built).
        switch: For each page stem (and ``index``), the matching stem in every other edition of
            its group: ``{stem: {edition id: stem}}``.
        pdf: The PDF to offer (an existing file, or the typeset one in the cache), or ``None``.
        pdf_name: The name it is published and downloaded as.
        pdf_status: For a typeset PDF: ``built``, ``cached``, ``stale`` or ``none``.
        pdf_pages: A PDF edition's page count (0 if unknown at build time).
    """
    edition: Edition
    title: str
    pages: list[Page]
    index_html: str
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    switch: dict[str, dict[str, str]] = field(default_factory=dict)
    pdf: Optional[Path] = None
    pdf_name: str = ''
    pdf_status: str = ''
    pdf_pages: int = 0


@dataclass
class BuildResult:
    """What a build wrote.

    Attributes:
        site: The output folder.
        editions: The rendered editions, in config order.
        warnings: Things worth fixing that did not stop the build.
    """
    site: Path
    editions: list[RenderedEdition]
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """One line per edition, e.g. ``book: 16 pages -> site/``."""
        lines = []
        for item in self.editions:
            where = self.site / item.edition.path if item.edition.path else self.site
            pdf_note = f', PDF {item.pdf_status}' if item.pdf_status else ''
            count = (f'{item.pdf_pages or "?"} PDF pages' if item.edition.layout == 'pdf'
                     else f'{len(item.pages)} pages')
            lines.append(f'{item.edition.id} ({item.edition.layout}): {count} -> {where}'
                         f'{pdf_note}')
        return '\n'.join(lines)


def build_project(project: Project, out_dir: Optional[Path] = None, force_pdf: bool = False,
                  require_pdf: bool = False) -> BuildResult:
    """Build the whole site.

    Editions with ``pdf: auto`` (or ``{engine, layout, name}``) are typeset first, unless their
    cached PDF is still current (:func:`deckbook.pdf.ensure_pdf`).

    Args:
        project: The project (:func:`deckbook.config.load_project`).
        out_dir: Output folder (default: the project's ``site``); it is emptied first.
        force_pdf: Typeset the PDFs even if they are current.
        require_pdf: Fail if a PDF cannot be made or is out of date (instead of warning).

    Returns:
        What was built.

    Raises:
        FileNotFoundError: If an edition's folder is missing.
        BuildError: If an edition has no pages, the checks find problems, or (with
            ``require_pdf``) a PDF cannot be made.
        deckbook.snippets.SnippetError: If a shared snippet cannot be inserted.
    """
    out = Path(out_dir or project.site)
    rendered = [render_edition(project, e) for e in project.editions]
    warnings = [w for r in rendered for w in r.warnings] + _link_editions(project, rendered)
    problems = [p for r in rendered for p in r.problems]
    if problems:
        raise BuildError('broken links, labels or figures:\n  ' + '\n  '.join(problems))
    template = TEMPLATE_PATH.read_text(encoding='utf-8')
    css_names = [css.name for css in project.css]
    if len(set(css_names)) != len(css_names):
        raise BuildError(f'css: two stylesheets share a file name: {css_names}')
    for css in project.css:
        if not css.is_file():
            raise FileNotFoundError(f'css: stylesheet not found: {css}')
    warnings += _prepare_pdfs(project, rendered, force_pdf, require_pdf)
    _reset(out, project)
    has_pdf = any(e.layout == 'pdf' for e in project.editions)
    shutil.copytree(STATIC_DIR, out / 'static', ignore=None if has_pdf else _skip_pdf_vendors)
    (out / '.nojekyll').write_text('')  # GitHub Pages from a branch: skip Jekyll
    if project.css:
        (out / PROJECT_CSS_DIR).mkdir(parents=True)
        for css in project.css:
            shutil.copyfile(css, out / PROJECT_CSS_DIR / css.name)
    for asset in project.assets:
        if (project.content / asset).is_dir():
            shutil.copytree(project.content / asset, out / asset)
    for item in rendered:
        warnings += _write_edition(project, item, rendered, template, out)
    if project.has_home:
        (out / 'index.html').write_text(home_html(project, rendered), encoding='utf-8')
    version_assets(out)
    return BuildResult(out, rendered, warnings)


def version_assets(site: Path) -> None:
    """Add ``?v=<content hash>`` to every page's links to the site's own scripts and
    stylesheets, so a browser may keep them (see :mod:`deckbook.serve`) and still fetches a file
    again once it changes.

    Args:
        site: The built site.
    """
    hashes: dict[Path, str] = {}

    def versioned(match: re.Match[str], page: Path) -> str:
        target = (page.parent / match['url']).resolve()
        if target not in hashes:
            if not target.is_file():
                return match[0]
            hashes[target] = hashlib.sha256(target.read_bytes()).hexdigest()[:VERSION_LENGTH]
        return f'{match["attr"]}="{match["url"]}?v={hashes[target]}"'

    for page in site.rglob('*.html'):
        text = page.read_text(encoding='utf-8')
        new = ASSET_URL_RE.sub(lambda m, page=page: versioned(m, page), text)
        if new != text:
            page.write_text(new, encoding='utf-8')


def render_edition(project: Project, edition: Edition) -> RenderedEdition:
    """Render and check one edition's pages and title page.

    Args:
        project: The project.
        edition: One of its editions.

    Returns:
        The rendered edition (``problems`` lists what the checks found).

    Raises:
        FileNotFoundError: If the edition's folder is missing.
        BuildError: If it has no pages.
    """
    if edition.layout == 'pdf':
        return _render_pdf_edition(project, edition)
    folder = project.source_dir(edition)
    if not edition.listed:
        raise BuildError(render.no_pages_message(edition))
    pages = render.edition_pages(project, edition)
    index_path = folder / 'index.md'
    index_text = read_markdown(index_path, project.content) if index_path.is_file() else ''
    title = edition.title or render.title_of(index_text) or project.title
    md = render.make_markdown(edition.layout, project.boxes, edition.root, project.assets)
    index_html, problems = render.render_pages(pages, index_text, md, edition.layout,
                                               edition.id)
    if not index_html:
        index_html = _generated_index(edition, title, pages, md)
    bodies = {p.filename: p.body_html for p in pages} | {'index.html': index_html}
    others = [e.path for e in project.editions if e.path and e.path != edition.path]
    skip = tuple(f'{name}/' for name in (*project.assets, 'static', *others))
    found = checks.check_links(bodies, skip) + checks.check_images(bodies, project.content,
                                                                  edition.root)
    problems += [f'{edition.id}/{problem}' for problem in found]
    unlisted = [f'{edition.id}: {name} is in {folder.name}/ but not listed in pages: or '
                'appendix: (not built)' for name in render.unlisted_files(folder, pages)]
    return RenderedEdition(edition, title, pages, index_html, problems, unlisted)


def home_html(project: Project, rendered: Sequence[RenderedEdition]) -> str:
    """The site's home page: the project's title and a card for each edition.

    Args:
        project: The project.
        rendered: Its rendered editions.

    Returns:
        A complete HTML page.
    """
    md = render.make_markdown('book', project.boxes)
    cards = []
    for item in rendered:
        edition = item.edition
        line = edition.description or ''
        cards.append(
            f'<li><a href="{html.escape(edition.path)}/index.html">'
            f'<p class="kind">{LAYOUT_LABELS[edition.layout]}</p>'
            f'<b>{render.title_html(edition.label)}</b>'
            f'<span>{render.title_html(item.title)}</span>'
            + (f'<span>{md.renderInline(line)}</span>' if line else '') + '</a></li>')
    intro = project.home_intro or project.description
    footer = md.render(project.home_footer) if project.home_footer else ''
    author = f'<p class="lede">{html.escape(project.author)}</p>' if project.author else ''
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="color-scheme" content="light">\n'
        '<style>html { background: #fbfaf6; }</style>\n'
        f'<title>{html.escape(project.home_title)}</title>\n'
        '<link rel="stylesheet" href="static/vendor/katex/katex.min.css">\n'
        '<link rel="stylesheet" href="static/css/deckbook.css">\n'
        + ''.join(f'<link rel="stylesheet" href="{PROJECT_CSS_DIR}/{html.escape(c.name)}">\n'
                  for c in project.css)
        + '</head>\n<body class="home-page">\n<main class="home">\n'
        f'<h1>{render.title_html(project.home_title)}</h1>\n{author}'
        + (f'<div class="lede">{md.render(intro)}</div>\n' if intro else '')
        + f'<ul class="editions">\n{chr(10).join(cards)}\n</ul>\n'
        + (f'<footer>{footer}</footer>\n' if footer else '')
        + '</main>\n<script src="static/vendor/katex/katex.min.js"></script>\n'
        '<script src="static/js/deckbook.js"></script>\n</body>\n</html>\n')


def apply_features(template: str, features: dict[str, bool]) -> str:
    """Keep the ``<!--if:name-->…<!--endif:name-->`` blocks of features that are on, and drop
    the others.

    Args:
        template: The page template.
        features: Feature names and whether each is on (unknown names count as off).

    Returns:
        The template without the markers.
    """
    previous = None
    while previous != template:
        previous = template
        template = FEATURE_BLOCK_RE.sub(
            lambda m: m['body'] if features.get(m['name'], False) else '', template)
    return template


def page_name(page: Page, edition: Edition) -> str:
    """How a page is named in titles and the pager: ``4. Title``, ``App. B. Title`` or just the
    title for an unnumbered page.

    Args:
        page: The page.
        edition: Its edition.

    Returns:
        Plain text.
    """
    nav = (edition.appendix_prefix if page.appendix else '') + page.shown_label
    return f'{nav}. {page.title}' if page.shown_label else page.title


def kicker(page: Page, edition: Edition) -> str:
    """The top-bar label of a page (from the edition's ``kicker`` / ``appendix_kicker``).

    Args:
        page: The page.
        edition: Its edition.

    Returns:
        Plain text; the title alone for an unnumbered page.
    """
    if not page.shown_label:
        return page.title
    pattern = edition.appendix_kicker if page.appendix else edition.kicker
    nav = (edition.appendix_prefix if page.appendix else '') + page.shown_label
    return pattern.format(label=page.shown_label, title=page.title, nav=nav)


def switch_targets(pages: Sequence[Page], others: Sequence[Page]) -> dict[str, str]:
    """Where the edition switch leads from each page of one edition into another.

    A page leads to the first page its ``<!-- match: … -->`` line names that the other edition
    has; failing that, to the first page of the other edition whose line names it; failing that,
    to the other edition's title page.

    Args:
        pages: This edition's pages.
        others: The other edition's pages.

    Returns:
        ``{stem: other stem}`` for every page, and ``index`` → ``index``.
    """
    known = {p.stem for p in others} | {INDEX}
    targets = {INDEX: INDEX}
    for page in pages:
        mine = next((s for s in page.matches if s in known), '')
        theirs = next((o.stem for o in others if page.stem in o.matches), '')
        targets[page.stem] = mine or theirs or INDEX
    return targets


#
# INTERNAL
#
def _link_editions(project: Project, rendered: list[RenderedEdition]) -> list[str]:
    """Fill each edition's switch targets; return warnings about unknown match stems."""
    by_id = {r.edition.id: r for r in rendered}
    warnings: list[str] = []
    for item in rendered:
        group = [by_id[e.id] for e in project.group_of(item.edition)
                 if e.id != item.edition.id and e.id in by_id]
        if not group:
            continue
        known = [p.stem for other in group for p in other.pages]
        warnings += checks.check_matches({p.stem: p.matches for p in item.pages}, known,
                                         item.edition.id)
        for other in group:
            for stem, target in switch_targets(item.pages, other.pages).items():
                item.switch.setdefault(stem, {})[other.edition.id] = target
    return warnings


def _prepare_pdfs(project: Project, rendered: Sequence[RenderedEdition], force: bool,
                  require: bool) -> list[str]:
    """Find or typeset each edition's PDF (sets ``pdf`` and ``pdf_name``); return warnings."""
    warnings: list[str] = []
    for item in rendered:
        edition = item.edition
        if edition.pdf is not None:
            if edition.pdf.is_file():
                item.pdf, item.pdf_name = edition.pdf, edition.pdf_name
            else:
                warnings.append(f'{edition.id}: pdf not found, no download button: '
                                f'{edition.pdf}')
        elif edition.pdf_build is not None:
            try:
                result = pdf.ensure_pdf(project, edition, force, require)
            except pdf.PdfError as err:
                raise BuildError(f'PDF: {err}') from err
            if result.message:
                warnings.append(result.message)
            item.pdf, item.pdf_name = result.path, edition.pdf_name or edition.pdf_build.name
            item.pdf_status = result.status
    return warnings


def _reset(out: Path, project: Project) -> None:
    """Empty the output folder, refusing to delete the project or its content."""
    out = out.resolve()
    if out in (project.root, project.content) or out in project.content.parents \
            or project.content in out.parents:
        raise BuildError(f'refusing to build into {out}: it holds the project or its content')
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)


def _write_edition(project: Project, item: RenderedEdition, rendered: Sequence[RenderedEdition],
                   template: str, out: Path) -> list[str]:
    """Write one edition's pages, title page and sections index; return warnings."""
    edition = item.edition
    folder = out / edition.path if edition.path else out
    folder.mkdir(parents=True, exist_ok=True)
    if edition.layout == 'pdf':
        return _write_pdf_edition(project, item, rendered, template, folder)
    warnings: list[str] = []
    pdf_button = ''
    if item.pdf is not None:
        served = item.pdf.name if edition.pdf_build is None else edition.pdf_build.name
        shutil.copyfile(item.pdf, folder / served)
        pdf_button = (f'<a class="btn" id="download-pdf" href="{html.escape(served)}" '
                      f'download="{html.escape(item.pdf_name)}" '
                      'title="Download this edition as a PDF">Download PDF</a>')
    page_template = _edition_template(project, edition, template, rendered, pdf_button)
    pages = item.pages
    for i, page in enumerate(pages):
        prev_page = pages[i - 1] if i > 0 else None
        next_page = pages[i + 1] if i + 1 < len(pages) else None
        fields = {
            '{{page_title}}': html.escape(f'{page_name(page, edition)} — {item.title}'),
            '{{sidebar}}': _sidebar_html(item, page),
            '{{kicker}}': html.escape(kicker(page, edition)),
            '{{pager}}': _pager_html(edition, prev_page, next_page),
            '{{companion}}': _notebook_html(page, edition),
            '{{body}}': page.body_html,
        }
        (folder / page.filename).write_text(_fill(project, page_template, item, page.stem, fields),
                                            encoding='utf-8')
    fields = {
        '{{page_title}}': html.escape(item.title),
        '{{sidebar}}': _sidebar_html(item, None),
        '{{kicker}}': '',
        '{{pager}}': _pager_html(edition, None, pages[0], first=True),
        '{{companion}}': '',
        '{{body}}': item.index_html,
    }
    (folder / 'index.html').write_text(_fill(project, page_template, item, INDEX, fields),
                                       encoding='utf-8')
    index_json = json.dumps(render.sections_index(pages), ensure_ascii=False, indent=1)
    index_json = index_json.replace('</', '<\\/')  # a title can never close the script tag
    (folder / SECTIONS_SCRIPT).write_text(f'window.BOOK_SECTIONS = {index_json};\n',
                                          encoding='utf-8')
    if edition.on('search'):
        index = search.search_index(pages, lambda page: page_name(page, edition))
        (folder / search.SEARCH_SCRIPT).write_text(search.search_script(index), encoding='utf-8')
    return warnings


def _edition_template(project: Project, edition: Edition, template: str,
                      rendered: Sequence[RenderedEdition], pdf_button: str) -> str:
    """The template with the edition's features applied and its fixed fields filled in."""
    features = {name: edition.on(name) for name in FEATURES}
    features['note_files'] = features['note_files'] and features['notes']
    if edition.layout == 'pdf':
        features['print'] = False  # a PDF edition offers "Download PDF" instead
        features['search'] = False  # nothing to index: PDF.js has its own find
    features['search_panel'] = features['search_panel'] and features['search']
    search_panel = edition.choice('search_panel') if features['search_panel'] else 'off'
    out = apply_features(template, features)
    root = edition.root
    sheets = [f'{root}static/css/{name}' for name in LAYOUT_CSS[edition.layout]]
    if edition.layout == 'pdf':
        sheets.insert(0, f'{root}static/vendor/pdfjs/pdf_viewer.css')
    sheets += [f'{root}static/css/auth.css'] + [f'{root}{PROJECT_CSS_DIR}/{c.name}'
                                                for c in project.css]
    classes = [f'layout-{edition.layout}', f'edition-{edition.id}']
    if features['search_panel']:
        classes.append('search-closed')  # search.js opens it; no empty panel on first paint
    home_href, home_title = ((f'{root}index.html', 'Home') if project.has_home
                             else ('index.html', 'Back to the title page'))
    fixed = {
        '{{stylesheets}}': '\n'.join(f'<link rel="stylesheet" href="{html.escape(s)}">'
                                     for s in sheets),
        '{{body_classes}}': ' '.join(classes),
        '{{root}}': root,
        '{{store}}': project.storage_key,
        '{{edition}}': edition.id,
        '{{notes_file}}': html.escape(edition.notes_file),
        '{{pdf_editions}}': html.escape(json.dumps(
            {e.id: f'{e.path}/' if e.path else '' for e in project.editions
             if e.layout == 'pdf'})),
        '{{layout}}': edition.layout,
        '{{zoom}}': 'on' if features['figure_zoom'] else 'off',
        '{{search_panel}}': search_panel,
        '{{home_href}}': home_href,
        '{{home_title}}': home_title,
        '{{pdf_button}}': pdf_button,
        '{{project_switch}}': project_switch_html(project, edition),
    }
    for key, value in fixed.items():
        out = out.replace(key, value)
    return out


def project_switch_html(project: Project, edition: Edition) -> str:
    """The project switcher (``switcher:``) for an edition's top bar, or ``''``.

    Each entry links to its first edition's title page; the entry holding ``edition`` is
    highlighted and links to the edition itself, so a reader stays in their group. On narrow
    screens a ``<select>`` takes the links' place.
    """
    if not any(edition.id in entry.editions for entry in project.switcher):
        return ''
    by_id = {e.id: e for e in project.editions}
    links, options = [], []
    for entry in project.switcher:
        current = edition.id in entry.editions
        target = edition if current else by_id[entry.editions[0]]
        folder = f'{target.path}/' if target.path else ''
        href = html.escape(f'{edition.root}{folder}index.html')
        label = html.escape(entry.label)
        mark = ' class="current" aria-current="true"' if current else ''
        links.append(f'<a href="{href}"{mark} data-editions="{" ".join(entry.editions)}">'
                     f'{label}</a>')
        options.append(f'<option value="{href}"{" selected" if current else ""}>{label}'
                       '</option>')
    return ('<nav class="project-switch" aria-label="Project">' + ''.join(links)
            + '<select aria-label="Go to" onchange="location.href=this.value">'
            + ''.join(options) + '</select></nav>')


def _fill(project: Project, template: str, item: RenderedEdition, stem: str,
          fields: dict[str, str]) -> str:
    """Fill the per-page fields (the body last, so text in it is never taken for a field)."""
    edition = item.edition
    filename = f'{stem}.html'
    values = {
        '{{page_id}}': f'{edition.path}/{stem}' if edition.path else stem,
        '{{file}}': filename,
        '{{edition_switch}}': _switch_html(project, item, stem, filename),
        '{{comments_id}}': f'{edition.id}/{stem}',
        **fields,
    }
    body = values.pop('{{body}}')
    out = template
    for key, value in values.items():
        out = out.replace(key, value)
    return out.replace('{{body}}', body)


def _switch_html(project: Project, item: RenderedEdition, stem: str, filename: str) -> str:
    """Links to this page and to its match in the other editions of its group (none alone)."""
    targets = item.switch.get(stem, {})
    if not targets:
        return ''
    edition = item.edition
    links: list[str] = []
    for other in project.group_of(edition):
        if other.id == edition.id:
            href, current = filename, ' class="current" aria-current="page"'
        elif other.id in targets:
            folder = f'{other.path}/' if other.path else ''
            href, current = f'{edition.root}{folder}{targets[other.id]}.html', ''
        else:
            continue
        links.append(f'<a href="{html.escape(href)}"{current} data-edition="{other.id}">'
                     f'{html.escape(other.label)}</a>')
    return f'<nav class="view-switch" aria-label="Edition">{"".join(links)}</nav>'


def _render_pdf_edition(project: Project, edition: Edition) -> RenderedEdition:
    """A PDF edition: no markdown pages, a viewer as its title page."""
    source = project.source_dir(edition)
    if not source.is_file():
        raise BuildError(f'{edition.id}: PDF not found: {source}')
    meta_title, page_count = _pdf_info(source)
    title = edition.title or meta_title or source.stem
    item = RenderedEdition(edition, title, [], _pdf_viewer_html(edition, source), [])
    item.pdf, item.pdf_name, item.pdf_pages = source, source.name, page_count
    return item


def _write_pdf_edition(project: Project, item: RenderedEdition,
                       rendered: Sequence[RenderedEdition], template: str,
                       folder: Path) -> list[str]:
    """Write a PDF edition: the viewer page, the PDF and ``sections.js``."""
    edition = item.edition
    assert item.pdf is not None
    shutil.copyfile(item.pdf, folder / item.pdf.name)
    download = (f'<a class="btn" id="download-pdf" href="{html.escape(item.pdf.name)}" '
                f'download="{html.escape(item.pdf.name)}" title="Download the original PDF '
                '(to print it, or read it elsewhere)">Download PDF</a>')
    page_template = _edition_template(project, edition, template, rendered, download)
    fields = {
        '{{page_title}}': html.escape(item.title),
        '{{sidebar}}': _pdf_sidebar_html(item),
        '{{kicker}}': '',
        '{{pager}}': '',
        '{{companion}}': '',
        '{{body}}': item.index_html,
        '{{comments_id}}': f'{edition.id}/{pdf_page_id(item.pdf)}',
    }
    (folder / 'index.html').write_text(_fill(project, page_template, item, INDEX, fields),
                                       encoding='utf-8')
    items = {f'p{n}': {'page': 'index.html', 'anchor': f'page={n}', 'title': f'p. {n}',
                       'kind': 'page'} for n in range(1, item.pdf_pages + 1)}
    index_json = json.dumps({'order': [], 'items': items}, ensure_ascii=False)
    (folder / SECTIONS_SCRIPT).write_text(f'window.BOOK_SECTIONS = {index_json};\n',
                                          encoding='utf-8')
    return []


def pdf_page_id(pdf: Path) -> str:
    """The page part of a PDF edition's comment id: its file stem, made safe (``smith-2020``).

    Args:
        pdf: The PDF.

    Returns:
        Letters, digits, ``_`` and ``-`` (at most 64).
    """
    return re.sub(r'[^A-Za-z0-9_-]+', '-', pdf.stem).strip('-')[:64] or 'pdf'


def _pdf_info(path: Path) -> tuple[str, int]:
    """The PDF's metadata title and page count, with PyMuPDF if it is installed (else
    ``('', 0)``: the viewer finds both itself)."""
    try:
        import pymupdf
    except ImportError:
        return '', 0
    try:
        with pymupdf.open(path) as document:
            return (document.metadata or {}).get('title', '').strip(), document.page_count
    except Exception:  # noqa: BLE001 - a PDF PyMuPDF can't read may still open in PDF.js
        return '', 0


def _pdf_viewer_html(edition: Edition, pdf: Path) -> str:
    """The viewer's markup (static/js/pdfview.mjs fills it in)."""
    comments = edition.on('comments')
    tools = ['<label class="pdf-goto">Page <input id="pdf-page" type="number" min="1" '
             'value="1" aria-label="Page number"> of <span id="pdf-count">…</span></label>',
             '<label class="pdf-width" title="Page width, as a share of the column (A− / A+ '
             'step through these)">Width <select id="pdf-width" aria-label="Page width">'
             + ''.join(f'<option value="{w:g}"{" selected" if w == 1 else ""}>'
                       f'{round(w * 100)}%{" (fit)" if w == 1 else ""}</option>'
                       for w in PDF_WIDTHS)
             + '</select></label>']
    if comments:
        tools += ['<button id="pdf-page-comment" class="btn small" type="button" '
                  'title="Comment on the page as a whole (the only kind of comment on a '
                  'scanned page)">+ Page comment</button>',
                  '<button id="pdf-export" class="btn small" type="button" title="Download a '
                  'copy of the PDF with these highlights and comments as PDF annotations">'
                  'Export annotated PDF</button>']
    return (f'<div class="pdf-toolbar no-annotate">{"".join(tools)}'
            '<span id="pdf-status" class="pdf-status"></span></div>\n'
            f'<div class="pdf-frame"><div id="pdf-container" class="pdf-container" tabindex="-1" '
            f'data-src="{html.escape(pdf.name)}" data-edition="{edition.id}">'
            '<div id="pdf-viewer" class="pdfViewer"></div></div></div>\n'
            '<noscript><p>The PDF viewer needs JavaScript: <a href="'
            f'{html.escape(pdf.name)}">open the PDF</a>.</p></noscript>\n'
            f'<script type="module" src="{edition.root}static/js/pdfview.mjs"></script>')


def _pdf_sidebar_html(item: RenderedEdition) -> str:
    outline, pages = item.edition.toc_groups
    return ('<nav class="toc no-annotate pdf-toc">'
            f'<a class="book-title" href="index.html">{render.title_html(item.title)}</a>'
            f'<div class="toc-group" id="pdf-outline-head" hidden>{html.escape(outline)}</div>'
            '<ol class="toc-list" id="pdf-outline"></ol>'
            f'<div class="toc-group">{html.escape(pages)}</div>'
            '<ol class="toc-list pdf-page-list" id="pdf-page-list"></ol></nav>')


def _skip_pdf_vendors(folder: str, names: list[str]) -> list[str]:
    """``copytree`` ignore: leave out PDF.js and pdf-lib (sites without a PDF edition)."""
    return [n for n in names if n in PDF_VENDORS] if Path(folder).name == 'vendor' else []


def _sidebar_html(item: RenderedEdition, current: Optional[Page]) -> str:
    edition = item.edition
    main_group, appendix_group = edition.toc_groups
    parts: list[str] = ['<nav class="toc no-annotate">',
                        f'<a class="book-title" href="index.html">{render.title_html(item.title)}'
                        '</a>',
                        f'<div class="toc-group">{html.escape(main_group)}</div>'
                        '<ol class="toc-list">']
    in_appendix = False
    for page in item.pages:
        if page.appendix and not in_appendix:
            in_appendix = True
            parts += ['</ol>', f'<div class="toc-group">{html.escape(appendix_group)}</div>',
                      '<ol class="toc-list">']
        if page.part_heading[0] or page.part_heading[1]:
            label, title = page.part_heading
            parts.append(f'<li class="toc-part"><span class="toc-num">{html.escape(label)}'
                         f'</span> {render.title_html(title)}</li>')
        is_current = current is not None and page.stem == current.stem
        cls = ' class="current"' if is_current else ''
        parts.append(f'<li{cls}><a href="{page.filename}"><span class="toc-num">'
                     f'{html.escape(page.shown_label)}</span> {render.title_html(page.title)}</a>')
        headings = [h for h in page.headings if h.level <= edition.toc_depth] \
            if is_current else []
        if headings:
            parts.append('<ol class="toc-sub">')
            for h in headings:
                cls = '' if h.level == 2 else ' class="toc-h3"'
                parts.append(f'<li{cls}><a href="#{h.anchor}">{html.escape(h.text)}</a></li>')
            parts.append('</ol>')
        parts.append('</li>')
    parts += ['</ol>', '</nav>']
    return '\n'.join(parts)


def _pager_html(edition: Edition, prev_page: Optional[Page], next_page: Optional[Page],
                first: bool = False) -> str:
    parts = ['<nav class="pager no-annotate">']
    if prev_page:
        parts.append(f'<a class="prev" href="{prev_page.filename}">← '
                     f'{render.title_html(page_name(prev_page, edition))}</a>')
    elif first:
        parts.append('<span></span>')
    else:
        parts.append('<a class="prev" href="index.html">← Title</a>')
    if next_page:
        parts.append(f'<a class="next" href="{next_page.filename}">'
                     f'{render.title_html(page_name(next_page, edition))} →</a>')
    parts.append('</nav>')
    return '\n'.join(parts)


def _notebook_html(page: Page, edition: Edition) -> str:
    """Names of the page's companion notebooks (``<stem>.ipynb``, ``<stem>_*.ipynb``)."""
    folder = edition.notebooks
    if folder is None or not folder.is_dir():
        return ''
    found = sorted(n.name for n in folder.glob(f'{page.stem}*.ipynb')
                   if n.stem == page.stem or n.stem.startswith(f'{page.stem}_'))
    if not found:
        return ''
    items = ''.join(f'<code>{html.escape(folder.name)}/{html.escape(n)}</code> ' for n in found)
    label = 'Companion notebook' if len(found) == 1 else 'Companion notebooks'
    return f'<div class="notebook-link no-annotate">{label}: {items}</div>'


def _generated_index(edition: Edition, title: str, pages: Sequence[Page],
                     md: MarkdownIt) -> str:
    """A title page for an edition without ``index.md``: its title, intro and contents."""
    parts = [f'<h1>{render.title_html(title)}</h1>']
    if edition.intro:
        parts.append(md.render(edition.intro))
    groups = ((edition.toc_groups[0], [p for p in pages if not p.appendix]),
              (edition.toc_groups[1], [p for p in pages if p.appendix and
                                       (p.top_level or p.part_heading != ('', ''))]))
    for heading, group in groups:
        if not group:
            continue
        parts.append(f'<h2>{html.escape(heading)}</h2><ol class="index-list">')
        for p in group:
            # a part with no front page is entered through its first subsection
            label, title = (p.part_heading if not p.top_level and p.part_heading[1]
                            else (p.shown_label, p.title))
            parts.append(f'<li><a href="{p.filename}"><span class="toc-num">'
                         f'{html.escape(label)}</span> {render.title_html(title)}</a></li>')
        parts.append('</ol>')
    return '\n'.join(parts)

