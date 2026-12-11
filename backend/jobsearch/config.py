"""Private, profile-scoped job-source configuration (R1)."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
import re
from typing import Annotated, Literal
from urllib.parse import parse_qsl, urlsplit

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

from jobsearch.storage import profile_document_path, read_yaml, save_yaml
from services.profile_store import ProfileStore


SOURCE_FILENAME = "job_sources.yaml"
StoreArg = ProfileStore | str | Path | None

# A tenant is one DNS label. A board token or site name is one path component.
Tenant = Annotated[
    str,
    StringConstraints(pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$"),
    AfterValidator(str.lower),
]
BoardToken = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
]
LeverToken = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,127}$")]
WorkdayInstance = Annotated[str, StringConstraints(pattern=r"^wd[1-9][0-9]?$")]
CountryHint = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
Company = Annotated[
    str,
    StringConstraints(
        min_length=1, max_length=160, strip_whitespace=True,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]

_LEVER_HOSTS = {"global": "api.lever.co", "eu": "api.eu.lever.co"}
_PERSONIO_SUFFIXES = {"de": "jobs.personio.de", "com": "jobs.personio.com"}
_URL_SECRET_PARAMS = {
    "apikey", "authorization", "code", "credentials", "key", "password",
    "signature", "session", "sessionid", "token",
}


def _has_url_credentials(query: str, fragment: str) -> bool:
    for params in (query, fragment):
        for name, _ in parse_qsl(params):
            normalized = re.sub(r"[^a-z0-9]", "", name.lower())
            if (
                normalized in _URL_SECRET_PARAMS
                or normalized.endswith(("apikey", "credential", "secret", "signature", "token"))
            ):
                return True
    return False


class _Source(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True,
        revalidate_instances="always", hide_input_in_errors=True,
    )

    family: str
    enabled: bool = True
    company: Company | None = None
    country_hint: CountryHint | None = None

    @property
    def source_id(self) -> str:
        raise NotImplementedError

    @property
    def label(self) -> str:
        return self.company or self.source_id


class _TenantSource(_Source):
    tenant: Tenant

    @property
    def source_id(self) -> str:
        return f"{self.family}:{self.tenant}"

    @property
    def label(self) -> str:
        return self.company or self.tenant


class _TokenSource(_Source):
    token: BoardToken

    @property
    def source_id(self) -> str:
        return f"{self.family}:{self.token}"

    @property
    def label(self) -> str:
        return self.company or self.token


class SoftgardenSource(_TenantSource):
    family: Literal["softgarden"] = "softgarden"


class PersonioSource(_TenantSource):
    family: Literal["personio"] = "personio"
    region: Literal["de", "com"] = "de"

    @property
    def source_id(self) -> str:
        if self.region == "de":
            return super().source_id
        return f"{self.family}:{self.region}:{self.tenant}"


class LeverSource(_TokenSource):
    family: Literal["lever"] = "lever"
    token: LeverToken
    region: Literal["global", "eu"] = "global"

    @property
    def source_id(self) -> str:
        if self.region == "global":
            return super().source_id
        return f"{self.family}:{self.region}:{self.token}"


class GreenhouseSource(_TokenSource):
    family: Literal["greenhouse"] = "greenhouse"


class AshbySource(_TokenSource):
    family: Literal["ashby"] = "ashby"


class RecruiteeSource(_TenantSource):
    family: Literal["recruitee"] = "recruitee"


class TeamtailorSource(_TenantSource):
    family: Literal["teamtailor"] = "teamtailor"


class WorkableSource(_TokenSource):
    family: Literal["workable"] = "workable"
    token: Tenant


class DvinciSource(_TenantSource):
    family: Literal["dvinci"] = "dvinci"


class ArbeitnowSource(_Source):
    family: Literal["arbeitnow"] = "arbeitnow"

    @property
    def source_id(self) -> str:
        return self.family

    @property
    def label(self) -> str:
        return self.company or "Arbeitnow"


#: Countries with a Jooble domain that the catalogue's markets use. One key per country.
JOOBLE_COUNTRIES = ("ie", "de", "at", "ch", "nl", "be", "fr", "es", "it", "pl", "pt", "se", "dk",
                    "fi", "no", "cz", "hu", "ro")


class JoobleSource(_Source):
    """A keyed Jooble search for one country (R31, owner decision Q2). The key is in ``.env``."""

    family: Literal["jooble"] = "jooble"
    country: Literal[JOOBLE_COUNTRIES]  # type: ignore[valid-type]

    @field_validator("country", mode="before")
    @classmethod
    def _lower(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @property
    def source_id(self) -> str:
        return f"{self.family}:{self.country}"

    @property
    def label(self) -> str:
        return self.company or f"Jooble {self.country.upper()}"

    @property
    def key_env(self) -> str:
        return f"JOOBLE_API_KEY_{self.country.upper()}"


class WorkdayLinkSource(_Source):
    family: Literal["workday_link"] = "workday_link"
    slug: Tenant
    company: Company
    careers_url: str

    @field_validator("careers_url")
    @classmethod
    def _validate_careers_url(cls, value: str) -> str:
        message = "Workday link cards require a public HTTPS careers URL without credentials."
        if len(value) > 2048 or any(char.isspace() or ord(char) < 32 or ord(char) == 127
                                    for char in value) or "\\" in value:
            raise ValueError(message)
        try:
            url = urlsplit(value)
            hostname = url.hostname or ""
            port = url.port
        except ValueError:
            raise ValueError(message) from None
        labels = hostname.split(".")
        if (
            url.scheme != "https"
            or url.username is not None
            or url.password is not None
            or port not in (None, 443)
            or _has_url_credentials(url.query, url.fragment)
            or len(labels) < 2
            or len(hostname) > 253
            or not re.fullmatch(r"[a-z][a-z0-9-]*", labels[-1])
            or hostname == "localhost"
            or hostname.endswith(".localhost")
            or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                   for label in labels)
        ):
            raise ValueError(message)
        return value

    @property
    def source_id(self) -> str:
        return f"{self.family}:{self.slug}"


class WorkdayCxsSource(_TenantSource):
    family: Literal["workday_cxs"] = "workday_cxs"
    instance: WorkdayInstance
    site: BoardToken
    opt_in: bool = False

    @property
    def source_id(self) -> str:
        return f"{self.family}:{self.tenant}:{self.instance}:{self.site}"


SourceEntry = Annotated[
    SoftgardenSource | PersonioSource | LeverSource | GreenhouseSource | AshbySource
    | RecruiteeSource | TeamtailorSource | WorkableSource | DvinciSource | ArbeitnowSource
    | JoobleSource | WorkdayLinkSource | WorkdayCxsSource,
    Field(discriminator="family"),
]
_SOURCE_ENTRY = TypeAdapter(SourceEntry, config=ConfigDict(hide_input_in_errors=True))

_IDENTIFIER_FIELDS = {
    "softgarden": "tenant",
    "personio": "tenant",
    "lever": "token",
    "greenhouse": "token",
    "ashby": "token",
    "recruitee": "tenant",
    "teamtailor": "tenant",
    "workable": "token",
    "dvinci": "tenant",
    "arbeitnow": None,
    "jooble": "country",
    "workday_link": "slug",
    "workday_cxs": "tenant",
}
_VALIDATED_FIELDS = {
    "careers_url", "company", "country", "country_hint", "enabled", "family", "instance",
    "opt_in", "region", "site", "slug", "sources", "tenant", "token", "version",
}


def _validation_message(error: ValidationError) -> str:
    issue = error.errors(include_input=False, include_context=False, include_url=False)[0]
    if issue["type"] == "extra_forbidden":
        return "Unsupported field in job source configuration."
    if issue["type"] in {"union_tag_invalid", "union_tag_not_found"}:
        return "A supported source family is required."
    if not issue["loc"] and issue["type"] == "value_error":
        return "Job sources contain a duplicate source identity."
    field = issue["loc"][-1] if issue["loc"] else None
    if field in _VALIDATED_FIELDS:
        return f"Invalid or missing {field} in job source configuration."
    return "Invalid job source configuration."


def parse_source(data: Mapping[str, object]) -> SourceEntry:
    """Apply the same discriminated validation as source document loading."""
    try:
        return _SOURCE_ENTRY.validate_python(data)
    except ValidationError as error:
        raise ValueError(_validation_message(error)) from None


def parse_source_spec(
    family: str,
    identifier: str | None = None,
    *,
    company: str | None = None,
    country_hint: str | None = None,
    region: str | None = None,
    careers_url: str | None = None,
    instance: str | None = None,
    site: str | None = None,
    opt_in: bool = False,
) -> SourceEntry:
    """Construct an entry from CLI-style fields, rejecting unused options."""
    if family not in _IDENTIFIER_FIELDS:
        raise ValueError("Unsupported source family.")
    field = _IDENTIFIER_FIELDS[family]
    if field is None and identifier is not None:
        raise ValueError("This source family does not accept a board identifier.")
    if field is not None and identifier is None:
        raise ValueError("This source family requires a board identifier.")

    data: dict[str, object] = {"family": family}
    if field is not None:
        data[field] = identifier
    options = {
        "company": company,
        "country_hint": country_hint,
        "region": region,
        "careers_url": careers_url,
        "instance": instance,
        "site": site,
        "opt_in": opt_in if opt_in is not False else None,
    }
    data.update({name: value for name, value in options.items() if value is not None})
    return parse_source(data)


def endpoint_for_source(source: SourceEntry) -> str | None:
    """Build the documented feed URL. Activation and robots checks belong to WP4."""
    # Also validate instances constructed with Pydantic's unchecked APIs.
    source = _SOURCE_ENTRY.validate_python(source)
    if isinstance(source, SoftgardenSource):
        return f"https://{source.tenant}.career.softgarden.de/jobs.feed.json"
    if isinstance(source, PersonioSource):
        return f"https://{source.tenant}.{_PERSONIO_SUFFIXES[source.region]}/xml"
    if isinstance(source, LeverSource):
        return f"https://{_LEVER_HOSTS[source.region]}/v0/postings/{source.token}?mode=json"
    if isinstance(source, GreenhouseSource):
        return f"https://boards-api.greenhouse.io/v1/boards/{source.token}/jobs?content=true"
    if isinstance(source, AshbySource):
        return f"https://api.ashbyhq.com/posting-api/job-board/{source.token}"
    if isinstance(source, RecruiteeSource):
        return f"https://{source.tenant}.recruitee.com/api/feeds/offers.xml"
    if isinstance(source, TeamtailorSource):
        return f"https://{source.tenant}.teamtailor.com/jobs.rss"
    if isinstance(source, WorkableSource):
        return f"https://www.workable.com/api/accounts/{source.token}?details=true"
    if isinstance(source, DvinciSource):
        return f"https://{source.tenant}.dvinci-hr.com/jobPublication/list.json?maxCacheAge=3600"
    if isinstance(source, ArbeitnowSource):
        return "https://www.arbeitnow.com/api/job-board-api"
    # Workday cards are links only. The dormant CXS adapter belongs to WP4.
    return None


class SourceConfig(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True,
        revalidate_instances="always", hide_input_in_errors=True,
    )

    version: Literal[1] = 1
    sources: tuple[SourceEntry, ...] = ()

    @field_validator("version", mode="before")
    @classmethod
    def _validate_version(cls, value: object) -> object:
        if type(value) is not int or value != 1:
            raise ValueError("Unsupported job source configuration version.")
        return value

    @field_validator("sources", mode="before")
    @classmethod
    def _accept_yaml_list(cls, value: object) -> object:
        return tuple(value) if isinstance(value, list) else value

    @model_validator(mode="after")
    def _unique_sources(self) -> "SourceConfig":
        source_ids = {source.source_id for source in self.sources}
        if len(source_ids) != len(self.sources):
            raise ValueError("Job sources contain a duplicate source identity.")
        return self


@dataclass(frozen=True)
class SourceSnapshot:
    config: SourceConfig
    revision: str | None


@dataclass(frozen=True)
class SourceSaveResult(SourceSnapshot):
    backup_path: Path | None


def load_sources(profile_id: str, *, store: StoreArg = None) -> SourceSnapshot:
    path = profile_document_path(profile_id, SOURCE_FILENAME, store=store)
    data, revision = read_yaml(path)
    if revision is None:
        return SourceSnapshot(SourceConfig(), None)
    if not isinstance(data, dict) or "version" not in data or "sources" not in data:
        raise ValueError("Job source configuration must contain version and sources.")
    try:
        config = SourceConfig.model_validate(data)
    except ValidationError as error:
        raise ValueError(_validation_message(error)) from None
    return SourceSnapshot(config, revision)


def save_sources(
    profile_id: str,
    config: SourceConfig,
    *,
    expected_revision: str | None,
    store: StoreArg = None,
) -> SourceSaveResult:
    path = profile_document_path(profile_id, SOURCE_FILENAME, store=store)
    try:
        config = SourceConfig.model_validate(config)
    except ValidationError as error:
        raise ValueError(_validation_message(error)) from None
    revision, backup = save_yaml(path, config.model_dump(mode="json"), expected_revision=expected_revision)
    return SourceSaveResult(config, revision, backup)


@dataclass(frozen=True)
class LegacyImportIssue:
    line: int
    code: Literal["invalid", "duplicate"]
    message: str


@dataclass(frozen=True)
class LegacyImportPreview:
    config: SourceConfig
    issues: tuple[LegacyImportIssue, ...]


def _parse_legacy_line(line: str) -> SourceEntry:
    parts = line.split(":", 3)
    if parts[0] == "ats" and len(parts) >= 3 and parts[1] in {"lever", "greenhouse", "ashby"}:
        company = parts[3] if len(parts) == 4 else None
        return parse_source_spec(parts[1], parts[2], company=company)
    if len(parts) == 2 and parts[0] in {"personio", "softgarden"}:
        return parse_source_spec(parts[0], parts[1])
    raise ValueError("Expected ats:family:token[:Company], personio:tenant or softgarden:tenant.")


def preview_legacy_sources(
    text: str, *, existing: SourceConfig | None = None
) -> LegacyImportPreview:
    """Review legacy lines entirely in memory, including duplicates of saved entries."""
    sources = list(existing.sources) if existing else []
    identities = {source.source_id for source in sources}
    issues = []
    for line_number, raw in enumerate(text.removeprefix("\ufeff").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            source = _parse_legacy_line(line)
        except ValueError as error:
            issues.append(LegacyImportIssue(line_number, "invalid", str(error)))
            continue
        if source.source_id in identities:
            issues.append(LegacyImportIssue(
                line_number, "duplicate", "Source identity duplicates an earlier or saved entry.",
            ))
            continue
        identities.add(source.source_id)
        sources.append(source)
    return LegacyImportPreview(SourceConfig(sources=tuple(sources)), tuple(issues))
