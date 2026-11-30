"""Versioned, profile-scoped saved searches (R15)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator, model_validator

from jobsearch.config import SourceConfig, StoreArg
from jobsearch.storage import profile_document_path, read_yaml, save_yaml
from models.job import normalise_country
from models.profile import JobSeniority

SavedSearchId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
SearchName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
SourceId = Annotated[str, StringConstraints(min_length=1, max_length=256)]


class SavedSearchFilters(BaseModel):
    """Unset options inherit the profile defaults at run time."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    country: str | None = None
    city: str | None = None
    remote_only: bool | None = None
    english_only: bool | None = None
    include_uncertain_locations: bool | None = None
    include_uncertain_eligibility: bool | None = None
    show_ineligible: bool | None = None
    seniority: tuple[JobSeniority, ...] | None = None
    limit: int | None = Field(default=None, ge=1)

    @field_validator("country")
    @classmethod
    def validate_country(cls, country: str | None) -> str | None:
        if country is None:
            return None
        if not country.strip():
            return ""
        canonical = normalise_country(country)
        if canonical is None:
            raise ValueError("use a supported country name or code")
        return canonical


class SavedSearch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    id: SavedSearchId
    name: SearchName
    query: str | None = None
    source_ids: tuple[SourceId, ...] | None = None
    filters: SavedSearchFilters = Field(default_factory=SavedSearchFilters)

    @field_validator("source_ids")
    @classmethod
    def validate_source_ids(cls, values: tuple[str, ...] | None) -> tuple[str, ...] | None:
        if values is not None and len(set(values)) != len(values):
            raise ValueError("source IDs must be unique")
        return values

    def missing_source_ids(self, config: SourceConfig) -> tuple[str, ...]:
        available = {source.source_id for source in config.sources}
        return tuple(source_id for source_id in self.source_ids or () if source_id not in available)


class SavedSearches(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    version: Literal[1] = 1
    searches: tuple[SavedSearch, ...] = ()

    @field_validator("version", mode="before")
    @classmethod
    def validate_version(cls, version: object) -> object:
        if type(version) is not int:
            raise ValueError("version must be an integer")
        return version

    @model_validator(mode="after")
    def unique_ids(self) -> SavedSearches:
        if len({search.id for search in self.searches}) != len(self.searches):
            raise ValueError("saved search IDs must be unique")
        return self

    def get(self, search_id: str) -> SavedSearch:
        for search in self.searches:
            if search.id == search_id:
                return search
        raise ValueError(f"No saved search with ID {search_id!r}.")


@dataclass(frozen=True)
class SavedSearchSnapshot:
    config: SavedSearches
    revision: str | None
    backup_path: Path | None = None


def load_saved_searches(profile_id: str, *, store: StoreArg = None) -> SavedSearchSnapshot:
    path = profile_document_path(profile_id, "saved_searches.yaml", store=store)
    data, revision = read_yaml(path)
    if revision is None:
        return SavedSearchSnapshot(SavedSearches(), None)
    if not isinstance(data, dict) or type(data.get("version")) is not int or "searches" not in data:
        raise ValueError("Saved searches must have an integer version and a searches list.")
    try:
        config = SavedSearches.model_validate(data)
    except ValidationError as error:
        raise ValueError("Invalid saved search configuration.") from error
    return SavedSearchSnapshot(config, revision)


def save_saved_searches(
    profile_id: str,
    config: SavedSearches,
    *,
    expected_revision: str | None,
    store: StoreArg = None,
) -> SavedSearchSnapshot:
    path = profile_document_path(profile_id, "saved_searches.yaml", store=store)
    try:
        validated = SavedSearches.model_validate(config.model_dump(mode="python", warnings=False))
    except ValidationError as error:
        raise ValueError("Invalid saved search configuration.") from error
    data = validated.model_dump(mode="json", exclude_none=True)
    revision, backup_path = save_yaml(path, data, expected_revision=expected_revision)
    return SavedSearchSnapshot(validated, revision, backup_path)
