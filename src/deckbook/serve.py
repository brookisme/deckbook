"""
Serve

``deckbook serve``: the built site, and a small JSON API that keeps what readers write.

Locally (no passwords) it is a single-user server: comments go to
``comments/<edition id>/<page>.json``, the
note to ``notes/notes.md`` (or another file there, from the reader's file menu), and the display
settings to ``settings.json``. Before each page it checks the content and the config for
changes and rebuilds first; a failed build shows its error in place of the page.

With passwords set (:mod:`deckbook.auth`) and editions marked ``password: true``:

- the protected editions' pages, and the assets, need a session; the login page is ``/login``;
- pages are sent with ``data-auth``, ``data-role`` and ``data-user`` on ``<html>``, so the page
  shows or hides the comment tools (readers of unprotected editions count as viewers);
- only commenters read and write comments, and edit or delete only their own;
- the notes and settings APIs are off (each reader's browser keeps them instead).

API (``<page>`` is ``<edition id>/<page stem>``, e.g. ``paper/04_models``, for every edition; a
PDF edition's one page is named after its PDF):

- ``GET    /api/session``: ``{"auth": bool, "role": ..., "name": ...}``;
- ``GET    /api/comments/<page>``: the page's comments;
- ``POST   /api/comments/<page>``: create one from ``{kind, anchor, body}`` (201, the comment);
- ``PATCH  /api/comments/<page>/<id>``: change its ``body``;
- ``DELETE /api/comments/<page>/<id>``: delete it;
- ``GET    /api/notes[?file=x.md]``: ``{"text", "revision", "file"}``;
- ``PUT    /api/notes[?file=x.md]`` with ``{"text", "base_revision"}``: save if the revision is
  still current (``{"revision"}``), else 409 with the current ``text`` and ``revision``;
- ``GET    /api/notes/files``: ``{"files": [{"name", "size", "modified"}], "default", "folder"}``;
- ``GET    /api/settings``: ``{"settings": {...}, "exists": bool}``;
- ``PUT    /api/settings`` with ``{"settings": {...}}``: replace them.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import errno
import http.cookies
import json
import re
import sys
import threading
import traceback
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Optional, Sequence
from urllib.parse import parse_qs, quote, urlsplit

from deckbook import notes
from deckbook.auth import COMMENTER, COOKIE_NAME, SESSION_SECONDS, VIEWER, Auth, LoginLimiter
from deckbook.auth import Session, login_page
from deckbook.config import Edition, Project
from deckbook.store import (CommentError, CommentStore, LocalStore, new_comment,
                            updated_comment, validate_comment_id, validate_page_id)


#
# CONSTANTS
#
COMMENTS_PREFIX: str = '/api/comments/'
SESSION_PATH: str = '/api/session'
NOTES_PATH: str = '/api/notes'
NOTES_FILES_PATH: str = '/api/notes/files'
SETTINGS_PATH: str = '/api/settings'
LOGIN_PATH: str = '/login'
LOGOUT_PATH: str = '/logout'
HEALTH_PATH: str = '/healthz'
NO_STORE: str = 'no-store'
REVALIDATE: str = 'no-cache'
VERSIONED_MAX_AGE: int = 365 * 24 * 3600
VENDOR_PREFIX: str = '/static/vendor/'
VENDOR_MAX_AGE: int = 24 * 3600
MAX_BODY_BYTES: int = 2_000_000
MAX_NOTES_BYTES: int = 5_000_000
MAX_SETTINGS_BYTES: int = 100_000
MAX_FORM_BYTES: int = 10_000
HTML_TAG_RE: re.Pattern[str] = re.compile(r'<html\b', re.IGNORECASE)
HTML_TYPE: str = 'text/html; charset=utf-8'


#
# PUBLIC
#
class Rebuilder:
    """Re-run a build when a watched file is added, removed or changed.

    Args:
        sources: Files and folders to watch (folders recursively).
        build_fn: Rebuilds the site; an exception means the build failed.
    """
    def __init__(self, sources: Sequence[Path], build_fn: Callable[[], object]) -> None:
        self.sources = [Path(s) for s in sources]
        self.build_fn = build_fn
        self._lock = threading.Lock()
        self._snapshot = self.snapshot()
        self._error: Optional[str] = None

    def snapshot(self) -> dict[str, int]:
        """The modification time (ns) of every watched file."""
        files: dict[str, int] = {}
        for source in self.sources:
            paths = source.rglob('*') if source.is_dir() else [source]
            for path in paths:
                if path.is_file():
                    files[str(path)] = path.stat().st_mtime_ns
        return files

    def check(self) -> Optional[str]:
        """Rebuild if the sources changed since the last check.

        Returns:
            The build error (traceback text) if the latest build failed, else ``None``.
        """
        with self._lock:
            current = self.snapshot()
            if current != self._snapshot:
                self._snapshot = current
                try:
                    self.build_fn()
                    self._error = None
                    print('sources changed: rebuilt', flush=True)
                except Exception:  # noqa: BLE001 (any build failure is shown to the reader)
                    self._error = traceback.format_exc()
                    print(f'sources changed: build FAILED\n{self._error}', file=sys.stderr,
                          flush=True)
            return self._error


def watched_paths(project: Project, config_path: Path) -> list[Path]:
    """What to watch for changes: the content, the config, the project's css, and the editions'
    PDFs and notebook folders.

    Args:
        project: The project.
        config_path: Its config file.

    Returns:
        Files and folders.
    """
    paths = [project.content, config_path, *project.css]
    for edition in project.editions:
        paths += [p for p in (edition.pdf, edition.notebooks) if p is not None]
    return paths


def make_server(project: Project, site_dir: Optional[Path] = None, host: Optional[str] = None,
                port: Optional[int] = None, tries: Optional[int] = None,
                rebuilder: Optional[Rebuilder] = None, auth: Optional[Auth] = None,
                store: Optional[CommentStore] = None) -> ThreadingHTTPServer:
    """Create (but do not start) the server.

    If ``port`` is in use, the next ports up are tried in turn, ``tries`` ports in all.

    Args:
        project: The project (its ``serve`` settings are the defaults below).
        site_dir: Built site to serve.
        host: Interface to bind.
        port: First port to try; 0 picks a free one.
        tries: How many ports to try, starting at ``port``.
        rebuilder: If given, checked before each page is served.
        auth: Passwords and session signing; logins are off if not given, if no password is
            set, or if no edition has the ``password`` feature.
        store: Comment backend (default: a :class:`~deckbook.store.LocalStore` on the project's
            comments folder).

    Returns:
        The server; call ``serve_forever()`` on it.

    Raises:
        FileNotFoundError: If the site folder does not exist.
        OSError: If every port tried is in use, or binding fails for another reason.
        ValueError: If ``tries`` is less than 1.
    """
    settings = project.serve
    site = Path(site_dir or project.site)
    if not site.is_dir():
        raise FileNotFoundError(f'site folder not found: {site} (run `deckbook build`)')
    handler = partial(_Handler, directory=str(site))
    server = _bind_first_free(settings.host if host is None else host,
                              settings.port if port is None else port,
                              settings.port_tries if tries is None else tries, handler)
    auth = auth or Auth()
    protected = [e for e in project.editions if e.on('password')]
    server.project = project  # type: ignore[attr-defined]
    server.rebuilder = rebuilder  # type: ignore[attr-defined]
    server.auth = auth if auth.enabled and protected else Auth()  # type: ignore[attr-defined]
    server.store = store or LocalStore(settings.comments)  # type: ignore[attr-defined]
    server.limiter = LoginLimiter()  # type: ignore[attr-defined]
    return server


def edition_for(project: Project, path: str) -> Optional[Edition]:
    """The edition a request path belongs to (``None``: shared files, or the home page).

    Args:
        project: The project.
        path: URL path, e.g. ``/paper/04_models.html``.

    Returns:
        The edition whose folder holds the path; the root edition for any other page.
    """
    first = path.lstrip('/').split('/', 1)[0]
    for edition in project.editions:
        if edition.path and edition.path == first:
            return edition
    root = next((e for e in project.editions if not e.path), None)
    shared = first in project.assets or first == 'static'
    return None if shared else root


def needs_session(project: Project, path: str) -> bool:
    """Whether a path needs a login (when logins are on).

    Protected editions' pages need one; so do the assets (figures may belong to a protected
    edition) and the home page if every edition is protected. The reader's code (``static/``)
    never does.

    Args:
        project: The project.
        path: URL path.

    Returns:
        ``True`` if a session is needed.
    """
    first = path.lstrip('/').split('/', 1)[0]
    if first == 'static':
        return False
    protected = [e.on('password') for e in project.editions]
    if first in project.assets:
        return any(protected)
    edition = edition_for(project, path)
    if edition is None:
        return all(protected)
    return edition.on('password')


#
# INTERNAL
#
def _bind_first_free(host: str, port: int, tries: int, handler: Any) -> ThreadingHTTPServer:
    """Bind to the first free port in ``port, port + 1, ...``, trying ``tries`` ports.

    Raises:
        OSError: If every port tried is in use, or binding fails for another reason.
        ValueError: If ``tries`` is less than 1.
    """
    if tries < 1:
        raise ValueError(f'tries must be at least 1, got {tries}')
    candidates = [0] if port == 0 else range(port, min(port + tries, 65536))
    for candidate in candidates:
        try:
            return ThreadingHTTPServer((host, candidate), handler)
        except OSError as err:
            if err.errno != errno.EADDRINUSE:
                raise
    raise OSError(errno.EADDRINUSE, f'ports {port}-{candidates[-1]} on {host} are all in use')


def _safe_next(target: str) -> str:
    """A same-site path to return to after logging in (``/`` if the target is unsafe)."""
    parts = urlsplit(target or '/')
    path = parts.path
    if parts.scheme or parts.netloc or not path.startswith('/') or path.startswith('//') \
            or '\\' in target or path in (LOGIN_PATH, LOGOUT_PATH):
        return '/'
    return path + (f'?{parts.query}' if parts.query else '')


def _attr(text: str) -> str:
    return (text.replace('&', '&amp;').replace('"', '&quot;').replace('<', '&lt;')
            .replace('>', '&gt;'))


class _BodyError(Exception):
    """A request body that is too large or has a bad length."""
    def __init__(self, status: HTTPStatus, message: str) -> None:
        super().__init__(message)
        self.status = status


class _Handler(SimpleHTTPRequestHandler):
    """Static files, logins, and the comment, note and settings API."""
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                      '.mjs': 'text/javascript', '.wasm': 'application/wasm',
                      '.pdf': 'application/pdf'}

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        """Serve a page, a file, the login page or the API."""
        self._handle('GET')

    def do_HEAD(self) -> None:  # noqa: N802 (http.server naming)
        """Like GET, without the body."""
        self._handle('HEAD')

    def do_POST(self) -> None:  # noqa: N802 (http.server naming)
        """Log in, or create a comment."""
        self._handle('POST')

    def do_PUT(self) -> None:  # noqa: N802 (http.server naming)
        """Save the note or the settings."""
        self._handle('PUT')

    def do_PATCH(self) -> None:  # noqa: N802 (http.server naming)
        """Edit a comment."""
        self._handle('PATCH')

    def do_DELETE(self) -> None:  # noqa: N802 (http.server naming)
        """Delete a comment."""
        self._handle('DELETE')

    def end_headers(self) -> None:
        """Pages, the API and errors are never cached, so rebuilt pages show up on reload; files
        are cached as :meth:`_file_cache` says."""
        self.send_header('Cache-Control', getattr(self, '_cache_control', NO_STORE))
        super().end_headers()

    def send_error(self, code: int, message: Optional[str] = None,
                   explain: Optional[str] = None) -> None:
        """Errors are never cached (a missing file may appear with the next build)."""
        self._cache_control = NO_STORE
        super().send_error(code, message, explain)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        """Log only API calls, logins and errors, to keep the console readable."""
        is_error = len(args) > 1 and str(args[1]).startswith(('4', '5'))
        path = getattr(self, 'path', '')
        if path.startswith(('/api/', LOGIN_PATH)) or is_error:
            super().log_message(format, *args)

    @property
    def project(self) -> Project:
        return self.server.project  # type: ignore[attr-defined]

    @property
    def auth(self) -> Auth:
        return self.server.auth  # type: ignore[attr-defined]

    def _handle(self, method: str) -> None:
        self._cache_control = NO_STORE  # one handler serves every request of a connection
        path = urlsplit(self.path).path
        if path == HEALTH_PATH:
            self._send_bytes(HTTPStatus.OK, b'ok', 'text/plain; charset=utf-8', method)
            return
        session: Optional[Session] = None
        if self.auth.enabled:
            if path == LOGIN_PATH:
                self._login(method)
                return
            if path == LOGOUT_PATH:
                self._redirect(LOGIN_PATH, self._cookie_header('', 0))
                return
            session = self.auth.decode(self._cookie())
            if session is None and (path.startswith('/api/') or method not in ('GET', 'HEAD')
                                    or needs_session(self.project, path)):
                self._refuse_anonymous(method, path)
                return
        try:
            if path == SESSION_PATH:
                self._send_json(HTTPStatus.OK, {
                    'auth': self.auth.enabled, 'role': session.role if session else None,
                    'name': session.name if session else None})
            elif path.startswith(COMMENTS_PREFIX):
                self._comments_api(method, path[len(COMMENTS_PREFIX):], session)
            elif path in (NOTES_PATH, NOTES_FILES_PATH, SETTINGS_PATH):
                self._reader_api(method, path)
            elif method not in ('GET', 'HEAD'):
                self._refuse(HTTPStatus.METHOD_NOT_ALLOWED, 'method not allowed')
            else:
                self._static(method, session)
        except _BodyError as err:
            self._refuse(err.status, str(err))
        except OSError as err:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {'error': str(err)})

    def _static(self, method: str, session: Optional[Session]) -> None:
        error = self._rebuild_if_changed()
        if error is not None:
            self._send_build_error(error)
            return
        if self.auth.enabled:
            page = self._html_file()
            if page is not None:
                self._send_page(page, session, method)
                return
        if self._html_file() is None and not Path(self.translate_path(self.path)).is_dir():
            self._cache_control = self._file_cache()
        if method == 'HEAD':
            super().do_HEAD()
        else:
            super().do_GET()

    def _file_cache(self) -> str:
        """``Cache-Control`` for a file that is not a page.

        - ``?v=`` (the build's content hash on scripts and stylesheets): kept for a year, since
          a changed file gets a new URL;
        - deckbook's bundled libraries (``static/vendor/``): kept for a day;
        - anything else (figures, PDFs): kept, but checked with the server before each use
          (an unchanged file costs a short 304).

        Files behind a login are ``private`` (kept by the reader's browser only).
        """
        parts = urlsplit(self.path)
        scope = 'private' if self.auth.enabled else 'public'
        if 'v' in parse_qs(parts.query):
            return f'{scope}, max-age={VERSIONED_MAX_AGE}, immutable'
        if parts.path.startswith(VENDOR_PREFIX):
            return f'{scope}, max-age={VENDOR_MAX_AGE}'
        return f'{scope}, {REVALIDATE}'

    def _html_file(self) -> Optional[Path]:
        """The HTML file a request maps to, or ``None`` (not HTML, missing, or a redirect)."""
        path = urlsplit(self.path).path
        local = Path(self.translate_path(self.path))
        if local.is_dir():
            if not path.endswith('/'):
                return None  # the base class redirects to the slash form
            local = local / 'index.html'
        return local if local.suffix == '.html' and local.is_file() else None

    def _send_page(self, page: Path, session: Optional[Session], method: str) -> None:
        """Send a page with the reader's role on ``<html>`` (anonymous readers are viewers)."""
        role = session.role if session else VIEWER
        name = session.name if session else ''
        attrs = f'<html data-auth="on" data-role="{role}" data-user="{_attr(name)}"'
        text = HTML_TAG_RE.sub(lambda _: attrs, page.read_text(encoding='utf-8'), count=1)
        self._send_bytes(HTTPStatus.OK, text.encode('utf-8'), HTML_TYPE, method)

    def _comments_api(self, method: str, rest: str, session: Optional[Session]) -> None:
        if self.auth.enabled and (session is None or session.role != COMMENTER):
            self._refuse(HTTPStatus.FORBIDDEN, 'comments need the comment password and a name',
                         close=method not in ('GET', 'HEAD'))
            return
        parts = rest.split('/')
        edition = next((e for e in self.project.editions if e.id == parts[0]), None)
        if len(parts) > 1:
            parts = [f'{parts[0]}/{parts[1]}', *parts[2:]]
        if edition is None or not edition.on('comments') or len(parts) > 2 or '/' not in \
                parts[0] or (len(parts) == 2 and not parts[1]):
            self._refuse(HTTPStatus.NOT_FOUND, 'not found')
            return
        if method in ('POST', 'PATCH', 'DELETE') and not self._same_origin():
            self._refuse(HTTPStatus.FORBIDDEN, 'cross-site request refused')
            return
        store: CommentStore = self.server.store  # type: ignore[attr-defined]
        try:
            page_id = validate_page_id(parts[0])
            if len(parts) == 1:
                self._page_comments(method, store, page_id, session)
            else:
                self._one_comment(method, store, page_id, validate_comment_id(parts[1]),
                                  session)
        except CommentError as err:
            self._refuse(HTTPStatus.BAD_REQUEST, str(err))

    def _page_comments(self, method: str, store: CommentStore, page_id: str,
                       session: Optional[Session]) -> None:
        if method in ('GET', 'HEAD'):
            self._send_json(HTTPStatus.OK, store.list_comments(page_id))
        elif method == 'POST':
            comment = new_comment(self._read_json(MAX_BODY_BYTES),
                                  session.name if session else None)
            store.save_comment(page_id, comment)
            self._send_json(HTTPStatus.CREATED, comment)
        else:
            self._refuse(HTTPStatus.METHOD_NOT_ALLOWED, 'method not allowed')

    def _one_comment(self, method: str, store: CommentStore, page_id: str, comment_id: str,
                     session: Optional[Session]) -> None:
        if method not in ('GET', 'HEAD', 'PATCH', 'DELETE'):
            self._refuse(HTTPStatus.METHOD_NOT_ALLOWED, 'method not allowed')
            return
        body = self._read_json(MAX_BODY_BYTES) if method == 'PATCH' else None
        comment = store.get_comment(page_id, comment_id)
        if comment is None:
            self._send_json(HTTPStatus.NOT_FOUND, {'error': 'no such comment'})
        elif method in ('GET', 'HEAD'):
            self._send_json(HTTPStatus.OK, comment)
        elif session is not None and comment.get('author') != session.name:
            self._send_json(HTTPStatus.FORBIDDEN,
                            {'error': 'only its author can change this comment'})
        elif method == 'PATCH':
            comment = updated_comment(comment, body)
            store.save_comment(page_id, comment)
            self._send_json(HTTPStatus.OK, comment)
        else:
            store.delete_comment(page_id, comment_id)
            self._send_json(HTTPStatus.OK, {'deleted': comment_id})

    def _reader_api(self, method: str, path: str) -> None:
        """The note and settings endpoints (off when logins are on: each browser keeps its own).
        """
        if self.auth.enabled:
            self._refuse(HTTPStatus.NOT_FOUND, 'notes and settings are kept in the browser here')
            return
        settings = self.project.serve
        if path == SETTINGS_PATH:
            if method in ('GET', 'HEAD'):
                found = notes.read_settings(settings.settings)
                self._send_json(HTTPStatus.OK, {'settings': found or {},
                                                'exists': found is not None})
            elif method == 'PUT':
                data = self._read_json(MAX_SETTINGS_BYTES)
                try:
                    if not isinstance(data, dict) or 'settings' not in data:
                        raise ValueError('body must be {"settings": {...}}')
                    saved = notes.write_settings(settings.settings, data['settings'])
                except ValueError as err:
                    self._send_json(HTTPStatus.BAD_REQUEST, {'error': str(err)})
                    return
                self._send_json(HTTPStatus.OK, {'saved': saved})
            else:
                self._refuse(HTTPStatus.METHOD_NOT_ALLOWED, 'method not allowed')
            return
        if path == NOTES_FILES_PATH:
            self._send_json(HTTPStatus.OK, {'files': notes.list_notes(settings.notes),
                                            'default': settings.notes_file,
                                            'folder': settings.notes.name})
            return
        values = parse_qs(urlsplit(self.path).query).get('file')
        try:
            file_name = notes.validate_notes_file(values[0] if values else settings.notes_file)
        except ValueError as err:
            self._refuse(HTTPStatus.BAD_REQUEST, str(err))
            return
        if method in ('GET', 'HEAD'):
            text, revision = notes.read_notes(settings.notes, file_name)
            self._send_json(HTTPStatus.OK, {'text': text, 'revision': revision,
                                            'file': file_name})
        elif method == 'PUT':
            data = self._read_json(MAX_NOTES_BYTES)
            if (not isinstance(data, dict) or not isinstance(data.get('text'), str)
                    or not isinstance(data.get('base_revision'), str)):
                self._send_json(HTTPStatus.BAD_REQUEST,
                                {'error': 'body must be {"text": str, "base_revision": str}'})
                return
            try:
                revision = notes.write_notes(settings.notes, data['text'],
                                             data['base_revision'], file_name)
            except notes.NotesConflict as err:
                self._send_json(HTTPStatus.CONFLICT, {'error': str(err), 'text': err.text,
                                                      'revision': err.revision})
                return
            self._send_json(HTTPStatus.OK, {'revision': revision})
        else:
            self._refuse(HTTPStatus.METHOD_NOT_ALLOWED, 'method not allowed')

    def _login(self, method: str) -> None:
        title = self.project.title
        if method in ('GET', 'HEAD'):
            target = _safe_next(parse_qs(urlsplit(self.path).query).get('next', ['/'])[0])
            if self.auth.decode(self._cookie()) is not None:
                self._redirect(target)
                return
            self._send_bytes(HTTPStatus.OK, login_page(title, '', target).encode('utf-8'),
                             HTML_TYPE, method)
            return
        if method != 'POST':
            self._refuse(HTTPStatus.METHOD_NOT_ALLOWED, 'method not allowed')
            return
        try:
            form = parse_qs(self._read_body(MAX_FORM_BYTES).decode('utf-8'))
        except (_BodyError, UnicodeDecodeError):
            self.close_connection = True
            self._send_bytes(HTTPStatus.BAD_REQUEST,
                             login_page(title, 'Could not read the form.').encode('utf-8'),
                             HTML_TYPE)
            return
        target = _safe_next(form.get('next', ['/'])[0])
        name = form.get('name', [''])[0]
        limiter: LoginLimiter = self.server.limiter  # type: ignore[attr-defined]
        client = self._client()
        wait = limiter.wait_seconds(client)
        if wait:
            message = f'Too many wrong passwords. Try again in {-(-wait // 60)} minute(s).'
            self._send_bytes(HTTPStatus.TOO_MANY_REQUESTS,
                             login_page(title, message, target, name).encode('utf-8'), HTML_TYPE)
            return
        session = self.auth.login(form.get('password', [''])[0], name)
        if session is None:
            limiter.record_failure(client)
            self._send_bytes(HTTPStatus.UNAUTHORIZED,
                             login_page(title, 'Wrong password.', target, name).encode('utf-8'),
                             HTML_TYPE)
            return
        limiter.reset(client)
        self._redirect(target, self._cookie_header(self.auth.encode(session), SESSION_SECONDS))

    def _refuse_anonymous(self, method: str, path: str) -> None:
        if path.startswith('/api/') or method not in ('GET', 'HEAD'):
            self._refuse(HTTPStatus.UNAUTHORIZED, 'log in first',
                         close=method not in ('GET', 'HEAD'))
            return
        self._redirect(f'{LOGIN_PATH}?next={quote(_safe_next(self.path), safe="/")}')

    def _refuse(self, status: HTTPStatus, message: str, close: bool = True) -> None:
        """Answer an error; ``close`` drops the connection (an unread body would corrupt the
        next request)."""
        self.close_connection = close
        self._send_json(status, {'error': message})

    def _cookie(self) -> str:
        raw = self.headers.get('Cookie', '')
        if not raw:
            return ''
        jar: http.cookies.SimpleCookie = http.cookies.SimpleCookie()
        try:
            jar.load(raw)
        except http.cookies.CookieError:
            return ''
        morsel = jar.get(COOKIE_NAME)
        return morsel.value if morsel else ''

    def _cookie_header(self, value: str, max_age: int) -> str:
        parts = [f'{COOKIE_NAME}={value}', 'Path=/', f'Max-Age={max_age}', 'HttpOnly',
                 'SameSite=Lax']
        if self.headers.get('X-Forwarded-Proto', '').split(',')[0].strip().lower() == 'https':
            parts.append('Secure')
        return '; '.join(parts)

    def _client(self) -> str:
        forwarded = self.headers.get('X-Forwarded-For', '')
        if forwarded:
            return forwarded.split(',')[-1].strip()  # added by the proxy in front of us
        return str(self.client_address[0])

    def _same_origin(self) -> bool:
        origin = self.headers.get('Origin', '')
        if not origin:
            return True  # same-origin fetches may omit it; the cookie is SameSite=Lax anyway
        return urlsplit(origin).netloc.lower() == self.headers.get('Host', '').lower()

    def _read_body(self, limit: int) -> bytes:
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            length = -1
        if length < 0 or length > limit:
            raise _BodyError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, 'bad body size')
        return self.rfile.read(length)

    def _read_json(self, limit: int) -> Any:
        body = self._read_body(limit)
        try:
            return json.loads(body.decode('utf-8') or 'null')
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise CommentError(f'invalid JSON: {err}') from err

    def _rebuild_if_changed(self) -> Optional[str]:
        path = urlsplit(self.path).path
        rebuilder = getattr(self.server, 'rebuilder', None)
        if rebuilder is None or not path.endswith(('/', '.html')):
            return None
        return rebuilder.check()

    def _send_build_error(self, error: str) -> None:
        body = ('<!DOCTYPE html><meta charset="utf-8"><title>Build failed</title>'
                '<body style="font: 14px system-ui; margin: 2rem">'
                '<h2>Build failed</h2><p>Fix the source and reload.</p><pre>'
                f'{error.replace("&", "&amp;").replace("<", "&lt;")}</pre></body>').encode('utf-8')
        self._send_bytes(HTTPStatus.INTERNAL_SERVER_ERROR, body, HTML_TYPE)

    def _redirect(self, location: str, cookie: Optional[str] = None) -> None:
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header('Location', location)
        if cookie is not None:
            self.send_header('Set-Cookie', cookie)
        self.send_header('Content-Length', '0')
        self.end_headers()

    def _send_json(self, status: HTTPStatus, payload: Any) -> None:
        self._send_bytes(status, json.dumps(payload).encode('utf-8'),
                         'application/json; charset=utf-8')

    def _send_bytes(self, status: HTTPStatus, body: bytes, content_type: str,
                    method: str = 'GET') -> None:
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if method != 'HEAD':
            self.wfile.write(body)
