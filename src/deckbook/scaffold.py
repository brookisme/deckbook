"""
Scaffold

``deckbook init``: a new project with a config, an edition or two of example pages, a shared
snippet and a ``.gitignore``. Files that already exist are left alone.

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path

from deckbook.config import CONFIG_NAME, slugify


#
# CONSTANTS
#
KINDS: tuple[str, ...] = ('book', 'talk')
GITIGNORE: str = """# deckbook: the built site and what readers write while it is served
site/
comments/
notes/
settings.json
auth.yaml
.deckbook/
"""
BOOK_CONFIG: str = """# deckbook project: the deckbook README lists every option
title: {title}
editions:
  - id: book
    source: book
    path: ''
    layout: book
    # the pages, in order (numbered 1, 2, … by position), then the appendix (A, B, …)
    pages:
      - introduction.md
      - next_steps.md
    appendix:
      path: details.md
features:
  print: true
  search_panel: auto     # search results panel: auto (opens on a search) | manual | false
"""
TALK_CONFIG: str = """# deckbook project: the deckbook README lists every option
title: {title}
features:
  home_button: true
  figure_zoom: true
editions:
  - id: slides
    label: Presentation
    layout: slides
    group: talk
    pages:
      - introduction.md
    appendix:
      path: methods.md
  - id: paper
    label: Paper
    layout: paper
    group: talk
    pages:
      - introduction.md
    appendix:
      path: methods.md
    features:
      print: true
"""
SHARED: str = """| Group | What it holds |
|-------|---------------|
| A     | written once in `content/shared/summary.md` |
| B     | inserted with `[[include: shared/summary.md]]` |
"""
PAGES: dict[str, dict[str, str]] = {
    'book': {
        'index.md': '# {title}\n\nA short introduction to the book.\n\n{{{{overview}}}}\n',
        'introduction.md': (
            '# Introduction\n<!-- result: what the book is about -->\n\n'
            '## Why\n\nText with maths: $e^{{i\\pi}} + 1 = 0$.\n\n'
            '$$\nf(x) = \\int_0^x g(t)\\,dt \\tag{{1.1}}\n$$\n\n'
            '::: key The main idea\nBoxes hold key results, notes and asides.\n:::\n\n'
            '## A shared table\n\n[[include: shared/summary.md]]\n'),
        'next_steps.md': ('# Next steps\n<!-- result: where to go from here -->\n\n'
                          'See [the introduction](introduction.html#why).\n'),
        'details.md': '# Details\n\nAppendix pages are lettered.\n',
    },
    'slides': {
        'index.md': '# {title}\n\n{{{{overview}}}}\n',
        'introduction.md': (
            '# Introduction\n<!-- result: the question -->\n\n'
            '::::: cols 3 2\n:::: col\n### The question\n\n- one\n- two\n::::\n'
            ':::: col\n::: key Takeaway\nThe answer, in a sentence.\n:::\n::::\n:::::\n\n'
            '[[include: shared/summary.md]]\n'),
        'methods.md': '# Methods\n\nMore detail for the curious.\n',
    },
    'paper': {
        'index.md': '# {title}\n\n{{{{overview}}}}\n',
        'introduction.md': (
            '# Introduction {{#sec:intro}}\n<!-- match: introduction -->\n'
            '<!-- result: the question -->\n\n'
            '## Background {{#sec:background}}\n\nThe paper says it in prose (@tab:groups).\n\n'
            'Table: The groups. {{#tab:groups}}\n\n[[include: shared/summary.md]]\n\n'
            '::: key\nBoxes become run-in paragraphs in a paper.\n:::\n'),
        'methods.md': '# Methods\n<!-- match: methods -->\n\nSee @sec:background.\n',
    },
}


#
# PUBLIC
#
def init_project(folder: Path, title: str = 'My Project', kind: str = 'book') -> list[Path]:
    """Write a new project's files.

    Args:
        folder: The project folder (created if needed).
        title: The project's title.
        kind: ``book`` (one book edition) or ``talk`` (a presentation and a paper, linked by
            the edition switch).

    Returns:
        The files written (existing files are skipped).

    Raises:
        ValueError: If ``kind`` is unknown.
    """
    if kind not in KINDS:
        raise ValueError(f'unknown kind {kind!r} (expected {" or ".join(KINDS)})')
    config = (BOOK_CONFIG if kind == 'book' else TALK_CONFIG).format(title=_yaml_text(title))
    files: dict[str, str] = {CONFIG_NAME: config, '.gitignore': GITIGNORE,
                             'content/shared/summary.md': SHARED,
                             'content/figures/.gitkeep': ''}
    for edition in (('book',) if kind == 'book' else ('slides', 'paper')):
        for name, text in PAGES[edition].items():
            files[f'content/{edition}/{name}'] = text.format(title=title)
    written: list[Path] = []
    for name, text in files.items():
        path = folder / name
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
        written.append(path)
    return written


#
# INTERNAL
#
def _yaml_text(text: str) -> str:
    """A title as a YAML scalar (quoted if it would not read back as itself)."""
    plain = slugify(text).replace('-', '')
    if plain and text.replace(' ', '').isalnum():
        return text
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'
