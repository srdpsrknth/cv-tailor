"""A resolved path is only ever tested for containment in a resolved folder (F1, F11).

The store's ``profiles/`` and ``outputs/`` folders may be links into a sync folder
(OneDrive), so ``path.resolve()`` lands outside the store while ``config.store.outputs_dir(...)``
still names the link. ``path.resolve().is_relative_to(folder)`` with an unresolved ``folder``
is then always false: the Library's freshness check found no files at all, and nothing
failed loudly. tests/test_linked_store.py covers the behaviour; this scan keeps the
pattern from coming back in code those tests do not reach.

Checked by parsing the source: in ``a.is_relative_to(b)`` and ``a.relative_to(b)``, when
``a`` is resolved, ``b`` must be resolved too. An expression counts as resolved when it is
a ``.resolve()`` call, its ``.parent``, a resolved path joined with ``/``, or a local name
whose every assignment in the function is resolved. Equality checks such as
``path.resolve() != path`` are deliberately not scanned: comparing a path with its own
resolved form is how the code asks "is this path canonical (no link inside)?", and the
linked-store tests cover the places where both sides come from the store.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCANNED = ['backend', 'scripts', 'cvtailor.py']
CONTAINMENT = {'is_relative_to', 'relative_to'}


def _sources():
    for entry in SCANNED:
        path = ROOT / entry
        files = [path] if path.is_file() else sorted(path.rglob('*.py'))
        for file in files:
            parts = set(file.relative_to(ROOT).parts)
            if parts & {'.venv', '__pycache__', 'node_modules'} or ' 2' in file.name:
                continue
            yield file


def _resolved_names(function: ast.AST) -> set[str]:
    """Local names whose every assignment in ``function`` is a resolved path.

    Starts from every assigned name and drops those with an unresolved assignment until
    nothing changes, so ``p = p if p.is_dir() else p.parent`` keeps a resolved ``p``.
    Loop variables and parameters are never assigned here, so never count as resolved.
    """
    assignments: dict[str, list[ast.expr]] = {}
    for node in _own_nodes(function):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments.setdefault(target.id, []).append(node.value)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and isinstance(node.target, ast.Name):
            assignments.setdefault(node.target.id, []).append(node.value)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension, ast.With, ast.AsyncWith)):
            for target in ast.walk(node.target if hasattr(node, 'target') else node):
                if isinstance(target, ast.Name):
                    assignments.setdefault(target.id, []).append(None)
    names = set(assignments)
    changed = True
    while changed:
        changed = False
        for name in list(names):
            if not all(value is not None and _is_resolved(value, names) for value in assignments[name]):
                names.discard(name)
                changed = True
    return names


def _is_resolved(node: ast.expr, names: set[str]) -> bool:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'resolve':
        return True
    if isinstance(node, ast.Attribute) and node.attr == 'parent':
        return _is_resolved(node.value, names)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _is_resolved(node.left, names)
    if isinstance(node, ast.IfExp):
        return _is_resolved(node.body, names) and _is_resolved(node.orelse, names)
    if isinstance(node, ast.Name):
        return node.id in names
    return False


_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _own_nodes(scope: ast.AST):
    """The nodes of ``scope`` outside any function nested in it."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, _SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def problems_in(source: str) -> list[tuple[int, str]]:
    found = []
    tree = ast.parse(source)
    for scope in [tree, *(n for n in ast.walk(tree) if isinstance(n, _SCOPES))]:
        names = _resolved_names(scope)
        for node in _own_nodes(scope):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in CONTAINMENT and len(node.args) == 1):
                continue
            if _is_resolved(node.func.value, names) and not _is_resolved(node.args[0], names):
                found.append((node.lineno, ast.unparse(node)))
    return sorted(set(found))


@pytest.mark.parametrize('snippet', [
    'def f(path, folder):\n    return path.resolve().is_relative_to(folder)\n',
    'def f(path, store):\n    return path.resolve().is_relative_to(store.root / "outputs")\n',
    'def f(path, folder):\n    root = path.resolve()\n    return root.relative_to(folder)\n',
    'def f(path, folder):\n    return path.resolve().parent.is_relative_to(folder / "source")\n',
    'def f(c, store):\n    p = Path(c).resolve()\n    p = p if p.is_dir() else p.parent\n'
    '    return p.is_relative_to(store.root / "outputs")\n',
    'def f(paths, folder):\n    return [p for p in paths if p.resolve().is_relative_to(folder)]\n',
])
def test_the_scan_flags_an_unresolved_folder(snippet):
    assert problems_in(snippet)


@pytest.mark.parametrize('snippet', [
    'def f(path, folder):\n    return path.resolve().is_relative_to(folder.resolve())\n',
    'def f(path, folder):\n    root = Path(folder).resolve()\n    return path.resolve().is_relative_to(root)\n',
    'def f(path, store):\n    out = (store.root / "outputs").resolve()\n    return path.resolve().relative_to(out / "x")\n',
    'def f(path, root):\n    return path.relative_to(root)\n',  # neither side resolved: same frame
    'def f(c, store):\n    p = Path(c).resolve()\n    p = p if p.is_dir() else p.parent\n'
    '    out = (store.root / "outputs").resolve()\n    return p.is_relative_to(out)\n',
])
def test_the_scan_accepts_resolved_on_both_sides(snippet):
    assert problems_in(snippet) == []


def test_no_resolved_path_is_contained_in_an_unresolved_folder():
    offenders = []
    for file in _sources():
        for line, text in problems_in(file.read_text(encoding='utf-8')):
            offenders.append(f'{file.relative_to(ROOT).as_posix()}:{line}: {text}')
    assert not offenders, (
        'Resolve both sides: the store folder may be a link to a sync folder (see '
        'tests/test_linked_store.py):\n' + '\n'.join(offenders)
    )
