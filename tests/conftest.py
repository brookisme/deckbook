"""
Conftest

Shared fixtures: small projects written into a temporary folder.

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path
from typing import Callable

import pytest


#
# CONSTANTS
#
TALK_CONFIG: str = """title: Test Talk
storage_key: test-talk
features:
  home_button: true
  figure_zoom: true
editions:
  - id: slides
    label: Presentation
    layout: slides
    group: talk
  - id: paper
    layout: paper
    group: talk
  - id: notes
    label: Lecture notes
    layout: book
    description: A book that is not in the group.
"""
PAGES: dict[str, str] = {
    'shared/table.md': '| a | b |\n|---|---|\n| 1 | 2 |\n',
    'figures/plot.png': '',
    'slides/index.md': '# The Talk\n\n{{overview}}\n',
    'slides/01_intro.md': ('# Intro\n<!-- result: it **works** -->\n\n## Part one\n\n'
                           '[[include: shared/table.md]]\n\n![a plot](figures/plot.png)\n'),
    'slides/02_more.md': '# More\n\nSee [part one](01_intro.html#part-one).\n',
    'slides/A_extra.md': '# Extra\n\n{{appendix}}\n',
    'slides/A1_detail.md': '# Detail\n\nDetails.\n',
    'paper/01_intro.md': ('# Introduction {#sec:intro}\n<!-- match: 01_intro -->\n\n'
                          '## Background {#sec:bg}\n\n![The plot.](figures/plot.png){#fig:plot}\n'
                          '*A caption.*\n\nSee @fig:plot and @sec:bg.\n\n'
                          'Table: Numbers. {#tab:n}\n\n[[include: shared/table.md]]\n'),
    'paper/02_refs.md': '# References\n<!-- unnumbered -->\n\nNone.\n',
    'notes/01_start.md': '# Start\n\n## First\n\n$$\nx = 1 \\tag{1.1}\n$$\n\n## Second\n',
}


#
# PUBLIC
#
def write_project(root: Path, config: str, pages: dict[str, str]) -> Path:
    """Write a config and content files; return the project folder."""
    root.mkdir(parents=True, exist_ok=True)
    (root / 'deckbook.yaml').write_text(config, encoding='utf-8')
    for name, text in pages.items():
        path = root / 'content' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    return root


@pytest.fixture
def make_project(tmp_path: Path) -> Callable[..., Path]:
    """A factory: ``make_project(config=..., pages=...)`` writes a project into ``tmp_path``."""
    def make(config: str = TALK_CONFIG, pages: dict[str, str] | None = None,
             name: str = 'project') -> Path:
        return write_project(tmp_path / name, config, PAGES if pages is None else pages)
    return make
