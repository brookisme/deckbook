"""
Tests for scripts/release.py

License: BSD 3-Clause
"""
#
# IMPORTS
#
import importlib.util
from pathlib import Path
from types import ModuleType

import pytest


#
# CONSTANTS
#
SCRIPT: Path = Path(__file__).resolve().parents[1] / 'scripts' / 'release.py'


#
# PUBLIC
#
def test_next_version_bumps() -> None:
    release = _load()
    assert release.next_version('0.2.0', 'patch') == '0.2.1'
    assert release.next_version('0.2.9', 'minor') == '0.3.0'
    assert release.next_version('1.4.2', 'major') == '2.0.0'


def test_next_version_explicit() -> None:
    release = _load()
    assert release.next_version('0.2.0', '0.2.0') == '0.2.0'
    assert release.next_version('0.2.0', '1.0.0') == '1.0.0'
    with pytest.raises(release.ReleaseError, match='lower'):
        release.next_version('0.2.0', '0.1.9')
    with pytest.raises(release.ReleaseError, match='X.Y.Z'):
        release.next_version('0.2.0', 'v1')


def test_read_and_write_version(tmp_path: Path) -> None:
    release = _load()
    path = tmp_path / '__init__.py'
    path.write_text("'''doc'''\n__version__: str = '0.2.0'\nOTHER = '0.2.0'\n", encoding='utf-8')
    assert release.read_version(path) == '0.2.0'
    release.write_version('0.3.0', path)
    assert path.read_text(encoding='utf-8') == \
        "'''doc'''\n__version__: str = '0.3.0'\nOTHER = '0.2.0'\n"
    path.write_text('nothing here\n', encoding='utf-8')
    with pytest.raises(release.ReleaseError):
        release.read_version(path)


def test_package_version_is_readable() -> None:
    import deckbook
    assert _load().read_version() == deckbook.__version__


#
# INTERNAL
#
def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location('deckbook_release', SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
