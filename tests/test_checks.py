"""
Test Checks

License: BSD 3-Clause
"""
#
# IMPORTS
#
from pathlib import Path

from deckbook import checks


#
# PUBLIC
#
def test_check_links() -> None:
    bodies = {'index.html': '<a href="01_a.html#x">a</a> <a href="https://x.org">w</a>',
              '01_a.html': '<h2 id="x">X</h2><a href="#y">bad</a><a href="02.html">gone</a>'
                           '<a href="../paper/01.html">other</a><a href="figures/a.pdf">f</a>'}
    assert checks.check_links(bodies, ('figures/',)) == [
        "01_a: link to missing anchor '#y'", "01_a: link to missing page '02.html'"]


def test_check_images(tmp_path: Path) -> None:
    (tmp_path / 'figures').mkdir()
    (tmp_path / 'figures' / 'a.png').write_text('')
    bodies = {'01_a.html': '<img src="../figures/a.png"><img src="../figures/b.png">'
                           '<img src="data:image/png;base64,xx">'}
    assert checks.check_images(bodies, tmp_path, '../') == ["01_a: missing image 'figures/b.png'"]


def test_check_matches() -> None:
    assert checks.check_matches({'01_a': ['01_x', 'index', '09_z']}, ['01_x'], 'paper') == [
        "paper/01_a: match: no page '09_z' in the other editions of its group"]


def test_collect() -> None:
    assert checks.collect_ids('<p id="a"><span id="b"></span></p>') == {'a', 'b'}
    assert checks.collect_attr('<a href="x">1</a><img src="y">', 'img', 'src') == ['y']
