"""WP12: the owner's 2026-11-29 decisions, at the API and service level.

* Provenance and pasted portal questions travel with the run request, are validated
  before anything is paid for, and are written the moment the run creates its folder,
  so a failed or cancelled run keeps them.
* A legacy answers-only application gets a first CV in a **new** application that
  carries its answers and provenance; the old application's answer history is untouched.
* The month's spend counts every paid call (drafts too), split into reported and
  estimated costs, from append-only records.
* Setup checks and application details keep local paths out of the main view.

Offline: synthetic profiles, a temporary store, stub providers. No paid or network call.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from services import paid_call_log, spend_summary
from services.application_store import ApplicationStore
from services.posting import clean_posting_provenance
from services import app_bridge as bridge

from test_api_v2 import (  # noqa: F401 - pytest fixtures
    BASE, JOB, POSTING, PROFILE, WRITE, FakeRun, app_url, client, code, fresh_runs, no_provider, start, store,
    wait_finished,
)

PROVENANCE = {"url": "https://jobs.example.org/postings/123", "source": "Example board",
              "posted_at": "2026-11-20", "transferred_at": "2026-11-29T10:00:00+00:00"}
QUESTIONS = ["Why do you want to work here?", "Describe a data quality problem you solved."]


# --- provenance validation -----------------------------------------------------------------


def test_provenance_is_cleaned_to_known_fields_and_http_urls():
    assert clean_posting_provenance({**PROVENANCE, "extra": "dropped", "source": "  "}) == {
        "url": PROVENANCE["url"], "posted_at": "2026-11-20", "transferred_at": PROVENANCE["transferred_at"]}
    assert clean_posting_provenance(None) == {}
    assert clean_posting_provenance({"url": "HTTP://Example.org/a"})["url"] == "HTTP://Example.org/a"


@pytest.mark.parametrize("url", [
    "javascript:alert(1)", "ftp://example.org/x", "file:///etc/passwd", "example.org/job",
    "https://user:pw@example.org/", "https://exa mple.org/", "data:text/html,hi", "https:///nohost",
])
def test_provenance_refuses_anything_but_a_plain_http_address(url):
    with pytest.raises(ValueError, match="http"):
        clean_posting_provenance({"url": url})


@pytest.mark.parametrize("field,value", [("posted_at", "last week"), ("posted_at", "2026-13-40"),
                                         ("transferred_at", "soon"), ("source", "x" * 201)])
def test_provenance_refuses_bad_dates_and_long_text(field, value):
    with pytest.raises(ValueError):
        clean_posting_provenance({field: value})


def test_the_provenance_route_validates_too(client, store):
    bad = client.put(app_url("/posting/provenance"), json={"url": "javascript:alert(1)"}, headers=WRITE)
    assert bad.status_code == 400 and code(bad) == "invalid_request"
    assert not (store / "outputs" / PROFILE / JOB / "source" / "posting_provenance.json").exists()


# --- the run request carries provenance and questions ---------------------------------------


def test_a_bad_url_or_too_many_questions_is_refused_before_any_run(client, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    bad = start(client, provenance={"url": "javascript:alert(1)"})
    assert bad.status_code == 400 and "http" in bad.json()["detail"]["message"]
    many = start(client, portal_questions=[f"Question {n}?" for n in range(13)])
    assert many.status_code == 400
    assert fake.calls == []


def test_the_seed_reaches_the_bridge_validated(client, monkeypatch):
    fake = FakeRun()
    fake.gate.set()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    response = start(client, provenance={**PROVENANCE, "source": None}, portal_questions=[" Why us? ", "", "Salary?"])
    assert response.status_code == 202, response.text
    wait_finished(PROFILE, response.json()["run_id"])
    seed = fake.calls[0][1]["seed"]
    assert seed.provenance == {k: v for k, v in PROVENANCE.items() if k != "source"}
    assert [q.text for q in seed.questions] == ["Why us?", "Salary?"]


def _fake_pipeline(store_root: Path, *, fail: bool):
    """Stands in for ``tailor_documents``: creates the folder as the pipeline does, then stops."""

    def tailor_documents(*, job_description, profile, config, profile_id, **_):
        application = ApplicationStore(store_root / "outputs", "20261129_seeded_job", profile_id)
        application.create(profile.model_dump(), job_description)
        if fail:
            raise RuntimeError("validation failed after the first paid call")
        raise AssertionError("not reached")

    return tailor_documents


def test_a_failed_run_keeps_the_provenance_and_questions(store, monkeypatch):
    from config import Config
    from services import tailor_service

    monkeypatch.setattr(tailor_service, "tailor_documents", _fake_pipeline(store, fail=True))
    seed = bridge.generation_seed(PROVENANCE, QUESTIONS)
    outcome = bridge.run_generation(Config.from_env(), PROFILE, POSTING, seed=seed)
    assert not outcome.ok
    source = store / "outputs" / PROFILE / "20261129_seeded_job" / "source"
    assert json.loads((source / "posting_provenance.json").read_text(encoding="utf-8")) == PROVENANCE
    sheet = bridge.answers_load(Config.from_env(), PROFILE, "20261129_seeded_job")
    assert [q["text"] for q in sheet["questions"]] == QUESTIONS and sheet["revision"]
    assert all(q["answer"] == "" for q in sheet["questions"]) and sheet["warnings"] == []


def test_a_cancelled_real_run_after_the_folder_exists_keeps_the_seed(
    isolated_service, offline_service, stub_renderers, analyst_session, monkeypatch,
):
    """The real pipeline with the recorded offline provider: the first CV is too long, and the
    person cancels during the first layout attempt, so the run stops before the paid shortening."""
    from config import Config
    from services.generation_progress import CancelToken

    offline_service(analyst_session.texts())
    stub_renderers([3, 3, 3, 2])
    token = CancelToken()
    seen = []

    def on_event(event):
        seen.append(event)
        if event["type"] == "stage" and event["stage"] == "layout_attempt":
            token.cancel()

    seed = bridge.generation_seed(PROVENANCE, QUESTIONS)
    config = Config.from_env()
    profile_id = PROFILE
    outcome = bridge.run_generation_with_progress(
        config, profile_id, analyst_session.job_description_text, company="Nordwind Analytics GmbH",
        role="Analytical Engineer", on_event=on_event, cancel_token=token, seed=seed,
    )
    folders = [p for p in config.store.outputs_dir(profile_id).iterdir() if p.is_dir()]
    assert folders, "the run created no folder"
    source = folders[0] / "source"
    assert json.loads((source / "posting_provenance.json").read_text(encoding="utf-8")) == PROVENANCE
    assert len(list((source / "portal_answers").glob("*.json"))) == 1
    assert seen[-1]["type"] == "cancelled", seen[-1]
    assert not outcome.ok and outcome.details["cancelled"]


def test_a_successful_real_run_saves_the_seed(
    isolated_service, offline_service, stub_renderers, analyst_session,
):
    from config import Config

    offline_service(analyst_session.texts())
    stub_renderers([2])
    config = Config.from_env()
    outcome = bridge.run_generation(
        config, PROFILE, analyst_session.job_description_text,
        company="Nordwind Analytics GmbH", role="Analytical Engineer",
        seed=bridge.generation_seed(PROVENANCE, QUESTIONS),
    )
    assert outcome.ok, outcome.error
    detail = bridge.load_application(config, PROFILE, outcome.job_id)
    assert detail["posting_provenance"] == PROVENANCE
    sheet = bridge.answers_load(config, PROFILE, outcome.job_id)
    assert [q["text"] for q in sheet["questions"]] == QUESTIONS


def test_an_answer_sheet_is_never_seeded_over_an_existing_history(tmp_path):
    from models.portal_answers import AnswerQuestion
    from services.portal_answer_store import AnswerSheetConflict, seed_answer_sheet

    source = tmp_path / "source"
    (source / "portal_answers").mkdir(parents=True)
    (source / "portal_answers" / ("a" * 32 + ".json")).write_text("{}", encoding="utf-8")
    with pytest.raises(AnswerSheetConflict):
        seed_answer_sheet(source, profile_id=PROFILE, job_id="x", questions=[AnswerQuestion(id="q1", text="Why?")])
    assert [p.name for p in (source / "portal_answers").iterdir()] == ["a" * 32 + ".json"]


# --- a first CV for an answers-only application ----------------------------------------------


@pytest.fixture
def answers_only(store):
    from config import Config
    from services.answers_only_application import create_answers_only_application

    config = Config.from_env()
    job_id = create_answers_only_application(config, PROFILE, POSTING, company="Harbourline", role="Analytics Engineer",
                                             work_country="Germany")
    saved = bridge.answers_save(
        config, PROFILE, job_id, expected_revision=None,
        questions=[{"id": "q1", "text": "Why Harbourline?"}, {"id": "q2", "text": "Notice period?"}],
        answers={"q1": "Because of the data platform work.", "q2": ""},
    )
    bridge.save_posting_provenance(config, PROFILE, job_id, PROVENANCE)
    return config, job_id, saved["revision"]


def _history(store, job_id):
    folder = store / "outputs" / PROFILE / job_id / "source" / "portal_answers"
    return {p.name: p.read_bytes() for p in sorted(folder.iterdir())}


def test_draft_cv_needs_confirmation_and_an_answers_only_application(client, store, answers_only, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    _, job_id, _ = answers_only
    refused = client.post(app_url("/draft-cv", job=job_id), json={}, headers=WRITE)
    assert refused.status_code == 428 and code(refused) == "confirm_paid_required"
    not_answers_only = client.post(app_url("/draft-cv"), json={"confirm_paid": True}, headers=WRITE)
    assert not_answers_only.status_code == 400 and "Regenerate" in not_answers_only.json()["detail"]["message"]
    assert fake.calls == []


def test_draft_cv_estimate_is_free_and_uses_the_saved_posting(client, answers_only, no_provider, monkeypatch):
    seen = {}

    def estimate(config, profile_id, job_description, **kwargs):
        seen.update(job_description=job_description, **kwargs)
        return {"ok": True, "label": "", "is_estimate": True, "cost_usd": {"low": 0.1, "high": 0.2},
                "expected_cost_usd": {"low": 0.1, "high": 0.2}, "cache": {}, "cap": {}, "prices": {}, "notes": []}

    monkeypatch.setattr(bridge, "estimate_generation", estimate)
    _, job_id, _ = answers_only
    response = client.post(app_url("/draft-cv/estimate", job=job_id), json={}, headers=WRITE)
    assert response.status_code == 200, response.text
    assert seen["job_description"].startswith("Nordwind Analytics") and seen["company"] == "Harbourline"
    assert seen["role"] == "Analytics Engineer" and seen["work_country"] == "Germany"
    assert no_provider == []


def test_draft_cv_carries_answers_and_provenance_into_a_new_linked_application(
    client, store, answers_only, monkeypatch,
):
    config, job_id, revision = answers_only
    before = _history(store, job_id)
    from services import tailor_service

    monkeypatch.setattr(tailor_service, "tailor_documents", _fake_pipeline(store, fail=True))
    response = client.post(app_url("/draft-cv", job=job_id), json={"confirm_paid": True}, headers=WRITE)
    assert response.status_code == 202, response.text
    wait_finished(PROFILE, response.json()["run_id"])

    new = "20261129_seeded_job"
    copied = bridge.answers_load(config, PROFILE, new)
    assert [q["text"] for q in copied["questions"]] == ["Why Harbourline?", "Notice period?"]
    assert copied["questions"][0]["answer"] == "Because of the data platform work."
    assert bridge.load_application(config, PROFILE, new)["posting_provenance"] == PROVENANCE
    assert _history(store, job_id) == before, "the answers-only history changed"

    old = client.get(app_url(job=job_id)).json()["links"]
    assert [row["job_id"] for row in old["cv_drafted_in"]] == [new]
    linked = client.get(app_url(job=new)).json()["links"]
    assert linked["answers_from"]["job_id"] == job_id and linked["answers_from"]["answers_revision"] == revision

    again = client.post(app_url("/draft-cv", job=job_id), json={"confirm_paid": True}, headers=WRITE)
    assert again.status_code == 400 and "already" in again.json()["detail"]["message"]


def test_draft_cv_is_refused_while_the_answer_history_needs_recovery(client, store, answers_only, monkeypatch):
    fake = FakeRun()
    monkeypatch.setattr(bridge, "run_generation_with_progress", fake)
    _, job_id, revision = answers_only
    folder = store / "outputs" / PROFILE / job_id / "source" / "portal_answers"
    (folder / f"{revision}.sync-conflict-20261129-ABC.json").write_text("{}", encoding="utf-8")
    response = client.post(app_url("/draft-cv", job=job_id), json={"confirm_paid": True}, headers=WRITE)
    assert response.status_code == 409 and code(response) == "answer_conflict"
    assert fake.calls == []


# --- every paid call counts in the month -----------------------------------------------------


NOW = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)


def _manifest(folder: Path, **manifest):
    (folder / "source").mkdir(parents=True)
    (folder / "source" / "generation_result.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_month_spend_counts_generation_and_drafts_split_by_source(tmp_path):
    out = tmp_path / "outputs"
    _manifest(out / "a", created_at="2026-11-02T10:00:00+00:00", token_usage={"estimated_cost_usd": 0.30},
              calls=[{"cost_usd": 0.20, "cost_source": "reported"}, {"cost_usd": 0.10, "cost_source": "estimated"}])
    _manifest(out / "b", created_at="2026-11-03T10:00:00+00:00", status="failed", cost_source="estimated",
              token_usage={"estimated_cost_usd": 0.05})
    _manifest(out / "old", created_at="2026-10-30T10:00:00+00:00", token_usage={"estimated_cost_usd": 9.0})
    paid_call_log.record_paid_call(out / "a" / "source", kind="claim_draft", cost_usd=0.01,
                                   cost_source="reported", now=NOW)
    paid_call_log.record_paid_call(out / "old" / "source", kind="answers_draft", cost_usd=0.02,
                                   cost_source="estimated", now=NOW)  # a draft this month on an old application
    paid_call_log.record_paid_call(out / "a" / "source", kind="answers_draft", cost_usd=5.0,
                                   cost_source="estimated", now=datetime(2026, 10, 1, tzinfo=timezone.utc))
    result = spend_summary.spend_summary(out, now=NOW)
    assert result["month_spend_usd"] == pytest.approx(0.38)
    assert result["month_generation_usd"] == pytest.approx(0.35)
    assert result["month_drafts_usd"] == pytest.approx(0.03)
    assert result["month_reported_usd"] == pytest.approx(0.21)
    assert result["month_estimated_usd"] == pytest.approx(0.17)
    assert result["month_basis"] == "mixed" and result["drafts_counted"] == 2
    assert "not included" not in result["scope_note"] and "portal-answers drafts" in result["scope_note"]


def test_the_paid_call_log_only_ever_appends(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    paid_call_log.record_paid_call(source, kind="claim_draft", cost_usd=0.01, cost_source="reported", now=NOW)
    first = (source / paid_call_log.LOG_NAME).read_bytes()
    (source / paid_call_log.LOG_NAME).write_bytes(first + b"not json\n")
    paid_call_log.record_paid_call(source, kind="answers_draft", cost_usd=0.02, cost_source="estimated", now=NOW)
    text = (source / paid_call_log.LOG_NAME).read_bytes()
    assert text.startswith(first + b"not json\n")
    assert [r["kind"] for r in paid_call_log.read_paid_calls(source)] == ["claim_draft", "answers_draft"]
    with pytest.raises(ValueError):
        paid_call_log.record_paid_call(source, kind="other", cost_usd=1, cost_source="reported")


class _Reply:
    text = json.dumps({"profile_entry": "Defined eligible cohorts.", "cv_bullet": "Defined eligible cohorts."})
    input_tokens = 100
    output_tokens = 20
    reported_cost_usd = 0.0042
    reported_model = None
    request_id = None


class _Provider:
    name = "openrouter"

    def __init__(self):
        self.calls = 0

    def generate(self, prompt, **kwargs):
        self.calls += 1
        return _Reply()


def test_a_claim_draft_records_its_cost_even_when_the_reply_is_unusable(client, store, monkeypatch):
    from services import provider as provider_module

    stub = _Provider()
    monkeypatch.setattr(provider_module, "build_provider", lambda config: stub)
    body = {"notes": "I defined eligible cohorts.", "confirm_paid": True}
    ok = client.post(app_url("/claims/1/draft"), json=body, headers=WRITE)
    assert ok.status_code == 200, ok.text
    monkeypatch.setattr(_Reply, "text", "not json")
    bad = client.post(app_url("/claims/1/draft"), json=body, headers=WRITE)
    assert bad.status_code == 400
    records = paid_call_log.read_paid_calls(store / "outputs" / PROFILE / JOB / "source")
    assert [(r["kind"], r["cost_source"], r["cost_usd"]) for r in records] == [
        ("claim_draft", "reported", 0.0042), ("claim_draft", "reported", 0.0042)]
    month = client.get(f"/api/v2/profiles/{PROFILE}/spend").json()
    assert month["month_drafts_usd"] == pytest.approx(0.0084) and month["drafts_counted"] == 2


def test_an_answers_draft_records_its_cost(client, store, monkeypatch):
    from config import Config
    from services import portal_answer_editor

    def draft(config, profile_id, job_id, questions, **kwargs):
        return {"drafts": [], "evidence": [], "warnings": [], "usage": {
            "provider": "openrouter", "requested_model": "m", "reported_model": None,
            "input_tokens": 10, "output_tokens": 5, "cost_usd": 0.003, "cost_source": "estimated"}}

    monkeypatch.setattr(portal_answer_editor, "draft_selected_answers", draft)
    bridge.answers_draft(Config.from_env(), PROFILE, JOB, [{"id": "q1", "text": "Why?"}])
    records = paid_call_log.read_paid_calls(store / "outputs" / PROFILE / JOB / "source")
    assert [(r["kind"], r["cost_source"], r["model"]) for r in records] == [("answers_draft", "estimated", "m")]


# --- no folder layout in the main view -------------------------------------------------------


def test_setup_checks_describe_folders_and_keep_paths_for_technical_details(client, store):
    checks = client.get("/api/v2/setup/checks").json()["checks"]
    by_name = {c["check"]: c for c in checks}
    assert by_name["store"]["label"] == "Private store"
    for check in checks:
        for field in ("label", "detail", "fix"):
            assert str(store) not in check[field] and str(Path.home()) not in check[field], (check, field)
    assert str(store) in by_name["store"]["technical"]
    assert "the private store" in by_name["store"]["detail"]


def test_the_desk_and_application_detail_carry_no_local_paths(client, store):
    folder = store / "outputs" / PROFILE / JOB / "source" / "generation_result.json"
    folder.write_text(json.dumps({"status": "success", "cv_path": str(store / "outputs" / PROFILE / JOB / "Analyst_CV.pdf"),
                                  "source_dir": str(store)}), encoding="utf-8")
    detail = client.get(app_url()).json()
    assert detail["manifest"]["cv_path"] == "Analyst_CV.pdf"
    assert str(store) not in json.dumps(detail)
    desk = client.get(f"/api/v2/profiles/{PROFILE}/desk").text
    assert str(store) not in desk and str(Path.home()) not in desk


def test_paths_are_described_in_words():
    from types import SimpleNamespace

    from services.display_paths import describe_paths

    config = SimpleNamespace(store=SimpleNamespace(root=Path("/Users/someone/Private/store")),
                             project_root=Path("/Users/someone/code/cv-tailor"))
    assert describe_paths("/Users/someone/Private/store (2 profiles)", config) == "the private store (2 profiles)"
    assert describe_paths("outside /Users/someone/code/cv-tailor/.venv", config) == "outside the project folder (.venv)"
    assert describe_paths(r"use C:\Users\someone\x\python.exe now", config) == "use a local folder now"
    assert describe_paths("found at /opt/homebrew/bin/pdflatex.", config) == "found at a local folder."
    assert describe_paths("and/or 1/2 https://example.org/a/b", config) == "and/or 1/2 https://example.org/a/b"


# --- code review fixes ------------------------------------------------------------------------


def test_a_failed_run_describes_local_folders_in_its_message(client, store, monkeypatch):
    def failing(config, profile_id, job_description, *, on_event, cancel_token, **options):
        message = f"LaTeXRendererError: see {store}/outputs/{profile_id}/x/cv.log"
        on_event({"type": "failed", "seq": 1, "at": "2026-11-29T00:00:00.000+00:00", "stage": None, "label": "",
                  "attempt": None, "max_attempts": None, "spend": None,
                  "data": {"job_id": None, "drafts_saved": False, "error": message}})
        return bridge.GenerationOutcome(ok=False, error=message)

    monkeypatch.setattr(bridge, "run_generation_with_progress", failing)
    response = start(client)
    run = wait_finished(PROFILE, response.json()["run_id"])
    status = client.get(f"/api/v2/profiles/{PROFILE}/runs/{run.run_id}").json()
    assert str(store) not in json.dumps(status)
    assert "the private store (cv.log)" in status["outcome"]["error"]
    assert "the private store" in status["events"][-1]["data"]["error"]


def test_nested_manifest_text_carries_no_local_paths(client, store):
    manifest = store / "outputs" / PROFILE / JOB / "source" / "generation_result.json"
    manifest.write_text(json.dumps({"status": "failed", "error": f"failed at {store}/outputs/x/cv.tex",
                                    "artifact_provenance": {"cv": {"template_path": f"{store}/t/cv.tex"}},
                                    "models": {"cv": "openai/gpt-6-luna"}}), encoding="utf-8")
    detail = client.get(app_url()).json()
    assert str(store) not in json.dumps(detail)
    assert detail["manifest"]["artifact_provenance"]["cv"]["template_path"] == "cv.tex"
    assert detail["manifest"]["models"]["cv"] == "openai/gpt-6-luna"


def test_a_folder_that_only_starts_like_the_store_is_not_named_as_the_store():
    from types import SimpleNamespace

    from services.display_paths import describe_paths

    config = SimpleNamespace(store=SimpleNamespace(root=Path("/Users/someone/store")), project_root=Path("/nowhere/x"))
    assert describe_paths("/Users/someone/store-old/profiles", config) == "a local folder"
    assert describe_paths("/Users/someone/store/profiles", config) == "the private store (profiles)"


def test_a_windows_store_is_named_whichever_separator_the_text_uses():
    # On Windows str(Path(...)) uses backslashes, but paths reach the text with either.
    from types import SimpleNamespace

    from services.display_paths import describe_paths

    config = SimpleNamespace(store=SimpleNamespace(root=r"C:\Users\someone\store"), project_root=None)
    assert describe_paths(r"C:\Users\someone\store\profiles\demo", config) == "the private store (demo)"
    assert describe_paths("C:/Users/someone/store/profiles/demo", config) == "the private store (demo)"
    assert describe_paths("C:/Users/someone/store-old", config) == "a local folder"
    config = SimpleNamespace(store=SimpleNamespace(root="/srv/store"), project_root=None)
    assert describe_paths(r"\srv\store\outputs", config) == "the private store (outputs)"


def test_lenient_provenance_keeps_the_valid_provenance_fields_when_one_is_bad(store):
    from config import Config

    saved = bridge.save_posting_provenance(Config.from_env(), PROFILE, JOB,
                                           {"url": "mailto:jobs@example.org", "source": "Example board",
                                            "posted_at": "2026-11-20"})
    assert saved == {"source": "Example board", "posted_at": "2026-11-20"}
    with pytest.raises(ValueError):
        bridge.save_posting_provenance(Config.from_env(), PROFILE, JOB, {"url": "mailto:x@example.org"}, strict=True)


# --- the cover letter of a CV-only application (2026-11-30) ----------------------------------


def test_drafting_a_missing_letter_needs_confirmation(client, monkeypatch):
    calls = []
    monkeypatch.setattr(bridge, "draft_cover_letter", lambda *a: calls.append(a) or {})
    refused = client.post(app_url("/cover-letter"), json={}, headers=WRITE)
    assert refused.status_code == 428 and code(refused) == "confirm_paid_required"
    assert calls == []


def test_drafting_a_missing_letter_forwards_to_the_service(client, monkeypatch):
    payload = {"job_id": "x", "cover_letter_page_count": 1, "cover_letter_words": 300,
               "files": ["a.docx", "a.pdf"], "cost_usd": 0.004, "calls": 1}
    seen = []
    monkeypatch.setattr(bridge, "draft_cover_letter", lambda config, profile, job: seen.append((profile, job)) or payload)
    response = client.post(app_url("/cover-letter"), json={"confirm_paid": True}, headers=WRITE)
    assert response.status_code == 200 and response.json() == payload
    assert seen and seen[0][0] == PROFILE


def test_an_application_with_a_letter_is_not_offered_another(client, no_provider):
    estimate = client.post(app_url("/cover-letter/estimate"), json={}, headers=WRITE)
    assert estimate.status_code == 400 and "already has a cover letter" in estimate.json()["detail"]["message"]
