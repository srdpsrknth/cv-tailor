"""WP7: undo an accepted addition, un-dismiss a rejected one, and ``lines_spare``.

Offline, synthetic profiles, a temporary store. Reuses the WP3 fixtures.
"""
from __future__ import annotations

import hashlib
import json

from services.application_review import lines_spare
from services.safe_files import backup_folder
from test_api_v2 import (  # noqa: F401 -- fixtures
    CLAIM_TEXT, JOB, PROFILE, WRITE, app_url, client, code, fresh_runs, store,
)


def _profile(store):
    return store / "profiles" / PROFILE / "profile.yaml"


def _record(store):
    path = store / "outputs" / PROFILE / JOB / "source" / "suggested_claims.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _accept(client, number=1):
    response = client.post(app_url("/claims/accept"), json={"numbers": [number]}, headers=WRITE)
    assert response.status_code == 200, response.text
    return response.json()["backup"]


def test_undo_restores_the_backup_and_sets_the_claim_back_to_pending(client, store):
    original = _profile(store).read_bytes()
    backup = _accept(client)
    assert CLAIM_TEXT in _profile(store).read_text(encoding="utf-8")

    undone = client.post(app_url("/claims/1/undo"), json={"backup": backup}, headers=WRITE)
    assert undone.status_code == 200, undone.text
    body = undone.json()
    assert body["reverted"] == [1] and body["restored_backup"] == backup and body["forced"] is False
    assert "/" not in body["safety_backup"]
    assert _profile(store).read_bytes() == original
    # The profile as it was before the undo is kept, and the original backup is not consumed.
    assert (backup_folder(_profile(store)) / body["safety_backup"]).is_file()
    assert (backup_folder(_profile(store)) / backup).is_file()
    claim = client.get(app_url("/claims")).json()[0]
    assert claim["status"] == "pending" and "accepted_text" not in claim and "write" not in claim


def test_undo_refuses_when_the_profile_changed_since_and_force_confirms(client, store):
    backup = _accept(client)
    profile = _profile(store)
    edited = profile.read_text(encoding="utf-8") + "\n# edited by hand after the addition\n"
    profile.write_text(edited, encoding="utf-8")

    refused = client.post(app_url("/claims/1/undo"), json={"backup": backup}, headers=WRITE)
    assert refused.status_code == 409 and code(refused) == "profile_changed"
    assert profile.read_text(encoding="utf-8") == edited  # nothing was touched
    assert client.get(app_url("/claims")).json()[0]["status"] == "accepted"

    forced = client.post(app_url("/claims/1/undo"), json={"backup": backup, "force": True}, headers=WRITE)
    assert forced.status_code == 200 and forced.json()["forced"] is True
    assert CLAIM_TEXT not in profile.read_text(encoding="utf-8")
    safety = backup_folder(profile) / forced.json()["safety_backup"]
    assert safety.read_text(encoding="utf-8") == edited  # the hand edit is recoverable


def test_undo_after_another_addition_needs_confirmation(client, store):
    first = _accept(client, 1)
    _accept(client, 2)
    refused = client.post(app_url("/claims/1/undo"), json={"backup": first}, headers=WRITE)
    assert refused.status_code == 409 and code(refused) == "profile_changed"


def test_undo_of_an_older_addition_without_a_recorded_hash_needs_confirmation(client, store):
    backup = _accept(client)
    path = store / "outputs" / PROFILE / JOB / "source" / "suggested_claims.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    del record["suggestions"][0]["write"]["profile_sha256"]  # as written before WP7
    path.write_text(json.dumps(record), encoding="utf-8")
    refused = client.post(app_url("/claims/1/undo"), json={"backup": backup}, headers=WRITE)
    assert refused.status_code == 409 and code(refused) == "profile_changed"
    assert client.post(app_url("/claims/1/undo"), json={"backup": backup, "force": True}, headers=WRITE).status_code == 200


def test_undo_only_restores_the_backup_recorded_for_that_claim(client, store):
    backup = _accept(client)
    profile = _profile(store)
    stray = profile.with_name("profile.backup-20200101-000000.yaml")
    stray.write_text("identity: {}\n", encoding="utf-8")
    for name in (stray.name, "../profile.yaml", "profile.yaml", "", f"../{backup}"):
        response = client.post(app_url("/claims/1/undo"), json={"backup": name, "force": True}, headers=WRITE)
        assert response.status_code in (400, 422), (name, response.text)
    assert CLAIM_TEXT in profile.read_text(encoding="utf-8")


def test_undo_refuses_a_claim_that_is_not_in_the_profile(client, store):
    response = client.post(app_url("/claims/1/undo"), json={"backup": "profile.backup-x.yaml"}, headers=WRITE)
    assert response.status_code == 422 and code(response) == "claim_error"
    assert client.post(app_url("/claims/9/undo"), json={"backup": "x"}, headers=WRITE).status_code == 422


def test_undo_rolls_back_when_the_backup_is_no_longer_a_valid_profile(client, store):
    backup = _accept(client)
    profile = _profile(store)
    (backup_folder(profile) / backup).write_text("identity: [not, a, mapping\n", encoding="utf-8")
    before = profile.read_bytes()
    response = client.post(app_url("/claims/1/undo"), json={"backup": backup, "force": True}, headers=WRITE)
    assert response.status_code == 422 and code(response) == "claim_error"
    assert profile.read_bytes() == before


def test_undo_needs_the_write_header_and_a_known_profile(client, store):
    assert client.post(app_url("/claims/1/undo"), json={"backup": "x"}).status_code == 403
    assert client.post(app_url("/claims/1/undo", profile="nobody"), json={"backup": "x"}, headers=WRITE).status_code == 404
    # force must be a real boolean, like confirm_paid.
    assert client.post(app_url("/claims/1/undo"), json={"backup": "x", "force": "true"}, headers=WRITE).status_code == 422


def test_restore_brings_a_dismissed_suggestion_back_and_survives_a_reload(client, store):
    assert client.post(app_url("/claims/reject"), json={"numbers": [2]}, headers=WRITE).json() == {"rejected": [2]}
    assert client.get(app_url("/claims")).json()[1]["status"] == "rejected"
    profile_before = _profile(store).read_bytes()

    restored = client.post(app_url("/claims/2/restore"), headers=WRITE)
    assert restored.status_code == 200 and restored.json() == {"restored": [2]}
    claim = client.get(app_url("/claims")).json()[1]  # a fresh read, as after a reload
    assert claim["status"] == "pending" and "decided_at" not in claim
    assert _profile(store).read_bytes() == profile_before


def test_restore_leaves_accepted_and_pending_suggestions_alone(client, store):
    _accept(client, 1)
    assert client.post(app_url("/claims/1/restore"), headers=WRITE).json() == {"restored": []}
    assert client.post(app_url("/claims/2/restore"), headers=WRITE).json() == {"restored": []}
    assert [c["status"] for c in client.get(app_url("/claims")).json()] == ["accepted", "pending"]
    assert client.post(app_url("/claims/7/restore"), headers=WRITE).status_code == 422
    assert client.post(app_url("/claims/2/restore")).status_code == 403


# --- lines_spare -------------------------------------------------------------------------------


def _layout(leading, tail_mm, pages=1):
    return {"leading": leading, "pages": [{"blank_tail_mm": 99.0}] * (pages - 1) + [{"blank_tail_mm": tail_mm}]}


def test_lines_spare_counts_whole_lines_of_the_measured_leading():
    pt = 25.4 / 72  # mm per point
    assert lines_spare(_layout(12.6, 12.6 * 4 * pt), 2, 2) == 4
    assert lines_spare(_layout(12.6, (12.6 * 4 - 1) * pt), 2, 2) == 3  # a partial line is not a line
    assert lines_spare(_layout(12.6, 0.0), 2, 2) == 0


def test_lines_spare_is_null_without_layout_or_over_the_page_limit():
    assert lines_spare(None, 2, 2) is None
    assert lines_spare({"pages": []}, 2, 2) is None
    assert lines_spare(_layout(None, 10), 2, 2) is None
    assert lines_spare(_layout(12.6, 40), 3, 2) is None


def test_the_application_detail_reports_lines_spare_from_the_server(client, monkeypatch):
    from services import application_review as review
    from renderers import cv_layout

    layout = {"leading": 12.0, "body_size": 10.5, "pages": [{"page": 1, "blank_tail_mm": 12.0 * 5 * 25.4 / 72 + 0.01}]}
    monkeypatch.setattr(cv_layout, "read_layout_metadata", lambda path: layout)
    quality = client.get(app_url("?include_quality=true")).json()["document_quality"]
    cv = quality["Analyst_CV.pdf"]
    assert cv["lines_spare"] == 5 and cv["page_limit"] == 2
    assert "lines_spare" not in quality["Analyst_cover_letter.pdf"]


# --- render limits -------------------------------------------------------------------------------


def test_render_limits_come_from_the_services_and_list_the_presets(client):
    from services import application_render, suggested_claims

    body = client.get(app_url("/render/limits")).json()
    assert body["bullet_chars"] == suggested_claims.MAX_BULLET_CHARS
    assert (body["letter_words_min"], body["letter_words_max"]) == application_render.COVER_LETTER_WORDS
    assert body["cv_pages"] == application_render.CV_PAGE_TARGET and body["letter_paragraphs"] == 4
    assert [p["id"] for p in body["layout_presets"]] == ["auto", "comfortable", "standard", "compact"]
    assert [p["label"] for p in body["layout_presets"]][1:] == ["Comfortable", "Standard", "Compact"]
    assert client.get(app_url("/render/limits", profile="nobody")).status_code == 404


def test_a_forced_undo_also_sets_back_additions_accepted_after_it(client, store):
    first = _accept(client, 1)
    _accept(client, 2)
    forced = client.post(app_url("/claims/1/undo"), json={"backup": first, "force": True}, headers=WRITE)
    assert forced.status_code == 200 and forced.json()["reverted"] == [1, 2]
    assert [c["status"] for c in client.get(app_url("/claims")).json()] == ["pending", "pending"]
    text = _profile(store).read_text(encoding="utf-8")
    assert CLAIM_TEXT not in text and "Cohort definition" not in text  # neither is in the profile any more


def test_undoing_the_later_addition_leaves_the_earlier_one(client, store):
    _accept(client, 1)
    second = _accept(client, 2)
    undone = client.post(app_url("/claims/2/undo"), json={"backup": second}, headers=WRITE)
    assert undone.status_code == 200 and undone.json()["reverted"] == [2]
    assert [c["status"] for c in client.get(app_url("/claims")).json()] == ["accepted", "pending"]
    assert CLAIM_TEXT in _profile(store).read_text(encoding="utf-8")
