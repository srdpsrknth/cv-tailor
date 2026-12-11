"""Offline R1/R25 coverage for private job-source configuration."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from jobsearch.config import (
    SourceConfig,
    endpoint_for_source,
    load_sources,
    parse_source,
    parse_source_spec,
    preview_legacy_sources,
    save_sources,
)
from jobsearch.storage import RevisionConflict
from services.profile_store import InvalidProfileIdError, ProfileStore, UnknownProfileError


@pytest.fixture
def store(tmp_path):
    result = ProfileStore.at(tmp_path)
    for profile_id in ("sample-analyst", "sample-engineer"):
        path = result.profile_path(profile_id)
        path.parent.mkdir(parents=True)
        path.write_text("{}\n", encoding="utf-8")
    return result


def test_empty_load_and_atomic_profile_scoped_round_trip(store):
    loaded = load_sources("sample-analyst", store=store)
    path = store.profile_dir("sample-analyst") / "job_sources.yaml"
    assert loaded.config.sources == ()
    assert loaded.revision is None
    assert not path.exists()

    board = parse_source_spec(
        "lever", "sample-company", company="Sample Company", region="eu", country_hint="DE"
    )
    config = SourceConfig(sources=(board,))
    first = save_sources("sample-analyst", config, expected_revision=None, store=store)
    raw = path.read_bytes()
    assert first.config == config
    assert first.backup_path is None
    assert load_sources("sample-analyst", store=store).revision == first.revision
    assert load_sources("sample-analyst", store=store).config == config
    assert load_sources("sample-engineer", store=store).config.sources == ()

    unchanged = save_sources(
        "sample-analyst", config, expected_revision=first.revision, store=store
    )
    assert unchanged.backup_path is None

    result = save_sources(
        "sample-analyst", SourceConfig(), expected_revision=first.revision, store=store
    )
    assert result.backup_path.parent == path.parent
    assert result.backup_path.read_bytes() == raw
    assert result.revision != first.revision
    with pytest.raises(RevisionConflict):
        save_sources("sample-analyst", config, expected_revision=first.revision, store=store)


@pytest.mark.parametrize("profile_id", ["../sample-analyst", "SAMPLE", None])
def test_bad_profile_id_is_rejected(store, profile_id):
    with pytest.raises(InvalidProfileIdError):
        load_sources(profile_id, store=store)


def test_unknown_profile_is_never_created(store):
    with pytest.raises(UnknownProfileError):
        save_sources("unknown", SourceConfig(), expected_revision=None, store=store)
    assert not store.profile_dir("unknown").exists()


@pytest.mark.parametrize(
    "value", ["//example.test", "some/path", "..", "some%2Fpath", "bad?foo=x",
              "user@host", "bad token", "bad\\token", "bad\n", "büro", "some#anchor"],
)
def test_injection_in_component_is_rejected(value):
    with pytest.raises(ValueError):
        parse_source({"family": "lever", "token": value})
    with pytest.raises(ValueError):
        parse_source({"family": "softgarden", "tenant": value})


def test_discriminants_reject_fields_and_config_rejects_duplicate_source_ids():
    with pytest.raises(ValueError) as error:
        parse_source({"family": "lever", "token": "sample", "test-secret-key": "test-key"})
    assert "test-key" not in str(error.value)
    assert "test-secret-key" not in str(error.value)
    with pytest.raises(ValueError):
        parse_source({"family": "jooble", "country": "xx"})  # only countries with a Jooble domain
    with pytest.raises(ValueError):
        parse_source_spec("arbeitnow", "sample")
    with pytest.raises(ValueError):
        parse_source_spec("ashby", "sample", instance="wd5")
    with pytest.raises(ValueError):
        parse_source_spec("workday_link", "sample", opt_in=True)
    with pytest.raises(ValueError):
        parse_source_spec("workday_link", "sample", company="Sample", careers_url="https://a@b.test")
    first = parse_source_spec("personio", "SAMPLE", company="Sample first")
    second = parse_source_spec("personio", "sample", company="Sample later")
    assert first.source_id == second.source_id == "personio:sample"
    with pytest.raises(ValueError):
        SourceConfig(sources=(first, second))


@pytest.mark.parametrize("value", [
    "http://careers.example.test/jobs", "javascript:alert(1)", "//careers.example.test/jobs",
    "https://127.0.0.1/jobs", "https://localhost/jobs", "https://0x7f.0x1/jobs",
    "https://careers.example.test:80/jobs", "https://careers.example.test/jobs\n",
    "https://careers.example.test/jobs?access%5ftoken=sensitive",
    "https://careers.example.test/jobs#id_token=sensitive",
])
def test_workday_link_cards_accept_only_external_https_urls(value):
    with pytest.raises(ValueError):
        parse_source_spec("workday_link", "sample", company="Sample", careers_url=value)


def test_endpoint_revalidates_unchecked_model_updates():
    source = parse_source_spec("personio", "sample")
    invalid = source.model_copy(update={"tenant": "bad/path"})
    with pytest.raises(ValueError):
        endpoint_for_source(invalid)


@pytest.mark.parametrize(
    ("family", "identifier", "kwargs", "source_id", "endpoint"),
    [
        ("softgarden", "sample", {}, "softgarden:sample",
         "https://sample.career.softgarden.de/jobs.feed.json"),
        ("personio", "sample", {"region": "com"}, "personio:com:sample",
         "https://sample.jobs.personio.com/xml"),
        ("lever", "sample", {"region": "eu"}, "lever:eu:sample",
         "https://api.eu.lever.co/v0/postings/sample?mode=json"),
        ("greenhouse", "Sample", {}, "greenhouse:Sample",
         "https://boards-api.greenhouse.io/v1/boards/Sample/jobs?content=true"),
        ("ashby", "Sample_name", {}, "ashby:Sample_name",
         "https://api.ashbyhq.com/posting-api/job-board/Sample_name"),
        ("recruitee", "sample", {}, "recruitee:sample",
         "https://sample.recruitee.com/api/feeds/offers.xml"),
        ("teamtailor", "sample", {}, "teamtailor:sample", "https://sample.teamtailor.com/jobs.rss"),
        ("workable", "sample", {}, "workable:sample",
         "https://www.workable.com/api/accounts/sample?details=true"),
        ("dvinci", "sample", {}, "dvinci:sample",
         "https://sample.dvinci-hr.com/jobPublication/list.json?maxCacheAge=3600"),
        ("arbeitnow", None, {}, "arbeitnow", "https://www.arbeitnow.com/api/job-board-api"),
        ("workday_link", "sample-link", {"company": "Sample",
                                       "careers_url": "https://careers.example.test/jobs"},
         "workday_link:sample-link", None),
        ("workday_cxs", "sample", {"instance": "wd5", "site": "Sample_Careers"},
         "workday_cxs:sample:wd5:Sample_Careers", None),
    ],
)
def test_stable_ids_and_fixed_endpoints(family, identifier, kwargs, source_id, endpoint):
    source = parse_source_spec(family, identifier, **kwargs)
    assert source.source_id == source_id
    assert endpoint_for_source(source) == endpoint


def test_legacy_preview_preserves_input_order_and_reports_line_failures(store):
    existing = SourceConfig(sources=(parse_source_spec("softgarden", "present"),))
    preview = preview_legacy_sources(
        "# boards\n\n"
        "ats:lever:sample:Sample: Holdings\n"
        "personio:Sample\n"
        "softgarden:present\n"
        "ats:greenhouse:bad%2fboard\n"
        "ats:unknown:sample\n"
        "personio:sample\n"
        "not-a-line\n"
        "softgarden:another\n",
        existing=existing,
    )
    assert [entry.source_id for entry in preview.config.sources] == [
        "softgarden:present", "lever:sample", "personio:sample", "softgarden:another"
    ]
    assert preview.config.sources[1].company == "Sample: Holdings"
    assert [(issue.line, issue.code) for issue in preview.issues] == [
        (5, "duplicate"), (6, "invalid"), (7, "invalid"), (8, "duplicate"), (9, "invalid")
    ]
    assert load_sources("sample-analyst", store=store).config.sources == ()


@pytest.mark.parametrize("body", [
    "sources: []\n",
    "version: 2\nsources: []\n",
    "version: true\nsources: []\n",
    "version: 1\nsources: []\nsources: []\n",
    "version: 1\nsources:\n- family: lever\n  token: sample\n  token: replaced\n",
    "version: 1\nsources: []\ndemo: true\n",
    "",
])
def test_existing_invalid_config_is_rejected_and_preserved(store, body):
    path = store.profile_dir("sample-analyst") / "job_sources.yaml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError):
        load_sources("sample-analyst", store=store)
    assert path.read_text(encoding="utf-8") == body


def test_load_and_preview_errors_omit_sensitive_input(store):
    path = store.profile_dir("sample-analyst") / "job_sources.yaml"
    path.write_text(
        "version: 1\nsources:\n- family: lever\n  token: sample\n"
        "  sensitive-field: sensitive-value\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError) as error:
        load_sources("sample-analyst", store=store)
    assert "sensitive" not in str(error.value)

    preview = preview_legacy_sources("ats:lever:sensitive/value\n")
    assert len(preview.issues) == 1
    assert "sensitive" not in preview.issues[0].message


def test_concurrent_saves_recheck_revision_after_lock(store):
    baseline = save_sources(
        "sample-analyst", SourceConfig(), expected_revision=None, store=store
    )
    start = Barrier(2)

    def update(tenant):
        config = SourceConfig(sources=(parse_source_spec("personio", tenant),))
        start.wait(timeout=5)
        try:
            return save_sources(
                "sample-analyst", config, expected_revision=baseline.revision, store=store
            )
        except RevisionConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(update, ("first", "second")))

    successful, = [result for result in results if result is not None]
    assert load_sources("sample-analyst", store=store).config == successful.config
    assert successful.backup_path is not None
