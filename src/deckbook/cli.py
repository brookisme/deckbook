"""
CLI

The ``deckbook`` command::

    deckbook init [FOLDER] [--title T] [--kind book|talk]   start a project
    deckbook build [-c deckbook.yaml] [-o site] [--force-pdf] [--require-pdf]   build the site
    deckbook pdf [EDITION ...] [-c deckbook.yaml] [--force] [--require-pdf]      typeset PDFs
    deckbook pages [EDITION ...] [-c deckbook.yaml]           print pages:/appendix: lists for
                                                              the NN_/A_ files there now
    deckbook ingest SOURCE --name NAME [-c deckbook.yaml] [--layout paper] [--force]
                                                              a paper as a new edition
    deckbook migrate-comments [-c deckbook.yaml] [--comments-s3 URL] [--dry-run]
                                                              move old comments to <edition>/
    deckbook serve [-c deckbook.yaml] [--port 8000] [...]     build, serve and keep rebuilding

License: BSD 3-Clause
"""
#
# IMPORTS
#
import argparse
import sys
from pathlib import Path
from typing import Optional, Sequence

from deckbook import __version__
from deckbook.auth import Auth, load_auth
from deckbook.build import BuildError, build_project
from deckbook.config import CONFIG_NAME, ConfigError, Project, load_project
from deckbook.ingest import IngestError, ingest
from deckbook.pagelist import project_lists_text
from deckbook.pdf import PdfError, ensure_pdf
from deckbook.scaffold import KINDS, init_project
from deckbook.snippets import SnippetError
from deckbook.store import make_store, migrate_local


#
# CONSTANTS
#
USER_ERRORS: tuple[type[Exception], ...] = (ConfigError, BuildError, SnippetError, IngestError,
                                            FileNotFoundError, ValueError, OSError)


#
# PUBLIC
#
def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the command line.

    Args:
        argv: Arguments (default: ``sys.argv[1:]``).

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(
        prog='deckbook', description='Build books, presentations and papers from markdown.')
    parser.add_argument('--version', action='version', version=f'deckbook {__version__}')
    commands = parser.add_subparsers(dest='command', required=True)
    init = commands.add_parser('init', help='start a new project')
    init.add_argument('folder', nargs='?', type=Path, default=Path('.'),
                      help='project folder (default: the current folder)')
    init.add_argument('--title', default='My Project', help='project title')
    init.add_argument('--kind', choices=KINDS, default='book',
                      help='book: one book edition; talk: a presentation and a paper')
    build = commands.add_parser('build', help='build the site')
    _add_config(build)
    build.add_argument('-o', '--out', type=Path, default=None,
                       help='output folder (default: site in the config)')
    build.add_argument('--force-pdf', action='store_true',
                       help='typeset the PDFs (pdf: auto) even if their inputs did not change')
    _add_require(build)
    pages_cmd = commands.add_parser(
        'pages', help='print the pages:/appendix: lists for the NN_*.md and A*_*.md files the '
                      'editions hold now (to paste into the config)')
    _add_config(pages_cmd)
    pages_cmd.add_argument('editions', nargs='*', metavar='EDITION',
                           help='edition ids (default: every edition with pages)')
    pdf_cmd = commands.add_parser('pdf', help='typeset the PDFs of editions with pdf: auto')
    _add_config(pdf_cmd)
    pdf_cmd.add_argument('editions', nargs='*', metavar='EDITION',
                         help='edition ids (default: every edition with a typeset PDF)')
    pdf_cmd.add_argument('--force', action='store_true',
                         help='typeset even if the inputs did not change')
    _add_require(pdf_cmd)
    ingest_cmd = commands.add_parser(
        'ingest', help='add a paper (arXiv id or URL, LaTeX archive or folder) as an '
                       'edition, for personal reading')
    ingest_cmd.add_argument('source', help='arXiv id or URL, or a .zip/.tar.gz/folder of LaTeX')
    ingest_cmd.add_argument('--name', required=True, help='the new edition id and folder name')
    ingest_cmd.add_argument('--layout', default='paper', choices=('paper', 'book', 'slides'),
                        help='the edition layout (default: paper)')
    ingest_cmd.add_argument('--force', action='store_true',
                        help='replace the edition folders if they exist')
    _add_config(ingest_cmd)
    serve = commands.add_parser('serve', help='build and serve the site, rebuilding on changes')
    _add_config(serve)
    serve.add_argument('--host', default=None, help='interface to bind (default: 127.0.0.1)')
    serve.add_argument('--port', type=int, default=None, help='first port to try (default: 8000)')
    serve.add_argument('--tries', type=int, default=None,
                       help='ports to try upward if the first is in use (default: 5)')
    serve.add_argument('--no-rebuild', action='store_true',
                       help='do not build first or rebuild when the content changes')
    serve.add_argument('--comments-s3', default='',
                       help='keep comments in s3://bucket/prefix (needs boto3)')
    migrate = commands.add_parser(
        'migrate-comments', help='move comments saved before deckbook 0.2 to <edition id>/ '
                                 'folders (local, or S3)')
    _add_config(migrate)
    migrate.add_argument('--comments-s3', default='',
                         help='migrate s3://bucket/prefix instead of the local comments folder')
    migrate.add_argument('--dry-run', action='store_true', help='only show what would move')
    args = parser.parse_args(argv)
    try:
        if args.command == 'init':
            return _init(args.folder, args.title, args.kind)
        if args.command == 'build':
            return _build(args.config, args.out, args.force_pdf, args.require_pdf)
        if args.command == 'ingest':
            report = ingest(args.source, args.name, args.config, args.layout, args.force)
            print(report.text())
            return 0
        if args.command == 'pages':
            print(project_lists_text(load_project(args.config), args.editions or None), end='')
            return 0
        if args.command == 'pdf':
            return _pdf(args.config, args.editions, args.force, args.require_pdf)
        if args.command == 'migrate-comments':
            return _migrate(args.config, args.comments_s3, args.dry_run)
        return _serve(args)
    except USER_ERRORS as err:
        print(f'deckbook {args.command}: {err}', file=sys.stderr)
        return 1


#
# INTERNAL
#
def _add_config(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('-c', '--config', type=Path, default=Path(CONFIG_NAME),
                        help=f'the project config, or its folder (default: {CONFIG_NAME})')


def _add_require(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--require-pdf', action='store_true',
                        help='fail if a PDF cannot be made or is out of date (pandoc or typst '
                             'missing), instead of warning')


def _init(folder: Path, title: str, kind: str) -> int:
    written = init_project(folder, title, kind)
    for path in written:
        print(f'wrote {path}')
    if not written:
        print(f'nothing to do: {folder} already has the files')
    print(f'next: cd {folder} && deckbook serve')
    return 0


def _build(config: Path, out: Optional[Path], force_pdf: bool = False,
           require_pdf: bool = False) -> int:
    project = load_project(config)
    result = build_project(project, out, force_pdf, require_pdf)
    for warning in result.warnings:
        print(f'warning: {warning}', file=sys.stderr)
    print(result.summary())
    return 0


def _pdf(config: Path, edition_ids: Sequence[str], force: bool, require: bool) -> int:
    project = load_project(config)
    typeset = [e for e in project.editions if e.pdf_build is not None]
    unknown = [i for i in edition_ids if i not in {e.id for e in typeset}]
    if unknown:
        raise ValueError(f'no edition with a typeset PDF (pdf: auto) called {", ".join(unknown)}'
                         f' (there are: {", ".join(e.id for e in typeset) or "none"})')
    status = 0
    for edition in typeset:
        if edition_ids and edition.id not in edition_ids:
            continue
        try:
            result = ensure_pdf(project, edition, force, require)
        except PdfError as err:
            print(f'deckbook pdf: {err}', file=sys.stderr)
            status = 1
            continue
        if result.message:
            print(f'warning: {result.message}', file=sys.stderr)
        print(f'{edition.id}: {result.status}' + (f' -> {result.path}' if result.path else ''))
    return status


def _migrate(config: Path, s3_url: str, dry_run: bool) -> int:
    project = load_project(config)
    if s3_url:
        store = make_store(project.serve.comments, s3_url)
        messages = store.migrate(_edition_paths(project), dry_run)  # type: ignore[attr-defined]
        where = s3_url
    else:
        messages = migrate_local(project.serve.comments, _edition_paths(project), dry_run)
        where = str(project.serve.comments)
    for message in messages:
        print(message)
    left = sum(m.startswith('left ') for m in messages)
    moved = len(messages) - left
    print(f'{where}: {moved} {"to move" if dry_run else "moved"}, {left} left in place'
          + (' (their targets exist: merge them by hand)' if left else ''))
    return 0


def _edition_paths(project: Project) -> list[tuple[str, str]]:
    return [(e.id, e.path) for e in project.editions]


def _serve(args: argparse.Namespace) -> int:
    from deckbook.serve import Rebuilder, make_server, watched_paths  # only the server needs it
    config = args.config / CONFIG_NAME if args.config.is_dir() else args.config
    project = load_project(config)
    rebuilder = None
    if not args.no_rebuild:
        _build(config, None)
        rebuilder = Rebuilder(watched_paths(project, config),
                              lambda: build_project(load_project(config)))
    auth = load_auth(project.serve.auth_file)
    if not args.comments_s3:
        for message in migrate_local(project.serve.comments, _edition_paths(project)):
            print(f'comments: {message}')
    store = make_store(project.serve.comments, args.comments_s3 or None)
    server = make_server(project, None, args.host, args.port, args.tries, rebuilder, auth, store)
    host, port = server.server_address[:2]
    wanted = project.serve.port if args.port is None else args.port
    if wanted and port != wanted:
        print(f'port {wanted} is in use; using {port}')
    print(f'serving {project.site} at http://{host}:{port}/  (comments -> {store!r})')
    _print_auth(server.auth, project)  # type: ignore[attr-defined]
    if rebuilder:
        print('rebuilding when the content or config change (reload the page)')
    print('press Ctrl+C to stop', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nstopped')
    finally:
        server.server_close()
    return 0


def _print_auth(auth: Auth, project: Project) -> None:
    protected = [e.id for e in project.editions if e.on('password')]
    if not auth.enabled:
        if protected:
            print(f'note: {", ".join(protected)} ask(s) for a password, but none is set '
                  f'({project.serve.auth_file.name} or DECKBOOK_*_PASSWORD): logins are off')
        else:
            print('logins off: single-user local mode (notes and settings saved to files)')
        return
    print(f'logins on for {", ".join(protected)}; notes and settings stay in each browser')
    if auth.secret_was_generated:
        print('note: no DECKBOOK_SESSION_SECRET set, so sessions end when the server restarts')
