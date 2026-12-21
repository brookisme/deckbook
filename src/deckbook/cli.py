"""
CLI

The ``deckbook`` command::

    deckbook init [FOLDER] [--title T] [--kind book|talk]   start a project
    deckbook build [-c deckbook.yaml] [-o site]               build the site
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
from deckbook.scaffold import KINDS, init_project
from deckbook.snippets import SnippetError
from deckbook.store import make_store


#
# CONSTANTS
#
USER_ERRORS: tuple[type[Exception], ...] = (ConfigError, BuildError, SnippetError,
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
    args = parser.parse_args(argv)
    try:
        if args.command == 'init':
            return _init(args.folder, args.title, args.kind)
        if args.command == 'build':
            return _build(args.config, args.out)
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


def _init(folder: Path, title: str, kind: str) -> int:
    written = init_project(folder, title, kind)
    for path in written:
        print(f'wrote {path}')
    if not written:
        print(f'nothing to do: {folder} already has the files')
    print(f'next: cd {folder} && deckbook serve')
    return 0


def _build(config: Path, out: Optional[Path]) -> int:
    project = load_project(config)
    result = build_project(project, out)
    for warning in result.warnings:
        print(f'warning: {warning}', file=sys.stderr)
    print(result.summary())
    return 0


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
