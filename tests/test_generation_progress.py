"""WP1: structured progress events, cooperative cancel, pre-run estimate, cache check.

Every test here is offline. The pipeline is driven from the recorded synthetic
transcript (:class:`OfflineGemini`) or a real :class:`LLMService` over a fake
provider, renderers are page-count stubs, and the store is a temporary directory.
"""
from __future__ import annotations

import json
import threading
from datetime import date

import pytest

from services import generation_estimate, generation_progress
from services import tailor_service as service
from services.generation_progress import (
    CancelToken,
    EventLog,
    GenerationCancelled,
    ProgressEvent,
    describe_events,
    observe,
)
from services.provider import Provider, ProviderResponse

NORDWIND = "Nordwind Analytics GmbH"
ANALYST_ROLE = "Analytical Engineer"
PROFILE_ID = "analyst_a"


def run(session, profile, **kwargs):
    return service.tailor_documents(
        session.job_description_text, profile,
        company_name=NORDWIND, role_title=ANALYST_ROLE, **kwargs,
    )


def collect():
    events: list = []
    return events, events.append


def kinds(events):
    return [(e.type, e.stage) for e in events]


def outputs_root(project_root):
    return project_root / "outputs" / PROFILE_ID


def job_folders(project_root):
    root = outputs_root(project_root)
    return sorted(p for p in root.iterdir() if p.is_dir()) if root.exists() else []


# --- a real LLMService over a fake provider, for spend accounting ------------------------


class ScriptedProvider(Provider):
    """Returns recorded texts; reports its own cost on the calls listed in ``reported``."""

    name = "openrouter"

    def __init__(self, texts, reported=None, cost=0.002):
        self.texts = list(texts)
        self.reported = set(reported if reported is not None else range(len(texts)))
        self.cost = cost
        self.calls = 0

    def generate(self, prompt, *, schema=None, max_tokens=None, model=None):
        index = min(self.calls, len(self.texts) - 1)
        self.calls += 1
        return ProviderResponse(
            self.texts[index], 1000, 200,
            reported_cost_usd=self.cost if index in self.reported else None,
        )


@pytest.fixture
def real_service(monkeypatch, isolated_service):
    """Build ``(config, LLMService)`` with a scripted provider and no network."""
    import config as config_module
    from services import llm_service

    def build(texts, reported=None, **overrides):
        provider = ScriptedProvider(texts, reported)
        monkeypatch.setattr(llm_service, "build_provider", lambda *a, **k: provider)
        cfg = config_module.Config.from_env(
            load_env_file=False,
            overrides={"project_root": isolated_service, "provider": "openrouter", **overrides},
        )
        return cfg, llm_service.LLMService(config=cfg, api_key="offline-test-key"), provider

    return build


# --- events on a fresh run --------------------------------------------------------------


def test_a_fresh_run_emits_named_stages_in_order_and_ends_with_done(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])
    events, on_event = collect()

    result = run(analyst_session, analyst_profile, progress_callback=on_event)

    stages = [e.stage for e in events if e.type == "stage"]
    expected = [
        "reading_posting", "checking_cache", "drafting_cv", "validating_cv",
        "drafting_cover_letter", "validating_cover_letter", "layout_attempt",
        "layout_attempt", "rendering_cover_letter", "rendering_autofill", "saving",
    ]
    assert stages == expected
    assert [e.seq for e in events] == list(range(1, len(events) + 1))
    cache = [e for e in events if e.type == "cache"]
    assert len(cache) == 1 and cache[0].data["hit"] is False
    assert sum(e.type == "spend" for e in events) == 2
    assert events[-1].type == "done" and events[-1].terminal
    assert events[-1].data["job_id"] == result.job_id
    assert events[-1].data["cache_hit"] is False
    layout = [e for e in events if e.stage == "layout_attempt"]
    assert layout[0].attempt == 1 and layout[0].max_attempts == 4
    assert layout[1].data == {"page_count": 2, "fits": True}
    # Plain data all the way down: every event serialises to JSON unchanged.
    for event in events:
        assert json.loads(json.dumps(event.as_dict())) == event.as_dict()


def test_events_change_no_status_message_no_prompt_and_no_call(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    """The string channel the CLI prints is byte-identical with or without events."""
    def one(**kwargs):
        offline = offline_service(analyst_session.texts())
        stub_renderers([3, 2])
        messages = []
        run(analyst_session, analyst_profile, status_callback=messages.append,
            use_cache=False, **kwargs)
        return messages, list(offline.prompts)

    plain_messages, plain_prompts = one()
    events, on_event = collect()
    evented_messages, evented_prompts = one(progress_callback=on_event)

    assert plain_messages == evented_messages == [
        "Drafting CV...", "CV is 3 pages; shortening content...",
    ]
    assert plain_prompts == evented_prompts
    assert len(evented_prompts) == 3


def test_layout_retry_reports_attempt_page_count_and_shortening(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([3, 2])
    events, on_event = collect()
    run(analyst_session, analyst_profile, progress_callback=on_event)

    shortening = [e for e in events if e.stage == "shortening"]
    assert len(shortening) == 1
    assert shortening[0].attempt == 1 and shortening[0].max_attempts == 4
    assert shortening[0].data["page_count"] == 3
    measured = [e.data for e in events if e.stage == "layout_attempt" and "page_count" in e.data]
    assert measured == [{"page_count": 3, "fits": False}, {"page_count": 2, "fits": True}]
    spend = [e for e in events if e.type == "spend"]
    assert [e.data["task"] for e in spend] == ["cv", "cover_letter", "layout_retry"]


def test_a_cache_hit_reports_reuse_and_makes_no_drafting_stage(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])
    run(analyst_session, analyst_profile)

    offline = offline_service(analyst_session.texts())
    stub_renderers([2])
    events, on_event = collect()
    run(analyst_session, analyst_profile, progress_callback=on_event)

    assert offline.call_count == 0
    cache = next(e for e in events if e.type == "cache")
    assert cache.data["hit"] is True and cache.data["original_created_at"]
    assert not [e for e in events if e.stage in generation_progress.PAID_STAGES]
    assert events[-1].type == "done" and events[-1].data["cache_hit"] is True
    assert events[-1].spend["calls"] == 0 and events[-1].spend["source"] == "none"


def test_a_fresh_draft_request_says_so_in_the_cache_event(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])
    events, on_event = collect()
    run(analyst_session, analyst_profile, progress_callback=on_event, use_cache=False)

    cache = next(e for e in events if e.type == "cache")
    assert cache.data["requested"] is False and cache.data["hit"] is False
    assert "checking_cache" not in [e.stage for e in events]


def test_a_failing_subscriber_does_not_fail_the_run(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])

    def broken(event):
        raise RuntimeError("browser tab closed")

    result = run(analyst_session, analyst_profile, progress_callback=broken)
    assert result.cv_page_count == 2


def test_a_validation_failure_ends_with_failed_and_drafts_saved(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(["not json at all"])
    stub_renderers([2])
    events, on_event = collect()

    with pytest.raises(ValueError):
        run(analyst_session, analyst_profile, progress_callback=on_event)

    last = events[-1]
    assert last.type == "failed"
    assert last.data["drafts_saved"] is True and last.data["job_id"]
    assert [e.attempt for e in events if e.stage == "drafting_cv"] == [1, 2, 3]
    folder = outputs_root(isolated_service) / last.data["job_id"]
    assert (folder / "source" / "drafts.json").is_file()
    manifest = json.loads((folder / "source" / "generation_result.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed" and "cancelled" not in manifest


# --- spend, labelled honestly ------------------------------------------------------------


def test_spend_events_label_reported_estimated_and_mixed(
    real_service, stub_renderers, analyst_profile, analyst_session,
):
    cfg, llm, _provider = real_service(analyst_session.texts(), reported={0})
    stub_renderers([2])
    events, on_event = collect()
    service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name=NORDWIND, role_title=ANALYST_ROLE, config=cfg, service=llm,
        profile_id=PROFILE_ID, progress_callback=on_event,
    )

    spend = [e.spend for e in events if e.type == "spend"]
    assert spend[0]["source"] == "reported" and spend[0]["is_estimate"] is False
    assert spend[0]["reported_usd"] == pytest.approx(0.002)
    assert spend[1]["source"] == "mixed" and spend[1]["is_estimate"] is True
    assert spend[1]["estimated_usd"] > 0
    assert spend[1]["usd"] == pytest.approx(spend[1]["reported_usd"] + spend[1]["estimated_usd"])
    assert spend[1]["calls"] == 2
    assert "reported by the provider" in spend[1]["label"]
    assert "estimated from the price table" in spend[1]["label"]
    assert events[-1].spend == spend[-1]


def test_the_cost_cap_stop_is_a_failed_event_with_the_spend(
    real_service, stub_renderers, analyst_profile, analyst_session,
):
    cfg, llm, provider = real_service(analyst_session.texts(), max_cost_usd=0.001)
    stub_renderers([2])
    events, on_event = collect()
    with pytest.raises(Exception, match="Cost cap reached"):
        service.tailor_documents(
            analyst_session.job_description_text, analyst_profile,
            company_name=NORDWIND, role_title=ANALYST_ROLE, config=cfg, service=llm,
            profile_id=PROFILE_ID, progress_callback=on_event,
        )
    assert provider.calls == 1
    assert events[-1].type == "failed"
    assert events[-1].spend["calls"] == 1 and events[-1].spend["cap_usd"] == 0.001


# --- cooperative cancel ------------------------------------------------------------------


def test_cancel_after_the_cv_call_stops_before_the_letter_and_keeps_drafts(
    real_service, stub_renderers, analyst_profile, analyst_session, isolated_service,
):
    cfg, llm, provider = real_service(analyst_session.texts())
    stub_renderers([2])
    token = CancelToken()
    events = []

    def on_event(event):
        events.append(event)
        if event.type == "spend":
            token.cancel()

    with pytest.raises(GenerationCancelled) as caught:
        service.tailor_documents(
            analyst_session.job_description_text, analyst_profile,
            company_name=NORDWIND, role_title=ANALYST_ROLE, config=cfg, service=llm,
            profile_id=PROFILE_ID, progress_callback=on_event, cancel_token=token,
        )

    assert provider.calls == 1, "no paid call may start after a cancel"
    error = caught.value
    assert error.stage == "drafting_cover_letter"
    assert error.spend["calls"] == 1 and error.spend["usd"] == pytest.approx(0.002)
    assert error.drafts_saved is True and error.job_id
    assert not isinstance(error, ValueError)
    last = events[-1]
    assert last.type == "cancelled" and last.stage == "drafting_cover_letter"
    assert last.spend == error.spend
    folder = outputs_root(isolated_service) / error.job_id / "source"
    drafts = json.loads((folder / "drafts.json").read_text(encoding="utf-8"))["drafts"]
    assert [d["component"] for d in drafts] == ["cv"]
    manifest = json.loads((folder / "generation_result.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "failed" and manifest["cancelled"] is True
    assert len(manifest["calls"]) == 1


def test_cancel_before_any_call_costs_nothing_and_leaves_no_folder(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline = offline_service(analyst_session.texts())
    stub_renderers([2])
    token = CancelToken()
    token.cancel("Changed my mind.")
    events, on_event = collect()

    with pytest.raises(GenerationCancelled) as caught:
        run(analyst_session, analyst_profile, progress_callback=on_event, cancel_token=token)

    assert offline.call_count == 0
    assert job_folders(isolated_service) == []
    assert caught.value.job_id is None and caught.value.drafts_saved is False
    assert "Changed my mind" in str(caught.value)
    assert events[-1].type == "cancelled"


def test_cancel_during_layout_stops_before_the_shortening_call(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline = offline_service(analyst_session.texts())
    stub_renderers([3, 2])
    token = CancelToken()
    events = []

    def on_event(event):
        events.append(event)
        if event.stage == "layout_attempt" and event.data.get("page_count") == 3:
            token.cancel()

    with pytest.raises(GenerationCancelled) as caught:
        run(analyst_session, analyst_profile, progress_callback=on_event, cancel_token=token)

    assert offline.call_count == 2, "the layout-retry call must not be made"
    assert caught.value.stage == "shortening"
    folder = outputs_root(isolated_service) / caught.value.job_id / "source"
    assert (folder / "content.json").is_file(), "the rendered draft is kept"
    manifest = json.loads((folder / "generation_result.json").read_text(encoding="utf-8"))
    assert manifest["cancelled"] is True and manifest["cv_page_history"] == [3]
    assert events[-1].type == "cancelled"


def test_cancel_on_a_cache_hit_leaves_no_folder(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])
    run(analyst_session, analyst_profile)
    before = job_folders(isolated_service)

    offline_service(analyst_session.texts())
    stub_renderers([2])
    token = CancelToken()
    token.cancel()
    with pytest.raises(GenerationCancelled):
        run(analyst_session, analyst_profile, cancel_token=token)
    assert job_folders(isolated_service) == before


def test_cancel_from_another_thread_is_honoured_at_the_next_call(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline = offline_service(analyst_session.texts())
    stub_renderers([2])
    token = CancelToken()
    first_call = threading.Event()
    release = threading.Event()
    original = offline._call_provider

    def slow_call(prompt, *args, **kwargs):
        first_call.set()
        release.wait(5)
        return original(prompt, *args, **kwargs)

    offline._call_provider = slow_call
    errors = []

    def worker():
        try:
            run(analyst_session, analyst_profile, cancel_token=token)
        except GenerationCancelled as error:
            errors.append(error)

    thread = threading.Thread(target=worker)
    thread.start()
    assert first_call.wait(5)
    token.cancel()
    release.set()
    thread.join(10)
    assert errors and offline.call_count == 1


# --- ambient binding and the event log ----------------------------------------------------


def test_observe_binds_progress_and_explicit_arguments_win(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])
    ambient, explicit = [], []
    with observe(ambient.append):
        run(analyst_session, analyst_profile, use_cache=False)
    assert ambient and ambient[-1].type == "done"

    offline_service(analyst_session.texts())
    stub_renderers([2])
    count = len(ambient)
    with observe(ambient.append):
        run(analyst_session, analyst_profile, use_cache=False, progress_callback=explicit.append)
    assert len(ambient) == count and explicit[-1].type == "done"
    assert generation_progress.bound() == (None, None)


def test_event_log_supports_reattach_from_a_sequence_number(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])
    log = EventLog()
    run(analyst_session, analyst_profile, progress_callback=log)

    everything = log.since(0)
    assert log.finished and everything[-1]["type"] == "done"
    tail = log.since(everything[4]["seq"])
    assert tail == everything[5:]
    assert log.wait(everything[-1]["seq"], timeout=0.01) == []

    dicts = EventLog()
    for record in everything:
        dicts.append(record)
    assert dicts.since(0) == everything and dicts.finished


def test_unknown_types_and_stages_are_programming_errors():
    reporter = generation_progress.ProgressReporter(lambda event: None)
    with pytest.raises(ValueError):
        reporter.emit("progressing")
    with pytest.raises(ValueError):
        reporter.stage("thinking")
    assert generation_progress.NULL_REPORTER.stage("thinking") is None


def test_describe_events_lists_every_stage_and_type():
    described = describe_events()
    assert set(described["types"]) == set(generation_progress.EVENT_TYPES)
    assert "layout_attempt" in described["stages"]
    assert set(described["terminal_types"]) == {"done", "failed", "cancelled"}
    assert set(described["fields"]) == set(
        ProgressEvent("stage", 1, "now").as_dict()
    )


# --- the cache key is byte-identical to the pre-WP1 formula --------------------------------


def _pre_wp1_key(job_description, profile, company, role, work_country, config, profile_id):
    """The cache key exactly as ``tailor_documents`` computed it before WP1 (58635a7).

    Copied statement for statement from the pre-extraction function body, so any
    drift in ``prepare_generation``/``generation_cache_key`` shows up here.
    """
    from services.cache_store import (
        CACHE_FORMAT_VERSION, cache_key, rules_fingerprint, serialize_profile_bytes,
    )
    from services.candidate_guidance import load_candidate_guidance
    from services.generation import (
        PROMPT_CL_PATH, PROMPT_CV_PATH, DocumentGenerator, ProfileRules,
    )
    from services.pipeline_fingerprint import pipeline_fingerprint
    from services.prompts import candidate_guidance_block, pinned_project_clause
    from services.writing_voice import writing_voice_context

    work_country = (work_country or "").strip() or None
    profile_bytes = serialize_profile_bytes(profile)
    guidance = load_candidate_guidance(config, profile_id)
    effective_rules = ProfileRules.from_profile(profile)
    cv_prompt_source = PROMPT_CV_PATH.read_text(encoding="utf-8")
    cl_prompt_source = PROMPT_CL_PATH.read_text(encoding="utf-8")
    cv_prompt_source += candidate_guidance_block(guidance.cv, existing=cv_prompt_source)
    cl_prompt_source += candidate_guidance_block(guidance.cover_letter, existing=cl_prompt_source)
    layout_guidance = candidate_guidance_block(
        guidance.layout, existing=pinned_project_clause(effective_rules)
    )
    cl_prompt_source += writing_voice_context(config, profile_id)
    generator = DocumentGenerator(
        service=None, profile=profile, rules=effective_rules, layout_guidance=layout_guidance,
    )
    return cache_key(
        profile_bytes=profile_bytes,
        job_description=job_description,
        company_name=company,
        role_title=role,
        work_country=work_country,
        prompt_cv=cv_prompt_source,
        prompt_cl=cl_prompt_source,
        prompt_layout=layout_guidance,
        prompt_version=service._source_digest(PROMPT_CV_PATH),
        schema_version=service._schema_digest(),
        provider=config.provider_name,
        model_cv=config.model_for("cv"),
        model_cl=config.model_for("cover_letter"),
        rules_fingerprint=rules_fingerprint(generator.rules),
        format_version=CACHE_FORMAT_VERSION,
        pipeline_version=pipeline_fingerprint(),
    )


@pytest.mark.parametrize("work_country", [None, "  ", "Ireland", "Germany"])
def test_cache_keys_are_byte_identical_to_the_pre_wp1_formula(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
    work_country,
):
    import config as config_module

    cfg = config_module.Config.from_env(
        load_env_file=False, overrides={"project_root": isolated_service},
    )
    posting = analyst_session.job_description_text.strip()
    expected = _pre_wp1_key(
        posting, analyst_profile, NORDWIND, ANALYST_ROLE, work_country, cfg, PROFILE_ID,
    )
    prepared = service.prepare_generation(
        cfg, PROFILE_ID, analyst_profile, posting,
        company_name=NORDWIND, role_title=ANALYST_ROLE, work_country=work_country,
    )
    assert service.generation_cache_key(prepared, cfg) == expected

    # And a real run files its entry under exactly that key.
    offline_service(analyst_session.texts())
    stub_renderers([2])
    try:
        run(analyst_session, analyst_profile, work_country=work_country)
    except ValueError:
        pytest.skip("this synthetic transcript does not validate for that country")
    cache = service.generation_cache(cfg, PROFILE_ID)
    assert cache.keys() == [expected]


def test_cache_key_with_private_guidance_and_voice_matches_too(
    isolated_service, analyst_profile, analyst_session,
):
    import config as config_module

    folder = isolated_service / "profiles" / PROFILE_ID
    (folder / "writing_style.json").write_text(json.dumps({
        "version": 1, "tone": "plain", "preferences": ["short sentences"], "avoid": [],
    }), encoding="utf-8")
    (folder / "candidate_guidance.json").write_text(json.dumps({
        "version": 1, "cv": ["Lead with data modelling."], "cover_letter": [],
        "layout": ["Keep the projects section."],
    }), encoding="utf-8")
    cfg = config_module.Config.from_env(
        load_env_file=False, overrides={"project_root": isolated_service},
    )
    posting = analyst_session.job_description_text.strip()
    prepared = service.prepare_generation(
        cfg, PROFILE_ID, analyst_profile, posting,
        company_name=NORDWIND, role_title=ANALYST_ROLE,
    )
    assert "short sentences" in prepared.cl_prompt_source
    assert service.generation_cache_key(prepared, cfg) == _pre_wp1_key(
        posting, analyst_profile, NORDWIND, ANALYST_ROLE, None, cfg, PROFILE_ID,
    )


# --- would_hit_cache ---------------------------------------------------------------------


@pytest.fixture
def no_provider(monkeypatch):
    """Fail loudly if anything constructs a provider or a paid service."""
    from services import llm_service, provider

    def refuse(*args, **kwargs):
        raise AssertionError("a pre-run check must never construct a provider")

    monkeypatch.setattr(provider, "build_provider", refuse)
    monkeypatch.setattr(llm_service, "build_provider", refuse)
    monkeypatch.setattr(service, "LLMService", refuse)


@pytest.fixture
def cfg(isolated_service):
    import config as config_module

    return config_module.Config.from_env(
        load_env_file=False, overrides={"project_root": isolated_service},
    )


def _populate(offline_service, stub_renderers, analyst_session, analyst_profile):
    offline_service(analyst_session.texts())
    stub_renderers([2])
    run(analyst_session, analyst_profile)


def test_would_hit_cache_is_a_miss_then_a_hit_and_never_calls_a_model(
    cfg, offline_service, stub_renderers, analyst_profile, analyst_session, monkeypatch,
):
    posting = analyst_session.job_description_text
    before = generation_estimate.would_hit_cache(
        cfg, PROFILE_ID, posting, company_name=NORDWIND, role_title=ANALYST_ROLE,
    )
    assert before["hit"] is False and before["stored"] is False
    assert not (cfg.store.root / "cache").exists(), "a check must write nothing"

    _populate(offline_service, stub_renderers, analyst_session, analyst_profile)

    from services import llm_service, provider

    monkeypatch.setattr(provider, "build_provider", lambda *a, **k: pytest.fail("provider"))
    monkeypatch.setattr(llm_service, "build_provider", lambda *a, **k: pytest.fail("provider"))
    after = generation_estimate.would_hit_cache(
        cfg, PROFILE_ID, posting, company_name=NORDWIND, role_title=ANALYST_ROLE,
    )
    assert after["hit"] is True and after["key"] == before["key"]
    assert after["created_at"] and after["models"]["cv"] == cfg.model_for("cv")

    other = generation_estimate.would_hit_cache(
        cfg, PROFILE_ID, posting, company_name="Another Company", role_title=ANALYST_ROLE,
    )
    assert other["hit"] is False and other["key"] != before["key"]

    fresh = generation_estimate.would_hit_cache(
        cfg, PROFILE_ID, posting, company_name=NORDWIND, role_title=ANALYST_ROLE,
        use_cache=False,
    )
    assert fresh["hit"] is False and fresh["stored"] is True


def test_would_hit_cache_agrees_with_the_run_on_a_corrupt_entry(
    cfg, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    _populate(offline_service, stub_renderers, analyst_session, analyst_profile)
    posting = analyst_session.job_description_text
    check = generation_estimate.would_hit_cache(
        cfg, PROFILE_ID, posting, company_name=NORDWIND, role_title=ANALYST_ROLE,
    )
    path = service.generation_cache(cfg, PROFILE_ID).path_for(check["key"])
    path.write_text("{ truncated", encoding="utf-8")

    check = generation_estimate.would_hit_cache(
        cfg, PROFILE_ID, posting, company_name=NORDWIND, role_title=ANALYST_ROLE,
    )
    assert check["stored"] is True and check["hit"] is False

    offline = offline_service(analyst_session.texts())
    stub_renderers([2])
    run(analyst_session, analyst_profile)
    assert offline.call_count == 2, "the run made the same decision: a fresh draft"


def test_pre_run_checks_fail_closed_on_the_candidate(cfg, analyst_session, no_provider):
    from services.profile_store import UnknownProfileError

    with pytest.raises(UnknownProfileError):
        generation_estimate.would_hit_cache(cfg, "nobody_here", analyst_session.job_description_text)
    with pytest.raises(UnknownProfileError):
        generation_estimate.estimate_generation(cfg, "nobody_here", analyst_session.job_description_text)
    with pytest.raises(ValueError):
        generation_estimate.estimate_generation(cfg, PROFILE_ID, "too short")


# --- estimate_generation -----------------------------------------------------------------


def test_estimate_is_a_priced_range_with_cap_and_freshness(
    cfg, analyst_session, no_provider,
):
    estimate = generation_estimate.estimate_generation(
        cfg, PROFILE_ID, analyst_session.job_description_text,
        company_name=NORDWIND, role_title=ANALYST_ROLE, today=date(2026, 11, 1),
    )
    assert estimate["is_estimate"] is True
    assert 0 < estimate["cost_usd"]["low"] < estimate["cost_usd"]["high"]
    assert estimate["expected_cost_usd"] == estimate["cost_usd"]
    assert estimate["calls"] == {"min": 2, "max": 15}
    assert estimate["tokens"]["cv_prompt"] > estimate["tokens"]["output_typical"]["cv"] / 10
    assert estimate["models"]["cv"] == cfg.model_for("cv")
    assert estimate["priced"]["cv"] is True and estimate["unpriced_models"] == []
    assert estimate["cap"]["configured"] is False
    assert estimate["prices"]["stale"] is False and estimate["prices"]["message"] is None
    assert estimate["cache"]["hit"] is False
    assert estimate["label"].startswith("Estimated $")
    assert json.loads(json.dumps(estimate)) == estimate

    # The low figure is the real pricing of the real prompt sizes.
    from services import pricing

    prepared = service.prepare_generation(
        cfg, PROFILE_ID, cfg.store.load(PROFILE_ID),
        analyst_session.job_description_text.strip(),
        company_name=NORDWIND, role_title=ANALYST_ROLE,
    )
    low = pricing.estimate_cost(
        generation_estimate.approx_tokens(prepared.cv_prompt), 3500,
        cfg.model_for("cv"), cfg.provider_name,
    ) + pricing.estimate_cost(
        generation_estimate.approx_tokens(prepared.cl_prompt), 900,
        cfg.model_for("cover_letter"), cfg.provider_name,
    )
    assert estimate["cost_usd"]["low"] == pytest.approx(low, abs=1e-6)


def test_estimate_flags_a_cap_and_stale_prices(cfg, analyst_session, no_provider):
    capped = cfg.with_overrides(max_cost_usd=0.000001)
    estimate = generation_estimate.estimate_generation(
        capped, PROFILE_ID, analyst_session.job_description_text, today=date(2030, 1, 1),
    )
    assert estimate["cap"] == {
        "configured": True, "usd": 0.000001, "low_exceeds": True, "high_exceeds": True,
        "note": estimate["cap"]["note"],
    }
    assert estimate["prices"]["stale"] is True and estimate["prices"]["age_days"] > 62
    assert any("Re-verify" in note for note in estimate["notes"])


def test_estimate_names_an_unpriced_model(cfg, analyst_session, no_provider):
    routed = cfg.with_overrides(task_models={"layout_retry": "someone/unlisted-model"})
    estimate = generation_estimate.estimate_generation(
        routed, PROFILE_ID, analyst_session.job_description_text,
    )
    assert estimate["priced"]["layout_retry"] is False
    assert estimate["unpriced_models"] == ["someone/unlisted-model"]
    assert any("unlisted-model" in note for note in estimate["notes"])


def test_estimate_is_free_when_the_cache_will_serve(
    cfg, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    _populate(offline_service, stub_renderers, analyst_session, analyst_profile)
    estimate = generation_estimate.estimate_generation(
        cfg, PROFILE_ID, analyst_session.job_description_text,
        company_name=NORDWIND, role_title=ANALYST_ROLE,
    )
    assert estimate["cache"]["hit"] is True
    assert estimate["expected_cost_usd"] == {"low": 0.0, "high": 0.0}
    assert estimate["cost_usd"]["low"] > 0, "the fresh-draft range is still shown"
    assert estimate["calls"] == {"min": 0, "max": 0}
    assert estimate["label"].startswith("Free")


# --- the bridge: plain data, additive -------------------------------------------------------


def test_bridge_exposes_estimate_cache_check_and_event_vocabulary(
    cfg, analyst_session, no_provider,
):
    from services import app_bridge as bridge

    estimate = bridge.estimate_generation(cfg, PROFILE_ID, analyst_session.job_description_text)
    assert estimate["ok"] is True and "cost_usd" in estimate
    check = bridge.would_hit_cache(cfg, PROFILE_ID, analyst_session.job_description_text)
    assert check["ok"] is True and check["hit"] is False
    assert bridge.estimate_generation(cfg, "Bad Id!", "x" * 80)["ok"] is False
    assert bridge.would_hit_cache(cfg, "nobody_here", "x" * 80)["ok"] is False
    assert bridge.generation_event_types() == describe_events()
    assert isinstance(bridge.new_cancel_token(), CancelToken)


def test_bridge_run_with_progress_streams_dicts_and_reports_a_cancel(
    cfg, offline_service, stub_renderers, analyst_session,
):
    from services import app_bridge as bridge

    offline_service(analyst_session.texts())
    stub_renderers([2])
    events = []
    outcome = bridge.run_generation_with_progress(
        cfg, PROFILE_ID, analyst_session.job_description_text, on_event=events.append,
        company=NORDWIND, role=ANALYST_ROLE,
    )
    assert outcome.ok and events[-1]["type"] == "done"
    assert all(isinstance(e, dict) for e in events)
    assert outcome.details["cancelled"] is False

    offline = offline_service(analyst_session.texts())
    stub_renderers([2])
    token = bridge.new_cancel_token()
    events = []

    def cancel_after_first_call(event):
        events.append(event)
        if event["type"] == "spend":
            token.cancel()

    outcome = bridge.run_generation_with_progress(
        cfg, PROFILE_ID, analyst_session.job_description_text,
        on_event=cancel_after_first_call, cancel_token=token,
        company=NORDWIND, role=ANALYST_ROLE, use_cache=False,
    )
    assert offline.call_count == 1
    assert outcome.ok is False and outcome.details["cancelled"] is True
    assert outcome.drafts_saved is True
    assert events[-1]["type"] == "cancelled"
    # The offline double keeps no spend counters, so it honestly reads as unpriced.
    assert outcome.details["spend"]["source"] == "none"
    assert outcome.details["terminal_event"] == events[-1]


def test_bridge_run_with_progress_always_ends_with_a_terminal_event(cfg, no_provider):
    from services import app_bridge as bridge

    events = []
    outcome = bridge.run_generation_with_progress(cfg, PROFILE_ID, "short", on_event=events.append)
    assert outcome.ok is False
    assert len(events) == 1 and events[0]["type"] == "failed"
    assert events[0]["data"]["error"] == outcome.error
