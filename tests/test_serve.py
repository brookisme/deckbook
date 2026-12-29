"""
Test Serve

License: BSD 3-Clause
"""
#
# IMPORTS
#
import http.client
import json
import re
import socket
import threading
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import pytest

import deckbook.serve
from deckbook.auth import Auth
from deckbook.build import build_project
from deckbook.cli import main
from deckbook.config import load_project
from deckbook.serve import Rebuilder, edition_for, make_server, needs_session, watched_paths


#
# CONSTANTS
#
ANCHOR: dict[str, str] = {'exact': 'x', 'prefix': '', 'suffix': ''}


#
# PUBLIC
#
class Client:
    """Requests to a running server, keeping its session cookie."""
    def __init__(self, port: int) -> None:
        self.port = port
        self.cookie = ''

    def request(self, method: str, path: str, body: Any = None, form: str = '',
                headers: Optional[dict[str, str]] = None) -> tuple[int, dict[str, str], str]:
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        sent = {**(headers or {})}
        if self.cookie:
            sent['Cookie'] = self.cookie
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            sent['Content-Type'] = 'application/json'
        elif form:
            data = form.encode()
            sent['Content-Type'] = 'application/x-www-form-urlencoded'
        conn.request(method, path, body=data, headers=sent)
        resp = conn.getresponse()
        text = resp.read().decode()
        got = {k.lower(): v for k, v in resp.getheaders()}
        if 'set-cookie' in got:
            self.cookie = got['set-cookie'].split(';')[0]
        conn.close()
        return resp.status, got, text

    def json(self, method: str, path: str, body: Any = None) -> tuple[int, Any]:
        status, _, text = self.request(method, path, body)
        return status, json.loads(text)


@pytest.fixture
def served(make_project: Callable[..., Path]) -> Iterator[Callable[..., Client]]:
    servers = []

    def start(auth: Optional[Auth] = None, config_extra: str = '') -> Client:
        root = make_project()
        if config_extra:
            config = (root / 'deckbook.yaml').read_text().replace(
                '  - id: slides\n', '  - id: slides\n' + config_extra)
            (root / 'deckbook.yaml').write_text(config)
        project = load_project(root)
        build_project(project)
        server = make_server(project, port=0, auth=auth)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        client = Client(server.server_address[1])
        client.root = root  # type: ignore[attr-defined]
        return client

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_pages_and_comments_per_edition(served: Callable[..., Client]) -> None:
    client = served()
    status, _, text = client.request('GET', '/slides/01_intro.html')
    assert status == 200 and 'data-page="slides/01_intro"' in text and 'data-auth' not in text
    assert client.json('GET', '/api/comments/slides/01_intro') == (200, [])
    status, comment = client.json('POST', '/api/comments/slides/01_intro',
                                  {'kind': 'comment', 'anchor': ANCHOR, 'body': 'hi'})
    assert status == 201 and 'author' not in comment
    root = client.root  # type: ignore[attr-defined]
    assert (root / 'comments' / 'slides' / '01_intro.json').is_file()
    path = f'/api/comments/slides/01_intro/{comment["id"]}'
    status, changed = client.json('PATCH', path, {'body': 'edited'})
    assert status == 200 and changed['body'] == 'edited'
    assert client.json('DELETE', path) == (200, {'deleted': comment['id']})
    assert client.json('GET', path)[0] == 404
    assert client.json('GET', '/api/comments/nowhere/01_intro')[0] == 404
    assert client.json('GET', '/api/comments/01_intro')[0] == 404  # no edition at the root
    assert client.json('POST', '/api/comments/slides/01_intro', {'body': 1})[0] == 400
    status, _ = client.json('PUT', '/api/comments/slides/01_intro', [])
    assert status == 405
    status, _, _ = client.request('POST', '/api/comments/slides/01_intro',
                                  {'kind': 'comment', 'anchor': ANCHOR, 'body': 'x'},
                                  headers={'Origin': 'http://evil.example'})
    assert status == 403


def test_caching(served: Callable[..., Client]) -> None:
    client = served()
    status, headers, page = client.request('GET', '/slides/01_intro.html')
    assert status == 200 and headers['cache-control'] == 'no-store'
    found = re.search(r'src="\.\./static/js/deckbook\.js\?v=([0-9a-f]{10})"', page)
    assert found and 'src="sections.js?v=' in page and '<style>html { background:' in page
    status, headers, _ = client.request('GET', f'/static/js/deckbook.js?v={found[1]}')
    assert status == 200 and headers['cache-control'] == 'public, max-age=31536000, immutable'
    vendor = client.request('GET', '/static/vendor/katex/katex.min.js')[1]['cache-control']
    assert vendor == 'public, max-age=86400'
    status, headers, _ = client.request('GET', '/figures/plot.png')
    assert status == 200 and headers['cache-control'] == 'public, no-cache'
    modified = headers['last-modified']
    status, headers, _ = client.request('GET', '/figures/plot.png',
                                        headers={'If-Modified-Since': modified})
    assert status == 304
    assert client.request('GET', '/static/js/nope.js?v=1')[1]['cache-control'] == 'no-store'
    assert client.json('GET', '/api/comments/slides/01_intro')[0] == 200
    assert client.request('GET', '/api/session')[1]['cache-control'] == 'no-store'
    assert client.request('GET', '/slides/')[1]['cache-control'] == 'no-store'


def test_notes_and_settings(served: Callable[..., Client]) -> None:
    client = served()
    assert client.json('GET', '/api/notes') == (200, {'text': '', 'revision': '',
                                                      'file': 'notes.md'})
    status, saved = client.json('PUT', '/api/notes', {'text': '# 1\n', 'base_revision': ''})
    assert status == 200 and saved['revision']
    status, conflict = client.json('PUT', '/api/notes', {'text': 'x', 'base_revision': ''})
    assert status == 409 and conflict['text'] == '# 1\n'
    assert client.json('PUT', '/api/notes?file=v2.md', {'text': 'v2', 'base_revision': ''})[0] \
        == 200
    status, files = client.json('GET', '/api/notes/files')
    assert [f['name'] for f in files['files']] == ['notes.md', 'v2.md']
    assert files['folder'] == 'notes' and files['default'] == 'notes.md'
    assert client.json('GET', '/api/notes?file=../x.md')[0] == 400
    assert client.json('PUT', '/api/notes', {'text': 1})[0] == 400
    assert client.json('GET', '/api/settings') == (200, {'settings': {}, 'exists': False})
    assert client.json('PUT', '/api/settings', {'settings': {'bookFont': 'Georgia'}}) == \
        (200, {'saved': 1})
    assert client.json('GET', '/api/settings')[1]['exists'] is True
    assert client.json('PUT', '/api/settings', {'nope': 1})[0] == 400


def test_logins_protect_marked_editions(served: Callable[..., Client]) -> None:
    client = served(Auth('view', 'comment', 'secret'), '    features:\n      password: true\n')
    status, headers, _ = client.request('GET', '/slides/01_intro.html')
    assert status == 303 and headers['location'] == '/login?next=/slides/01_intro.html'
    assert client.request('GET', '/figures/plot.png')[0] == 303  # assets may be private
    assert client.request('GET', '/slides/search-index.js')[0] == 303  # the index too
    assert client.request('GET', '/paper/search-index.js')[0] == 200
    assert client.request('GET', '/static/js/deckbook.js')[0] == 200
    assert client.request('GET', '/static/js/deckbook.js')[1]['cache-control'] == \
        'private, no-cache'  # behind a login: the reader's browser only
    status, _, text = client.request('GET', '/paper/01_intro.html')  # not protected
    assert status == 200 and 'data-auth="on" data-role="viewer"' in text
    assert client.request('GET', '/index.html')[0] == 200  # the home page lists them all
    assert client.json('GET', '/api/comments/paper/01_intro')[0] == 401
    assert client.json('GET', '/api/notes')[0] == 401
    status, _, text = client.request('POST', '/login', form='password=bad&name=Ada&next=/')
    assert status == 401 and 'Wrong password.' in text
    status, headers, _ = client.request(
        'POST', '/login', form='password=comment&name=Ada&next=/slides/01_intro.html')
    assert status == 303 and headers['location'] == '/slides/01_intro.html' and client.cookie
    status, _, text = client.request('GET', '/slides/01_intro.html')
    assert status == 200 and 'data-role="commenter" data-user="Ada"' in text
    status, comment = client.json('POST', '/api/comments/slides/01_intro',
                                  {'kind': 'comment', 'anchor': ANCHOR, 'body': 'hi'})
    assert status == 201 and comment['author'] == 'Ada'
    assert client.json('GET', '/api/session') == (200, {'auth': True, 'role': 'commenter',
                                                        'name': 'Ada'})
    assert client.json('GET', '/api/notes')[0] == 404  # kept in the browser when hosted
    status, headers, _ = client.request('GET', '/logout')
    assert status == 303 and client.cookie == 'deckbook_session='
    client.request('POST', '/login', form='password=view&next=/')
    assert client.json('GET', '/api/comments/slides/01_intro')[0] == 403


def test_logins_stay_off_without_protected_editions(served: Callable[..., Client]) -> None:
    client = served(Auth('view', 'comment', 'secret'))
    assert client.request('GET', '/slides/01_intro.html')[0] == 200
    assert client.json('GET', '/api/session')[1]['auth'] is False


def test_paths_belong_to_editions(make_project: Callable[..., Path]) -> None:
    project = load_project(make_project())
    assert edition_for(project, '/paper/01_intro.html').id == 'paper'  # type: ignore[union-attr]
    assert edition_for(project, '/figures/a.png') is None
    assert edition_for(project, '/index.html') is None  # the home page
    assert not needs_session(project, '/static/css/deckbook.css')
    assert not needs_session(project, '/paper/01_intro.html')


def test_port_fallback_and_health(make_project: Callable[..., Path]) -> None:
    project = load_project(make_project())
    build_project(project)
    blocker = socket.socket()
    blocker.bind(('127.0.0.1', 0))
    blocker.listen()
    taken = blocker.getsockname()[1]
    try:
        server = make_server(project, port=taken, tries=3)
        assert server.server_address[1] != taken
        threading.Thread(target=server.serve_forever, daemon=True).start()
        assert Client(server.server_address[1]).request('GET', '/healthz')[2] == 'ok'
        server.shutdown()
        server.server_close()
        with pytest.raises(OSError):
            make_server(project, port=taken, tries=1)
        with pytest.raises(ValueError):
            make_server(project, port=taken, tries=0)
    finally:
        blocker.close()


def test_missing_site(make_project: Callable[..., Path]) -> None:
    with pytest.raises(FileNotFoundError, match='deckbook build'):
        make_server(load_project(make_project()), port=0)


def test_rebuilder(tmp_path: Path) -> None:
    calls: list[int] = []
    source = tmp_path / 'a.md'
    source.write_text('1')

    def build_fn() -> None:
        calls.append(1)
        if source.read_text() == 'bad':
            raise ValueError('broken')

    rebuilder = Rebuilder([tmp_path], build_fn)
    assert rebuilder.check() is None and calls == []
    source.write_text('22')
    assert rebuilder.check() is None and calls == [1]
    source.write_text('bad')
    assert 'broken' in (rebuilder.check() or '')
    assert 'broken' in (rebuilder.check() or '') and len(calls) == 2


def test_pages_rebuild_and_show_build_errors(make_project: Callable[..., Path]) -> None:
    root = make_project()
    project = load_project(root)
    build_project(project)
    rebuilder = Rebuilder(watched_paths(project, root / 'deckbook.yaml'),
                          lambda: build_project(load_project(root)))
    server = make_server(project, port=0, rebuilder=rebuilder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = Client(server.server_address[1])
    try:
        (root / 'content/slides/02_more.md').write_text('# Changed\n')
        status, _, text = client.request('GET', '/slides/02_more.html')
        assert status == 200 and '<h1>Changed</h1>' in text
        (root / 'content/slides/02_more.md').write_text('# More\n\n[x](gone.html)\n')
        status, _, text = client.request('GET', '/slides/02_more.html')
        assert status == 500 and 'Build failed' in text and 'gone.html' in text
    finally:
        server.shutdown()
        server.server_close()


def test_comments_are_kept_per_edition_id(make_project: Callable[..., Path]) -> None:
    config = ('title: T\neditions:\n  - id: book\n    path: ""\n    source: paper\n'
              '  - id: talk\n    path: slides\n    source: slides\n')
    root = make_project(config)
    project = load_project(root)
    build_project(project)
    page = (root / 'site/01_intro.html').read_text()
    assert 'data-page="01_intro"' in page and 'data-comments="book/01_intro"' in page
    assert 'data-comments="talk/01_intro"' in (root / 'site/slides/01_intro.html').read_text()
    server = make_server(project, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = Client(server.server_address[1])
        for page_id in ('book/01_intro', 'talk/01_intro'):
            status, _ = client.json('POST', f'/api/comments/{page_id}',
                                    {'anchor': {**ANCHOR, 'page': 2}, 'body': page_id})
            assert status == 201
            assert (root / f'comments/{page_id}.json').is_file()
        stored = client.json('GET', '/api/comments/talk/01_intro')[1]
        assert stored[0]['anchor']['page'] == 2
        for path in ('/api/comments/01_intro', '/api/comments/slides/01_intro',
                     '/api/comments/book', '/api/comments/book/'):
            assert client.json('GET', path)[0] in (400, 404), path
    finally:
        server.shutdown()
        server.server_close()


def test_pdf_edition_comments_and_files(tmp_path: Path) -> None:
    pymupdf = pytest.importorskip('pymupdf')
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), 'Some text.')
    (tmp_path / 'content').mkdir()
    document.save(tmp_path / 'content/smith-2020.pdf')
    (tmp_path / 'deckbook.yaml').write_text(
        'title: T\neditions:\n  - id: reading\n    layout: pdf\n'
        '    source: smith-2020.pdf\n')
    project = load_project(tmp_path)
    build_project(project)
    server = make_server(project, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = Client(server.server_address[1])
        api = '/api/comments/reading/smith-2020'
        page_comment = {'anchor': {'exact': '', 'prefix': '', 'suffix': '', 'page': 1},
                        'body': 'On the page'}
        assert client.json('POST', api, {'anchor': {**ANCHOR, 'page': 1}, 'body': 'x'})[0] == 201
        assert client.json('POST', api, page_comment)[0] == 201
        assert client.json('POST', api, {'anchor': {**ANCHOR, 'page': 0}, 'body': 'x'})[0] == 400
        stored = json.loads((tmp_path / 'comments/reading/smith-2020.json').read_text())
        assert [c['anchor']['page'] for c in stored] == [1, 1]
        for path, kind in (('/static/js/pdfview.mjs', 'text/javascript'),
                           ('/static/vendor/pdfjs/pdf.worker.min.mjs', 'text/javascript'),
                           ('/smith-2020.pdf', 'application/pdf')):
            status, headers, _ = client.request('GET', path)
            assert status == 200 and headers['content-type'].startswith(kind), path
    finally:
        server.shutdown()
        server.server_close()


def test_cli_migrates_comments(make_project: Callable[..., Path],
                               capsys: pytest.CaptureFixture[str]) -> None:
    config = 'title: T\neditions:\n  - id: book\n    path: ""\n    source: paper\n'
    root = make_project(config)
    old = root / 'comments/01_intro.json'
    old.parent.mkdir()
    old.write_text('[]')
    assert main(['migrate-comments', '-c', str(root), '--dry-run']) == 0
    assert 'would move comments/01_intro.json -> comments/book/01_intro.json' in \
        capsys.readouterr().out and old.exists()
    assert main(['migrate-comments', '-c', str(root)]) == 0
    assert '1 moved, 0 left in place' in capsys.readouterr().out
    assert (root / 'comments/book/01_intro.json').is_file() and not old.exists()
    old.write_text('[]')
    assert main(['migrate-comments', '-c', str(root)]) == 0
    assert '(their targets exist: merge them by hand)' in capsys.readouterr().out
    assert old.exists()


def test_serve_migrates_at_startup(make_project: Callable[..., Path],
                                   monkeypatch: pytest.MonkeyPatch,
                                   capsys: pytest.CaptureFixture[str]) -> None:
    def stop(*_: Any, **__: Any) -> None:
        raise ValueError('stopped before serving')
    monkeypatch.setattr(deckbook.serve, 'make_server', stop)
    root = make_project('title: T\neditions:\n  - id: book\n    path: ""\n    source: paper\n')
    (root / 'comments/book').mkdir(parents=True)
    (root / 'comments/01_intro.json').write_text('[]')
    (root / 'comments/02_more.json').write_text('[]')
    (root / 'comments/book/02_more.json').write_text('[{"keep": 1}]')
    assert main(['serve', '-c', str(root), '--no-rebuild']) == 1
    out = capsys.readouterr().out
    assert 'comments: moved comments/01_intro.json -> comments/book/01_intro.json' in out
    assert 'comments: left comments/02_more.json: comments/book/02_more.json exists' in out
    assert (root / 'comments/book/02_more.json').read_text() == '[{"keep": 1}]'
