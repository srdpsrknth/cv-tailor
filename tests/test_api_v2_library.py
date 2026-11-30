"""WP8: the Library health route and the Desk route. Offline, synthetic, read-only.

Neither route may call a provider, render a document or write to the store.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from support import load_profile, make_blank_pdf

from test_api_v2 import (  # noqa: F401  (fixtures)
    JOB, OTHER, PROFILE, ROOT, _application, client, fresh_runs, no_provider, store,
)


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            digest.update(str(path.relative_to(root)).encode() + path.read_bytes())
    return digest.hexdigest()


def health_url(profile=PROFILE):
    return f"/api/v2/profiles/{profile}/library/health"


def desk_url(profile=PROFILE):
    return f"/api/v2/profiles/{profile}/desk"


def by_job(response):
    assert response.status_code == 200, response.text
    return {row["job_id"]: row for row in response.json()}


def test_current_application_reports_pages_and_limits(client, store, no_provider):
    row = by_job(client.get(health_url()))[JOB]
    assert row["health"] == "current"
    assert row["problems"] == []
    assert (row["cv_pages"], row["cv_page_limit"]) == (2, 2)
    assert (row["letter_pages"], row["letter_page_limit"]) == (1, 1)
    assert row["cost_usd"] is None  # the synthetic manifest records no cost


def test_failed_check_explains_itself(client, store):
    folder = _application(store, PROFILE, "long_letter")
    make_blank_pdf(folder / "Analyst_cover_letter.pdf", 2)
    row = by_job(client.get(health_url()))["long_letter"]
    assert row["health"] == "check_failed"
    assert "The cover letter spans 2 pages; the limit is 1." in row["problems"]
    assert row["note"] == row["problems"][0]


def test_validator_failure_is_a_failed_check(client, store):
    folder = _application(store, PROFILE, "bad_content")
    path = folder / "source" / "content.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["cover_letter"]
    path.write_text(json.dumps(data), encoding="utf-8")
    row = by_job(client.get(health_url()))["bad_content"]
    assert row["health"] == "check_failed"
    assert any("cover_letter" in p for p in row["problems"])


def test_changed_profile_makes_it_stale(client, store):
    folder = _application(store, PROFILE, "old_draft")
    snapshot = json.loads((folder / "source" / "profile_snapshot.json").read_text(encoding="utf-8"))
    snapshot["identity"]["location"] = "Somewhere Else"
    (folder / "source" / "profile_snapshot.json").write_text(json.dumps(snapshot), encoding="utf-8")
    row = by_job(client.get(health_url()))["old_draft"]
    assert row["health"] == "stale"
    assert row["note"] == "Your profile changed after this draft."


def test_run_without_content_is_not_checked(client, store):
    folder = store / "outputs" / PROFILE / "failed_run"
    (folder / "source").mkdir(parents=True)
    (folder / "source" / "generation_result.json").write_text(json.dumps({"status": "failed"}), encoding="utf-8")
    row = by_job(client.get(health_url()))["failed_run"]
    assert row["health"] == "not_checked"
    assert row["cv_pages"] is None


def test_recorded_cost_is_reported(client, store):
    folder = store / "outputs" / PROFILE / JOB / "source" / "generation_result.json"
    folder.write_text(json.dumps({"status": "success", "token_usage": {"estimated_cost_usd": 0.21}}), encoding="utf-8")
    assert by_job(client.get(health_url()))[JOB]["cost_usd"] == 0.21


def test_routes_are_scoped_to_the_profile_and_fail_closed(client, store):
    assert set(by_job(client.get(health_url(OTHER)))) == {"job2"}
    assert client.get(health_url("nobody")).status_code == 404
    assert client.get(desk_url("nobody")).status_code == 404
    assert client.get(health_url("..%2Fx")).status_code in (400, 404)


def test_desk_lists_what_needs_the_candidate(client, store):
    body = client.get(desk_url()).json()
    assert [(i["job_id"], i["pending"], i["total"]) for i in body["suggestions"]] == [(JOB, 2, 2)]
    assert body["stale"] == [] and body["answers"] == []
    # The synthetic store has a key present but never verified.
    unverified = [i for i in body["setup"] if i["status"] == "unverified"]
    assert [i["id"] for i in unverified] == ["api-key-unverified"]
    assert "SYNTHETIC" not in json.dumps(body)


def test_desk_counts_only_pending_suggestions(client, store):
    path = store / "outputs" / PROFILE / JOB / "source" / "suggested_claims.json"
    from services import suggested_claims

    record = suggested_claims.load_suggestions(path.parent / "content.json")
    record["suggestions"][0]["status"] = "rejected"
    suggested_claims.write_suggestions(path.parent / "content.json", record)
    assert client.get(desk_url()).json()["suggestions"][0]["pending"] == 1


def test_desk_reports_stale_and_unanswered_questions(client, store):
    from config import Config
    from services import portal_answer_editor

    folder = _application(store, PROFILE, "needs_answers")
    snapshot_path = folder / "source" / "profile_snapshot.json"
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    snapshot["identity"]["location"] = "Elsewhere"
    snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
    config = Config.from_env()
    portal_answer_editor.save_editor(
        config, PROFILE, "needs_answers",
        questions=[{"id": "q1", "text": "Why us?"}, {"id": "q2", "text": "Salary?", "manual_only": True}],
        answers={"q1": "Because."}, public_sources=[], expected_revision=None,
    )
    body = client.get(desk_url()).json()
    answers = [i for i in body["answers"] if i["job_id"] == "needs_answers"]
    assert [(i["unanswered"], i["total"]) for i in answers] == [(1, 2)]
    assert [i["job_id"] for i in body["stale"]] == ["needs_answers"]
    assert body["stale"][0]["reason"] == "Your profile changed after this draft."


def test_library_routes_write_nothing_and_call_no_provider(client, store, no_provider):
    before = tree_digest(store)
    assert client.get(health_url()).status_code == 200
    assert client.get(desk_url()).status_code == 200
    assert tree_digest(store) == before
    assert no_provider == []


def test_messages_read_cleanly_and_setup_never_names_a_folder(client, store):
    from api_v2.routes_library import _redact
    from config import Config
    from services.application_health import _tidy

    assert _tidy("Cover letter: Cover letter has 4 paragraphs") == "Cover letter has 4 paragraphs"
    assert _tidy("CV: CV has too many pages") == "CV has too many pages"
    assert _tidy("Could not read content.json: boom") == "Could not read content.json: boom"
    config = Config.from_env()
    redacted = _redact(f"Add a key to {config.project_root}/.env and see {config.store.root}", config)
    assert str(config.project_root) not in redacted and str(config.store.root) not in redacted
    assert "/store" not in json.dumps(client.get(desk_url()).json()["setup"])
