"""Every text read and write names its encoding.

Without ``encoding=``, Python uses the locale's code page, which is cp1252 on Windows.
A profile holds UTF-8 (names with accents, em dashes, curly quotes), so a read without
an encoding turns "—" into "â€”" or fails outright on bytes such as 0x9D, and a write
that follows saves the damage back into the profile. CI went red on Windows for exactly
this in three tests; the scan keeps it from coming back in the app or in the tests.

Checked by parsing the source: ``Path.read_text()``, ``Path.write_text(data)``, ``open()``
and ``Path.open()`` in a text mode, and ``subprocess`` calls with ``text=True`` or
``universal_newlines=True``, each without ``encoding``.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCANNED = ['backend', 'ui', 'scripts', 'tests', 'web/tests/e2e/server', 'cvtailor.py']
# Calls named ``open`` that are not text file opens.
NOT_FILE_OPEN = {'pdfplumber.open', 'os.open', 'webbrowser.open', 'Image.open', 'zipfile.ZipFile.open'}
SUBPROCESS = {'run', 'check_output', 'Popen', 'call', 'check_call'}


def _sources():
    for entry in SCANNED:
        path = ROOT / entry
        files = [path] if path.is_file() else sorted(path.rglob('*.py'))
        for file in files:
            parts = set(file.relative_to(ROOT).parts)
            # iCloud " 2" copies and caches are not the code under test.
            if parts & {'.venv', '__pycache__', 'node_modules'} or ' 2' in file.name:
                continue
            yield file


def _has(call: ast.Call, name: str) -> bool:
    return any(keyword.arg == name for keyword in call.keywords)


def _text_mode(mode) -> bool:
    """A literal mode without 'b' is text; a computed mode is assumed text (be explicit)."""
    if mode is None:
        return True
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return 'b' not in mode.value
    return True


def problems_in(source: str) -> list[tuple[int, str]]:
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or _has(node, 'encoding'):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', None)
        dotted = ast.unparse(func)
        if name == 'read_text' and isinstance(func, ast.Attribute) and not node.args:
            found.append((node.lineno, f'{dotted}() without encoding'))
        elif name == 'write_text' and isinstance(func, ast.Attribute) and len(node.args) < 2:
            found.append((node.lineno, f'{dotted}() without encoding'))
        elif name == 'open' and dotted not in NOT_FILE_OPEN:
            builtin = isinstance(func, ast.Name) or dotted in ('io.open', 'codecs.open')
            index = 1 if builtin else 0  # open(path, mode) / Path(...).open(mode)
            mode = next((k.value for k in node.keywords if k.arg == 'mode'),
                        node.args[index] if len(node.args) > index else None)
            if builtin and len(node.args) > 3:
                continue  # encoding given positionally
            if _text_mode(mode):
                found.append((node.lineno, f'{dotted}() in text mode without encoding'))
        elif name in SUBPROCESS and (_has(node, 'text') or _has(node, 'universal_newlines')):
            found.append((node.lineno, f'{dotted}(text=True) without encoding'))
    return found


def test_every_text_read_and_write_names_its_encoding():
    files = list(_sources())
    assert len(files) > 50, 'the scan found too few sources to be checking anything'
    offenders = [
        f'{file.relative_to(ROOT).as_posix()}:{line}: {what}'
        for file in files
        for line, what in problems_in(file.read_text(encoding='utf-8'))
    ]
    assert not offenders, 'name the encoding (encoding="utf-8"):\n' + '\n'.join(offenders)


@pytest.mark.parametrize('code', [
    'p.read_text()',
    'p.write_text(s)',
    'open(p)',
    'open(p, "w")',
    'p.open("a")',
    'subprocess.run(cmd, text=True)',
    'run(cmd, capture_output=True, universal_newlines=True)',
])
def test_the_scan_catches_text_io_without_an_encoding(code):
    assert problems_in(code)


@pytest.mark.parametrize('code', [
    'p.read_text(encoding="utf-8")',
    'p.read_text("utf-8")',
    'p.write_text(s, encoding="utf-8")',
    'p.read_bytes()',
    'open(p, "rb")',
    'p.open(mode="wb")',
    'open(p, "w", encoding="utf-8")',
    'pdfplumber.open(p)',
    'os.open(p, flags)',
    'subprocess.run(cmd, text=True, encoding="utf-8")',
    'subprocess.run(cmd, capture_output=True)',
])
def test_the_scan_leaves_explicit_and_binary_io_alone(code):
    assert not problems_in(code)
