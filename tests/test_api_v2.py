"""WP3: the ``/api/v2`` router. Offline, synthetic profiles, a temporary store, stub providers.

Covers every route, the fail-closed profile id, the paid-call confirmation (refused calls
reach no provider), path safety, the local-only guard, SSE runs with reattach and
cancel, and the 409 conflicts. No test makes a network or paid call.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from api_v2 import errors as api_errors
from api_v2 import routes as api_routes
from api_v2 import runs as api_runs
from services import suggested_claims as claims_service
from support import load_profile, make_blank_pdf
from services import app_bridge as bridge

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "tests" / "fixtures" / "profiles"
PROFILE = "analyst_a"
OTHER = "marketer_b"
JOB = "job1"
SECRET = "sk-or-v1-SYNTHETIC-SECRET-0123456789"
BASE = "http://127.0.0.1:8000"
WRITE = {"X-CV-Tailor": "1"}
CLAIM_TEXT = "Applied inclusion and exclusion criteria to define eligible cohorts from source records."
POSTING = (
    "Nordwind Analytics GmbH is hiring an Analytics Engineer in Berlin to build dbt models, "
    "SQL pipelines and dashboards for marketing attribution. You will own data quality."
)


# --- fixtures ---------------------------------------------------------------------------


def _application(store: Path, profile_id: str, job_id: str) -> Path:
    folder = store / "outputs" / profile_id / job_id
    source = folder / "source"
    source.mkdir(parents=True)
    fixture = "synthetic_analyst" if profile_id == PROFILE else "synthetic_marketer"
    (source / "profile_snapshot.json").write_text(load_profile(fixture).model_dump_json(), encoding="utf-8")
    shutil.copy2(ROOT / "tests/fixtures/content/valid_content.json", source / "content.json")
    (source / "job_description.txt").write_text(POSTING, encoding="utf-8")
    (source / "generation_result.json").write_text(json.dumps({"status": "success"}), encoding="utf-8")
    make_blank_pdf(folder / "Analyst_CV.pdf", 2)
    make_blank_pdf(folder / "Analyst_cover_letter.pdf", 1)
    (folder / "Analyst_cover_letter.docx").write_bytes(b"PK synthetic docx")
    return folder


@pytest.fixture
def store(tmp_path, monkeypatch):
    root = tmp_path / "store"
    for profile_id, fixture in ((PROFILE, "synthetic_analyst"), (OTHER, "synthetic_marketer")):
        folder = root / "profiles" / profile_id
        folder.mkdir(parents=True)
        shutil.copy2(PROFILES / f"{fixture}.yaml", folder / "profile.yaml")
    broken = root / "profiles" / "broken"
    broken.mkdir()
    (broken / "profile.yaml").write_text("identity: [not, a, mapping\n", encoding="utf-8")

    folder = _application(root, PROFILE, JOB)
    kept, _ = claims_service.validate_suggestions([
        {"requirement": "Cohort definition", "proposed_text": CLAIM_TEXT, "rationale": "Plausible.",
         "attach_to": {"type": "experience_project", "company": "Northwind Analytics GmbH",
                       "project": "Attribution Rebuild"}},
        {"requirement": "Cohorts", "proposed_text": "Cohort definition", "rationale": "Plausible.",
         "attach_to": {"type": "skill", "category": "core_analytics"}},
    ], load_profile("synthetic_analyst"))
    claims_service.save_suggestions(folder / "source", kept, [])
    # Files the artifact routes must refuse.
    (folder / "Analyst_CV.sync-conflict-20261129-ABCDEF.pdf").write_bytes(b"%PDF-1.4 conflict")
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"%PDF-1.4 outside the application")
    os.symlink(outside, folder / "escape.pdf")
    os.symlink(folder / "Analyst_CV.pdf", folder / "alias.pdf")
    _application(root, OTHER, "job2")

    monkeypatch.setenv("CVTAILOR_STORE", str(root))
    monkeypatch.setenv("CVTAILOR_PROFILE_ID", PROFILE)  # configured, and must never be used as a fallback
    monkeypatch.setenv("CVTAILOR_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    return root


@pytest.fixture(autouse=True)
def fresh_runs(monkeypatch):
    monkeypatch.setattr(api_runs, "registry", api_runs.RunRegistry())
    monkeypatch.setattr(api_runs, "KEEPALIVE_SECONDS", 0.05)
    with api_routes._PREVIEWS_LOCK:
        api_routes._PREVIEWS.clear()


@pytest.fixture
def no_provider(monkeypatch):
    """Fail the test if anything constructs a provider or the LLM service."""
    from services import llm_service, provider
    from services import tailor_service

    calls = []

    def refuse(*args, **kwargs):
        calls.append(args)
        raise AssertionError("a provider was constructed")

    monkeypatch.setattr(provider, "build_provider", refuse)
    monkeypatch.setattr(llm_service, "build_provider", refuse)
    monkeypatch.setattr(tailor_service, "LLMService", refuse)
    return calls


@pytest.fixture
def client(store):
    with TestClient(main.app, base_url=BASE) as test_client:
        yield test_client


def app_url(path="", profile=PROFILE, job=JOB):
    return f"/api/v2/profiles/{profile}/applications/{job}{path}"


def code(response):
    return response.json()["detail"]["code"]


def parse_sse(text):
    events = []
    for block in text.split("\n\n"):
        fields = {}
        for line in block.splitlines():
            if line.startswith(":") or ":" not in line:
                continue
            key, _, value = line.partition(":")
            fields[key] = value.lstrip(" ")
        if "data" in fields:
            events.append({"id": int(fields["id"]), "event": fields["event"], "data": json.loads(fields["data"])})
    return events


# --- route inventory ----------------------------------------------------------------------

COVERED = {
    ("GET", "/api/v2/setup"),
    ("GET", "/api/v2/profiles"),
    ("GET", "/api/v2/profiles/{profile_id}"),
    ("GET", "/api/v2/profiles/{profile_id}/document"),
    ("GET", "/api/v2/preferences/gui-profile"),
    ("PUT", "/api/v2/preferences/gui-profile"),
    ("GET", "/api/v2/models"),
    ("GET", "/api/v2/generation/events"),
    ("POST", "/api/v2/profiles/{profile_id}/estimate"),
    ("POST", "/api/v2/profiles/{profile_id}/cache-check"),
    ("POST", "/api/v2/profiles/{profile_id}/runs"),
    ("GET", "/api/v2/profiles/{profile_id}/runs"),
    ("GET", "/api/v2/profiles/{profile_id}/runs/{run_id}"),
    ("GET", "/api/v2/profiles/{profile_id}/runs/{run_id}/events"),
    ("POST", "/api/v2/profiles/{profile_id}/runs/{run_id}/cancel"),
    ("GET", "/api/v2/profiles/{profile_id}/applications"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/artifacts"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/artifacts/{name}"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/posting"),
    ("PUT", "/api/v2/profiles/{profile_id}/applications/{job_id}/posting/provenance"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/upload-cv"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/word-layout"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/claims"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/claims/plan"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/claims/accept"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/claims/reject"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/claims/{number}/draft"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/claims/{number}/cv-options"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/claims/{number}/cv-revisions"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/claim-revisions"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/claim-revisions/{revision}/artifacts/{label}"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/render/source-id"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/render/revisions"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/render/revisions"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/revisions"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/revisions/open-folder"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/revisions/{version}/restore"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/revisions/{revision}/content"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/render/revisions/{revision}/artifacts/{name}"),
    ("POST", "/api/v2/diff"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/layout-preview"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/layout-preview/{preview_id}/pdf"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/layout-preview/{preview_id}/save"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/answers"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/answers/draft"),
    ("PUT", "/api/v2/profiles/{profile_id}/applications/{job_id}/answers"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/answers/estimate"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/draft-cv"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/draft-cv/estimate"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/cover-letter"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/cover-letter/estimate"),
    ("POST", "/api/v2/answers/split-questions"),
    ("POST", "/api/v2/answers/public-source"),
    ("POST", "/api/v2/profiles/{profile_id}/edits/plan"),
    ("POST", "/api/v2/profiles/{profile_id}/edits/apply"),
    ("GET", "/api/v2/profiles/{profile_id}/sidecars"),
    # WP10: api_v2/routes_profile.py (tests in test_api_v2_profile.py)
    ("GET", "/api/v2/profiles/{profile_id}/sections"),
    ("GET", "/api/v2/settings"),
    ("POST", "/api/v2/settings/verify-key"),
    ("GET", "/api/v2/setup/checks"),
    ("GET", "/api/v2/job-sources"),
    ("POST", "/api/v2/profiles/{profile_id}/job-search"),
    # WP7 (routes_workspace.py; tested in test_api_v2_workspace.py)
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/claims/{number}/undo"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/claims/{number}/restore"),
    ("GET", "/api/v2/profiles/{profile_id}/applications/{job_id}/render/limits"),
    # WP6: New application helpers (routes_newapp.py, tested in test_api_newapp.py)
    ("POST", "/api/v2/profiles/{profile_id}/new/parse"),
    ("GET", "/api/v2/profiles/{profile_id}/new/options"),
    ("GET", "/api/v2/profiles/{profile_id}/new/work-rule"),
    ("POST", "/api/v2/profiles/{profile_id}/new/estimate"),
    ("GET", "/api/v2/profiles/{profile_id}/spend"),
    # WP8 (tested in tests/test_api_v2_library.py)
    ("GET", "/api/v2/profiles/{profile_id}/library/health"),
    ("GET", "/api/v2/profiles/{profile_id}/devices"),  # S5: heartbeat notices (test_change_detection.py)
    ("GET", "/api/v2/profiles/{profile_id}/desk"),
    ("PUT", "/api/v2/profiles/{profile_id}/applications/{job_id}/stage"),
    # WP11: Jobs (routes_jobs.py, tested in test_api_v2_jobs.py)
    ("GET", "/api/v2/profiles/{profile_id}/jobs/defaults"),
    ("POST", "/api/v2/profiles/{profile_id}/jobs/search"),
    ("GET", "/api/v2/jobs/sources"),
    # S2 (F4): sync conflicts (routes_conflicts.py, tested in test_api_v2_conflicts.py)
    ("GET", "/api/v2/profiles/{profile_id}/conflicts"),
    ("POST", "/api/v2/profiles/{profile_id}/conflicts/resolve"),
    ("POST", "/api/v2/profiles/{profile_id}/applications/{job_id}/conflicts/resolve"),
}


def test_every_v2_route_is_in_the_covered_inventory():
    routes = {
        (method, route.path)
        for route in main.app.routes
        if getattr(route, "path", "").startswith("/api/v2")
        for method in route.methods - {"HEAD"}
    }
    assert routes == COVERED


def test_every_candidate_route_takes_profile_id_from_the_path():
    for method, path in COVERED:
        if "{job_id}" in path or "/runs" in path or path.endswith(("/estimate", "/cache-check", "/edits/plan",
                                                                   "/edits/apply", "/sidecars", "/job-search",
                                                                   "/document", "/jobs/defaults", "/jobs/search")):
            assert path.startswith("/api/v2/profiles/{profile_id}/"), path


def test_generated_typescript_is_current():
    import importlib.util

    spec = importlib.util.spec_from_file_location("generate_api_types", ROOT / "scripts" / "generate_api_types.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--check"]) == 0, "Run: python scripts/generate_api_types.py"


# --- local-only guard ----------------------------------------------------------------------


def test_a_foreign_host_header_is_refused(store):
    with TestClient(main.app, base_url="http://testserver") as other:
        response = other.get("/api/v2/profiles")
    assert response.status_code == 403 and code(response) == "forbidden_host"


@pytest.mark.parametrize("host", ["evil.example", "127.0.0.1.evil.example", "localhost.evil.example:8000",
                                  "user@127.0.0.1", "[::1", "127.0.0.1:80:80", ""])
def test_dns_rebinding_hosts_are_refused(client, host):
    response = client.get("/api/v2/profiles", headers={"Host": host})
    assert response.status_code in (400, 403)
    if response.status_code == 403:
        assert code(response) == "forbidden_host"


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "LOCALHOST"])
def test_loopback_hosts_are_accepted(client, host):
    assert client.get("/api/v2/profiles", headers={"Host": host}).status_code == 200


def test_cross_origin_requests_are_refused_and_same_origin_accepted(client):
    evil = client.get("/api/v2/profiles", headers={"Origin": "http://evil.example"})
    assert evil.status_code == 403 and code(evil) == "cross_origin"
    other_port = client.get("/api/v2/profiles", headers={"Origin": "http://127.0.0.1:8501"})
    assert other_port.status_code == 403
    site = client.get("/api/v2/profiles", headers={"Sec-Fetch-Site": "cross-site"})
    assert site.status_code == 403
    same_site = client.get("/api/v2/profiles", headers={"Sec-Fetch-Site": "same-site"})
    assert same_site.status_code == 403
    same = client.get("/api/v2/profiles", headers={"Origin": BASE, "Sec-Fetch-Site": "same-origin"})
    assert same.status_code == 200


def test_writes_need_the_client_header(client):
    body = {"before": "a b", "after": "a c"}
    refused = client.post("/api/v2/diff", json=body)
    assert refused.status_code == 403 and code(refused) == "missing_client_header"
    assert client.post("/api/v2/diff", json=body, headers={"X-CV-Tailor": "yes"}).status_code == 403
    assert client.post("/api/v2/diff", json=body, headers=WRITE).status_code == 200


def test_no_cors_headers_are_ever_sent(client):
    for response in (
        client.get("/api/v2/profiles", headers={"Origin": "http://evil.example"}),
        client.options("/api/v2/diff", headers={"Origin": "http://evil.example",
                                                "Access-Control-Request-Method": "POST"}),
        client.get("/api/v2/profiles", headers={"Origin": BASE}),
    ):
        assert not any(name.lower().startswith("access-control-") for name in response.headers)


def test_legacy_routes_are_unaffected_by_the_guard(store):
    with TestClient(main.app) as legacy:
        assert legacy.get("/health").json() == {"status": "ok"}


# --- setup, profiles, preferences ----------------------------------------------------------


def test_setup_reports_presence_and_never_the_key(client):
    response = client.get("/api/v2/setup")
    assert response.status_code == 200
    data = response.json()
    assert data["preflight"]["key_configured"] is True
    assert data["configuration"]["usable_profiles"] == 2
    assert {c["check"] for c in data["checks"]} >= {"python", "api key"}
    assert SECRET not in response.text and "SYNTHETIC-SECRET" not in response.text


def test_profiles_list_includes_unusable_profiles_with_the_reason(client):
    rows = {row["id"]: row for row in client.get("/api/v2/profiles").json()}
    assert set(rows) == {PROFILE, OTHER, "broken"}
    assert rows[PROFILE]["usable"] is True and rows[PROFILE]["name"]
    assert rows["broken"]["usable"] is False and rows["broken"]["unusable_reason"]


def test_profile_summary_and_document(client):
    summary = client.get(f"/api/v2/profiles/{PROFILE}").json()
    assert summary["id"] == PROFILE and summary["roles"] >= 1
    document = client.get(f"/api/v2/profiles/{PROFILE}/document").json()
    assert document["identity"]["full_name"] == summary["name"]


@pytest.mark.parametrize("bad", ["Analyst_A", "bad!id", "%20", "-leading", "a%2Fb"])
def test_malformed_profile_ids_fail_closed(client, bad):
    response = client.get(f"/api/v2/profiles/{bad}/applications")
    assert response.status_code in (400, 404)
    assert "detail" in response.json()
    # Never the configured fallback (CVTAILOR_PROFILE_ID=analyst_a).
    assert JOB not in response.text


def test_unknown_and_blank_profiles_are_refused_with_a_safe_message(client, store):
    unknown = client.get("/api/v2/profiles/nobody/applications")
    assert unknown.status_code == 404 and code(unknown) == "unknown_profile"
    assert str(store) not in unknown.text  # no store path in the message
    blank = client.get("/api/v2/profiles/%20/applications")
    assert blank.status_code == 400 and code(blank) == "invalid_profile"


def test_one_candidate_cannot_reach_another_candidates_application(client):
    assert client.get(app_url("", profile=OTHER)).status_code == 404
    assert client.get(app_url("/artifacts/Analyst_CV.pdf", profile=OTHER)).status_code == 404
    assert client.get(app_url("", profile=OTHER, job="job2")).status_code == 200


def test_gui_preference_round_trip_and_unknown_id(client, store):
    assert client.get("/api/v2/preferences/gui-profile").json() == {"profile_id": None}  # two usable: choose
    saved = client.put("/api/v2/preferences/gui-profile", json={"profile_id": OTHER}, headers=WRITE)
    assert saved.json() == {"saved": True, "warning": None}
    assert client.get("/api/v2/preferences/gui-profile").json() == {"profile_id": OTHER}
    assert json.loads((store / "preferences" / "gui.json").read_text(encoding="utf-8")) == {"last_profile_id": OTHER}
    unknown = client.put("/api/v2/preferences/gui-profile", json={"profile_id": "nobody"}, headers=WRITE)
    assert unknown.status_code == 404
    bad = client.put("/api/v2/preferences/gui-profile", json={"profile_id": "../x"}, headers=WRITE)
    assert bad.status_code == 400


def test_models_and_event_vocabulary(client):
    models = client.get("/api/v2/models").json()
    assert models["provider"] == "openrouter" and models["models"]
    assert {"id", "label", "tier"} <= set(models["models"][0])
    vocabulary = client.get("/api/v2/generation/events").json()
    assert set(vocabulary["terminal_types"]) == {"done", "failed", "cancelled"}


# --- estimate and cache --------------------------------------------------------------------


def test_estimate_and_cache_check_are_free(client, no_provider):
    body = {"job_description": POSTING, "company": "Nordwind", "role": "Analytics Engineer"}
    estimate = client.post(f"/api/v2/profiles/{PROFILE}/estimate", json=body, headers=WRITE)
    assert estimate.status_code == 200, estimate.text
    data = estimate.json()
    assert data["is_estimate"] is True and data["cost_usd"]["high"] >= data["cost_usd"]["low"]
    cache = client.post(f"/api/v2/profiles/{PROFILE}/cache-check", json=body, headers=WRITE)
    assert cache.status_code == 200 and cache.json()["hit"] is False
    short = client.post(f"/api/v2/profiles/{PROFILE}/estimate", json={"job_description": "too short"}, headers=WRITE)
    assert short.status_code == 400 and code(short) == "invalid_request"
    assert no_provider == []


# --- paid confirmation ----------------------------------------------------------------------


@pytest.mark.parametrize("confirm", [None, False, "true", 1, "yes"])
def test_generation_without_explicit_confirmation_is_refused_and_calls_nothing(
    client, store, no_provider, monkeypatch, confirm,
):
    called = []
    monkeypatch.setattr(bridge, "run_generation_with_progress", lambda *a, **k: called.append(a))
    body = {"job_description": POSTING}
    if confirm is not None:
        body["confirm_paid"] = confirm
    response = client.post(f"/api/v2/profiles/{PROFILE}/runs", json=body, headers=WRITE)
    assert response.status_code in (422, 428)
    if response.status_code == 428:
        assert code(response) == "confirm_paid_required"
    assert called == [] and no_provider == []
    assert api_runs.registry.for_profile(PROFILE) == []
    assert sorted(p.name for p in (store / "outputs" / PROFILE).iterdir()) == [JOB]


def test_claim_draft_needs_confirmation(client, no_provider, monkeypatch):
    called = []
    monkeypatch.setattr(bridge, "draft_claim", lambda *a, **k: called.append(a))
    refused = client.post(app_url("/claims/1/draft"), json={"notes": "n"}, headers=WRITE)
    assert refused.status_code == 428 and called == [] and no_provider == []

    from services.claim_drafting import ClaimDraft

    monkeypatch.setattr(bridge, "draft_claim",
                        lambda *a, **k: ClaimDraft("Defined cohorts.", "Defined cohorts.", 0.001, True))
    allowed = client.post(app_url("/claims/1/draft"), json={"notes": "n", "confirm_paid": True}, headers=WRITE)
    assert allowed.status_code == 200
    assert allowed.json() == {"profile_entry": "Defined cohorts.", "cv_bullet": "Defined cohorts.",
                              "cost_usd": 0.001, "cost_estimated": True}


def test_answers_draft_needs_confirmation_then_uses_the_stub_provider(client, no_provider, monkeypatch):
    question = {"id": "q1", "text": "Why us?"}
    refused = client.post(app_url("/answers/draft"), json={"questions": [question]}, headers=WRITE)
    assert refused.status_code == 428 and no_provider == []

    from services import provider as provider_module

    class Stub(provider_module.Provider):
        name = "openrouter"

        def generate(self, prompt, *, schema=None, max_tokens=None, model=None):
            return provider_module.ProviderResponse(
                json.dumps({"answers": [{"question_id": "q1", "text": "Drafted.",
                                         "evidence_ids": ["posting"], "missing_facts": []}]}),
                10, 5, reported_cost_usd=0.001, reported_model="stub")

    monkeypatch.setattr(provider_module, "build_provider", lambda cfg: Stub())
    allowed = client.post(app_url("/answers/draft"), json={"questions": [question], "confirm_paid": True},
                          headers=WRITE)
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["drafts"][0]["question_id"] == "q1"


def test_a_provider_failure_while_drafting_is_a_safe_502(client, monkeypatch):
    from services import provider as provider_module

    def fail(cfg):
        raise provider_module.ProviderError("upstream unavailable")

    monkeypatch.setattr(provider_module, "build_provider", fail)
    response = client.post(app_url("/answers/draft"),
                           json={"questions": [{"id": "q1", "text": "Why?"}], "confirm_paid": True}, headers=WRITE)
    assert response.status_code == 502 and code(response) == "draft_failed"
    assert "Traceback" not in response.text


# --- runs: SSE, reattach, cancel, conflicts ------------------------------------------------


class FakeRun:
    """Stands in for ``bridge.run_generation_with_progress``: emits WP1-shaped events."""

    def __init__(self, crash=False):
        self.gate = threading.Event()
        self.calls = []
        self.crash = crash

    def event(self, seq, kind, stage=None, data=None):
        return {"type": kind, "seq": seq, "at": "2026-11-29T00:00:00.000+00:00", "stage": stage,
                "label": stage or kind, "attempt": None, "max_attempts": None,
                "spend": {"usd": 0.0, "calls": 0}, "data": data or {}}

    def __call__(self, config, profile_id, job_description, *, on_event, cancel_token, **options):
        self.calls.append((profile_id, options))
        on_event(self.event(1, "stage", "reading_posting"))
        on_event(self.event(2, "stage", "drafting_cv"))
        if self.crash:
            raise RuntimeError("secret internal detail /private/path")
        while not self.gate.wait(0.01):
            if cancel_token.cancelled:
                on_event(self.event(3, "cancelled", "drafting_cv", {"job_id": None, "drafts_saved": False}))
                return bridge.GenerationOutcome(ok=False, error="Cancelled.",
                                                details={"cancelled": True, "spend": {"usd": 0.0}})
        on_event(self.event(3, "done", None, {"job_id": "new-job"}))
        return bridge.GenerationOutcome(ok=True, job_id="new-job", summary=["Done."],
                                        details={"spend": {"usd": 0.01}})


def start(client, profile=PROFILE, **extra):
    return client.post(f"/api/v2/profiles/{profile}/runs",
                       json={"job_description": POSTING, "confirm_paid": True, **extra}, headers=WRITE)


def wait_finished(profile, run_id):
    run = api_runs.registry.get(profile, run_id)
    assert run.done.wait(5), "run did not finish"
    return run


def test_a_run_streams_live_events_and_a_reload_reattaches(client, monkeypatch, no_provider):
    fake = FakeRun()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    started = start(client, company="Nordwind", balance_cv_pages=True)
    assert started.status_code == 202, started.text
    run_id = started.json()["run_id"]
    events_url = started.json()["events_url"]
    assert fake.calls[0][1]["company"] == "Nordwind" and fake.calls[0][1]["balance_cv_pages"] is True

    # The stream is opened while the run is still waiting; release it shortly after.
    threading.Timer(0.3, fake.gate.set).start()
    live = client.get(events_url)
    assert live.status_code == 200 and live.headers["content-type"].startswith("text/event-stream")
    assert ": keep-alive" in live.text
    events = parse_sse(live.text)
    assert [e["id"] for e in events] == [1, 2, 3]
    assert [e["event"] for e in events] == ["stage", "stage", "done"]

    # A reloaded page reattaches with Last-Event-ID (EventSource) or ?after= and gets only what it missed.
    again = parse_sse(client.get(events_url, headers={"Last-Event-ID": "1"}).text)
    assert [e["id"] for e in again] == [2, 3]
    assert [e["id"] for e in parse_sse(client.get(events_url + "?after=2").text)] == [3]
    assert client.get(events_url + "?after=3").status_code == 204

    status = client.get(f"/api/v2/profiles/{PROFILE}/runs/{run_id}").json()
    assert status["state"] == "finished" and status["outcome"]["ok"] is True
    assert status["outcome"]["job_id"] == "new-job" and len(status["events"]) == 3
    listed = client.get(f"/api/v2/profiles/{PROFILE}/runs").json()
    assert [r["run_id"] for r in listed] == [run_id]


def test_one_active_run_per_profile(client, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    first = start(client).json()["run_id"]
    second = start(client)
    assert second.status_code == 409 and code(second) == "run_active"
    other = start(client, profile=OTHER)
    assert other.status_code == 202  # another candidate is independent
    fake.gate.set()
    wait_finished(PROFILE, first)
    wait_finished(OTHER, other.json()["run_id"])
    third = start(client)
    assert third.status_code == 202
    wait_finished(PROFILE, third.json()["run_id"])


def test_cancel_stops_the_run_and_the_stream_ends_cancelled(client, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    run_id = start(client).json()["run_id"]
    cancelled = client.post(f"/api/v2/profiles/{PROFILE}/runs/{run_id}/cancel", headers=WRITE)
    assert cancelled.status_code == 200
    assert cancelled.json()["cancel_requested"] is True and "billed" in cancelled.json()["note"]
    run = wait_finished(PROFILE, run_id)
    events = parse_sse(client.get(f"/api/v2/profiles/{PROFILE}/runs/{run_id}/events").text)
    assert events[-1]["event"] == "cancelled"
    assert run.outcome["cancelled"] is True and run.outcome["error_code"] == "cancelled"
    # Cancel without the client header is refused like any write.
    assert client.post(f"/api/v2/profiles/{PROFILE}/runs/{run_id}/cancel").status_code == 403


def test_runs_are_scoped_to_their_profile(client, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    run_id = start(client).json()["run_id"]
    for path in ("", "/events"):
        assert client.get(f"/api/v2/profiles/{OTHER}/runs/{run_id}{path}").status_code == 404
    assert client.post(f"/api/v2/profiles/{OTHER}/runs/{run_id}/cancel", headers=WRITE).status_code == 404
    assert client.get(f"/api/v2/profiles/{PROFILE}/runs/not-a-run").status_code == 404
    fake.gate.set()
    wait_finished(PROFILE, run_id)


def test_a_disconnected_client_does_not_affect_the_run(client, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    run_id = start(client).json()["run_id"]
    run = api_runs.registry.get(PROFILE, run_id)
    stream = api_runs.event_stream(run, 0, keepalive=0.01)
    assert next(stream).startswith("retry:")
    assert "id: 1" in next(stream)
    stream.close()  # what Starlette does when the browser goes away
    fake.gate.set()
    wait_finished(PROFILE, run_id)
    assert run.outcome["ok"] is True and run.log.since(0)[-1]["type"] == "done"


def test_a_crashing_run_ends_with_a_safe_failed_event(client, monkeypatch):
    monkeypatch.setattr(bridge, "run_generation_with_progress", FakeRun(crash=True))
    run_id = start(client).json()["run_id"]
    wait_finished(PROFILE, run_id)
    response = client.get(f"/api/v2/profiles/{PROFILE}/runs/{run_id}/events")
    events = parse_sse(response.text)
    assert events[-1]["event"] == "failed" and events[-1]["id"] == 3
    assert "secret internal detail" not in response.text and "/private/path" not in response.text
    status = client.get(f"/api/v2/profiles/{PROFILE}/runs/{run_id}").json()
    assert status["outcome"]["error_code"] == "internal_error"


def test_an_unknown_model_is_refused_before_a_run_starts(client, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    response = start(client, model="not/a-curated-model")
    assert response.status_code == 400 and fake.calls == []


def test_a_real_offline_run_through_the_pipeline(
    isolated_service, offline_service, stub_renderers, analyst_session, monkeypatch,
):
    """Router -> bridge -> pipeline with the recorded offline provider and stub renderers."""
    offline_service(analyst_session.texts())
    stub_renderers([2])
    monkeypatch.setenv("CVTAILOR_PROFILE_ID", PROFILE)
    with TestClient(main.app, base_url=BASE) as local:
        response = local.post(f"/api/v2/profiles/{PROFILE}/runs", headers=WRITE, json={
            "job_description": analyst_session.job_description_text, "company": "Nordwind Analytics GmbH",
            "role": "Analytical Engineer", "confirm_paid": True,
        })
        assert response.status_code == 202, response.text
        run = wait_finished(PROFILE, response.json()["run_id"])
        events = parse_sse(local.get(response.json()["events_url"]).text)
        assert events[-1]["event"] == "done", events[-1]
        assert [e["id"] for e in events] == list(range(1, len(events) + 1))
        job_id = run.outcome["job_id"]
        assert job_id and any(r["job_id"] == job_id for r in local.get(f"/api/v2/profiles/{PROFILE}/applications").json())


# --- applications and artifacts -------------------------------------------------------------


def test_application_list_and_detail(client):
    rows = client.get(f"/api/v2/profiles/{PROFILE}/applications").json()
    assert [r["job_id"] for r in rows] == [JOB]
    assert rows[0]["status"] == "Generated" and rows[0]["has_content"] is True
    detail = client.get(app_url()).json()
    assert detail["job_id"] == JOB and "path" not in detail
    assert detail["comparison_available"] is True
    assert all("path" not in a for a in detail["artifacts"])
    assert client.get(app_url(job="missing")).status_code == 404


def test_artifact_list_excludes_symlinks_and_sync_conflicts(client):
    names = {a["name"]: a for a in client.get(app_url("/artifacts")).json()}
    assert set(names) == {"Analyst_CV.pdf", "Analyst_cover_letter.pdf", "Analyst_cover_letter.docx"}
    assert names["Analyst_CV.pdf"]["label"] == "CV · PDF"


def test_artifact_download_is_whitelisted(client, store):
    pdf = client.get(app_url("/artifacts/Analyst_CV.pdf"))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.headers["content-disposition"].startswith("attachment")
    assert pdf.headers["x-content-type-options"] == "nosniff"
    inline = client.get(app_url("/artifacts/Analyst_CV.pdf?inline=true"))
    assert inline.headers["content-disposition"].startswith("inline")
    docx = client.get(app_url("/artifacts/Analyst_cover_letter.docx?inline=true"))
    assert docx.headers["content-disposition"].startswith("attachment")  # only PDFs render inline


@pytest.mark.parametrize("name", [
    "escape.pdf", "alias.pdf", "Analyst_CV.sync-conflict-20261129-ABCDEF.pdf", "secret.pdf",
    "..%2F..%2F..%2Fprofiles%2Fanalyst_a%2Fprofile.yaml", "%2E%2E", ".hidden.pdf",
    "..%5C..%5Cprofile.yaml", "source%2Fcontent.json", "Analyst_CV.pdf%00.txt",
])
def test_artifact_path_traversal_symlinks_and_conflicts_are_refused(client, name):
    response = client.get(app_url(f"/artifacts/{name}"))
    assert response.status_code in (400, 404), name
    assert b"outside the application" not in response.content
    assert b"identity" not in response.content


@pytest.mark.parametrize("job", ["%2E%2E", "..%2Fjob2", "job1%2F..%2F..", "linked"])
def test_job_id_traversal_is_refused(client, store, job):
    os.symlink(store / "outputs" / OTHER / "job2", store / "outputs" / PROFILE / "linked")
    response = client.get(f"/api/v2/profiles/{PROFILE}/applications/{job}")
    assert response.status_code in (400, 404), job


def test_posting_and_provenance(client, store):
    assert POSTING in client.get(app_url("/posting")).json()["text"]
    body = {"url": "https://example.com/job", "source": "example", "posted_at": None, "transferred_at": None}
    assert client.put(app_url("/posting/provenance"), json=body, headers=WRITE).status_code == 200
    saved = json.loads((store / "outputs" / PROFILE / JOB / "source" / "posting_provenance.json").read_text(encoding="utf-8"))
    assert saved["url"] == "https://example.com/job"


def test_upload_cv_export_returns_file_names_only(client, store):
    response = client.post(app_url("/upload-cv"), headers=WRITE)
    assert response.status_code == 200, response.text
    files = response.json()["files"]
    assert files and all("/" not in name for name in files)
    assert all((store / "outputs" / PROFILE / JOB / name).is_file() for name in files)


def test_word_layout_check(client, monkeypatch):
    monkeypatch.setattr(bridge, "check_word_layout",
                        lambda config, pid, job: {"Analyst_cover_letter.docx": {"status": "unavailable"}})
    response = client.post(app_url("/word-layout"), headers=WRITE)
    assert response.json() == {"reports": {"Analyst_cover_letter.docx": {"status": "unavailable"}}}


# --- suggested claims ------------------------------------------------------------------------


def test_claims_list_plan_accept_reject(client, store):
    listed = client.get(app_url("/claims")).json()
    assert [c["number"] for c in listed] == [1, 2]
    assert listed[0]["cv_text_limit"] > listed[1]["cv_text_limit"]  # limits come from the bridge
    assert listed[0]["target_label"]
    profile_before = (store / "profiles" / PROFILE / "profile.yaml").read_text(encoding="utf-8")

    plan = client.post(app_url("/claims/plan"), json={"numbers": [1]}, headers=WRITE).json()
    assert plan["dry_run"] is True and plan["accepted"] == [1]
    assert (store / "profiles" / PROFILE / "profile.yaml").read_text(encoding="utf-8") == profile_before

    accepted = client.post(app_url("/claims/accept"), json={"numbers": [1]}, headers=WRITE)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["accepted"] == [1] and "/" not in (accepted.json()["backup"] or "")
    assert CLAIM_TEXT in (store / "profiles" / PROFILE / "profile.yaml").read_text(encoding="utf-8")

    rejected = client.post(app_url("/claims/reject"), json={"numbers": [2]}, headers=WRITE).json()
    assert rejected == {"rejected": [2]}
    statuses = [c["status"] for c in client.get(app_url("/claims")).json()]
    assert statuses == ["accepted", "rejected"]


def test_claim_cv_options_and_revision_conflict(client, monkeypatch):
    client.post(app_url("/claims/accept"), json={"numbers": [1]}, headers=WRITE)
    options = client.get(app_url("/claims/1/cv-options"))
    assert options.status_code == 200, options.text
    source_id = options.json()["source_id"]
    stale = client.post(app_url("/claims/1/cv-revisions"),
                        json={"wording": CLAIM_TEXT, "replace_at": None, "source_id": "0" * 64}, headers=WRITE)
    assert stale.status_code == 409 and code(stale) == "stale_source"

    monkeypatch.setattr(bridge, "save_claim_cv_revision", lambda *a: "1764374400000000000-0123456789")
    saved = client.post(app_url("/claims/1/cv-revisions"),
                        json={"wording": CLAIM_TEXT, "replace_at": None, "source_id": source_id}, headers=WRITE)
    assert saved.status_code == 201 and saved.json() == {"revision": "1764374400000000000-0123456789"}


def test_claim_cv_options_before_acceptance_is_a_400(client):
    response = client.get(app_url("/claims/1/cv-options"))
    assert response.status_code == 400 and "profile" in response.json()["detail"]["message"]


def test_claim_revisions_and_their_artifacts(client, store):
    revision = "1764374400000000000-0123456789"
    folder = store / "outputs" / PROFILE / JOB / "source" / "cv_revisions" / revision
    folder.mkdir(parents=True)
    (folder / "revision.json").write_text(json.dumps({"id": revision, "claim": 1, "pages": 2}), encoding="utf-8")
    make_blank_pdf(folder / "cv.pdf", 2)
    listed = client.get(app_url("/claim-revisions")).json()
    assert listed["formats"] == ["PDF", "Word", "Text"] and listed["revisions"][0]["id"] == revision
    pdf = client.get(app_url(f"/claim-revisions/{revision}/artifacts/PDF"))
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get(app_url(f"/claim-revisions/{revision}/artifacts/Bogus")).status_code == 400
    assert client.get(app_url("/claim-revisions/..%2F..%2Fx/artifacts/PDF")).status_code in (400, 404)
    assert client.get(app_url("/claim-revisions/123/artifacts/PDF")).status_code == 400


# --- render ---------------------------------------------------------------------------------


def test_render_source_id_conflict_and_validation(client, monkeypatch):
    source_id = client.get(app_url("/render/source-id")).json()["source_id"]
    stale = client.post(app_url("/render/revisions"), json={"expected_source_id": "0" * 64}, headers=WRITE)
    assert stale.status_code == 409 and code(stale) == "stale_source"
    bad = client.post(app_url("/render/revisions"), json={"edits": {"bogus": {}}}, headers=WRITE)
    assert bad.status_code == 400 and "bogus" in bad.json()["detail"]["message"]
    assert client.get(app_url("/render/source-id?base_revision=nope")).status_code == 400

    record = {"id": "1764374400000000000-0123456789", "source_id": "b" * 64, "base_source_id": source_id,
              "base_revision": None, "layout_preset": "compact", "cv_pages": 2, "cover_letter_pages": 1,
              "cover_letter_words": 300, "warnings": [], "artifacts": ["cv.pdf"]}
    seen = {}

    def fake_render(config, pid, job, **kwargs):
        seen.update(kwargs)
        return record

    monkeypatch.setattr(bridge, "render_revision", fake_render)
    made = client.post(app_url("/render/revisions"), headers=WRITE,
                       json={"edits": {"role_title": "Engineer"}, "layout_preset": "compact",
                             "expected_source_id": source_id})
    assert made.status_code == 201 and made.json()["id"] == record["id"]
    assert seen["layout_preset"] == "compact" and seen["edits"] == {"role_title": "Engineer"}


def test_render_validation_failures_are_422_with_every_message(client, monkeypatch):
    from services.application_render import RenderValidationError

    def fail(*a, **k):
        raise RenderValidationError(["CV is too long.", "Letter has 280 words."])

    monkeypatch.setattr(bridge, "render_revision", fail)
    response = client.post(app_url("/render/revisions"), json={}, headers=WRITE)
    assert response.status_code == 422 and code(response) == "render_invalid"
    assert [p["message"] for p in response.json()["detail"]["problems"]] == ["CV is too long.", "Letter has 280 words."]


def test_render_revisions_list_and_artifact(client, store):
    revision = "1764374400000000000-abcdef0123"
    folder = store / "outputs" / PROFILE / JOB / "source" / "render_revisions" / revision
    folder.mkdir(parents=True)
    (folder / "revision.json").write_text(json.dumps({"id": revision, "source_id": "c" * 64, "artifacts": ["cv.pdf"]}), encoding="utf-8")
    make_blank_pdf(folder / "cv.pdf", 2)
    (folder / "unlisted.pdf").write_bytes(b"%PDF-1.4")
    assert client.get(app_url("/render/revisions")).json()["revisions"][0]["id"] == revision
    ok = client.get(app_url(f"/render/revisions/{revision}/artifacts/cv.pdf"))
    assert ok.status_code == 200 and ok.content.startswith(b"%PDF")
    assert client.get(app_url(f"/render/revisions/{revision}/artifacts/unlisted.pdf")).status_code == 400
    assert client.get(app_url(f"/render/revisions/{revision}/artifacts/..%2Fcontent.json")).status_code in (400, 404)


def test_revision_timeline_and_content_cover_both_kinds_and_fill_the_revisions_folder(client, store):
    folder = store / "outputs" / PROFILE / JOB
    claim, render = "1764374400000000000-0123456789", "1764374500000000000-abcdef0123"
    for kind, revision, record in (("cv_revisions", claim, {"claim": 1, "pages": 2}),
                                   ("render_revisions", render, {"source_id": "c" * 64, "artifacts": ["cv.pdf"]})):
        root = folder / "source" / kind / revision
        (root / "source").mkdir(parents=True)
        (root / "revision.json").write_text(json.dumps({"id": revision, **record}), encoding="utf-8")
        make_blank_pdf(root / "cv.pdf", 2)
        (root / "source" / "content.json").write_text(json.dumps({"cv": {"title": kind}}), encoding="utf-8")
        (root / "source" / "profile_snapshot.json").write_text("{}", encoding="utf-8")
    listed = client.get(app_url("/revisions")).json()
    assert listed["folder"] == "Revisions"
    assert [(r["number"], r["kind"], r["label"], r["claim"]) for r in listed["revisions"]] == [
        (2, "render", "edited", None), (1, "claim", "with-S1", 1)]
    assert listed["revisions"][0]["files"] == ["cv_rev02_edited.pdf"]
    assert (folder / "Revisions" / "Analyst_CV_rev01_with-S1.pdf").is_file()
    # The copies are not the application's own documents.
    assert not any("rev0" in a["name"] for a in client.get(app_url("/artifacts")).json())
    assert client.get(app_url("/artifacts/Analyst_CV_rev01_with-S1.pdf")).status_code in (400, 404)
    body = client.get(app_url(f"/revisions/{render}/content")).json()
    assert body["content"] == {"cv": {"title": "render_revisions"}} and body["snapshot"] == {}
    assert client.get(app_url("/revisions/123/content")).status_code == 400
    assert client.get(app_url(f"/revisions/{'0' * 19}-{'a' * 10}/content")).status_code == 400


def test_revision_chain_fields_restore_and_open_folder_routes(client, store, monkeypatch):
    folder = store / "outputs" / PROFILE / JOB
    claim, render = "1764374400000000000-0123456789", "1764374500000000000-abcdef0123"
    for kind, revision, record in (("cv_revisions", claim, {"claim": 1, "pages": 2}),
                                   ("render_revisions", render, {"source_id": "c" * 64, "artifacts": ["cv.pdf"],
                                                                 "parent": claim, "summary": "Edited CV wording"})):
        root = folder / "source" / kind / revision
        (root / "source").mkdir(parents=True)
        (root / "revision.json").write_text(json.dumps({"id": revision, **record}), encoding="utf-8")
        make_blank_pdf(root / "cv.pdf", 2)
        (root / "source" / "content.json").write_text(json.dumps({"cv": {"title": kind}}), encoding="utf-8")
        (root / "source" / "profile_snapshot.json").write_text("{}", encoding="utf-8")
    newest, oldest = client.get(app_url("/revisions")).json()["revisions"]
    assert (newest["parent"], newest["parent_number"], newest["summary"]) == (claim, 1, "Edited CV wording")
    assert (oldest["parent"], oldest["parent_number"]) == (None, None) and "S1" in oldest["summary"]

    # "original" is a valid base; other malformed ids are not.
    assert client.get(app_url("/render/source-id?base_revision=original")).status_code in (200, 400)
    assert client.get(app_url("/render/source-id?base_revision=nope")).status_code == 400
    assert client.get(app_url("/claims/1/cv-options?base_revision=nope")).status_code == 400
    assert client.post(app_url("/revisions/nope/restore"), headers=WRITE).status_code == 400
    assert client.post(app_url("/revisions/restore-me/restore"), headers=WRITE).status_code == 400

    restored = client.post(app_url(f"/revisions/{claim}/restore"), headers=WRITE)
    assert restored.status_code == 201, restored.text
    latest = client.get(app_url("/revisions")).json()["revisions"][0]
    assert latest["id"] == restored.json()["revision"] and latest["kind"] == "restore"
    assert (latest["parent"], latest["summary"]) == (claim, "Restored version 1")

    from services import revision_files

    opened = []
    monkeypatch.setattr(revision_files, "_launch_file_manager", opened.append)
    done = client.post(app_url("/revisions/open-folder"), headers=WRITE)
    assert done.status_code == 200 and done.json() == {"folder": "Revisions"}
    assert opened == [folder / "Revisions"]
    assert client.post(app_url("/revisions/open-folder")).status_code == 403  # writes need the client header


def test_open_folder_without_revisions_is_a_plain_400(client):
    response = client.post(app_url("/revisions/open-folder"), headers=WRITE)
    assert response.status_code == 400 and "Revisions folder" in response.json()["detail"]["message"]


# --- diff and layout preview ------------------------------------------------------------------


def test_word_diff(client):
    response = client.post("/api/v2/diff", json={"before": "<b>old</b> text", "after": "new text"}, headers=WRITE)
    segments = response.json()["segments"]
    assert "".join(s["before"] for s in segments) == "<b>old</b> text"
    assert "".join(s["after"] for s in segments) == "new text"


def test_layout_preview_show_save_and_stale(client, store, monkeypatch):
    detail = client.get(app_url()).json()
    revision = bridge.layout_source_revision(detail["content"], detail["snapshot"])
    report = {"page_count": 2, "blank_tails_mm": [12, 30], "text_preserved": True, "clipping": False,
              "orphan_headings": False, "source_revision": revision,
              "baseline": {"page_count": 2, "blank_tails_mm": [40, 5]}}
    monkeypatch.setattr(bridge, "preview_saved_cv_layout", lambda *a: (b"%PDF-1.4 preview", dict(report)))

    made = client.post(app_url("/layout-preview"), headers=WRITE)
    assert made.status_code == 200, made.text
    preview = made.json()
    assert [r["label"] for r in preview["rows"]] == ["Existing layout rules", "Preview"]
    pdf = client.get(preview["pdf_url"])
    assert pdf.content == b"%PDF-1.4 preview" and pdf.headers["content-disposition"].startswith("inline")
    assert client.get(app_url(f"/layout-preview/{preview['preview_id']}/pdf", profile=OTHER, job="job2")).status_code == 404

    saved = client.post(app_url(f"/layout-preview/{preview['preview_id']}/save"), headers=WRITE)
    assert saved.status_code == 201 and saved.json()["name"].startswith("cv_balanced_")
    assert (store / "outputs" / PROFILE / JOB / saved.json()["name"]).read_bytes() == b"%PDF-1.4 preview"

    second = client.post(app_url("/layout-preview"), headers=WRITE).json()
    content = store / "outputs" / PROFILE / JOB / "source" / "content.json"
    data = json.loads(content.read_text(encoding="utf-8"))
    data["role_title"] = "Changed after the preview"
    content.write_text(json.dumps(data), encoding="utf-8")
    stale = client.post(app_url(f"/layout-preview/{second['preview_id']}/save"), headers=WRITE)
    assert stale.status_code == 409 and code(stale) == "stale_source"
    assert client.get(app_url(f"/layout-preview/{'0' * 32}/pdf")).status_code == 404
    assert client.get(app_url("/layout-preview/nothex/pdf")).status_code == 400


def test_a_renderer_failure_is_a_safe_error(client, monkeypatch):
    def fail(*a):
        raise ValueError("The CV could not be rendered. Check the local PDF compiler.")

    monkeypatch.setattr(bridge, "preview_saved_cv_layout", fail)
    response = client.post(app_url("/layout-preview"), headers=WRITE)
    assert response.status_code == 400 and "PDF compiler" in response.json()["detail"]["message"]


# --- answers ---------------------------------------------------------------------------------


def test_answers_load_save_and_conflict(client):
    empty = client.get(app_url("/answers")).json()
    assert empty["questions"] == [] and empty["revision"] is None and empty["max_questions"] > 0
    assert empty["max_public_sources"] == 8
    body = {"expected_revision": None, "questions": [{"id": "q1", "text": "Why us?", "max_characters": 500}],
            "answers": {"q1": "Because."}, "public_sources": [{"url": "https://example.com", "snippet": "Public"}]}
    first = client.put(app_url("/answers"), json=body, headers=WRITE)
    assert first.status_code == 200, first.text
    revision = first.json()["revision"]
    conflict = client.put(app_url("/answers"), json=body, headers=WRITE)
    assert conflict.status_code == 409 and code(conflict) == "answer_conflict"
    newer = client.put(app_url("/answers"), json={**body, "expected_revision": revision}, headers=WRITE)
    assert newer.status_code == 200
    loaded = client.get(app_url("/answers")).json()
    assert loaded["revision"] == newer.json()["revision"] and loaded["questions"][0]["answer"] == "Because."


def test_answers_estimate_is_free_and_never_builds_a_provider(client, no_provider):
    questions = [{"id": "q1", "text": "Why us?", "max_characters": 500},
                 {"id": "q2", "text": "Salary?", "manual_only": True}]
    response = client.post(app_url("/answers/estimate"), json={"questions": questions}, headers=WRITE)
    assert response.status_code == 200, response.text
    body = response.json()
    assert no_provider == []
    assert (body["questions"], body["to_draft"], body["manual"]) == (2, 1, 1)
    assert body["input_tokens"] > 0 and body["output_tokens"] > 0 and body["model"]
    assert body["cost_usd"] is None or body["cost_usd"] >= 0
    only_manual = client.post(app_url("/answers/estimate"), json={"questions": questions[1:]}, headers=WRITE).json()
    assert only_manual["to_draft"] == 0 and only_manual["cost_usd"] is None and only_manual["input_tokens"] == 0


def test_answer_helpers(client):
    split = client.post("/api/v2/answers/split-questions", json={"text": "Why?\n\nSalary?"}, headers=WRITE).json()
    assert split["questions"] == ["Why?", "Salary?"] and len(set(split["new_ids"])) == 2
    ok = client.post("/api/v2/answers/public-source", json={"url": " https://example.com ", "snippet": " x "},
                     headers=WRITE)
    assert ok.json() == {"url": "https://example.com", "snippet": "x"}
    bad = client.post("/api/v2/answers/public-source", json={"url": "ftp://x", "snippet": "x"}, headers=WRITE)
    assert bad.status_code == 400


# --- profile edits ---------------------------------------------------------------------------


def test_profile_edit_plan_apply_and_stale_conflict(client, store):
    path = store / "profiles" / PROFILE / "profile.yaml"
    operations = [{"op": "set", "path": ["identity", "location"], "value": "Hamburg, Germany"}]
    plan = client.post(f"/api/v2/profiles/{PROFILE}/edits/plan", json={"operations": operations}, headers=WRITE)
    assert plan.status_code == 200, plan.text
    sha = plan.json()["base_sha256"]
    assert plan.json()["changed"] is True and "Hamburg" not in path.read_text(encoding="utf-8")

    stale = client.post(f"/api/v2/profiles/{PROFILE}/edits/apply",
                        json={"operations": operations, "expected_base_sha256": "f" * 64}, headers=WRITE)
    assert stale.status_code == 409 and code(stale) == "stale_profile"
    applied = client.post(f"/api/v2/profiles/{PROFILE}/edits/apply",
                          json={"operations": operations, "expected_base_sha256": sha}, headers=WRITE)
    assert applied.status_code == 200, applied.text
    assert applied.json()["written"] is True and "/" not in applied.json()["backup"]
    assert "Hamburg, Germany" in path.read_text(encoding="utf-8")


def test_an_invalid_profile_edit_is_422_with_problems(client):
    response = client.post(f"/api/v2/profiles/{PROFILE}/edits/plan",
                           json={"operations": [{"op": "explode", "path": ["identity"]}]}, headers=WRITE)
    assert response.status_code == 422 and code(response) == "profile_edit_invalid"
    assert response.json()["detail"]["problems"]


def test_sidecar_status(client):
    data = client.get(f"/api/v2/profiles/{PROFILE}/sidecars").json()
    assert data["writing_voice"]["state"] in ("absent", "valid", "invalid")
    assert data["candidate_guidance"]["state"] in ("absent", "valid", "invalid")


# --- jobs ------------------------------------------------------------------------------------


def test_job_sources_and_search_without_network(client, monkeypatch):
    sources = client.get("/api/v2/job-sources").json()["sources"]
    assert sources and all(isinstance(s, str) for s in sources)

    from models.job import SearchQuery
    from services.job_search import SearchOutcome

    seen = {}

    def fake_search(config, profile_id, query, **kwargs):
        seen["profile_id"], seen["query"] = profile_id, query
        return SearchOutcome(query=query, notes=["synthetic"])

    monkeypatch.setattr(bridge, "run_job_search", fake_search)
    response = client.post(f"/api/v2/profiles/{PROFILE}/job-search",
                           json={"keywords": "analytics", "country": "Germany"}, headers=WRITE)
    assert response.status_code == 200, response.text
    assert response.json()["notes"] == ["synthetic"] and seen["profile_id"] == PROFILE
    default_limit = SearchQuery(keywords="x").limit
    assert seen["query"].limit == default_limit
    bad = client.post(f"/api/v2/profiles/{PROFILE}/job-search", json={"country": "Atlantis"}, headers=WRITE)
    assert bad.status_code == 400


# --- error mapping ---------------------------------------------------------------------------


def _errors():
    from config import ConfigError
    from renderers.latex_renderer import LaTeXRendererError
    from services.claim_acceptance import ClaimError
    from services.llm_service import LLMServiceError
    from services.portal_answer_store import AnswerSheetConflict
    from services.profile_store import InvalidProfileIdError, ProfileMismatchError, UnknownProfileError
    from services.provider import ProviderError

    return [
        (InvalidProfileIdError("bad"), 400, "invalid_profile"),
        (UnknownProfileError("nobody"), 404, "unknown_profile"),
        (ProfileMismatchError("mismatch"), 409, "profile_mismatch"),
        (ClaimError("no"), 422, "claim_error"),
        (AnswerSheetConflict("changed"), 409, "answer_conflict"),
        (LaTeXRendererError("pdflatex"), 503, "renderer_error"),
        (ProviderError("down"), 502, "provider_error"),
        (ConfigError("bad config"), 503, "config_error"),
        (LLMServiceError("Cost cap reached: $1 spent against CVTAILOR_MAX_COST_USD=$1"), 402, "budget_exceeded"),
        (ValueError("Readable message."), 400, "invalid_request"),
        (FileNotFoundError("/private/x"), 404, "not_found"),
    ]


@pytest.mark.parametrize("index", range(11))
def test_typed_errors_map_to_status_codes(index):
    error, status, expected = _errors()[index]
    http = api_errors.to_http(error)
    assert http.status_code == status and http.detail["code"] == expected
    assert "/private/x" not in http.detail["message"]


def test_an_unexpected_error_is_a_generic_500_without_details(client, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("internal /Users/someone/secret detail")

    monkeypatch.setattr(bridge, "diff_words", boom)
    response = client.post("/api/v2/diff", json={"before": "a", "after": "b"}, headers=WRITE)
    assert response.status_code == 500 and code(response) == "internal_error"
    assert "secret" not in response.text and "Traceback" not in response.text


def test_run_errors_are_classified_for_the_ui():
    assert api_errors.classify_run_error("LLMServiceError: Cost cap reached: $0.5") == "budget_exceeded"
    assert api_errors.classify_run_error("ProviderError: timeout") == "provider_error"
    assert api_errors.classify_run_error("LaTeXRendererError: x") == "renderer_error"
    assert api_errors.classify_run_error("Paste the job description first") == "generation_failed"
    assert api_errors.classify_run_error("") is None


def test_the_router_holds_no_limits_or_prices():
    """ADR 0031: rules stay in the services. No price table or page/word limit literals here."""
    import re as _re

    source = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "backend" / "api_v2").glob("*.py"))
    for pattern in (r"\b290\b", r"\b310\b", r"\b320\b", r"\b1600\b", r"per_1m\s*=", r"MAX_BULLET", r"PRICE"):
        assert not _re.search(pattern, source), pattern
    assert "services.pricing" not in source
