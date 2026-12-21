"""
Auth

Shared-password logins for ``deckbook serve``, for editions with the ``password`` feature on.

Two passwords, both set outside the project's config (never in the site):

- the **view** password lets a reader see the protected editions, without comments;
- the **comment** password does the same, or, with a name, lets the reader see and write
  comments, signed with that name. Names are self-declared, not verified.

A login sets a signed session cookie (HMAC-SHA256 of the role, name and expiry, keyed by the
session secret and both passwords, so changing a password logs everyone out). With no password
configured, logins are off and the server behaves as the single-user local server.

Configuration, environment first, then an optional YAML file (``auth.yaml`` next to
``deckbook.yaml`` by default, or ``serve.auth_file``; keep it out of git):

- ``DECKBOOK_VIEW_PASSWORD`` / ``view_password``;
- ``DECKBOOK_COMMENT_PASSWORD`` / ``comment_password``;
- ``DECKBOOK_SESSION_SECRET`` / ``session_secret``: any long random string. Needed when more
  than one server instance runs or sessions should survive restarts; without it a random one is
  made at start-up.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

import yaml


#
# CONSTANTS
#
ENV_VIEW_PASSWORD: str = 'DECKBOOK_VIEW_PASSWORD'
ENV_COMMENT_PASSWORD: str = 'DECKBOOK_COMMENT_PASSWORD'
ENV_SESSION_SECRET: str = 'DECKBOOK_SESSION_SECRET'
ENV_AUTH_CONFIG: str = 'DECKBOOK_AUTH_FILE'
AUTH_KEYS: frozenset[str] = frozenset({'view_password', 'comment_password', 'session_secret'})
VIEWER: str = 'viewer'
COMMENTER: str = 'commenter'
ROLES: tuple[str, ...] = (VIEWER, COMMENTER)
COOKIE_NAME: str = 'deckbook_session'
SESSION_SECONDS: int = 30 * 24 * 3600
NAME_MAX_CHARS: int = 60
MAX_FAILURES: int = 5
FAILURE_WINDOW_SECONDS: int = 15 * 60
CONTROL_RE: re.Pattern[str] = re.compile(r'[\x00-\x1f\x7f]')


#
# PUBLIC
#
@dataclass(frozen=True)
class Session:
    """A signed-in reader.

    Attributes:
        role: ``viewer`` or ``commenter``.
        name: The commenter's name (empty for viewers).
        expires: Unix time after which the session is no longer valid.
    """
    role: str
    name: str
    expires: int


class Auth:
    """The two passwords and the session signing.

    Args:
        view_password: Grants read-only access (empty: no view password).
        comment_password: Grants read-only access, or commenting with a name (empty: none).
        secret: Session secret; a random one is generated if empty.
    """
    def __init__(self, view_password: str = '', comment_password: str = '',
                 secret: str = '') -> None:
        self.view_password = view_password or ''
        self.comment_password = comment_password or ''
        self.secret_was_generated = not secret
        secret = secret or secrets.token_urlsafe(32)
        material = '\0'.join(('deckbook-session-v1', self.view_password, self.comment_password))
        self._key = hmac.new(secret.encode('utf-8'), material.encode('utf-8'),
                             hashlib.sha256).digest()

    @property
    def enabled(self) -> bool:
        """Whether logins are required (at least one password is set)."""
        return bool(self.view_password or self.comment_password)

    def login(self, password: str, name: str = '', now: Optional[float] = None
              ) -> Optional[Session]:
        """Check a password and name.

        The comment password with a non-empty name gives a commenter; either password without
        a name (or the view password with one) gives a viewer.

        Args:
            password: The password typed.
            name: The name typed (may be empty).
            now: Current Unix time (tests).

        Returns:
            The new session, or ``None`` if the password is wrong.
        """
        name = clean_name(name)
        is_comment = _matches(password, self.comment_password)
        is_view = _matches(password, self.view_password)
        if is_comment and name:
            role = COMMENTER
        elif is_comment or is_view:
            role, name = VIEWER, ''
        else:
            return None
        start = int(time.time() if now is None else now)
        return Session(role, name, start + SESSION_SECONDS)

    def encode(self, session: Session) -> str:
        """Sign a session into a cookie value.

        Args:
            session: The session.

        Returns:
            ``<base64 payload>.<base64 signature>``.
        """
        payload = json.dumps({'r': session.role, 'n': session.name, 'e': session.expires},
                             separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        body = _b64(payload)
        return f'{body}.{_b64(self._sign(body))}'

    def decode(self, value: str, now: Optional[float] = None) -> Optional[Session]:
        """Check a cookie value's signature and expiry.

        Args:
            value: The cookie value.
            now: Current Unix time (tests).

        Returns:
            The session, or ``None`` if the value is missing, forged, malformed or expired.
        """
        if not value or value.count('.') != 1:
            return None
        body, signature = value.split('.')
        try:
            if not hmac.compare_digest(_unb64(signature), self._sign(body)):
                return None
            data = json.loads(_unb64(body).decode('utf-8'))
            session = Session(str(data['r']), str(data['n']), int(data['e']))
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            return None
        if session.role not in ROLES or session.expires < (time.time() if now is None else now):
            return None
        return session

    def _sign(self, body: str) -> bytes:
        return hmac.new(self._key, body.encode('ascii'), hashlib.sha256).digest()


class LoginLimiter:
    """Slow down password guessing: after ``MAX_FAILURES`` wrong passwords from one client in
    ``FAILURE_WINDOW_SECONDS``, further attempts are refused until the oldest failure ages out.
    """
    def __init__(self, max_failures: int = MAX_FAILURES,
                 window: int = FAILURE_WINDOW_SECONDS) -> None:
        self.max_failures = max_failures
        self.window = window
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def wait_seconds(self, client: str, now: Optional[float] = None) -> int:
        """Seconds the client must wait before trying again (0: may try now)."""
        now = time.time() if now is None else now
        with self._lock:
            recent = self._recent(client, now)
            if len(recent) < self.max_failures:
                return 0
            return max(1, int(recent[0] + self.window - now) + 1)

    def record_failure(self, client: str, now: Optional[float] = None) -> None:
        """Count a wrong password."""
        now = time.time() if now is None else now
        with self._lock:
            self._failures[client] = self._recent(client, now) + [now]

    def reset(self, client: str) -> None:
        """Forget a client's failures (after a successful login)."""
        with self._lock:
            self._failures.pop(client, None)

    def _recent(self, client: str, now: float) -> list[float]:
        return [t for t in self._failures.get(client, []) if t > now - self.window]


def load_auth(config_path: Optional[Path] = None,
              environ: Optional[Mapping[str, str]] = None) -> Auth:
    """Read the passwords and secret from the environment, then the optional YAML file.

    Args:
        config_path: YAML file (``$DECKBOOK_AUTH_FILE`` takes precedence; a path that does not
            exist is ignored unless it came from that variable).
        environ: Environment (defaults to ``os.environ``).

    Returns:
        The configuration; ``enabled`` is false if no password is set anywhere.

    Raises:
        FileNotFoundError: If ``$DECKBOOK_AUTH_FILE`` names a missing file.
        ValueError: If the file is not valid YAML or has unknown keys.
    """
    environ = os.environ if environ is None else environ
    if environ.get(ENV_AUTH_CONFIG):
        config_path = Path(environ[ENV_AUTH_CONFIG])
        if not config_path.is_file():
            raise FileNotFoundError(f'auth file not found: {config_path} (${ENV_AUTH_CONFIG})')
    values: dict[str, str] = {}
    if config_path is not None and config_path.is_file():
        try:
            data = yaml.safe_load(config_path.read_text(encoding='utf-8')) or {}
        except yaml.YAMLError as err:
            raise ValueError(f'{config_path} is not valid YAML: {err}') from err
        if not isinstance(data, dict):
            raise ValueError(f'{config_path}: expected key: value lines')
        unknown = set(data) - AUTH_KEYS
        if unknown:
            raise ValueError(f'{config_path}: unknown keys {sorted(unknown)} (known: '
                             f'{", ".join(sorted(AUTH_KEYS))})')
        values = {key: str(value) for key, value in data.items() if value is not None}
    return Auth(environ.get(ENV_VIEW_PASSWORD) or values.get('view_password', ''),
                environ.get(ENV_COMMENT_PASSWORD) or values.get('comment_password', ''),
                environ.get(ENV_SESSION_SECRET) or values.get('session_secret', ''))


def clean_name(name: str) -> str:
    """A commenter's name: control characters become spaces, spaces collapse, at most 60 characters.

    Args:
        name: The name typed.

    Returns:
        The cleaned name (empty if nothing usable was typed).
    """
    name = CONTROL_RE.sub(' ', str(name or ''))
    return ' '.join(name.split())[:NAME_MAX_CHARS]


def login_page(title: str, error: str = '', next_path: str = '/', name: str = '') -> str:
    """The login form, styled like the site (no external assets, so it needs no session).

    Args:
        title: Project title shown above the form.
        error: Message shown above the form (empty: none).
        next_path: Where to go after logging in.
        name: Name to pre-fill.

    Returns:
        A complete HTML page.
    """
    esc = html.escape
    error_html = f'<p class="error" role="alert">{esc(error)}</p>' if error else ''
    return f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Log in — {esc(title)}</title>
<style>
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #fbfaf6;
         color: #23211d; font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }}
  main {{ width: min(26rem, 90vw); padding: 2rem; background: #fff; border: 1px solid #e2ded3;
         border-radius: 8px; }}
  h1 {{ font: 600 1.25rem/1.3 Georgia, "Times New Roman", serif; margin: 0 0 1.25rem; }}
  label {{ display: block; font-size: 0.85rem; color: #5d5950; margin: 0.9rem 0 0.25rem; }}
  input {{ width: 100%; box-sizing: border-box; font: inherit; padding: 0.45rem 0.6rem;
          border: 1px solid #cfcabe; border-radius: 4px; }}
  input:focus {{ outline: 2px solid #2f5d8a; outline-offset: 1px; }}
  button {{ margin-top: 1.2rem; width: 100%; font: inherit; font-weight: 600; padding: 0.5rem;
           color: #fff; background: #2f5d8a; border: 0; border-radius: 4px; cursor: pointer; }}
  .hint {{ font-size: 0.8rem; color: #5d5950; margin: 0.3rem 0 0; }}
  .error {{ color: #a1301d; background: #fbe9e5; padding: 0.4rem 0.6rem; border-radius: 4px; }}
</style>
</head>
<body>
<main>
<h1>{esc(title)}</h1>
{error_html}
<form method="post" action="/login">
  <input type="hidden" name="next" value="{esc(next_path)}">
  <label for="password">Password</label>
  <input id="password" name="password" type="password" autocomplete="current-password"
         required autofocus>
  <label for="name">Name (to comment)</label>
  <input id="name" name="name" type="text" autocomplete="name" maxlength="{NAME_MAX_CHARS}"
         value="{esc(name)}">
  <p class="hint">Leave the name empty to read only. With the comment password and your name,
    your comments are signed with that name.</p>
  <button type="submit">Log in</button>
</form>
</main>
</body>
</html>
'''


#
# INTERNAL
#
def _matches(given: str, expected: str) -> bool:
    if not expected:
        return False
    return hmac.compare_digest(str(given or '').encode('utf-8'), expected.encode('utf-8'))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode('ascii').rstrip('=')


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))
