"""
Store

Comment storage for ``deckbook serve``, one comment at a time, so readers commenting at the same
moment can't overwrite each other.

A comment is a JSON object:

- ``id``: server-generated (letters, digits, ``_`` and ``-``);
- ``kind``: ``"comment"`` (the default) or ``"highlight"`` (no body);
- ``anchor``: ``{exact, prefix, suffix}``, the quoted text and some context around it;
- ``body``: markdown + LaTeX (empty for highlights);
- ``created`` / ``updated``: ISO 8601 times set by the server;
- ``author``: the commenter's name when the server runs with logins (absent locally).

Two backends:

- :class:`LocalStore`: ``<dir>/<page>.json`` holds the page's list of comments;
- :class:`S3Store`: ``s3://<bucket>/<prefix>/<page>/<id>.json``, one object per comment, for a
  hosted server without a lasting disk (needs ``boto3``).

A page id is ``<edition id>/<page stem>`` (``paper/04_plot_models``) for every edition, the one
at the site root included: ``<dir>/paper/04_plot_models.json`` locally and
``<prefix>/paper/04_plot_models/<id>.json`` in S3, so editions keep separate comments. A PDF
edition has one page, named after its PDF (``reading/smith2020``).

Comments stored before that (page ids ``<stem>`` at the root and ``<edition path>/<stem>``
elsewhere) are moved by :func:`migrate_local` and :meth:`S3Store.migrate`.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Protocol, Sequence


#
# CONSTANTS
#
PAGE_ID_RE: re.Pattern[str] = re.compile(r'^(?:[a-z0-9][a-z0-9_-]{0,63}/)?[A-Za-z0-9_-]{1,64}$')
COMMENT_ID_RE: re.Pattern[str] = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
REQUIRED_ANCHOR_KEYS: tuple[str, ...] = ('exact', 'prefix', 'suffix')
MAX_PDF_PAGE: int = 100_000
COMMENT_KINDS: tuple[str, ...] = ('comment', 'highlight')
MAX_BODY_CHARS: int = 20_000
MAX_ANCHOR_CHARS: int = 5_000
S3_URL_RE: re.Pattern[str] = re.compile(r'^s3://(?P<bucket>[a-z0-9][a-z0-9.-]{1,61}[a-z0-9])'
                                        r'(?:/(?P<prefix>.*))?$')


#
# PUBLIC
#
class CommentError(ValueError):
    """Raised when a page id, comment id or comment payload is invalid."""


class CommentStore(Protocol):
    """What the server needs from a comment backend."""
    def list_comments(self, page_id: str) -> list[dict[str, Any]]:
        """All comments of a page."""

    def get_comment(self, page_id: str, comment_id: str) -> Optional[dict[str, Any]]:
        """One comment, or ``None`` if there is none with that id."""

    def save_comment(self, page_id: str, comment: dict[str, Any]) -> None:
        """Create or replace one comment (keyed by its ``id``)."""

    def delete_comment(self, page_id: str, comment_id: str) -> bool:
        """Delete one comment; ``True`` if it existed."""


def validate_page_id(page_id: str) -> str:
    """Check that a page id is safe to use as a file name or key part.

    Args:
        page_id: The page id taken from the request path, e.g. ``04_plot_models`` or
            ``paper/04_plot_models``.

    Returns:
        The same page id.

    Raises:
        CommentError: If the id has characters other than letters, digits, ``_`` and ``-`` (apart
            from one leading edition folder such as ``paper/``).
    """
    if not isinstance(page_id, str) or not PAGE_ID_RE.match(page_id):
        raise CommentError(f'invalid page id: {page_id!r}')
    return page_id


def validate_comment_id(comment_id: str) -> str:
    """Check that a comment id is safe to use as a file name or key part.

    Args:
        comment_id: The comment id.

    Returns:
        The same id.

    Raises:
        CommentError: If the id has characters other than letters, digits, ``_`` and ``-``.
    """
    if not isinstance(comment_id, str) or not COMMENT_ID_RE.match(comment_id):
        raise CommentError(f'invalid comment id: {comment_id!r}')
    return comment_id


def validate_comment(item: Any, where: str = 'comment') -> dict[str, Any]:
    """Check the shape of one stored comment.

    Args:
        item: Decoded JSON.
        where: Label used in error messages.

    Returns:
        The comment, typed as a dict.

    Raises:
        CommentError: If the comment is malformed.
    """
    if not isinstance(item, dict):
        raise CommentError(f'{where} is not an object')
    if not isinstance(item.get('id'), str) or not item['id']:
        raise CommentError(f'{where} needs a non-empty string "id"')
    _check_content(item, where)
    return item


def validate_comments(data: Any) -> list[dict[str, Any]]:
    """Check a list of stored comments (a local ``<page>.json`` file).

    Args:
        data: Decoded JSON.

    Returns:
        The list.

    Raises:
        CommentError: If it is not a list of valid comments, or ids repeat.
    """
    if not isinstance(data, list):
        raise CommentError('comments must be a JSON list')
    seen: set[str] = set()
    for i, item in enumerate(data):
        validate_comment(item, f'comment {i}')
        if item['id'] in seen:
            raise CommentError(f'duplicate comment id {item["id"]!r}')
        seen.add(item['id'])
    return data


def new_comment(data: Any, author: Optional[str] = None) -> dict[str, Any]:
    """Build a stored comment from a client's request; the server sets id, times and author.

    Only ``kind``, ``anchor`` and ``body`` are taken from the client.

    Args:
        data: Decoded request body.
        author: The commenter's name (``None`` when the server runs without logins).

    Returns:
        The new comment.

    Raises:
        CommentError: If the payload is malformed.
    """
    if not isinstance(data, dict):
        raise CommentError('payload must be a JSON object')
    _check_content(data, 'comment')
    anchor = data['anchor']
    now = now_iso()
    comment: dict[str, Any] = {
        'id': uuid.uuid4().hex,
        'kind': data.get('kind', 'comment'),
        'anchor': {key: anchor[key] for key in (*REQUIRED_ANCHOR_KEYS, 'page') if key in anchor},
        'body': data['body'],
        'created': now,
        'updated': now,
    }
    if author:
        comment['author'] = author
    return comment


def updated_comment(comment: dict[str, Any], data: Any) -> dict[str, Any]:
    """Apply a client's edit (only ``body`` can change) to a stored comment.

    Args:
        comment: The stored comment.
        data: Decoded request body, ``{"body": ...}``.

    Returns:
        A new dict with the new body and ``updated`` time.

    Raises:
        CommentError: If the payload is malformed.
    """
    if not isinstance(data, dict) or not isinstance(data.get('body'), str):
        raise CommentError('payload must be {"body": "..."}')
    if len(data['body']) > MAX_BODY_CHARS:
        raise CommentError(f'body is longer than {MAX_BODY_CHARS} characters')
    return {**comment, 'body': data['body'], 'updated': now_iso()}


def now_iso() -> str:
    """The current UTC time in ISO 8601, to the millisecond (e.g. ``2026-12-16T05:01:02.345Z``)."""
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


class LocalStore:
    """Comments in ``<directory>/<page>.json``, one JSON list per page.

    Writes are atomic (temporary file, then rename) and serialised by a lock, so concurrent
    requests to one server can't lose each other's comments.

    Args:
        directory: Folder of page files (created on the first write).
    """
    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self._lock = threading.Lock()

    def __repr__(self) -> str:
        return f'LocalStore({str(self.directory)!r})'

    def list_comments(self, page_id: str) -> list[dict[str, Any]]:
        """All comments of a page (``[]`` if the page has no file).

        Raises:
            CommentError: If the page id is invalid or the file is malformed.
        """
        path = self._path(page_id)
        if not path.is_file():
            return []
        try:
            return validate_comments(json.loads(path.read_text(encoding='utf-8')))
        except json.JSONDecodeError as err:
            raise CommentError(f'{path.name} is not valid JSON: {err}') from err

    def get_comment(self, page_id: str, comment_id: str) -> Optional[dict[str, Any]]:
        """One comment, or ``None``."""
        validate_comment_id(comment_id)
        return next((c for c in self.list_comments(page_id) if c['id'] == comment_id), None)

    def save_comment(self, page_id: str, comment: dict[str, Any]) -> None:
        """Create or replace one comment."""
        validate_comment(comment)
        validate_comment_id(comment['id'])
        with self._lock:
            comments = self.list_comments(page_id)
            for i, existing in enumerate(comments):
                if existing['id'] == comment['id']:
                    comments[i] = comment
                    break
            else:
                comments.append(comment)
            self._write(page_id, comments)

    def delete_comment(self, page_id: str, comment_id: str) -> bool:
        """Delete one comment; an emptied page's file is removed."""
        validate_comment_id(comment_id)
        with self._lock:
            comments = self.list_comments(page_id)
            kept = [c for c in comments if c['id'] != comment_id]
            if len(kept) == len(comments):
                return False
            self._write(page_id, kept)
            return True

    def _path(self, page_id: str) -> Path:
        return self.directory / f'{validate_page_id(page_id)}.json'

    def _write(self, page_id: str, comments: list[dict[str, Any]]) -> None:
        path = self._path(page_id)
        if not comments:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(comments, indent=2, ensure_ascii=False) + '\n'
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.stem}.', suffix='.tmp')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                handle.write(text)
            os.replace(tmp_name, path)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise


class S3Store:
    """Comments in S3, one object per comment: ``<prefix>/<page>/<id>.json``.

    Args:
        bucket: Bucket name.
        prefix: Key prefix (no leading or trailing ``/`` needed; may be empty).
        client: A boto3 S3 client (or a compatible object); created if not given.
    """
    def __init__(self, bucket: str, prefix: str = '', client: Any = None) -> None:
        self.bucket = bucket
        self.prefix = prefix.strip('/')
        if client is None:
            import boto3  # only needed for comments in S3
            client = boto3.client('s3')
        self.client = client

    def __repr__(self) -> str:
        return f'S3Store(s3://{self.bucket}/{self.prefix})'

    def list_comments(self, page_id: str) -> list[dict[str, Any]]:
        """All comments of a page, oldest first."""
        page_prefix = self._key(page_id, '')
        comments = []
        token: Optional[str] = None
        while True:
            kwargs: dict[str, Any] = {'Bucket': self.bucket, 'Prefix': page_prefix}
            if token:
                kwargs['ContinuationToken'] = token
            response = self.client.list_objects_v2(**kwargs)
            for item in response.get('Contents', []):
                if item['Key'].endswith('.json'):
                    comment = self._read(item['Key'])
                    if comment is not None:
                        comments.append(comment)
            if not response.get('IsTruncated'):
                break
            token = response.get('NextContinuationToken')
        return sorted(comments, key=lambda c: str(c.get('created', '')))

    def get_comment(self, page_id: str, comment_id: str) -> Optional[dict[str, Any]]:
        """One comment, or ``None``."""
        return self._read(self._key(page_id, validate_comment_id(comment_id)))

    def save_comment(self, page_id: str, comment: dict[str, Any]) -> None:
        """Create or replace one comment."""
        validate_comment(comment)
        key = self._key(page_id, validate_comment_id(comment['id']))
        body = json.dumps(comment, indent=2, ensure_ascii=False).encode('utf-8')
        self.client.put_object(Bucket=self.bucket, Key=key, Body=body,
                               ContentType='application/json')

    def delete_comment(self, page_id: str, comment_id: str) -> bool:
        """Delete one comment; ``True`` if it existed."""
        if self.get_comment(page_id, comment_id) is None:
            return False
        self.client.delete_object(Bucket=self.bucket, Key=self._key(page_id, comment_id))
        return True

    def migrate(self, editions: Sequence[tuple[str, str]], dry_run: bool = False) -> list[str]:
        """Move comments stored under old page ids to ``<edition id>/<stem>``.

        Keys ``<prefix>/<stem>/<id>.json`` belong to the root edition (``path ''``), and keys
        ``<prefix>/<path>/<stem>/<id>.json`` to the edition with that path, when its path is not
        its id. Each comment is copied, then the old key deleted; a comment whose new key
        exists is left where it is.

        Args:
            editions: ``(id, path)`` of each edition.
            dry_run: Only report what would move.

        Returns:
            One message per comment moved or left.
        """
        moves = _legacy_folders(editions)
        base = f'{self.prefix}/' if self.prefix else ''
        messages: list[str] = []
        for key in self._all_keys():
            parts = key[len(base):].split('/')
            old_folder = '' if len(parts) == 2 else parts[0] if len(parts) == 3 else None
            if old_folder is None or old_folder not in moves or not parts[-1].endswith('.json'):
                continue
            target = f'{base}{moves[old_folder]}/{"/".join(parts[-2:])}'
            if self._exists(target):
                messages.append(f'left {key}: {target} exists')
                continue
            messages.append(f'{"would move" if dry_run else "moved"} {key} -> {target}')
            if not dry_run:
                body = self.client.get_object(Bucket=self.bucket, Key=key)['Body'].read()
                self.client.put_object(Bucket=self.bucket, Key=target, Body=body,
                                       ContentType='application/json')
                self.client.delete_object(Bucket=self.bucket, Key=key)
        return messages

    def _all_keys(self) -> list[str]:
        keys: list[str] = []
        token: Optional[str] = None
        while True:
            kwargs: dict[str, Any] = {'Bucket': self.bucket,
                                      'Prefix': f'{self.prefix}/' if self.prefix else ''}
            if token:
                kwargs['ContinuationToken'] = token
            response = self.client.list_objects_v2(**kwargs)
            keys += [item['Key'] for item in response.get('Contents', [])]
            if not response.get('IsTruncated'):
                return keys
            token = response.get('NextContinuationToken')

    def _exists(self, key: str) -> bool:
        try:
            self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as err:  # noqa: BLE001 (boto3 raises its own ClientError types)
            if _is_missing(err):
                return False
            raise
        return True

    def _key(self, page_id: str, comment_id: str) -> str:
        name = f'{validate_page_id(page_id)}/{comment_id}.json' if comment_id \
            else f'{validate_page_id(page_id)}/'
        return f'{self.prefix}/{name}' if self.prefix else name

    def _read(self, key: str) -> Optional[dict[str, Any]]:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as err:  # noqa: BLE001 (boto3 raises its own ClientError types)
            if _is_missing(err):
                return None
            raise
        try:
            return validate_comment(json.loads(response['Body'].read().decode('utf-8')), key)
        except (json.JSONDecodeError, UnicodeDecodeError, CommentError) as err:
            raise CommentError(f'{key} is not a valid comment: {err}') from err


def migrate_local(directory: Path, editions: Sequence[tuple[str, str]],
                  dry_run: bool = False) -> list[str]:
    """Move local comment files stored under old page ids to ``<edition id>/<stem>.json``.

    ``<dir>/<stem>.json`` belongs to the root edition (``path ''``) and goes to
    ``<dir>/<root id>/``; ``<dir>/<path>/<stem>.json`` goes to ``<dir>/<id>/`` for an edition
    whose path is not its id. A file whose target exists is left where it is (with a message),
    never merged or overwritten.

    Args:
        directory: The comments folder.
        editions: ``(id, path)`` of each edition.
        dry_run: Only report what would move.

    Returns:
        One message per file moved or left.
    """
    directory = Path(directory)
    messages: list[str] = []
    if not directory.is_dir():
        return messages
    for old_folder, new_folder in _legacy_folders(editions).items():
        source = directory / old_folder if old_folder else directory
        if not source.is_dir():
            continue
        for path in sorted(source.glob('*.json')):
            target = directory / new_folder / path.name
            shown = f'{directory.name}/{path.relative_to(directory)}'
            if target.exists():
                messages.append(f'left {shown}: {directory.name}/{new_folder}/{path.name} '
                                'exists')
                continue
            messages.append(f'{"would move" if dry_run else "moved"} {shown} -> '
                            f'{directory.name}/{new_folder}/{path.name}')
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                path.rename(target)
        if old_folder and not dry_run and source.is_dir() and not any(source.iterdir()):
            source.rmdir()
    return messages


def parse_s3_url(url: str) -> tuple[str, str]:
    """Split ``s3://bucket/prefix`` into bucket and prefix.

    Args:
        url: The URL.

    Returns:
        ``(bucket, prefix)``; the prefix has no surrounding ``/`` and may be empty.

    Raises:
        ValueError: If the URL is not an ``s3://`` URL with a valid bucket name.
    """
    match = S3_URL_RE.match(url.strip())
    if not match:
        raise ValueError(f'not an s3://bucket/prefix URL: {url!r}')
    return match['bucket'], (match['prefix'] or '').strip('/')


def make_store(comments_dir: Path, s3_url: Optional[str] = None,
               client: Any = None) -> CommentStore:
    """The local store, or the S3 store if an ``s3://`` URL is given.

    Args:
        comments_dir: Folder for :class:`LocalStore`.
        s3_url: ``s3://bucket/prefix`` for :class:`S3Store`.
        client: S3 client to use (tests); a boto3 client by default.

    Returns:
        The store.
    """
    if s3_url:
        bucket, prefix = parse_s3_url(s3_url)
        return S3Store(bucket, prefix, client)
    return LocalStore(comments_dir)


#
# INTERNAL
#
def _check_content(item: dict[str, Any], where: str) -> None:
    if not isinstance(item.get('body'), str):
        raise CommentError(f'{where} needs a string "body"')
    if len(item['body']) > MAX_BODY_CHARS:
        raise CommentError(f'{where}: body is longer than {MAX_BODY_CHARS} characters')
    if item.get('kind', 'comment') not in COMMENT_KINDS:
        raise CommentError(f'{where} has an unknown "kind" {item.get("kind")!r}')
    anchor = item.get('anchor')
    if not isinstance(anchor, dict) or not all(
            isinstance(anchor.get(k), str) for k in REQUIRED_ANCHOR_KEYS):
        raise CommentError(f'{where} needs an "anchor" with string '
                           f'{", ".join(REQUIRED_ANCHOR_KEYS)}')
    if any(len(anchor[k]) > MAX_ANCHOR_CHARS for k in REQUIRED_ANCHOR_KEYS):
        raise CommentError(f'{where}: anchor text is longer than {MAX_ANCHOR_CHARS} characters')
    page = anchor.get('page')
    if page is not None and (not isinstance(page, int) or isinstance(page, bool)
                             or not 1 <= page <= MAX_PDF_PAGE):
        raise CommentError(f'{where}: anchor "page" must be a page number')
    if 'author' in item and not isinstance(item['author'], str):
        raise CommentError(f'{where}: "author" must be a string')


def _legacy_folders(editions: Sequence[tuple[str, str]]) -> dict[str, str]:
    """``{old folder: edition id}`` for the editions whose comments must move: the root edition
    (old folder ``''``) and editions whose path is not their id. A path that is also another
    edition's id is ambiguous and is not moved."""
    ids = {edition_id for edition_id, _ in editions}
    return {path: edition_id for edition_id, path in editions
            if path != edition_id and (not path or path not in ids)}


def _is_missing(err: Exception) -> bool:
    response = getattr(err, 'response', None)
    if isinstance(response, dict):
        code = str(response.get('Error', {}).get('Code', ''))
        return code in ('NoSuchKey', '404', 'NotFound')
    return type(err).__name__ == 'NoSuchKey'
