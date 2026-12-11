"""Change detection across devices and the device heartbeat (ONEDRIVE_SYNC_PLAN S5, F8).

Every save path that edits a synced file refuses with 409 ``changed_elsewhere`` ("Changed on another
device. Reload to see the newer version.") when the file changed since it was loaded. The heartbeat
in ``outputs/.cvtailor-devices/`` holds no paths or personal data. Offline and synthetic.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from services import change_guard, device_heartbeat as heartbeat, sync_conflicts
from services.application_stage import read_stage, write_stage
from test_api_v2 import (  # noqa: F401 -- fixtures
    JOB, PROFILE, WRITE, app_url, client, code, fresh_runs, store,
)

MESSAGE = "Changed on another device. Reload to see the newer version."


def _detail(client):
    response = client.get(app_url(""))
    assert response.status_code == 200, response.text
    return response.json()


def _source(store):
    return store / "outputs" / PROFILE / JOB / "source"


def _touch(path, text="changed on the other device\n"):
    path.write_text(path.read_text(encoding="utf-8") + text if path.exists() else text, encoding="utf-8")


# --- the guard ---------------------------------------------------------------------------------

def test_version_changes_with_the_bytes_and_marks_missing(tmp_path):
    path = tmp_path / "content.json"
    assert change_guard.version_of(path) == change_guard.MISSING
    path.write_text("{}", encoding="utf-8")
    first = change_guard.version_of(path)
    change_guard.require(first, path)
    change_guard.require(None, path)  # no expectation: old clients and the CLI
    path.write_text('{"a": 1}', encoding="utf-8")
    with pytest.raises(change_guard.ChangedElsewhere, match="another device"):
        change_guard.require(first, path)


# --- the stage file ----------------------------------------------------------------------------

def test_stage_save_refuses_when_the_file_changed_elsewhere(client, store):
    loaded = _detail(client)["stage_version"]
    saved = client.put(app_url("/stage"), json={"stage": "sent", "expected_version": loaded}, headers=WRITE)
    assert saved.status_code == 200, saved.text
    newer = saved.json()["stage_version"]
    assert newer != loaded
    # The other device saves next; this device still holds ``newer``.
    write_stage(store / "outputs" / PROFILE / JOB, "not_sending")
    refused = client.put(app_url("/stage"), json={"stage": "in_progress", "expected_version": newer}, headers=WRITE)
    assert refused.status_code == 409 and code(refused) == "changed_elsewhere"
    assert refused.json()["detail"]["message"] == MESSAGE
    assert read_stage(store / "outputs" / PROFILE / JOB)["stage"] == "not_sending"


def test_the_library_lists_each_stage_version(client, store):
    rows = {r["job_id"]: r for r in client.get(f"/api/v2/profiles/{PROFILE}/applications").json()}
    assert rows[JOB]["stage_version"] == change_guard.MISSING


# --- suggestions and the profile ---------------------------------------------------------------

def test_the_detail_carries_the_versions_to_send_back(client, store):
    versions = _detail(client)["versions"]
    assert set(versions) == {"application", "profile"}
    assert versions["profile"] == change_guard.version_of(store / "profiles" / PROFILE / "profile.yaml")


def test_accept_refuses_when_suggestions_changed_elsewhere(client, store):
    versions = _detail(client)["versions"]
    _touch(_source(store) / "content.json", "")
    (_source(store) / "content.json").write_text(
        json.dumps({**json.loads((_source(store) / "content.json").read_text(encoding="utf-8")), "note": "x"}),
        encoding="utf-8")
    before = (store / "profiles" / PROFILE / "profile.yaml").read_bytes()
    refused = client.post(app_url("/claims/accept"), json={"numbers": [1], "expected_version": versions["application"]},
                          headers=WRITE)
    assert refused.status_code == 409 and code(refused) == "changed_elsewhere"
    assert (store / "profiles" / PROFILE / "profile.yaml").read_bytes() == before


def test_accept_refuses_when_the_profile_changed_elsewhere(client, store):
    versions = _detail(client)["versions"]
    profile = store / "profiles" / PROFILE / "profile.yaml"
    _touch(profile, "# edited on the other device\n")
    before = profile.read_bytes()
    refused = client.post(app_url("/claims/accept"), json={
        "numbers": [1], "expected_version": versions["application"], "expected_profile_version": versions["profile"],
    }, headers=WRITE)
    assert refused.status_code == 409 and code(refused) == "changed_elsewhere"
    assert profile.read_bytes() == before


def test_accept_and_reject_work_with_current_versions(client, store):
    versions = _detail(client)["versions"]
    accepted = client.post(app_url("/claims/accept"), json={
        "numbers": [1], "expected_version": versions["application"], "expected_profile_version": versions["profile"],
    }, headers=WRITE)
    assert accepted.status_code == 200, accepted.text
    versions = _detail(client)["versions"]
    rejected = client.post(app_url("/claims/reject"), json={"numbers": [2], "expected_version": versions["application"]},
                           headers=WRITE)
    assert rejected.status_code == 200, rejected.text


def test_reject_refuses_a_stale_version(client, store):
    versions = _detail(client)["versions"]
    client.post(app_url("/claims/reject"), json={"numbers": [2]}, headers=WRITE)  # the other window
    refused = client.post(app_url("/claims/reject"), json={"numbers": [3], "expected_version": versions["application"]},
                          headers=WRITE)
    assert refused.status_code == 409 and code(refused) == "changed_elsewhere"


def test_a_stale_profile_edit_says_it_changed_on_another_device(client, store):
    plan = client.post(f"/api/v2/profiles/{PROFILE}/edits/plan",
                       json={"operations": [{"op": "set", "path": ["identity", "location"], "value": "Hamburg, Germany"}]},
                       headers=WRITE)
    assert plan.status_code == 200, plan.text
    _touch(store / "profiles" / PROFILE / "profile.yaml", "# edited on the other device\n")
    refused = client.post(f"/api/v2/profiles/{PROFILE}/edits/apply", json={
        "operations": [{"op": "set", "path": ["identity", "location"], "value": "Hamburg, Germany"}],
        "expected_base_sha256": plan.json()["base_sha256"]}, headers=WRITE)
    assert refused.status_code == 409 and refused.json()["detail"]["message"] == MESSAGE


def test_a_stale_answer_sheet_says_it_changed_on_another_device():
    import inspect

    from services import portal_answer_store

    assert MESSAGE in inspect.getsource(portal_answer_store)


# --- the heartbeat -----------------------------------------------------------------------------

@pytest.fixture
def device_store(tmp_path, monkeypatch):
    (tmp_path / "outputs").mkdir()
    monkeypatch.setattr(sync_conflicts, "this_device_names", lambda: {"Studio-Mac"})
    monkeypatch.setattr("services.app_version.current", lambda root: "aaaaaaaaaaaa")
    heartbeat._state.update(written_at=0.0, store=None, renders={})
    yield tmp_path
    sync_conflicts.forget_registered_devices()


def _mine(store):
    return json.loads((store / "outputs" / ".cvtailor-devices" / "Studio-Mac.json").read_text(encoding="utf-8"))


def test_the_heartbeat_holds_no_paths_or_personal_data(device_store):
    heartbeat.beat(device_store, "/opt/app", force=True)
    data = _mine(device_store)
    assert set(data) == {"version", "device", "app_version", "last_active", "rendering"}
    assert data["device"] == "Studio-Mac" and data["app_version"] == "aaaaaaaaaaaa" and data["rendering"] is None
    text = json.dumps(data)
    assert str(device_store) not in text and "/opt/app" not in text and "\\\\" not in text
    assert PROFILE not in text and JOB not in text
    assert not [p for p in (device_store / "outputs" / ".cvtailor-devices").iterdir() if p.name.startswith(".")]


def test_rendering_is_flagged_while_a_render_runs(device_store):
    with heartbeat.rendering(device_store, "/opt/app", PROFILE, JOB):
        token = _mine(device_store)["rendering"]
        assert token == heartbeat.application_token(PROFILE, JOB)
        assert PROFILE not in token and JOB not in token
    assert _mine(device_store)["rendering"] is None


def test_rendering_is_cleared_when_the_render_fails(device_store):
    with pytest.raises(RuntimeError):
        with heartbeat.rendering(device_store, "/opt/app", PROFILE, JOB):
            raise RuntimeError("renderer crashed")
    assert _mine(device_store)["rendering"] is None


def _other(store, **fields):
    folder = store / "outputs" / ".cvtailor-devices"
    folder.mkdir(parents=True, exist_ok=True)
    record = {"version": 1, "device": "DESKTOP-AB12CD3", "app_version": "aaaaaaaaaaaa",
              "last_active": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rendering": None, **fields}
    (folder / "DESKTOP-AB12CD3.json").write_text(json.dumps(record), encoding="utf-8")


def test_no_notice_when_both_devices_match(device_store):
    _other(device_store)
    assert heartbeat.notices(device_store, "/opt/app", PROFILE, JOB) == []


def test_a_different_app_version_is_a_notice(device_store):
    _other(device_store, app_version="bbbbbbbbbbbb")
    [notice] = heartbeat.notices(device_store, "/opt/app")
    assert "DESKTOP-AB12CD3 runs app version bbbbbbbbbbbb" in notice and "same version" in notice


def test_a_render_of_the_same_application_elsewhere_is_a_notice(device_store):
    _other(device_store, rendering=heartbeat.application_token(PROFILE, JOB))
    [notice] = heartbeat.notices(device_store, "/opt/app", PROFILE, JOB)
    assert "rendering this application" in notice
    assert heartbeat.notices(device_store, "/opt/app", PROFILE, "another_job") == []


def test_an_old_render_flag_or_device_is_ignored(device_store):
    old = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(timespec="seconds")
    _other(device_store, rendering=heartbeat.application_token(PROFILE, JOB), last_active=old)
    assert heartbeat.notices(device_store, "/opt/app", PROFILE, JOB) == []
    ancient = (datetime.now(timezone.utc) - timedelta(days=60)).isoformat(timespec="seconds")
    _other(device_store, app_version="bbbbbbbbbbbb", last_active=ancient)
    assert heartbeat.notices(device_store, "/opt/app") == []


def test_the_devices_route_returns_notices(client, store, monkeypatch):
    monkeypatch.setattr("services.app_version.current", lambda root: "aaaaaaaaaaaa")
    _other(store, app_version="bbbbbbbbbbbb", rendering=heartbeat.application_token(PROFILE, JOB))
    response = client.get(f"/api/v2/profiles/{PROFILE}/devices", params={"job_id": JOB})
    assert response.status_code == 200, response.text
    assert len(response.json()["notices"]) == 2
    sync_conflicts.forget_registered_devices()


def test_the_doctor_lists_both_versions(device_store):
    from services.store_doctor import OK, WARN, check_version
    from types import SimpleNamespace

    git = lambda *a, **k: SimpleNamespace(returncode=0, stdout="aaaaaaaaaaaa\n")  # noqa: E731
    assert "has not reported" in check_version(device_store, git, device_store).detail
    _other(device_store)
    same = check_version(device_store, git, device_store)
    assert same.status == OK and "DESKTOP-AB12CD3 runs aaaaaaaaaaaa" in same.detail
    _other(device_store, app_version="bbbbbbbbbbbb")
    assert check_version(device_store, git, device_store).status == WARN
