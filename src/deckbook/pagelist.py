"""
Page lists

``deckbook pages``: the ``pages:`` and ``appendix:`` lists for the markdown files an edition's
folder holds now, named the way deckbook 0.2 found them (``01_intro.md`` for section 1,
``A_details.md`` for appendix A, ``A4_3_results.md`` for appendix page A.4.3). Labels the list
order alone would not give are written as ``{path, label}``, so a project moves to lists with the
same numbers it had. ``deckbook ingest`` uses it to list the pages it writes.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from deckbook.config import Project
from deckbook.render import UNNUMBERED_RE, without_code


#
# CONSTANTS
#
SECTION_RE: re.Pattern[str] = re.compile(r'^(?P<num>\d{2})_(?P<slug>[a-z0-9_]+)$')
APPENDIX_RE: re.Pattern[str] = re.compile(
    r'^(?P<letter>[A-Z])(?P<ref>\d+(?:_\d+)*)?_(?P<slug>[a-z][a-z0-9_]*)$')


@dataclass
class Entry:
    """One file of the list, and the label to write for it (``None``: its position gives it)."""
    path: str
    label: Optional[str] = None


@dataclass
class Part:
    """One appendix part: its front page (``''``: none), the letter to write (``None``: its
    position gives it) and subsections; ``letter`` and ``numbered`` are bookkeeping, not
    written."""
    path: str = ''
    label: Optional[str] = None
    pages: list[Entry] = field(default_factory=list)
    letter: str = ''
    numbered: int = 0


#
# PUBLIC
#
def legacy_lists(folder: Path) -> tuple[list[Entry], list[Part]]:
    """The lists that keep the numbers deckbook 0.2 gave a folder's files.

    Args:
        folder: An edition's folder.

    Returns:
        The main pages and the appendix parts, in reading order. Files whose names deckbook 0.2
        did not build (no ``NN_`` or ``A…_`` prefix) are left out.

    Raises:
        FileNotFoundError: If ``folder`` does not exist.
    """
    if not folder.is_dir():
        raise FileNotFoundError(f'content folder not found: {folder}')
    main: list[tuple[int, str, bool]] = []
    appendix: list[tuple[tuple[int, ...], str, str, bool]] = []
    for path in sorted(folder.glob('*.md')):
        hidden = bool(UNNUMBERED_RE.search(without_code(path.read_text(encoding='utf-8'))))
        match = SECTION_RE.match(path.stem)
        if match:
            main.append((int(match['num']), path.name, hidden))
            continue
        match = APPENDIX_RE.match(path.stem)
        if match:
            ref = tuple(int(n) for n in match['ref'].split('_')) if match['ref'] else ()
            appendix.append(((ord(match['letter']), *ref), match['letter'], path.name, hidden))
    entries: list[Entry] = []
    position = 0
    for number, name, hidden in sorted(main):
        if hidden:
            entries.append(Entry(name))
            continue
        position += 1
        entries.append(Entry(name, None if number == position else str(number)))
    parts: list[Part] = []
    for key, letter, name, hidden in sorted(appendix):
        label = letter + ''.join(f'.{n}' for n in key[1:])
        if not parts or parts[-1].letter != letter:
            parts.append(Part(label=None if letter == chr(ord('A') + len(parts)) else letter,
                              letter=letter))
        part = parts[-1]
        if len(key) == 1:
            part.path = name
            continue
        if hidden:
            part.pages.append(Entry(name))
            continue
        part.numbered += 1
        part.pages.append(Entry(name, None if label == f'{letter}.{part.numbered}' else label))
    return entries, parts


def lists_yaml(entries: list[Entry], parts: list[Part], indent: str = '') -> list[str]:
    """``pages:`` and ``appendix:`` as YAML lines.

    Args:
        entries: The main pages.
        parts: The appendix parts.
        indent: Put before every line (the edition's indent in the config).

    Returns:
        The lines (one part is written as a mapping, several as a list).
    """
    lines: list[str] = []
    if entries:
        lines.append('pages:')
        lines += [f'  - {_entry(e)}' for e in entries]
    if parts:
        lines.append('appendix:')
        single = len(parts) == 1
        for part in parts:
            body = []
            if part.path:
                body.append(f'path: {part.path}')
            if part.label is not None:
                body.append(f'label: {part.label}')
            if part.pages:
                body.append('pages:')
                body += [f'  - {_entry(e)}' for e in part.pages]
            pad = '  ' if single else '    '
            for i, line in enumerate(body):
                lead = pad if single or i else '  - '
                lines.append(lead + line)
    return [indent + line for line in lines]


def project_lists_text(project: Project, editions: Optional[list[str]] = None) -> str:
    """``deckbook pages``: the lists of a project's editions, ready to paste into the config.

    Args:
        project: The project.
        editions: Edition ids to list (``None``: every edition with pages).

    Returns:
        One commented block per edition.

    Raises:
        ValueError: If an id is not an edition of the project.
    """
    known = {e.id: e for e in project.editions}
    unknown = sorted(set(editions or ()) - set(known))
    if unknown:
        raise ValueError(f'unknown edition(s): {", ".join(unknown)}')
    blocks = []
    for edition in project.editions:
        if edition.layout == 'pdf' or (editions and edition.id not in editions):
            continue
        folder = project.source_dir(edition)
        entries, parts = legacy_lists(folder)
        lines = [f'# editions[{edition.id}] (content/{edition.source}/)']
        lines += lists_yaml(entries, parts) or ['# (no NN_*.md or A*_*.md files)']
        blocks.append('\n'.join(lines))
    return '\n\n'.join(blocks) + '\n'


#
# INTERNAL
#
def _entry(entry: Entry) -> str:
    if entry.label is None:
        return entry.path
    return f'{{path: {entry.path}, label: {_label_text(entry.label)}}}'


def _label_text(label: str) -> str:
    """A label as YAML: quoted when YAML would read it as a number."""
    return f"'{label}'" if re.fullmatch(r'[\d.]+', label) else label
