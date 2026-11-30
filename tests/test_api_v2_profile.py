"""WP10: the Profile editor and Settings routes. Offline: synthetic profiles, a temporary store.

The provider check is stubbed, so no test touches the network. A synthetic key is configured
and every response is searched for it.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from cli.commands import doctor

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "tests" / "fixtures" / "profiles"
PROFILE = "analyst_a"
SECRET = "sk-or-v1-SYNTHETIC-SECRET-0123456789"
BASE = "http://127.0.0.1:8000"
WRITE = {"X-CV-Tailor": "1"}


@pytest.fixture
def store(tmp_path, monkeypatch):
    root = tmp_path / "store"
    folder = root / "profiles" / PROFILE
    folder.mkdir(parents=True)
    shutil.copy2(PROFILES / "synthetic_analyst.yaml", folder / "profile.yaml")
    monkeypatch.setenv("CVTAILOR_STORE", str(root))
    monkeypatch.delenv("CVTAILOR_PROFILE_ID", raising=False)
    monkeypatch.setenv("CVTAILOR_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)
    monkeypatch.delenv("CVTAILOR_MAX_COST_USD", raising=False)
    return root


@pytest.fixture
def client(store):
    with TestClient(main.app, base_url=BASE) as test_client:
        yield test_client


@pytest.fixture
def no_network(monkeypatch):
    """Any real provider contact fails the test; the key check is replaced by a stub."""
    import requests

    def refuse(*args, **kwargs):
        raise AssertionError("network used")

    monkeypatch.setattr(requests, "get", refuse)
    monkeypatch.setattr(requests.sessions.Session, "request", refuse)


def _stub_openrouter(monkeypatch, result):
    calls = []

    def fake(key, fix):
        calls.append(key)
        return result(key, fix)

    monkeypatch.setattr(doctor, "_check_openrouter_key", fake)
    return calls


def test_sections_come_from_the_model(client):
    data = client.get(f"/api/v2/profiles/{PROFILE}/sections").json()
    assert data["order"][0] == "experience"
    assert set(data["order"]) <= set(data["default_order"])
    assert {"summary", "employer_projects"} <= set(data["hideable"])


def test_sections_reflect_a_saved_order_and_hidden_section(client):
    operations = [{"op": "set", "path": ["cv_section_order"], "value": ["skills", "education"]},
                  {"op": "set", "path": ["cv_hidden_sections"], "value": ["languages"]}]
    applied = client.post(f"/api/v2/profiles/{PROFILE}/edits/apply", json={"operations": operations}, headers=WRITE)
    assert applied.status_code == 200, applied.text
    data = client.get(f"/api/v2/profiles/{PROFILE}/sections").json()
    assert data["order"][:2] == ["skills", "education"] and "languages" not in data["order"]
    assert data["hidden"] == ["languages"]


def test_sections_for_an_unknown_profile_is_404(client):
    assert client.get("/api/v2/profiles/nobody/sections").status_code == 404


def test_profile_edit_routes_preview_and_apply_a_cefr_confirmation(client):
    profile_url = f"/api/v2/profiles/{PROFILE}"
    operations = [{"op": "set", "path": ["languages", 1, "proficiency"], "value": "A2 (basic)"}]
    preview = client.post(f"{profile_url}/edits/plan", json={"operations": operations}, headers=WRITE)
    assert preview.status_code == 200, preview.text
    plan = preview.json()
    suggestion, = plan["language_cefr_suggestions"]
    assert suggestion["canonical_name"] == "German"
    assert suggestion["cefr"] == "A2"
    assert "cefr:" not in plan["diff"]
    assert "cefr" not in client.get(f"{profile_url}/document").json()["languages"][1]

    confirmed_operations = [*operations, suggestion["operation"]]
    confirmed = client.post(
        f"{profile_url}/edits/plan", json={"operations": confirmed_operations}, headers=WRITE,
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["language_cefr_suggestions"] == []
    assert "cefr: A2" in confirmed.json()["diff"]
    applied = client.post(
        f"{profile_url}/edits/apply",
        json={"operations": confirmed_operations, "expected_base_sha256": confirmed.json()["base_sha256"]},
        headers=WRITE,
    )
    assert applied.status_code == 200, applied.text
    assert client.get(f"{profile_url}/document").json()["languages"][1] == {
        "name": "German", "proficiency": "A2 (basic)", "cefr": "A2",
    }


def test_settings_report_configuration_and_never_the_key(client, monkeypatch):
    monkeypatch.setenv("CVTAILOR_MAX_COST_USD", "2.5")
    response = client.get("/api/v2/settings")
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "openrouter"
    assert data["key"] == {"state": "present", "env_var": "OPENROUTER_API_KEY"}
    assert data["cost_cap"]["configured"] is True and data["cost_cap"]["usd"] == 2.5
    assert set(data["task_models"]) == {"cv", "cover_letter", "layout_retry"}
    assert "verified_on" in data["price_freshness"]
    assert SECRET not in response.text


def test_settings_without_a_key_or_cap(client, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    data = client.get("/api/v2/settings").json()
    assert data["key"]["state"] == "missing" and data["cost_cap"]["configured"] is False


def test_verify_key_success_reports_remaining_limit_and_never_the_key(client, monkeypatch, no_network):
    calls = _stub_openrouter(monkeypatch, lambda key, fix: doctor.Check(
        "api key", doctor.OK, f"verified with OpenRouter key metadata; key limit remaining: $4.25 (key {key})"))
    response = client.post("/api/v2/settings/verify-key", headers=WRITE)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["state"] == "verified" and data["limit_remaining_usd"] == 4.25
    assert calls == [SECRET]  # the stub received the key; the response must not
    assert SECRET not in response.text and "SYNTHETIC-SECRET" not in response.text


def test_verify_key_failure_scrubs_the_key_from_detail_and_fix(client, monkeypatch, no_network):
    _stub_openrouter(monkeypatch, lambda key, fix: doctor.Check(
        "api key", doctor.FAIL, f"OpenRouter key check returned HTTP 401 for {key}", f"{fix} ({key})"))
    response = client.post("/api/v2/settings/verify-key", headers=WRITE)
    data = response.json()
    assert response.status_code == 200 and data["state"] == "failed"
    assert data["limit_remaining_usd"] is None and data["fix"]
    assert SECRET not in response.text


def test_verify_key_with_no_key_does_not_contact_the_provider(client, monkeypatch, no_network):
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    calls = _stub_openrouter(monkeypatch, lambda key, fix: pytest.fail("provider contacted"))
    data = client.post("/api/v2/settings/verify-key", headers=WRITE).json()
    assert data["state"] == "missing" and "OPENROUTER_API_KEY" in data["fix"] and calls == []


def test_verify_key_is_a_write_and_needs_the_client_header(client):
    assert client.post("/api/v2/settings/verify-key").status_code == 403


def test_setup_checks_include_fonts_and_libreoffice_with_fix_hints(client, monkeypatch):
    from services import word_layout

    monkeypatch.setattr(word_layout, "_find_soffice", lambda: None)
    monkeypatch.setattr(doctor, "check_fonts", lambda *a, **k: doctor.Check(
        "fonts", doctor.WARN, "Carlito missing; documents fall back to Lato", "Install the TeX package 'carlito'."))
    response = client.get("/api/v2/setup/checks")
    assert response.status_code == 200
    rows = {c["check"]: c for c in response.json()["checks"]}
    assert {"python", "pdflatex", "fonts", "libreoffice", "api key"} <= set(rows)
    assert "profile" not in rows
    assert rows["fonts"]["status"] == "warn" and "carlito" in rows["fonts"]["fix"]
    assert rows["libreoffice"]["status"] == "warn" and rows["libreoffice"]["fix"]
    assert rows["api key"]["status"] == "ok" and "not verified" in rows["api key"]["detail"]
    assert SECRET not in response.text


def test_setup_checks_report_fonts_as_unchecked_without_kpsewhich(client, monkeypatch):
    monkeypatch.setattr(doctor, "check_fonts", lambda *a, **k: None)
    rows = {c["check"]: c for c in client.get("/api/v2/setup/checks").json()["checks"]}
    assert rows["fonts"]["status"] == "warn" and rows["fonts"]["fix"]


def test_no_wp10_route_ever_returns_the_key(client, monkeypatch, no_network):
    _stub_openrouter(monkeypatch, lambda key, fix: doctor.Check("api key", doctor.OK, "verified"))
    for method, path in (("GET", f"/api/v2/profiles/{PROFILE}/sections"), ("GET", "/api/v2/settings"),
                         ("GET", "/api/v2/setup/checks"), ("GET", "/api/v2/setup"),
                         ("POST", "/api/v2/settings/verify-key")):
        response = client.request(method, path, headers=WRITE if method == "POST" else {})
        assert SECRET not in response.text, path
