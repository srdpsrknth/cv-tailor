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
from services import sync_conflicts as sc
from test_linked_store import JOB, PROFILE, add_application, config_for

BASE = "http://127.0.0.1:8000"
WRITE = {"X-CV-Tailor": "1"}


@pytest.fixture(autouse=True)
def known_devices(monkeypatch):
    monkeypatch.setattr(sc, "this_device_names", lambda: {"Janes-MacBook-Pro"})
    yield
    sc.forget_registered_devices()


@pytest.fixture
def folder(any_store_layout, monkeypatch):
    monkeypatch.setenv("CVTAILOR_PROFILE_ID", PROFILE)
    folder = add_application(config_for(any_store_layout))
    (folder / "source" / "content-DESKTOP-AB12CD3.json").write_text('{"from": "windows"}', encoding="utf-8")
    (folder / "source" / "application_stage.json").write_text(
        json.dumps({"version": 1, "stage": "sent", "stage_changed_at": None}), encoding="utf-8")
    (folder / "Analyst_CV-LAPTOP-XYZ1234.pdf").write_bytes(b"%PDF-1.4 other device")
    return folder


@pytest.fixture
def client(folder):
    with TestClient(main.app, base_url=BASE) as test_client:
        yield test_client


APP = f"/api/v2/profiles/{PROFILE}/applications/{JOB}"


def _choice(client, file, keep, url=APP):
    """The resolve body for ``file``, with the times the list shows (as the UI sends them)."""
    rows = client.get(url).json()["conflicts"] if url == APP else client.get(url).json()
    row = next(r for r in rows if r["file"] == file)
    return {"file": row["file"], "copy_file": row["copy_file"], "keep": keep,
            "file_modified": row["file_modified"], "copy_modified": row["copy_modified"]}


def test_application_detail_lists_conflicts_and_hides_the_copy(client):
    body = client.get(APP).json()
    assert {(c["file"], c["copy_file"]) for c in body["conflicts"]} == {
        ("source/content.json", "source/content-DESKTOP-AB12CD3.json"),
        ("Analyst_CV.pdf", "Analyst_CV-LAPTOP-XYZ1234.pdf")}
    assert all(c["newer"] in ("file", "copy", None) for c in body["conflicts"])
    assert "Analyst_CV-LAPTOP-XYZ1234.pdf" not in {a["name"] for a in body["artifacts"]}
    response = client.get(f"{APP}/artifacts/Analyst_CV-LAPTOP-XYZ1234.pdf")
    assert response.status_code == 400


def test_the_artifact_guard_uses_the_files_beside_the_name(client, folder):
    (folder / "Analyst_CV-Janes-MacBook-Pro.pdf").write_bytes(b"%PDF-1.4 mac")
    assert client.get(f"{APP}/artifacts/Analyst_CV-Janes-MacBook-Pro.pdf").status_code == 400
    (folder / "Analyst_CV-final.pdf").write_bytes(b"%PDF-1.4 a real document")
    assert client.get(f"{APP}/artifacts/Analyst_CV-final.pdf").status_code == 200


def test_starting_the_app_registers_this_device_in_the_store(client, any_store_layout):
    saved = sc.devices_folder(any_store_layout) / "Janes-MacBook-Pro.json"
    record = json.loads(saved.read_text(encoding="utf-8"))
    # S5 extends the entry into a heartbeat; readers of the device list only use "device".
    assert {k: record[k] for k in ("version", "device")} == {"version": 1, "device": "Janes-MacBook-Pro"}
    assert set(record) == {"version", "device", "app_version", "last_active", "rendering"}


def test_library_and_desk_list_conflicts_even_for_a_sent_application(client):
    rows = client.get(f"/api/v2/profiles/{PROFILE}/library/health").json()
    assert {c["file"] for c in rows[0]["conflicts"]} == {"source/content.json", "Analyst_CV.pdf"}
    desk = client.get(f"/api/v2/profiles/{PROFILE}/desk").json()
    assert [item["job_id"] for item in desk["conflicts"]] == [JOB]
    assert {c["label"] for c in desk["conflicts"][0]["files"]} == {"CV and cover letter content", "Document"}


def test_resolving_keeps_one_version_and_backs_up_the_other(client, folder):
    choice = _choice(client, "source/content.json", "copy")
    response = client.post(f"{APP}/conflicts/resolve", headers=WRITE, json=choice)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kept"] == "source/content.json"
    assert body["backup"].startswith("source/conflicts/") and body["backup"].endswith("-content.json")
    assert [c["file"] for c in body["conflicts"]] == ["Analyst_CV.pdf"]
    assert (folder / "source" / "content.json").read_text(encoding="utf-8") == '{"from": "windows"}'
    assert (folder / body["backup"]).is_file()
    again = client.post(f"{APP}/conflicts/resolve", headers=WRITE, json=choice)
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "sync_conflict_gone"


def test_a_version_changed_since_it_was_shown_is_refused(client, folder):
    choice = {**_choice(client, "source/content.json", "copy"), "copy_modified": "2000-01-01T00:00:00+00:00"}
    response = client.post(f"{APP}/conflicts/resolve", headers=WRITE, json=choice)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "sync_conflict_changed"
    assert (folder / "source" / "content-DESKTOP-AB12CD3.json").is_file()


def test_an_unreadable_copy_is_refused_with_a_reason(client, folder):
    (folder / "source" / "content-DESKTOP-AB12CD3.json").write_text("{cut off", encoding="utf-8")
    response = client.post(f"{APP}/conflicts/resolve", headers=WRITE, json=_choice(client, "source/content.json", "copy"))
    assert response.status_code == 422 and response.json()["detail"]["code"] == "sync_conflict_invalid"
    assert "cannot be read" in response.json()["detail"]["message"]


def test_resolving_is_refused_while_a_run_or_write_is_in_progress(client, folder, monkeypatch):
    from api_v2 import activity

    choice = _choice(client, "source/content.json", "file")
    monkeypatch.setattr(activity, "_in_flight", activity.Counter({PROFILE: 1}))
    response = client.post(f"{APP}/conflicts/resolve", headers=WRITE, json=choice)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "run_active"
    assert (folder / "source" / "content-DESKTOP-AB12CD3.json").is_file()
    monkeypatch.setattr(activity, "_in_flight", activity.Counter())

    class Running:
        run_id = "r1"

    from api_v2 import runs

    monkeypatch.setattr(runs.registry, "active_for", lambda profile_id: Running())
    assert client.post(f"{APP}/conflicts/resolve", headers=WRITE, json=choice).status_code == 409


def test_writes_are_counted_only_while_they_run(client, monkeypatch):
    from api_v2 import activity
    from services import app_bridge as bridge

    during = []
    real = bridge.set_application_stage

    def spy(*args, **kwargs):
        during.append(activity.busy(PROFILE))
        return real(*args, **kwargs)

    monkeypatch.setattr(bridge, "set_application_stage", spy)
    assert client.put(f"{APP}/stage", headers=WRITE, json={"stage": "sent"}).status_code == 200
    assert during == [True]
    assert not activity.busy(PROFILE)


@pytest.mark.parametrize("payload", [
    {"file": "source/content.json", "copy_file": "source/content-DESKTOP-AB12CD3.json", "keep": "both",
     "file_modified": None, "copy_modified": None},
    {"file": "../../profiles/analyst_a/profile.yaml", "copy_file": "source/content-DESKTOP-AB12CD3.json",
     "keep": "copy", "file_modified": None, "copy_modified": None},
    {"file": "source/content.json", "copy_file": "source/content-DESKTOP-AB12CD3.json", "keep": "file"},
])
def test_bad_choices_are_refused_and_change_nothing(client, folder, payload):
    before = sorted(p.name for p in folder.rglob("*"))
    response = client.post(f"{APP}/conflicts/resolve", headers=WRITE, json=payload)
    assert response.status_code in (409, 422)
    assert sorted(p.name for p in folder.rglob("*")) == before


def test_resolve_needs_the_write_header(client):
    response = client.post(f"{APP}/conflicts/resolve", json=_choice(client, "source/content.json", "file"))
    assert response.status_code == 403


def test_profile_conflicts_are_listed_and_resolved(client, any_store_layout):
    directory = config_for(any_store_layout).store.profile_dir(PROFILE)
    (directory / "profile-Janes-MacBook-Pro.yaml").write_text(
        (directory / "profile.yaml").read_text(encoding="utf-8") + "\n# Mac\n", encoding="utf-8")
    url = f"/api/v2/profiles/{PROFILE}/conflicts"
    listed = client.get(url).json()
    assert [(c["file"], c["copy_file"], c["device"]) for c in listed] == [
        ("profile.yaml", "profile-Janes-MacBook-Pro.yaml", "Janes-MacBook-Pro")]
    response = client.post(f"{url}/resolve", headers=WRITE, json=_choice(client, "profile.yaml", "file", url))
    assert response.status_code == 200, response.text
    assert response.json()["conflicts"] == []
    assert (directory / response.json()["backup"]).read_text(encoding="utf-8").endswith("# Mac\n")
    assert client.get(url).json() == []
