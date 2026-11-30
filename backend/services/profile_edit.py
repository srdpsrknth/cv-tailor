"""Validated, backed-up, atomic edits to one profile (WP2 of the UI redesign, ADR 0031).

The profile editor never writes YAML itself. It sends a short list of *operations* and
this module

1. applies them to the profile's parsed data in memory (never inventing fields: every key
   and value comes from the operation, and the result must validate as a
   :class:`~models.profile.Profile`, whose models forbid unknown fields);
2. turns the data change into **targeted text edits** (replace one scalar, insert or remove
   one list item or key, reorder list items) so comments, quoting, blank lines and key order
   survive, the approach ``claim_acceptance`` uses (``services.profile_text_edit``). When the
   file's shape is not one the editor handles it falls back to a full ``yaml.safe_dump`` and
   says so in ``warnings`` (comments are lost; the backup keeps the original);
3. verifies the new text reloads to exactly the intended data;
4. on apply: writes ``profile.backup-<timestamp>.yaml`` first, replaces the profile
   atomically, reloads it through the real validator and **restores the backup** on any
   failure.

``plan_profile_edit`` never writes. ``apply_profile_edit`` writes only when the plan changes
something and (optionally) the file is still the one that was planned against.

Operations (plain dicts; paths are lists of mapping keys and list indexes)::

    {"op": "set",    "path": ["experience", 0, "role"], "value": "Data Engineer"}
    {"op": "insert", "path": ["experience", 0, "bullets"], "value": "Text", "index": 1}  # index optional
    {"op": "remove", "path": ["skills", "core_analytics", 2]}
    {"op": "move",   "path": ["experience"], "from": 2, "to": 0}

``set`` creates missing intermediate mappings (for example ``rules`` ->
``country_overrides`` -> ``DE``); ``insert`` creates a missing list.
"""
from __future__ import annotations

import copy
import difflib
import hashlib
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Sequence

import yaml
from pydantic import ValidationError

from models.profile import Profile
from services.claim_acceptance import _backup_path
from services.profile_store import (
    ProfileStore,
    UnknownProfileError,
    validate_profile_id,
)
from services.profile_text_edit import (
    Unsupported,
    _compose,
    _last_line,
    _locate,
    _single_line_scalar,
    render_scalar,
)
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

logger = logging.getLogger(__name__)

APPROACH_TARGETED = "targeted-edit"
APPROACH_FULL_DUMP = "full-dump"
APPROACH_NONE = "none"
OPERATIONS = ("set", "insert", "remove", "move")
#: Top-level keys the editor must not change: the schema version is not a candidate fact.
PROTECTED_KEYS = ("version",)
_BOM = "﻿"
_CEFR_LABELS = {
    "beginner": "A1",
    "elementary": "A2",
    "intermediate": "B1",
    "upper intermediate": "B2",
    "advanced": "C1",
}
_CEFR_PROFICIENCY_LABELS = "|".join((*_CEFR_LABELS, "basic", "fluent", "native"))
_CEFR_PROFICIENCY = re.compile(
    rf"(?:(?:cefr(?: level)?|current(?: cefr)? level)\s*:?\s*)?"
    rf"(?P<level>[abc][12])(?: level|\s*\(\s*(?:{_CEFR_PROFICIENCY_LABELS})\s*\))?"
    rf"|(?:{_CEFR_PROFICIENCY_LABELS})\s*\(\s*(?:cefr\s+)?(?P<annotation>[abc][12])\s*\)"
)


class ProfileEditError(ValueError):
    """The edit was refused; nothing was written (or the original was restored).

    ``problems`` is a list of ``{"path": "experience[0].role", "message": "..."}`` so a form
    can show each message beside its field. ``str(error)`` joins them for a plain message.
    """

    def __init__(self, message: str, problems: Optional[list] = None):
        super().__init__(message)
        self.problems = problems or [{"path": "", "message": message}]


# --------------------------------------------------------------------------- results


@dataclass
class ProfileEditPlan:
    """Exactly what an edit would do. Nothing has been written."""

    profile_id: str
    profile_path: Path
    operations: list
    changes: list = field(default_factory=list)
    diff: str = ""
    approach: str = APPROACH_NONE
    warnings: list = field(default_factory=list)
    language_cefr_suggestions: list = field(default_factory=list)
    base_sha256: str = ""
    new_sha256: str = ""
    new_text: str = ""

    @property
    def changed(self) -> bool:
        return bool(self.changes)

    def as_dict(self) -> dict:
        return {
            "profile_id": self.profile_id,
            "changed": self.changed,
            "changes": self.changes,
            "diff": self.diff,
            "approach": self.approach,
            "warnings": self.warnings,
            "language_cefr_suggestions": self.language_cefr_suggestions,
            "base_sha256": self.base_sha256,
            "new_sha256": self.new_sha256,
            "dry_run": True,
        }


@dataclass
class ProfileEditResult:
    """The plan that was applied, and where the backup went."""

    plan: ProfileEditPlan
    written: bool = False
    backup: Optional[Path] = None

    def as_dict(self) -> dict:
        data = self.plan.as_dict()
        data.update({
            "dry_run": False,
            "written": self.written,
            "backup": self.backup.name if self.backup else None,
        })
        return data


# --------------------------------------------------------------------------- paths


def _path_label(path: Sequence) -> str:
    out = ""
    for part in path:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out


def _is_index(part) -> bool:
    return isinstance(part, int) and not isinstance(part, bool)


def _clean_path(raw, what: str) -> list:
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ProfileEditError(f"{what}: the path must be a non-empty list of keys and indexes.")
    path = []
    for part in raw:
        if isinstance(part, str) and part.strip() and part == part.strip():
            path.append(part)
        elif _is_index(part) and part >= 0:
            path.append(part)
        else:
            raise ProfileEditError(f"{what}: bad path element {part!r}.")
    root = path[0]
    if not isinstance(root, str) or root not in Profile.model_fields:
        raise ProfileEditError(
            f"{what}: {root!r} is not a profile field. Known fields: "
            f"{', '.join(sorted(Profile.model_fields))}."
        )
    if root in PROTECTED_KEYS:
        raise ProfileEditError(f"{what}: {root!r} cannot be edited here.")
    return path


def _clean_value(value, where: str):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise ProfileEditError(f"{where}: numbers must be finite.")
        return value
    if isinstance(value, (list, tuple)):
        return [_clean_value(item, where) for item in value]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ProfileEditError(f"{where}: mapping keys must be text, got {key!r}.")
            out[key] = _clean_value(item, where)
        return out
    raise ProfileEditError(f"{where}: unsupported value of type {type(value).__name__}.")


# --------------------------------------------------------------------------- data edits


def _walk(data, path: Sequence, what: str, *, create: bool = False):
    node = data
    for position, part in enumerate(path):
        here = _path_label(path[:position + 1])
        if isinstance(node, dict) and isinstance(part, str):
            if part not in node or node[part] is None:
                if not create:
                    raise ProfileEditError(f"{what}: {here} does not exist in the profile.")
                node[part] = {}
            node = node[part]
        elif isinstance(node, list) and _is_index(part):
            if part >= len(node):
                raise ProfileEditError(
                    f"{what}: {here} is out of range (the list has {len(node)} entries)."
                )
            node = node[part]
        else:
            raise ProfileEditError(f"{what}: {here} does not fit the profile's structure.")
    return node


def _apply_operation(data: dict, raw: Any, number: int) -> None:
    what = f"Edit {number}"
    if not isinstance(raw, dict) or raw.get("op") not in OPERATIONS:
        raise ProfileEditError(f"{what}: 'op' must be one of {', '.join(OPERATIONS)}.")
    kind = raw["op"]
    path = _clean_path(raw.get("path"), what)
    if kind == "set":
        if "value" not in raw:
            raise ProfileEditError(f"{what}: 'set' needs a value.")
        value = _clean_value(raw["value"], what)
        parent = _walk(data, path[:-1], what, create=True)
        last = path[-1]
        if isinstance(parent, dict) and isinstance(last, str):
            parent[last] = value
        elif isinstance(parent, list) and _is_index(last) and last < len(parent):
            parent[last] = value
        else:
            raise ProfileEditError(f"{what}: cannot set {_path_label(path)}.")
    elif kind == "insert":
        if "value" not in raw:
            raise ProfileEditError(f"{what}: 'insert' needs a value.")
        value = _clean_value(raw["value"], what)
        parent = _walk(data, path[:-1], what, create=True)
        last = path[-1]
        if isinstance(parent, dict) and isinstance(last, str):
            if parent.get(last) is None:
                parent[last] = []
            target = parent[last]
        elif isinstance(parent, list) and _is_index(last) and last < len(parent):
            target = parent[last]
        else:
            raise ProfileEditError(f"{what}: cannot insert into {_path_label(path)}.")
        if not isinstance(target, list):
            raise ProfileEditError(f"{what}: {_path_label(path)} is not a list.")
        index = raw.get("index")
        if index is None:
            index = len(target)
        if not _is_index(index) or not 0 <= index <= len(target):
            raise ProfileEditError(
                f"{what}: index {index!r} is outside 0..{len(target)} for {_path_label(path)}."
            )
        target.insert(index, value)
    elif kind == "remove":
        parent = _walk(data, path[:-1], what)
        last = path[-1]
        if isinstance(parent, dict) and isinstance(last, str) and last in parent:
            del parent[last]
        elif isinstance(parent, list) and _is_index(last) and last < len(parent):
            del parent[last]
        else:
            raise ProfileEditError(f"{what}: {_path_label(path)} does not exist in the profile.")
    else:  # move
        target = _walk(data, path, what)
        if not isinstance(target, list):
            raise ProfileEditError(f"{what}: {_path_label(path)} is not a list.")
        source, destination = raw.get("from"), raw.get("to")
        for name, value in (("from", source), ("to", destination)):
            if not _is_index(value) or not 0 <= value < len(target):
                raise ProfileEditError(
                    f"{what}: '{name}' must be an index from 0 to {len(target) - 1}."
                )
        target.insert(destination, target.pop(source))


def section_order_operations(order: Optional[Sequence[str]] = None,
                             hidden: Optional[Sequence[str]] = None) -> list:
    """Operations that set the CV section order and/or hidden sections.

    ``order`` lists sections to put first; the rest follow in the default order
    (``resolve_cv_section_order``). ``hidden`` may also name ``summary`` and
    ``employer_projects``. Validation is the model's.
    """
    operations = []
    if order is not None:
        operations.append({"op": "set", "path": ["cv_section_order"], "value": list(order)})
    if hidden is not None:
        operations.append({"op": "set", "path": ["cv_hidden_sections"], "value": list(hidden)})
    return operations


# --------------------------------------------------------------------------- validation


def _problems(error: ValidationError) -> list:
    problems = []
    for item in error.errors():
        loc = [part for part in item["loc"] if not (isinstance(part, str) and part.startswith("function-"))]
        message = item["msg"]
        if message.startswith("Value error, "):
            message = message[len("Value error, "):]
        if item["type"] == "extra_forbidden":
            message = "This field does not exist in the profile format."
        problems.append({"path": _path_label(loc), "message": message})
    return problems


def validate_profile_data(data) -> Profile:
    """The data as a validated profile, or a :class:`ProfileEditError` listing every problem."""
    if not isinstance(data, dict):
        raise ProfileEditError("The profile is not a YAML mapping.")
    try:
        return Profile(**data)
    except ValidationError as error:
        problems = _problems(error)
        shown = "; ".join(f"{p['path'] or 'profile'}: {p['message']}" for p in problems[:5])
        more = f" (and {len(problems) - 5} more)" if len(problems) > 5 else ""
        raise ProfileEditError(f"The edited profile is not valid: {shown}{more}", problems) from error


# --------------------------------------------------------------------------- change summary


def _key(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _shorten(value, limit: int = 600):
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + "…"
    return value


def _describe_changes(old, new, path: tuple, out: list) -> None:
    if _key(old) == _key(new):
        return
    label = _path_label(path) or "profile"
    if isinstance(old, dict) and isinstance(new, dict):
        for name in old:
            if name not in new:
                out.append({"path": _path_label(path + (name,)), "kind": "removed",
                            "before": _shorten(old[name]), "after": None})
        for name in new:
            if name not in old:
                out.append({"path": _path_label(path + (name,)), "kind": "added",
                            "before": None, "after": _shorten(new[name])})
        for name in old:
            if name in new:
                _describe_changes(old[name], new[name], path + (name,), out)
        return
    if isinstance(old, list) and isinstance(new, list):
        if sorted(map(_key, old)) == sorted(map(_key, new)):
            out.append({"path": label, "kind": "reordered",
                        "before": [_shorten(item) for item in old],
                        "after": [_shorten(item) for item in new]})
            return
        if len(old) == len(new):
            for index, (a, b) in enumerate(zip(old, new)):
                _describe_changes(a, b, path + (index,), out)
            return
        pool = [_key(item) for item in old]
        matched = []
        for item in new:
            k = _key(item)
            if k in pool:
                pool.remove(k)
                matched.append(True)
            else:
                matched.append(False)
        kept_old = set(pool)
        for index, item in enumerate(old):
            if _key(item) in kept_old:
                kept_old.discard(_key(item))
                out.append({"path": _path_label(path + (index,)), "kind": "removed",
                            "before": _shorten(item), "after": None})
        for index, (item, was_matched) in enumerate(zip(new, matched)):
            if not was_matched:
                out.append({"path": _path_label(path + (index,)), "kind": "added",
                            "before": None, "after": _shorten(item)})
        return
    out.append({"path": label, "kind": "changed", "before": _shorten(old), "after": _shorten(new)})


# --------------------------------------------------------------------------- text edits
#
# Every function takes the whole text and returns new text, re-composing each time so
# marks are never stale. Anything not understood raises ``Unsupported``; the caller then
# falls back to a full dump. Nothing here is trusted: the result is reloaded and compared.


def _lines(text: str):
    lines = text.split("\n")
    return lines, ("\r" if lines and lines[0].endswith("\r") else "")


def _dump_lines(value) -> list:
    dumped = yaml.safe_dump(value, sort_keys=False, allow_unicode=True,
                            default_flow_style=False, width=10 ** 9)
    return dumped.rstrip("\n").split("\n")


def _scalar_text(value, style) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    return render_scalar(value, style)


def _is_collection(value) -> bool:
    return isinstance(value, (dict, list))


def _check_dash(lines: list, node) -> int:
    """Index of the line that starts a list item, if it reads ``<indent>- <item>``."""
    line = lines[node.start_mark.line]
    if not re.match(r"^\s*-\s+$", line[:node.start_mark.column]):
        raise Unsupported("list item does not start on its dash line")
    return node.start_mark.line


def _replace_span(text: str, node, replacement: str) -> str:
    if node.start_mark.line != node.end_mark.line:
        raise Unsupported("multi-line value")
    lines, _ = _lines(text)
    line = lines[node.start_mark.line]
    lines[node.start_mark.line] = line[:node.start_mark.column] + replacement + line[node.end_mark.column:]
    return "\n".join(lines)


def _is_empty_value(node) -> bool:
    if isinstance(node, ScalarNode):
        return node.value == "" and node.style is None
    if isinstance(node, (SequenceNode, MappingNode)):
        return node.flow_style and not node.value
    return False


def _replace_node(text: str, path: Sequence, new) -> str:
    """Replace the value at ``path`` (a scalar, null, or an empty ``[]``/``{}``) with ``new``."""
    root = _compose(text)
    key, node = _locate(root, path)
    scalar_node = isinstance(node, ScalarNode) and (_single_line_scalar(node) or _is_empty_value(node))
    if not (scalar_node or _is_empty_value(node)):
        raise Unsupported("value shape is not editable in place")
    if not _is_collection(new):
        if _is_empty_value(node) and isinstance(node, ScalarNode):
            raise Unsupported("filling an empty value")
        return _replace_span(text, node, _scalar_text(new, getattr(node, "style", None)))
    if not new:
        if _is_empty_value(node) and not isinstance(node, ScalarNode):
            raise Unsupported("already empty")
        return _replace_span(text, node, "[]" if isinstance(new, list) else "{}")
    if key is None:
        raise Unsupported("expanding a list item in place")
    lines, cr = _lines(text)
    line_index = key.start_mark.line
    if node.start_mark.line != line_index or node.end_mark.line != line_index:
        raise Unsupported("value is not on the key's line")
    line = lines[line_index]
    start = node.start_mark.column if not _is_empty_value(node) or not isinstance(node, ScalarNode) \
        else key.end_mark.column + 1
    end = node.end_mark.column if not isinstance(node, ScalarNode) or node.value else start
    head = line[:start].rstrip()
    rest = line[end:].strip().rstrip("\r")
    if not head.endswith(":"):
        raise Unsupported("unexpected key line layout")
    lines[line_index] = head + (("  " + rest) if rest else "") + cr
    indent = " " * (key.start_mark.column + 2)
    block = [indent + row + cr for row in _dump_lines(new)]
    lines[line_index + 1:line_index + 1] = block
    return "\n".join(lines)


def _remove_lines(text: str, first: int, last: int) -> str:
    lines, _ = _lines(text)
    del lines[first:last + 1]
    return "\n".join(lines)


def _remove_key(text: str, path: Sequence) -> str:
    root = _compose(text)
    key, node = _locate(root, path)
    parent_path = path[:-1]
    _, parent = _locate(root, parent_path)
    if not isinstance(parent, MappingNode) or parent.flow_style or len(parent.value) < 2:
        raise Unsupported("cannot remove the only key of a mapping in place")
    lines, _ = _lines(text)
    if lines[key.start_mark.line][:key.start_mark.column].strip():
        raise Unsupported("key shares its line with a list dash")
    return _remove_lines(text, key.start_mark.line, _last_line(node) if not _is_empty_value(node) else key.start_mark.line)


def _add_key(text: str, path: Sequence, name: str, value) -> str:
    root = _compose(text)
    _, mapping = _locate(root, path)
    if not isinstance(mapping, MappingNode) or mapping.flow_style or not mapping.value:
        raise Unsupported("target is not a non-empty block mapping")
    first = mapping.value[0][0]
    if any(k.start_mark.column != first.start_mark.column for k, _ in mapping.value):
        raise Unsupported("inconsistent key indentation")
    lines, cr = _lines(text)
    indent = " " * first.start_mark.column
    if not isinstance(name, str) or not re.match(r"^[A-Za-z0-9_][A-Za-z0-9_ .-]*$", name):
        raise Unsupported("key needs quoting")
    if _is_collection(value) and value:
        body = _dump_lines({name: value})
    else:
        body = [f"{name}: {_scalar_text(value, None) if not _is_collection(value) else ('[]' if isinstance(value, list) else '{}')}"]
    last = _last_line(mapping)
    lines[last + 1:last + 1] = [indent + row + cr for row in body]
    return "\n".join(lines)


def _item_blocks(lines: list, seq: SequenceNode, floor: int) -> list:
    """``[(first_line, last_line)]`` per item, including comment lines directly above it."""
    blocks = []
    previous_end = floor - 1
    for item in seq.value:
        start = _check_dash(lines, item)
        end = _last_line(item)
        while start - 1 > previous_end and lines[start - 1].lstrip().startswith("#"):
            start -= 1
        blocks.append((start, end))
        previous_end = end
    return blocks


def _seq_at(text: str, path: Sequence):
    root = _compose(text)
    key, seq = _locate(root, path)
    if not isinstance(seq, SequenceNode):
        raise Unsupported("target is not a list")
    return key, seq


def _floor(key, seq) -> int:
    return key.start_mark.line + 1 if key is not None else seq.value[0].start_mark.line


def _reorder(text: str, path: Sequence, order: list) -> str:
    """Put the items of the block list at ``path`` into ``order`` (old indexes), keeping gaps."""
    key, seq = _seq_at(text, path)
    if seq.flow_style or len(order) != len(seq.value):
        raise Unsupported("not a block list")
    lines, _ = _lines(text)
    blocks = _item_blocks(lines, seq, _floor(key, seq))
    contents = [lines[a:b + 1] for a, b in blocks]
    out, cursor = [], 0
    for slot, (a, b) in enumerate(blocks):
        out.extend(lines[cursor:a])
        out.extend(contents[order[slot]])
        cursor = b + 1
    out.extend(lines[cursor:])
    return "\n".join(out)


def _insert_item(text: str, path: Sequence, index: int, value) -> str:
    key, seq = _seq_at(text, path)
    lines, cr = _lines(text)
    if seq.flow_style:
        raise Unsupported("flow list")
    if not seq.value:
        raise Unsupported("empty list")
    first = seq.value[0]
    _check_dash(lines, first)
    dash_col = len(re.match(r"^\s*", lines[first.start_mark.line]).group(0))
    indent = " " * dash_col
    if _is_collection(value):
        body = _dump_lines([value])
    else:
        style = seq.value[-1].style if isinstance(seq.value[-1], ScalarNode) else None
        body = ["- " + _scalar_text(value, style)]
    new_lines = [indent + row + cr for row in body]
    if index >= len(seq.value):
        at = _last_line(seq) + 1
    else:
        at = _item_blocks(lines, seq, _floor(key, seq))[index][0]
    lines[at:at] = new_lines
    return "\n".join(lines)


def _remove_item(text: str, path: Sequence, index: int) -> str:
    key, seq = _seq_at(text, path)
    lines, _ = _lines(text)
    if seq.flow_style or len(seq.value) < 2:
        raise Unsupported("cannot remove from a flow or single-item list in place")
    start, end = _item_blocks(lines, seq, _floor(key, seq))[index]
    return _remove_lines(text, start, end)


def _collapse_list(text: str, path: Sequence) -> str:
    """Make the block list at ``path`` empty: ``key: []``."""
    key, seq = _seq_at(text, path)
    if key is None or seq.flow_style:
        raise Unsupported("cannot empty this list in place")
    lines, cr = _lines(text)
    line = lines[key.start_mark.line]
    colon = key.end_mark.column
    rest = line[colon + 1:].rstrip("\r").strip()
    if line[colon:colon + 1] != ":" or (rest and not rest.startswith("#")):
        raise Unsupported("unexpected key line layout")
    lines[key.start_mark.line] = line[:colon + 1].rstrip("\r") + " []" + (("  " + rest) if rest else "") + cr
    del lines[key.start_mark.line + 1:_last_line(seq) + 1]
    return "\n".join(lines)


def _flow_list_text(items: list, style) -> str:
    return "[" + ", ".join(_scalar_text(item, style) if not isinstance(item, str)
                           else render_scalar(item, style, flow=True) for item in items) + "]"


def _sync(text: str, path: tuple, old, new) -> str:
    if _key(old) == _key(new):
        return text
    if isinstance(old, dict) and isinstance(new, dict):
        if not old or not new:
            return _replace_node(text, path, new) if not old else _unsupported("emptying a mapping")
        for name in old:
            if name in new:
                text = _sync(text, path + (name,), old[name], new[name])
        for name in old:
            if name not in new:
                text = _remove_key(text, path + (name,))
        for name in new:
            if name not in old:
                text = _add_key(text, path, name, new[name])
        return text
    if isinstance(old, list) and isinstance(new, list):
        return _sync_list(text, path, old, new)
    if _is_collection(old) and not (_is_collection(new)):
        raise Unsupported("replacing a collection with a scalar")
    return _replace_node(text, path, new)


def _unsupported(reason: str):
    raise Unsupported(reason)


def _sync_list(text: str, path: tuple, old: list, new: list) -> str:
    if not old:
        return _replace_node(text, path, new)
    _, seq = _seq_at(text, path)
    if seq.flow_style:
        if all(not _is_collection(item) for item in old + new) and seq.start_mark.line == seq.end_mark.line:
            style = seq.value[-1].style if seq.value and isinstance(seq.value[-1], ScalarNode) else None
            return _replace_span(text, seq, _flow_list_text(new, style))
        raise Unsupported("flow list with structured items")
    if not new:
        return _collapse_list(text, path)
    old_keys = [_key(item) for item in old]
    new_keys = [_key(item) for item in new]
    aligned = all(_identity(a) == _identity(b) for a, b in zip(old, new))
    if len(old) == len(new) and sorted(old_keys) != sorted(new_keys) and aligned:
        for index, (a, b) in enumerate(zip(old, new)):
            text = _sync(text, path + (index,), a, b)
        return text
    # Remove what is gone, reorder what stays, insert what is new, then edit survivors in place.
    pool = {}
    for index, k in enumerate(new_keys):
        pool.setdefault(k, []).append(index)
    kept, gone, modified = [], [], []  # kept: (old_index, new_index)
    for index, k in enumerate(old_keys):
        if pool.get(k):
            kept.append((index, pool[k].pop(0)))
        else:
            gone.append(index)
    free_new = sorted(j for js in pool.values() for j in js)
    for index in list(gone):  # an edited entry keeps its identity (same first field value)
        identity = _identity(old[index])
        if identity is None:
            continue
        match = next((j for j in free_new if _identity(new[j]) == identity), None)
        if match is not None:
            free_new.remove(match)
            gone.remove(index)
            kept.append((index, match))
            modified.append((index, match))
    if not kept:
        raise Unsupported("no entry survives; replacing the whole list")
    for index in sorted(gone, reverse=True):
        text = _remove_item(text, path, index)
    kept.sort(key=lambda pair: pair[0])
    survivors = sorted(range(len(kept)), key=lambda i: kept[i][1])
    if survivors != list(range(len(kept))):
        text = _reorder(text, path, survivors)
    present = {new_index for _, new_index in kept}
    for new_index in range(len(new)):
        if new_index not in present:
            text = _insert_item(text, path, new_index, new[new_index])
    for old_index, new_index in modified:
        text = _sync(text, path + (new_index,), old[old_index], new[new_index])
    return text


def _identity(item):
    """What makes a structured entry "the same entry" after an edit: its first field's value."""
    if isinstance(item, dict) and item:
        first = next(iter(item.values()))
        return _key(first) if not _is_collection(first) else None
    return None


def _full_dump(data) -> str:
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000)


def _edited_text(raw: str, old: dict, new: dict, warnings: list) -> tuple:
    """``(text, approach)``. Targeted edits first; a verified full dump as the fallback."""
    bom = raw.startswith(_BOM)
    body = raw[len(_BOM):] if bom else raw
    try:
        text = _sync(body, (), old, new)
        if _key(yaml.safe_load(text)) != _key(new):
            raise Unsupported("the edited text does not reload to the intended data")
        return (_BOM if bom else "") + text, APPROACH_TARGETED
    except (Unsupported, KeyError, IndexError, TypeError, AttributeError, ValueError,
            yaml.YAMLError) as error:
        warnings.append(
            "Could not edit the profile's text in place "
            f"({error}); the profile will be rewritten with a full YAML dump, which drops "
            "comments and formatting. The backup keeps the original."
        )
        return _full_dump(new), APPROACH_FULL_DUMP


# --------------------------------------------------------------------------- planning


def _locate_profile(store: ProfileStore, profile_id) -> tuple:
    resolved = validate_profile_id(profile_id)
    path = store.profile_path(resolved)
    if not path.is_file():
        raise UnknownProfileError(store.unknown_message(resolved))
    return resolved, path


def _unified(old: str, new: str, name: str) -> str:
    return "".join(difflib.unified_diff(
        old.splitlines(keepends=True), new.splitlines(keepends=True),
        fromfile=f"{name} (current)", tofile=f"{name} (after edit)", n=2,
    ))


def language_cefr_suggestions(profile: Profile) -> list:
    """Offer explicit per-language confirmation operations for a validated draft."""
    suggestions = []
    for index, language in enumerate(profile.languages):
        if language.cefr is not None or not language.canonical_name:
            continue
        text = language.proficiency
        label = " ".join(text.casefold().replace("-", " ").split())
        match = _CEFR_PROFICIENCY.fullmatch(label)
        level = (match["level"] or match["annotation"]).upper() if match else _CEFR_LABELS.get(label)
        if level is None:
            continue
        suggestions.append({
            "index": index,
            "name": language.name,
            "canonical_name": language.canonical_name,
            "proficiency": text,
            "cefr": level,
            "operation": {"op": "set", "path": ["languages", index, "cefr"], "value": level},
        })
    return suggestions


def plan_profile_edit(store: ProfileStore, profile_id, operations: Sequence[dict]) -> ProfileEditPlan:
    """What ``operations`` would change in the profile, without writing anything.

    Raises :class:`ProfileEditError` for a malformed operation or an edit that would leave the
    profile invalid, and the profile-store errors for a missing or malformed ``profile_id``.
    """
    resolved, path = _locate_profile(store, profile_id)
    if not isinstance(operations, (list, tuple)) or not operations:
        raise ProfileEditError("No edits were given.")
    raw_bytes = path.read_bytes()
    try:
        raw = raw_bytes.decode("utf-8")
        original = yaml.safe_load(raw.lstrip(_BOM))
    except (UnicodeDecodeError, yaml.YAMLError) as error:
        raise ProfileEditError(f"The profile cannot be read as YAML: {error}")
    if not isinstance(original, dict):
        raise ProfileEditError("The profile is not a YAML mapping.")

    warnings: list = []
    try:
        Profile(**original)
    except ValidationError:
        warnings.append("The profile did not validate before this edit; the edit must fix it.")

    edited = copy.deepcopy(original)
    for number, operation in enumerate(operations, 1):
        _apply_operation(edited, operation, number)
    profile = validate_profile_data(edited)

    plan = ProfileEditPlan(
        profile_id=resolved, profile_path=path,
        operations=[copy.deepcopy(op) for op in operations],
        base_sha256=hashlib.sha256(raw_bytes).hexdigest(), warnings=warnings,
        language_cefr_suggestions=language_cefr_suggestions(profile),
    )
    _describe_changes(original, edited, (), plan.changes)
    if not plan.changes:
        plan.new_text = raw
        plan.new_sha256 = plan.base_sha256
        return plan
    plan.new_text, plan.approach = _edited_text(raw, original, edited, warnings)
    plan.new_sha256 = hashlib.sha256(plan.new_text.encode("utf-8")).hexdigest()
    plan.diff = _unified(raw, plan.new_text, PROFILE_NAME)
    return plan


PROFILE_NAME = "profile.yaml"


# --------------------------------------------------------------------------- applying


def _atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_name(path.name + ".tmp")
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            shutil.copymode(path, temporary)
        except OSError:
            pass
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass


def apply_profile_edit(
    store: ProfileStore, profile_id, operations: Sequence[dict], *,
    expected_base_sha256: Optional[str] = None, now: Optional[datetime] = None,
) -> ProfileEditResult:
    """Write ``operations`` into the profile: backup first, atomic replace, rollback on failure.

    ``expected_base_sha256`` (from a plan) refuses the write if the file changed since it was
    planned, so an edit never overwrites someone else's change. An edit that changes nothing
    writes nothing and makes no backup.
    """
    from services.profile_loader import load_profile

    plan = plan_profile_edit(store, profile_id, operations)
    result = ProfileEditResult(plan=plan)
    if expected_base_sha256 is not None and expected_base_sha256 != plan.base_sha256:
        raise ProfileEditError(
            "The profile changed since this edit was planned. Reload it and review the edit again."
        )
    if not plan.changed:
        return result

    path = plan.profile_path
    backup = _backup_path(path, now or datetime.now(timezone.utc))
    shutil.copy2(path, backup)
    result.backup = backup
    original_bytes = backup.read_bytes()
    intended = yaml.safe_load(plan.new_text.lstrip(_BOM))
    try:
        _atomic_write(path, plan.new_text.encode("utf-8"))
        load_profile(str(path))
        if _key(yaml.safe_load(path.read_text(encoding="utf-8").lstrip(_BOM))) != _key(intended):
            raise ValueError("the written profile does not match the intended content")
    except Exception as error:  # noqa: BLE001 -- restore on any failure, then report it
        try:
            _atomic_write(path, original_bytes)
        except OSError:
            shutil.copy2(backup, path)
        raise ProfileEditError(
            f"Writing the profile failed ({error}); the original was restored from {backup.name}."
        ) from error
    result.written = True
    logger.info("Edited profile %s (%d changes, %s).", plan.profile_id, len(plan.changes), plan.approach)
    return result


# --------------------------------------------------------------------------- sidecar status

VOICE_FILENAME = "writing_style.json"
GUIDANCE_FILENAME = "candidate_guidance.json"


def _sidecar(config, profile_id, filename: str, label: str, summarise) -> dict:
    resolved = validate_profile_id(profile_id)
    if not config.store.exists(resolved):
        raise UnknownProfileError(config.store.unknown_message(resolved))
    path = config.store.profile_path(resolved).with_name(filename)
    status = {"name": label, "filename": filename, "present": False, "valid": None,
              "state": "absent", "summary": f"No {label} file. Generation uses the shared defaults.",
              "problem": None, "size_bytes": None}
    if not path.exists() and not path.is_symlink():
        return status
    status["present"] = True
    try:
        status["size_bytes"] = path.stat().st_size
        status["summary"] = summarise(config, resolved, path)
        status.update(valid=True, state="valid")
    except (OSError, ValueError, UnicodeError) as error:
        status.update(valid=False, state="invalid", problem=str(error),
                      summary=f"The {label} file is present but invalid; generation will refuse to run until it is fixed.")
    return status


def _voice_summary(config, profile_id, path: Path) -> str:
    from services.writing_voice import writing_voice_context

    writing_voice_context(config, profile_id)  # the generation-time loader decides validity
    data = json.loads(path.read_text(encoding="utf-8"))
    parts = []
    if str(data.get("tone", "")).strip():
        parts.append("tone")
    if data.get("preferences"):
        parts.append(f"{len(data['preferences'])} preference(s)")
    if data.get("avoid"):
        parts.append(f"{len(data['avoid'])} to avoid")
    if str(data.get("sign_off", "")).strip():
        parts.append("sign-off")
    return "Writing voice set: " + ", ".join(parts) + "."


def _guidance_summary(config, profile_id, path: Path) -> str:
    from services.candidate_guidance import load_candidate_guidance

    guidance = load_candidate_guidance(config, profile_id)
    parts = [f"{len(values)} {name}" for name, values in (
        ("CV", guidance.cv), ("cover letter", guidance.cover_letter),
        ("layout", guidance.layout), ("acronym", guidance.acronyms)) if values]
    return "Guidance set: " + (", ".join(parts) if parts else "no rules") + "."


def writing_voice_status(config, profile_id) -> dict:
    """Read-only: is ``writing_style.json`` present and valid? Never returns its text."""
    return _sidecar(config, profile_id, VOICE_FILENAME, "writing voice", _voice_summary)


def candidate_guidance_status(config, profile_id) -> dict:
    """Read-only: is ``candidate_guidance.json`` present and valid? Never returns its text."""
    return _sidecar(config, profile_id, GUIDANCE_FILENAME, "candidate guidance", _guidance_summary)


def profile_sidecar_status(config, profile_id) -> dict:
    """``{"writing_voice": {...}, "candidate_guidance": {...}}`` for one profile."""
    return {
        "writing_voice": writing_voice_status(config, profile_id),
        "candidate_guidance": candidate_guidance_status(config, profile_id),
    }
