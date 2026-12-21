"""
Checks

Problems a build looks for before writing anything: links to pages or anchors that don't exist,
images missing from the content folder, and ``<!-- match: … -->`` lines naming pages that the
other editions don't have.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Mapping, Optional, Sequence


#
# CONSTANTS
#
SCHEME_RE: re.Pattern[str] = re.compile(r'^[a-z][a-z0-9+.-]*:', re.I)


#
# PUBLIC
#
def check_links(bodies: Mapping[str, str], skip: Sequence[str] = ()) -> list[str]:
    """Find relative links between pages that point at a missing page or anchor.

    Args:
        bodies: Each page's file name (``04_models.html``) and its article HTML.
        skip: Link prefixes not checked (other editions, ``static/``, assets folders).

    Returns:
        One message per broken link (``04_models: link to missing anchor '#x'``).
    """
    anchors = {name: collect_ids(body) for name, body in bodies.items()}
    problems: list[str] = []
    for name, body in bodies.items():
        for href in collect_attr(body, 'a', 'href'):
            if SCHEME_RE.match(href) or href.startswith(('/', '../', *skip)):
                continue
            target, _, fragment = href.partition('#')
            target = target or name
            stem = name.removesuffix('.html')
            if target not in anchors:
                problems.append(f'{stem}: link to missing page {href!r}')
            elif fragment and fragment not in anchors[target]:
                problems.append(f'{stem}: link to missing anchor {href!r}')
    return problems


def check_images(bodies: Mapping[str, str], content_dir: Path, root: str = '') -> list[str]:
    """Find images that point at a file missing from the content folder.

    Args:
        bodies: Each page's file name and its article HTML.
        content_dir: Folder the image paths are relative to.
        root: Prefix the edition adds to image paths (``'../'`` below the site root), removed
            first.

    Returns:
        One message per missing image.
    """
    problems: list[str] = []
    for name, body in bodies.items():
        for src in collect_attr(body, 'img', 'src'):
            if SCHEME_RE.match(src) or src.startswith('/'):
                continue
            local = src[len(root):] if root and src.startswith(root) else src
            if not (content_dir / local.partition('#')[0].partition('?')[0]).is_file():
                problems.append(f'{name.removesuffix(".html")}: missing image {local!r}')
    return problems


def check_matches(matches: Mapping[str, Sequence[str]], known: Sequence[str],
                  where: str) -> list[str]:
    """Find ``<!-- match: … -->`` stems that no other edition in the group has.

    Args:
        matches: Each page stem of one edition and the stems it names.
        known: Stems of the other editions' pages (``index`` is always known).
        where: The edition's id, for messages.

    Returns:
        One message per unknown stem.
    """
    pool = set(known) | {'index'}
    return [f'{where}/{stem}: match: no page {target!r} in the other editions of its group'
            for stem, targets in matches.items() for target in targets if target not in pool]


def collect_ids(fragment: str) -> set[str]:
    """The ``id`` attributes in an HTML fragment.

    Args:
        fragment: HTML.

    Returns:
        The ids.
    """
    collector = _Collector()
    collector.feed(fragment)
    return collector.ids


def collect_attr(fragment: str, tag: str, attr: str) -> list[str]:
    """The values of one attribute of one tag in an HTML fragment, in order.

    Args:
        fragment: HTML.
        tag: Tag name (``a``).
        attr: Attribute name (``href``).

    Returns:
        The values.
    """
    collector = _Collector(tag, attr)
    collector.feed(fragment)
    return collector.values


#
# INTERNAL
#
class _Collector(HTMLParser):
    """Collect ``id`` attributes, and one attribute of one tag, from an HTML fragment."""
    def __init__(self, tag: str = '', attr: str = '') -> None:
        super().__init__()
        self.tag = tag
        self.attr = attr
        self.ids: set[str] = set()
        self.values: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        for name, value in attrs:
            if name == 'id' and value:
                self.ids.add(value)
            if tag == self.tag and name == self.attr and value:
                self.values.append(value)
