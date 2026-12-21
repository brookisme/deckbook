"""
Release

Cut a deckbook release in one command: check the repository is ready, run the tests, bump the
version in ``src/deckbook/__init__.py``, build and check the sdist and wheel, then commit, tag
(``vX.Y.Z``) and push. Pushing the tag runs ``.github/workflows/publish.yml``, which builds the
package again and publishes it to PyPI with Trusted Publishing (no API token on this machine).

Usage (through pixi)::

    pixi run release              # 0.2.0 -> 0.2.1
    pixi run release minor        # 0.2.0 -> 0.3.0
    pixi run release major        # 0.2.0 -> 1.0.0
    pixi run release 0.2.0        # an explicit version (the current one is allowed if untagged)
    pixi run release --dry-run    # every check and the build, but no changes

License: BSD 3-Clause
"""
#
# IMPORTS
#
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional, Sequence


#
# CONSTANTS
#
REPO_ROOT: Path = Path(__file__).resolve().parents[1]
VERSION_FILE: Path = REPO_ROOT / 'src' / 'deckbook' / '__init__.py'
VERSION_RE: re.Pattern[str] = re.compile(r"^__version__: str = '(?P<version>[^']+)'$", re.M)
SEMVER_RE: re.Pattern[str] = re.compile(r'^(\d+)\.(\d+)\.(\d+)$')
BUMPS: tuple[str, ...] = ('patch', 'minor', 'major')
BRANCH: str = 'main'
REMOTE: str = 'origin'


#
# PUBLIC
#
class ReleaseError(RuntimeError):
    """Raised when the repository is not ready for a release, or a step fails."""


def read_version(path: Path = VERSION_FILE) -> str:
    """Read ``__version__`` from the package's ``__init__.py``.

    Args:
        path: The file holding ``__version__: str = 'X.Y.Z'``.

    Returns:
        The version string.

    Raises:
        ReleaseError: If the file has no such line.
    """
    match = VERSION_RE.search(path.read_text(encoding='utf-8'))
    if not match:
        raise ReleaseError(f"no line `__version__: str = '...'` in {path}")
    return match.group('version')


def write_version(version: str, path: Path = VERSION_FILE) -> None:
    """Replace ``__version__`` in the package's ``__init__.py``.

    Args:
        version: The new version.
        path: The file holding ``__version__``.
    """
    text = path.read_text(encoding='utf-8')
    path.write_text(VERSION_RE.sub(f"__version__: str = '{version}'", text, count=1),
                    encoding='utf-8')


def next_version(current: str, request: str) -> str:
    """Work out the version to release.

    Args:
        current: The version now in the code, ``X.Y.Z``.
        request: ``patch``, ``minor``, ``major`` or an explicit ``X.Y.Z``.

    Returns:
        The new version.

    Raises:
        ReleaseError: If a version is not ``X.Y.Z``, or an explicit one is lower than ``current``.
    """
    parts = _parse(current)
    if request in BUMPS:
        major, minor, patch = parts
        if request == 'major':
            return f'{major + 1}.0.0'
        if request == 'minor':
            return f'{major}.{minor + 1}.0'
        return f'{major}.{minor}.{patch + 1}'
    if _parse(request) < parts:
        raise ReleaseError(f'{request} is lower than the current version {current}')
    return request


def release(request: str = 'patch', dry_run: bool = False, run_tests: bool = True) -> str:
    """Check, test, bump, build, commit, tag and push a release.

    Args:
        request: ``patch``, ``minor``, ``major`` or an explicit ``X.Y.Z``.
        dry_run: Run the checks, the tests and the build, but change nothing.
        run_tests: Run the test suite first.

    Returns:
        The released (or, with ``dry_run``, the would-be) version.

    Raises:
        ReleaseError: If the repository is not ready or a step fails. A version already written
            to the code is put back.
    """
    current = read_version()
    version = next_version(current, request)
    tag = f'v{version}'
    _check_repository(tag)
    print(f'releasing deckbook {current} -> {version}' + (' (dry run)' if dry_run else ''),
          flush=True)
    if run_tests:
        _run([sys.executable, '-m', 'pytest', '-q'], 'tests')
    if dry_run:
        _build_and_check()
        print(f'dry run passed: `pixi run release {request}` would tag and push {tag}')
        return version
    if version != current:
        write_version(version)
    try:
        _build_and_check()
        if version != current:
            _run(['git', 'add', str(VERSION_FILE)], 'git add')
            _run(['git', 'commit', '-q', '-m',
                  f'(release) src/deckbook/__init__.py: version {version}'], 'git commit')
    except ReleaseError:
        if version != current:
            write_version(current)
        raise
    _run(['git', 'tag', '-a', tag, '-m', f'deckbook {version}'], 'git tag')
    _run(['git', 'push', '--atomic', REMOTE, BRANCH, tag], 'git push')
    print(f'pushed {tag}: GitHub Actions now publishes it to PyPI '
          f'(watch with `gh run watch` or the Actions tab)')
    return version


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Command-line entry point.

    Args:
        argv: Arguments (defaults to ``sys.argv[1:]``).

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(
        description='Bump the version, tag and push a deckbook release; GitHub Actions '
                    'publishes the tag to PyPI.')
    parser.add_argument('version', nargs='?', default='patch',
                        help='patch (default), minor, major, or an explicit X.Y.Z')
    parser.add_argument('--dry-run', action='store_true',
                        help='run the checks, tests and build without changing anything')
    parser.add_argument('--skip-tests', action='store_true', help='do not run the test suite')
    args = parser.parse_args(argv)
    try:
        release(args.version, dry_run=args.dry_run, run_tests=not args.skip_tests)
    except ReleaseError as err:
        print(f'release stopped: {err}', file=sys.stderr)
        return 1
    return 0


#
# INTERNAL
#
def _parse(version: str) -> tuple[int, int, int]:
    match = SEMVER_RE.match(version)
    if not match:
        raise ReleaseError(f'version must look like X.Y.Z, got {version!r}')
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def _check_repository(tag: str) -> None:
    """The work tree is clean, on ``main``, not behind the remote, and ``tag`` is new."""
    branch = _output(['git', 'branch', '--show-current'])
    if branch != BRANCH:
        raise ReleaseError(f'releases are made from {BRANCH}; this is {branch or "a detached HEAD"}')
    if _output(['git', 'status', '--porcelain']):
        raise ReleaseError('the work tree has uncommitted changes: commit or stash them first')
    _run(['git', 'fetch', '-q', REMOTE, BRANCH, '--tags'], 'git fetch')
    behind = _output(['git', 'rev-list', '--count', f'HEAD..{REMOTE}/{BRANCH}'])
    if behind != '0':
        raise ReleaseError(f'{BRANCH} is {behind} commit(s) behind {REMOTE}: pull first')
    if _output(['git', 'tag', '--list', tag]):
        raise ReleaseError(f'tag {tag} already exists')


def _build_and_check() -> None:
    """Build the sdist and wheel into a scratch folder and check them with twine."""
    out = Path(tempfile.mkdtemp(prefix='deckbook-dist-'))
    try:
        _run([sys.executable, '-m', 'build', '-o', str(out)], 'build')
        files = sorted(str(p) for p in out.iterdir())
        _run([sys.executable, '-m', 'twine', 'check', '--strict', *files], 'twine check')
    finally:
        shutil.rmtree(out, ignore_errors=True)


def _run(cmd: Sequence[str], what: str) -> None:
    result = subprocess.run(cmd, cwd=REPO_ROOT, check=False)
    if result.returncode != 0:
        raise ReleaseError(f'{what} failed (exit {result.returncode})')


def _output(cmd: Sequence[str]) -> str:
    result = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise ReleaseError(f'`{" ".join(cmd)}` failed: {result.stderr.strip()}')
    return result.stdout.strip()


if __name__ == '__main__':
    sys.exit(main())
