"""
Snippets

Shared markdown: a line holding only ``[[include: shared/input_groups.md]]`` is replaced by that
file's text, so a table or a paragraph written once in ``content/shared/`` can appear in several
editions. The space after the colon is optional, and ``insert`` works as well as ``include``.
The path is relative to the content folder and must stay inside it.

- Inserted files may insert others; a file that ends up inserting itself is an error that shows
  the chain (``a.md -> b.md -> a.md``).
- The directive's indentation is kept on every inserted line, so a snippet can go inside a list
  item.
- Directives inside fenced code blocks (````` ``` ````` or ``~~~``) or inline code are left as
  written, so the syntax can be shown in documentation.
- A missing file is an error naming the page and line.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import re
from pathlib import Path
from typing import Optional, Sequence


#
# CONSTANTS
#
INCLUDE_RE: re.Pattern[str] = re.compile(
    r'^(?P<indent>[ \t]*)\[\[(?:include|insert):\s*(?P<path>[^\s\]]+)\s*\]\]\s*$')
FENCE_RE: re.Pattern[str] = re.compile(r'^\s*(?P<fence>`{3,}|~{3,})')
MAX_DEPTH: int = 20


#
# PUBLIC
#
class SnippetError(ValueError):
    """A directive that cannot be expanded: a missing file, a path outside the content folder, or a
    cycle."""


def expand(text: str, content_dir: Path, source: str = '<text>',
           chain: Optional[Sequence[str]] = None) -> str:
    """Replace every ``[[include: path]]`` line in ``text`` with the file it names.

    Args:
        text: Markdown source.
        content_dir: The content folder; paths in directives are relative to it.
        source: Name of ``text`` for messages and cycle detection (a path relative to
            ``content_dir`` when ``text`` is a content file).
        chain: Files being expanded, outermost first (used by the recursion).

    Returns:
        The text with the snippets in place.

    Raises:
        SnippetError: If a file is missing, lies outside ``content_dir``, or inserts itself.
    """
    chain = list(chain or []) + [source]
    if len(chain) > MAX_DEPTH:
        raise SnippetError(f'snippets nested more than {MAX_DEPTH} deep: {" -> ".join(chain)}')
    root = content_dir.resolve()
    out: list[str] = []
    fence = ''
    for number, line in enumerate(text.splitlines(keepends=True), start=1):
        opening = FENCE_RE.match(line)
        if opening and (not fence or opening['fence'].startswith(fence)):
            fence = '' if fence else opening['fence'][:3]
            out.append(line)
            continue
        match = INCLUDE_RE.match(line) if not fence else None
        if match is None:
            out.append(line)
            continue
        name = match['path']
        target = (root / name).resolve()
        if target != root and root not in target.parents:
            raise SnippetError(f'{source}:{number}: {name!r} is outside the content folder')
        relative = target.relative_to(root).as_posix()
        if relative in chain:
            raise SnippetError(f'{source}:{number}: snippets insert each other in a loop: '
                               f'{" -> ".join(chain + [relative])}')
        if not target.is_file():
            raise SnippetError(f'{source}:{number}: snippet not found: {name} '
                               f'(looked for {target})')
        inner = expand(target.read_text(encoding='utf-8'), root, relative, chain)
        out.append(_indent(inner, match['indent'], line.endswith('\n')))
    return ''.join(out)


def read_markdown(path: Path, content_dir: Path) -> str:
    """Read a content file with its snippets expanded.

    Args:
        path: The markdown file.
        content_dir: The content folder.

    Returns:
        The expanded text.

    Raises:
        SnippetError: As :func:`expand`.
    """
    try:
        name = path.resolve().relative_to(content_dir.resolve()).as_posix()
    except ValueError:
        name = path.name
    return expand(path.read_text(encoding='utf-8'), content_dir, name)


def find_directives(text: str) -> list[str]:
    """The snippet paths a text inserts directly (outside code blocks), in order.

    Args:
        text: Markdown source.

    Returns:
        The paths as written.
    """
    found: list[str] = []
    fence = ''
    for line in text.splitlines():
        opening = FENCE_RE.match(line)
        if opening and (not fence or opening['fence'].startswith(fence)):
            fence = '' if fence else opening['fence'][:3]
            continue
        match = INCLUDE_RE.match(line) if not fence else None
        if match:
            found.append(match['path'])
    return found


#
# INTERNAL
#
def _indent(text: str, indent: str, keep_newline: bool) -> str:
    """Indent every non-empty line of ``text``; end with a newline if the directive line did."""
    lines = text.splitlines()
    body = '\n'.join(indent + line if line.strip() else line for line in lines)
    return body + ('\n' if keep_newline else '')
