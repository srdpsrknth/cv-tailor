"""Edit a profile's job sources and saved searches, for the web UI (R1, R15, R22).

The CLI and the API share the loaders in :mod:`jobsearch.config` and
:mod:`jobsearch.saved`; this module adds the edits the Jobs screen makes, so no
route holds a rule of its own. Every write goes through the optimistic revision
check, a backup and an atomic replace (``jobsearch.storage.save_yaml``).

Validation failures raise :class:`SourceEditError`, whose ``problems`` name the
field a form should mark (``{"path", "message"}``).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping, Optional
from uuid import uuid4

from pydantic import ValidationError

from jobsearch.config import (
    _IDENTIFIER_FIELDS,
    _validation_message,
    SourceConfig,
    load_sources,
    parse_source_spec,
    preview_legacy_sources,
    save_sources,
)
from jobsearch.saved import (
    SavedSearch,
    SavedSearches,
    SavedSearchFilters,
    load_saved_searches,
    save_saved_searches,
)

#: ``config._validation_message`` for a list that names one board twice.
DUPLICATE_MESSAGE = "Job sources contain a duplicate source identity."

#: The options a source form may send beside the identifier.
SPEC_OPTIONS = ("company", "country_hint", "region", "careers_url", "instance", "site")

_FIELD_MESSAGES = {
    "tenant": "Use the board's name as it appears in its address: letters, digits and hyphens only.",
    "token": "Use the board's name as it appears in its address: letters, digits, hyphens and underscores only.",
    "slug": "Use a short name: letters, digits and hyphens only.",
    "careers_url": "Use the public https:// address of the careers page, without a password or key.",
    "company": "Use a company name of up to 160 characters on one line.",
    "country_hint": "Use a two-letter country code such as DE, or leave it empty.",
    "region": "Choose one of the offered regions.",
    "instance": "Use the Workday instance, such as wd3.",
    "site": "Use the careers site name from the Workday address.",
}


class SourceEditError(ValueError):
    """An edit was refused; ``problems`` say which field and why."""

    def __init__(self, message: str, problems: Optional[list] = None):
        super().__init__(message)
        self.problems = list(problems or [])


def _field_of(message: str) -> Optional[str]:
    match = re.search(r"Invalid or missing (\w+)", message)
    return match.group(1) if match else None


def build_source(family: str, identifier: Optional[str] = None, **options):
    """A validated :class:`jobsearch.config.SourceEntry` from form fields, or :class:`SourceEditError`."""
    family = (family or "").strip()
    if family not in _IDENTIFIER_FIELDS:
        raise SourceEditError("Choose a supported source family.",
                              [{"path": "family", "message": "Choose a supported source family."}])
    identifier = (identifier or "").strip() or None
    clean = {}
    for name, value in options.items():
        if name not in SPEC_OPTIONS:
            raise SourceEditError(f"Unsupported option {name!r}.")
        if isinstance(value, str):
            value = value.strip() or None
        if value is not None:
            clean[name] = value
    try:
        return parse_source_spec(family, identifier, **clean)
    except ValueError as error:
        message = str(error)
        field = _field_of(message)
        if "requires a board identifier" in message or (field and field == _IDENTIFIER_FIELDS[family]):
            path = "identifier"
            text = _FIELD_MESSAGES.get(_IDENTIFIER_FIELDS[family] or "", message)
            if "requires" in message:
                text = "Enter the board's name."
        elif field in _FIELD_MESSAGES:
            path, text = field, _FIELD_MESSAGES[field]
        elif "does not accept" in message:
            path, text = "identifier", "This source needs no board name. Leave it empty."
        else:
            path, text = "", message
        raise SourceEditError(text, [{"path": path, "message": text}]) from None


@dataclass(frozen=True)
class Sources:
    config: SourceConfig
    revision: Optional[str]


def sources(profile_id: str, *, store=None) -> Sources:
    snapshot = load_sources(profile_id, store=store)
    return Sources(snapshot.config, snapshot.revision)


def _save(profile_id: str, entries, *, expected_revision, store) -> Sources:
    try:
        config = SourceConfig(sources=tuple(entries))
    except ValidationError as error:
        message = _validation_message(error)
        if message == DUPLICATE_MESSAGE:
            raise SourceEditError("This board is already in the list.",
                                  [{"path": "identifier", "message": "This board is already in the list."}]) from None
        raise SourceEditError(f"The board list cannot be saved. {message}") from None
    saved = save_sources(profile_id, config, expected_revision=expected_revision, store=store)
    return Sources(saved.config, saved.revision)


def add_source(profile_id: str, spec: Mapping, *, expected_revision: Optional[str], store=None) -> Sources:
    entry = build_source(spec.get("family", ""), spec.get("identifier"),
                         **{name: spec.get(name) for name in SPEC_OPTIONS if spec.get(name) is not None})
    current = load_sources(profile_id, store=store).config
    if any(existing.source_id == entry.source_id for existing in current.sources):
        raise SourceEditError("This board is already in the list.",
                              [{"path": "identifier", "message": "This board is already in the list."}])
    return _save(profile_id, (*current.sources, entry), expected_revision=expected_revision, store=store)


def _require(config: SourceConfig, source_id: str):
    for entry in config.sources:
        if entry.source_id == source_id:
            return entry
    raise SourceEditError(f"No board {source_id!r} in this candidate's list. Reload the list.")


def remove_source(profile_id: str, source_id: str, *, expected_revision: Optional[str], store=None) -> Sources:
    current = load_sources(profile_id, store=store).config
    _require(current, source_id)
    remaining = tuple(entry for entry in current.sources if entry.source_id != source_id)
    return _save(profile_id, remaining, expected_revision=expected_revision, store=store)


def set_source_enabled(profile_id: str, source_id: str, enabled: bool, *,
                       expected_revision: Optional[str], store=None) -> Sources:
    current = load_sources(profile_id, store=store).config
    _require(current, source_id)
    updated = tuple(entry.model_copy(update={"enabled": bool(enabled)}) if entry.source_id == source_id else entry
                    for entry in current.sources)
    return _save(profile_id, updated, expected_revision=expected_revision, store=store)


@dataclass(frozen=True)
class ImportPreview:
    added: tuple
    issues: tuple
    config: SourceConfig


def preview_import(profile_id: str, text: str, *, store=None) -> ImportPreview:
    """What importing these board-list lines would add, with per-line issues. Writes nothing."""
    current = load_sources(profile_id, store=store).config
    preview = preview_legacy_sources(text or "", existing=current)
    known = {entry.source_id for entry in current.sources}
    added = tuple(entry for entry in preview.config.sources if entry.source_id not in known)
    return ImportPreview(added, preview.issues, preview.config)


def apply_import(profile_id: str, text: str, *, expected_revision: Optional[str], store=None) -> Sources:
    """Import the lines only when every line is valid and something is added."""
    preview = preview_import(profile_id, text, store=store)
    if preview.issues:
        problems = [{"path": f"line {issue.line}", "message": issue.message} for issue in preview.issues]
        raise SourceEditError("Fix the lines marked below before importing.", problems)
    if not preview.added:
        raise SourceEditError("There are no new boards to import.")
    return _save(profile_id, preview.config.sources, expected_revision=expected_revision, store=store)


# --- saved searches (R15) ----------------------------------------------------------------------

@dataclass(frozen=True)
class Saved:
    searches: SavedSearches
    revision: Optional[str]
    sources: SourceConfig


def saved_searches(profile_id: str, *, store=None) -> Saved:
    snapshot = load_saved_searches(profile_id, store=store)
    return Saved(snapshot.config, snapshot.revision, load_sources(profile_id, store=store).config)


def _slug(name: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "search"
    if not re.match(r"^[a-z0-9]", base):
        base = f"s-{base}"
    candidate = base
    while candidate in taken:
        candidate = f"{base}-{uuid4().hex[:6]}"
    return candidate


def save_search(profile_id: str, *, name: str, query: Optional[str], filters: Mapping,
                source_ids: Optional[tuple], expected_revision: Optional[str], store=None) -> Saved:
    """Save a new search from the screen's current values (unset filters inherit the profile)."""
    current = saved_searches(profile_id, store=store)
    taken = {search.id for search in current.searches.searches}
    try:
        definition = SavedSearch(
            id=_slug(name or "", taken), name=name, query=query,
            source_ids=tuple(source_ids) if source_ids is not None else None,
            filters=SavedSearchFilters(**{key: value for key, value in filters.items()
                                          if key in SavedSearchFilters.model_fields}),
        )
    except ValidationError as error:
        on_name = any(issue["loc"][:1] == ("name",) for issue in error.errors(include_input=False))
        message = "Give the search a name of up to 120 characters." if on_name else \
            "These search values cannot be saved. Check the country and the page size."
        raise SourceEditError(message, [{"path": "name" if on_name else "", "message": message}]) from None
    if any(search.name.casefold() == definition.name.casefold() for search in current.searches.searches):
        message = "A saved search already has this name."
        raise SourceEditError(message, [{"path": "name", "message": message}])
    missing = definition.missing_source_ids(current.sources)
    if missing:
        raise SourceEditError(f"Unknown source IDs: {', '.join(missing)}.")
    updated = SavedSearches(searches=(*current.searches.searches, definition))
    snapshot = save_saved_searches(profile_id, updated, expected_revision=expected_revision, store=store)
    return Saved(snapshot.config, snapshot.revision, current.sources)


def delete_search(profile_id: str, search_id: str, *, expected_revision: Optional[str], store=None) -> Saved:
    current = saved_searches(profile_id, store=store)
    current.searches.get(search_id)
    updated = SavedSearches(searches=tuple(s for s in current.searches.searches if s.id != search_id))
    snapshot = save_saved_searches(profile_id, updated, expected_revision=expected_revision, store=store)
    return Saved(snapshot.config, snapshot.revision, current.sources)


# --- starter catalogue (R3) ------------------------------------------------------------------

@dataclass(frozen=True)
class CatalogueAdd:
    sources: Sources
    added: tuple
    skipped: tuple  # already in the list


def add_from_catalogue(profile_id: str, entry_ids, *, expected_revision: Optional[str], store=None,
                       catalogue=None) -> CatalogueAdd:
    """Copy catalogue boards into the candidate's own list in one save. Boards already listed are skipped."""
    from jobsearch.catalogue import default_catalogue

    catalogue = catalogue or default_catalogue()
    known = catalogue.by_id()
    ids = list(dict.fromkeys(entry_ids or ()))
    if not ids:
        raise SourceEditError("Choose at least one board from the catalogue.")
    unknown = [entry_id for entry_id in ids if entry_id not in known]
    if unknown:
        raise SourceEditError("Some boards are not in the catalogue. Reload the catalogue.",
                              [{"path": "ids", "message": f"Not in the catalogue: {', '.join(unknown[:5])}."}])
    current = load_sources(profile_id, store=store).config
    present_ids = {entry.source_id for entry in current.sources}
    added = tuple(known[entry_id].to_source() for entry_id in ids if entry_id not in present_ids)
    skipped = tuple(entry_id for entry_id in ids if entry_id in present_ids)
    if not added:
        raise SourceEditError("These boards are already in the list.")
    saved = _save(profile_id, (*current.sources, *added), expected_revision=expected_revision, store=store)
    return CatalogueAdd(saved, tuple(entry.source_id for entry in added), skipped)
