"""
Test Auth

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path

import pytest

from deckbook.auth import (COMMENTER, VIEWER, Auth, LoginLimiter, clean_name, load_auth,
                           login_page)


#
# PUBLIC
#
def test_roles() -> None:
    auth = Auth('view', 'comment', 'secret')
    assert auth.enabled and not Auth().enabled
    assert auth.login('view', 'Ada').role == VIEWER  # type: ignore[union-attr]
    assert auth.login('comment').role == VIEWER  # type: ignore[union-attr]
    session = auth.login('comment', '  Ada \n Lovelace ')
    assert session is not None and session.role == COMMENTER and session.name == 'Ada Lovelace'
    assert auth.login('wrong', 'Ada') is None


def test_sessions_are_signed_and_expire() -> None:
    auth = Auth('view', 'comment', 'secret')
    session = auth.login('comment', 'Ada', now=1000)
    assert session is not None
    cookie = auth.encode(session)
    assert auth.decode(cookie, now=1001) == session
    assert auth.decode(cookie, now=session.expires + 1) is None
    assert auth.decode(cookie[:-2] + 'xx', now=1001) is None
    assert auth.decode('garbage', now=1001) is None
    assert Auth('view', 'other', 'secret').decode(cookie, now=1001) is None  # password changed
    assert Auth('view', 'comment', 'secret').decode(cookie, now=1001) == session


def test_limiter() -> None:
    limiter = LoginLimiter(max_failures=2, window=60)
    assert limiter.wait_seconds('a', now=0) == 0
    limiter.record_failure('a', now=0)
    limiter.record_failure('a', now=1)
    assert limiter.wait_seconds('a', now=2) > 0 and limiter.wait_seconds('b', now=2) == 0
    assert limiter.wait_seconds('a', now=70) == 0
    limiter.record_failure('a', now=71)
    limiter.reset('a')
    assert limiter.wait_seconds('a', now=72) == 0


def test_load_auth_from_yaml_and_environment(tmp_path: Path) -> None:
    path = tmp_path / 'auth.yaml'
    assert not load_auth(path, {}).enabled  # a missing default file is fine
    path.write_text('view_password: v\ncomment_password: c\nsession_secret: s\n')
    auth = load_auth(path, {})
    assert auth.view_password == 'v' and not auth.secret_was_generated
    auth = load_auth(path, {'DECKBOOK_VIEW_PASSWORD': 'env'})
    assert auth.view_password == 'env' and auth.comment_password == 'c'
    path.write_text('view_pasword: v\n')
    with pytest.raises(ValueError, match='unknown keys'):
        load_auth(path, {})
    with pytest.raises(FileNotFoundError):
        load_auth(None, {'DECKBOOK_AUTH_FILE': str(tmp_path / 'none.yaml')})


def test_clean_name_and_login_page() -> None:
    assert clean_name('a\x00b' + 'x' * 100)[:3] == 'a b' and len(clean_name('x' * 100)) == 60
    page = login_page('My <Book>', 'Wrong password.', '/paper/', 'Ada')
    assert 'My &lt;Book&gt;' in page and 'Wrong password.' in page
    assert 'value="/paper/"' in page and 'value="Ada"' in page
