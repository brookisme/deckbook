"""
Notes

What ``deckbook serve`` keeps for the reader besides comments: the site-wide note (markdown files
in the notes folder, saved with a revision check so two tabs can't overwrite each other) and the
display settings (one JSON file).

License: BSD 3-Clause
"""
#
# IMPORTS
#
import hashlib
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from deckbook.config import NOTES_FILE_RE


#
# CONSTANTS
#
NOTES_FILE_NAME: str = 'notes.md'
MAX_SETTINGS: int = 200
SETTING_NAME_RE: re.Pattern[str] = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,63}$')
_NOTES_LOCK: threading.Lock = threading.Lock()


#
# PUBLIC
#
class NotesConflict(Exception):
    """Raised when a note is saved on top of a revision that is no longer current.

    Attributes:
        text: The note as it is now on disk.
        revision: Its revision.
    """
    def __init__(self, text: str, revision: str) -> None:
        super().__init__('the note changed since it was loaded')
        self.text = text
        self.revision = revision


def note_revision(text: str) -> str:
    """Revision id of a note: a hash of its text, or ``""`` for no note at all.

    Args:
        text: The note's text, or ``""`` when there is no note file.

    Returns:
        The first 16 hex digits of the text's SHA-256, or ``""`` for empty text.
    """
    if not text:
        return ''
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def validate_notes_file(name: str) -> str:
    """Check that a note file name is a plain ``.md`` name inside the notes folder.

    Args:
        name: File name, e.g. ``notes.v2.md``.

    Returns:
        The same name.

    Raises:
        ValueError: If the name has a folder part, odd characters, or does not end in ``.md``.
    """
    if not NOTES_FILE_RE.match(name) or '..' in name:
        raise ValueError(f'invalid notes file name {name!r}: use letters, digits, ".", "_", "-" '
                         f'and end in .md (e.g. notes.v2.md)')
    return name


def read_notes(notes_dir: Path, file_name: str = NOTES_FILE_NAME) -> tuple[str, str]:
    """Load a note file.

    Args:
        notes_dir: Folder holding the note file.
        file_name: The note file's name.

    Returns:
        The note's text and revision; ``("", "")`` if there is no note yet.
    """
    path = notes_dir / validate_notes_file(file_name)
    text = path.read_text(encoding='utf-8') if path.is_file() else ''
    return text, note_revision(text)


def write_notes(notes_dir: Path, text: str, base_revision: str,
                file_name: str = NOTES_FILE_NAME) -> str:
    """Save a note file if nobody else changed it since ``base_revision``.

    The check and the write happen under one lock, and the file is replaced atomically.

    Args:
        notes_dir: Folder holding the note file (created if missing).
        text: The new text.
        base_revision: The revision the text was edited from.
        file_name: The note file's name.

    Returns:
        The new revision.

    Raises:
        NotesConflict: If the note on disk is no longer at ``base_revision``.
    """
    with _NOTES_LOCK:
        current_text, current_revision = read_notes(notes_dir, file_name)
        if base_revision != current_revision:
            raise NotesConflict(current_text, current_revision)
        path = notes_dir / file_name
        if text == current_text and (text or path.is_file()):
            return current_revision
        notes_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(path, text)  # saving "" to a missing file creates it (a new, empty note)
    return note_revision(text)


def list_notes(notes_dir: Path) -> list[dict[str, Any]]:
    """List the note files in the notes folder.

    Args:
        notes_dir: Folder holding the note files (may be missing).

    Returns:
        One ``{"name", "size", "modified"}`` per ``.md`` file with a valid name, sorted by name;
        ``modified`` is an ISO-8601 UTC time.
    """
    if not notes_dir.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for path in sorted(notes_dir.glob('*.md')):
        if not path.is_file() or not NOTES_FILE_RE.match(path.name) or '..' in path.name:
            continue
        stat = path.stat()
        modified = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        out.append({'name': path.name, 'size': stat.st_size,
                    'modified': modified.isoformat(timespec='seconds')})
    return out


def validate_settings(data: Any) -> dict[str, Any]:
    """Check a settings object.

    Args:
        data: Decoded JSON.

    Returns:
        ``data``, if it is a flat object of short names to strings (at most 500 characters),
        numbers, booleans or null.

    Raises:
        ValueError: If it is not.
    """
    if not isinstance(data, dict):
        raise ValueError('settings must be a JSON object')
    if len(data) > MAX_SETTINGS:
        raise ValueError(f'too many settings (at most {MAX_SETTINGS})')
    for name, value in data.items():
        if not SETTING_NAME_RE.match(name):
            raise ValueError(f'invalid setting name: {name!r}')
        ok = (value is None or isinstance(value, (bool, int, float))
              or (isinstance(value, str) and len(value) <= 500))
        if not ok:
            raise ValueError(f'invalid value for setting {name!r}')
    return data


def read_settings(path: Path) -> Optional[dict[str, Any]]:
    """Read the settings file.

    Args:
        path: The settings JSON file.

    Returns:
        The settings, or None if the file does not exist. A file that is not valid settings
        counts as empty (``{}``), so a hand-edit gone wrong does not break the site.
    """
    try:
        text = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return None
    try:
        return validate_settings(json.loads(text))
    except (json.JSONDecodeError, ValueError):
        return {}


def write_settings(path: Path, data: Any) -> int:
    """Validate and save the settings (atomically, as pretty JSON).

    Args:
        path: The settings JSON file (its folder is created if needed).
        data: The settings object.

    Returns:
        How many settings were saved.

    Raises:
        ValueError: If ``data`` is not valid settings.
    """
    settings = validate_settings(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _NOTES_LOCK:
        _atomic_write(path, json.dumps(settings, indent=2, sort_keys=True) + '\n')
    return len(settings)


#
# INTERNAL
#
def _atomic_write(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` through a temporary file, so readers never see half a file."""
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.stem}.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
