"""``/api/v2`` sync conflict reporting and resolving (F4, ONEDRIVE_SYNC_PLAN S2).

The Library health rows, the Desk and the application detail list conflicts; the resolve routes
keep one version and move the other into ``conflicts/``. Runs under the plain and the linked store
layout. Offline, synthetic, free.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import main
from test_linked_store import JOB, PROFILE, add_application, config_for

BASE = "http://127.0.0.1:8000"
WRITE = {"X-CV-Tailor": "1"}


@pytest.fixture
def folder(any_store_layout, monkeypatch):
    monkeypatch.setenv("CVTAILOR_PROFILE_ID", PROFILE)
    folder = add_application(config_for(any_store_layout))
    (folder / "source" / "content-DESKTOP-AB12CD.json").write_text('{"from": "windows"}', encoding="utf-8")
    (folder / "source" / "application_stage.json").write_text(
        json.dumps({"version": 1, "stage": "sent", "stage_changed_at": None}), encoding="utf-8")
    (folder / "Analyst_CV-LAPTOP-XYZ.pdf").write_bytes(b"%PDF-1.4 other device")
    return folder


@pytest.fixture
def client(folder):
    with TestClient(main.app, base_url=BASE) as test_client:
        yield test_client


APP = f"/api/v2/profiles/{PROFILE}/applications/{JOB}"


def test_application_detail_lists_conflicts_and_hides_the_copy(client):
    body = client.get(APP).json()
    assert {(c["file"], c["copy_file"]) for c in body["conflicts"]} == {
        ("source/content.json", "source/content-DESKTOP-AB12CD.json"),
        ("Analyst_CV.pdf", "Analyst_CV-LAPTOP-XYZ.pdf")}
    assert "Analyst_CV-LAPTOP-XYZ.pdf" not in {a["name"] for a in body["artifacts"]}
    response = client.get(f"{APP}/artifacts/Analyst_CV-LAPTOP-XYZ.pdf")
    assert response.status_code == 404


def test_library_and_desk_list_conflicts_even_for_a_sent_application(client):
    rows = client.get(f"/api/v2/profiles/{PROFILE}/library/health").json()
    assert {c["file"] for c in rows[0]["conflicts"]} == {"source/content.json", "Analyst_CV.pdf"}
    desk = client.get(f"/api/v2/profiles/{PROFILE}/desk").json()
    assert [item["job_id"] for item in desk["conflicts"]] == [JOB]
    assert {c["label"] for c in desk["conflicts"][0]["files"]} == {"CV and cover letter content", "Document"}


def test_resolving_keeps_one_version_and_backs_up_the_other(client, folder):
    response = client.post(f"{APP}/conflicts/resolve", headers=WRITE, json={
        "file": "source/content.json", "copy_file": "source/content-DESKTOP-AB12CD.json", "keep": "copy"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kept"] == "source/content.json"
    assert body["backup"].startswith("source/conflicts/") and body["backup"].endswith("-content.json")
    assert [c["file"] for c in body["conflicts"]] == ["Analyst_CV.pdf"]
    assert (folder / "source" / "content.json").read_text(encoding="utf-8") == '{"from": "windows"}'
    assert (folder / body["backup"]).is_file()
    again = client.post(f"{APP}/conflicts/resolve", headers=WRITE, json={
        "file": "source/content.json", "copy_file": "source/content-DESKTOP-AB12CD.json", "keep": "copy"})
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "sync_conflict_gone"


@pytest.mark.parametrize("payload", [
    {"file": "source/content.json", "copy_file": "source/content-DESKTOP-AB12CD.json", "keep": "both"},
    {"file": "../../profiles/analyst_a/profile.yaml", "copy_file": "source/content-DESKTOP-AB12CD.json",
     "keep": "copy"},
])
def test_bad_choices_are_refused_and_change_nothing(client, folder, payload):
    before = sorted(p.name for p in folder.rglob("*"))
    response = client.post(f"{APP}/conflicts/resolve", headers=WRITE, json=payload)
    assert response.status_code in (409, 422)
    assert sorted(p.name for p in folder.rglob("*")) == before


def test_resolve_needs_the_write_header(client):
    response = client.post(f"{APP}/conflicts/resolve", json={
        "file": "source/content.json", "copy_file": "source/content-DESKTOP-AB12CD.json", "keep": "file"})
    assert response.status_code == 403


def test_profile_conflicts_are_listed_and_resolved(client, any_store_layout):
    directory = config_for(any_store_layout).store.profile_dir(PROFILE)
    (directory / "profile-Janes-MacBook-Pro.yaml").write_text(
        (directory / "profile.yaml").read_text(encoding="utf-8") + "\n# Mac\n", encoding="utf-8")
    listed = client.get(f"/api/v2/profiles/{PROFILE}/conflicts").json()
    assert [(c["file"], c["copy_file"], c["device"]) for c in listed] == [
        ("profile.yaml", "profile-Janes-MacBook-Pro.yaml", "Janes-MacBook-Pro")]
    response = client.post(f"/api/v2/profiles/{PROFILE}/conflicts/resolve", headers=WRITE, json={
        "file": "profile.yaml", "copy_file": "profile-Janes-MacBook-Pro.yaml", "keep": "file"})
    assert response.status_code == 200, response.text
    assert response.json()["conflicts"] == []
    assert (directory / response.json()["backup"]).read_text(encoding="utf-8").endswith("# Mac\n")
    assert client.get(f"/api/v2/profiles/{PROFILE}/conflicts").json() == []
