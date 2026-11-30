"""Run the tests the quick way, or the whole way.

    python scripts/test.py quick      # Python tests without TeX, in parallel (seconds)
    python scripts/test.py changed    # only the tests that mention what you changed, in parallel
    python scripts/test.py full       # the whole Python suite, TeX renders included, in parallel
    python scripts/test.py web        # web: svelte-check, vitest, API types, Playwright
    python scripts/test.py all        # full + web: what CI runs

Extra arguments go to pytest (``quick``, ``changed``, ``full``) or are ignored (``web``, ``all``):
``python scripts/test.py quick -k claim``. Every mode runs the same tests CI runs on its OS;
``quick`` and ``changed`` only leave some out for speed, and ``full`` / ``all`` leave none out.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
SOURCE_DIRS = ('backend', 'ui', 'scripts', 'evaluation')


def _pytest(extra: list[str], args: list[str]) -> int:
    # -n auto spreads the tests over every core; --dist loadfile keeps a file's tests together,
    # so module-scoped fixtures are built once per file instead of once per worker.
    command = [sys.executable, '-m', 'pytest', '-q', '-n', 'auto', '--dist', 'loadfile', *extra, *args]
    print('+', ' '.join(command), flush=True)
    return subprocess.run(command, cwd=ROOT).returncode


def _git_changed() -> list[str]:
    """Files that differ from HEAD (staged, unstaged and untracked)."""
    names: set[str] = set()
    for command in (['git', 'diff', '--name-only', 'HEAD'], ['git', 'ls-files', '--others', '--exclude-standard']):
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
        if result.returncode != 0:
            raise SystemExit(f'{" ".join(command)} failed: {result.stderr.strip()}')
        names.update(line.strip() for line in result.stdout.splitlines() if line.strip())
    return sorted(names)


def changed_tests(changed: list[str]) -> list[str]:
    """Test files that changed, plus tests that mention a changed module by name."""
    tests = sorted(ROOT.glob('tests/test_*.py'))
    selected: set[Path] = set()
    stems: set[str] = set()
    for name in changed:
        path = Path(name)
        if path.parts[0] == 'tests' and path.name.startswith('test_') and path.suffix == '.py' and (ROOT / path).exists():
            selected.add(ROOT / path)
        elif path.suffix == '.py' and path.parts[0] in SOURCE_DIRS and path.stem not in ('__init__', 'test'):
            stems.add(path.stem)
        elif path.parts[0] in ('templates', 'cover_letter_latex_template') or path.parts[0:2] == ('tests', 'fixtures'):
            stems.add(path.parts[0] if path.parts[0] != 'tests' else 'fixtures')
    if stems:
        pattern = re.compile(r'\b(' + '|'.join(re.escape(stem) for stem in sorted(stems)) + r')\b')
        for test in tests:
            if pattern.search(test.read_text(encoding='utf-8', errors='replace')):
                selected.add(test)
    # POSIX separators on every OS, so the list reads (and compares) the same on Windows.
    return sorted(path.relative_to(ROOT).as_posix() for path in selected)


def run_web() -> int:
    npm = 'npm.cmd' if sys.platform == 'win32' else 'npm'
    env = dict(os.environ, CVTAILOR_PYTHON=os.environ.get('CVTAILOR_PYTHON', sys.executable))
    steps = [
        ([npm, 'run', 'check'], WEB),
        ([npm, 'run', 'test'], WEB),
        ([sys.executable, 'scripts/generate_api_types.py', '--check'], ROOT),
        ([npm, 'run', 'test:e2e'], WEB),
    ]
    for command, cwd in steps:
        print('+', ' '.join(command), flush=True)
        code = subprocess.run(command, cwd=cwd, env=env).returncode
        if code:
            return code
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('mode', choices=['quick', 'changed', 'full', 'web', 'all'])
    options, rest = parser.parse_known_args(argv)

    if options.mode == 'quick':
        return _pytest(['-m', 'not requires_latex'], rest)
    if options.mode == 'changed':
        targets = changed_tests(_git_changed())
        if not targets:
            print('No test file changed and no test mentions a changed module. Use `quick` or `full`.')
            return 0
        print(f'{len(targets)} test file(s) selected.')
        return _pytest([], [*targets, *rest])
    if options.mode == 'full':
        return _pytest([], rest)
    if options.mode == 'web':
        return run_web()
    code = _pytest([], [])
    return code or run_web()


if __name__ == '__main__':
    sys.exit(main())
