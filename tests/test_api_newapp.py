"""WP6: the New application helpers in ``api_v2/routes_newapp.py`` and ``services/spend_summary``.

Offline, synthetic profile with a ``rules`` block, temporary store. Nothing here calls a model.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main
from services import spend_summary

ROOT = Path(__file__).resolve().parents[1]
PROFILES = ROOT / "tests" / "fixtures" / "profiles"
PROFILE = "analyst_a"
BASE = "http://127.0.0.1:8000"
RULES = """
rules:
  visa_label: Work permit required
  home_countries: [Germany]
  country_overrides:
    Netherlands:
      work_authorization: EU Blue Card holder
      requires_employer_support: false
      authorization_basis: Blue Card issued 2025
      tailoring_guidance: Mention the Blue Card in the letter only.
    Ireland:
      work_authorization: ""
      requires_employer_support: true
"""
POSTING = """Analytics Engineer, Nordwind Analytics GmbH (Berlin, Germany)

Nordwind runs marketing attribution for 40 retail brands. We need an engineer to own the dbt project.
"""


@pytest.fixture
def store(tmp_path, monkeypatch):
    folder = tmp_path / "store" / "profiles" / PROFILE
    folder.mkdir(parents=True)
    text = (PROFILES / "synthetic_analyst.yaml").read_text(encoding="utf-8")
    assert "\nrules:" not in text
    (folder / "profile.yaml").write_text(text + RULES, encoding="utf-8")
    monkeypatch.setenv("CVTAILOR_STORE", str(tmp_path / "store"))
    monkeypatch.setenv("CVTAILOR_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "")
    return tmp_path / "store"


@pytest.fixture
def client(store):
    with TestClient(main.app, base_url=BASE) as c:
        yield c


def url(path, profile=PROFILE):
    return f"/api/v2/profiles/{profile}/{path}"


def test_parse_reads_company_role_and_stated_country(client):
    body = client.post(url("new/parse"), json={"job_description": POSTING}, headers={"X-CV-Tailor": "1"}).json()
    assert body["valid"] and body["message"] is None
    assert (body["role"], body["company"], body["work_country"]) == ("Analytics Engineer", "Nordwind Analytics GmbH", "Germany")


def test_parse_two_line_shape_and_no_country_from_a_city(client):
    text = "Senior Analytics Engineer\nFernhill Logistics, Rotterdam (hybrid)\n\nWe move pallets. " * 3
    body = client.post(url("new/parse"), json={"job_description": text}, headers={"X-CV-Tailor": "1"}).json()
    assert (body["role"], body["company"]) == ("Senior Analytics Engineer", "Fernhill Logistics")
    assert body["work_country"] is None  # Rotterdam is a city; a country is never guessed from it


def test_parse_uses_the_servers_validation(client):
    short = client.post(url("new/parse"), json={"job_description": "too short"}, headers={"X-CV-Tailor": "1"}).json()
    assert not short["valid"] and "too short" in short["message"] and short["minimum"] == 50
    command = client.post(url("new/parse"), json={"job_description": "python cvtailor.py generate --job-file x.txt " * 3},
                          headers={"X-CV-Tailor": "1"}).json()
    assert not command["valid"] and "CV Tailor command" in command["message"]
    assert command["company"] is None and command["role"] is None


def test_options_lead_with_the_profiles_own_countries(client):
    body = client.get(url("new/options")).json()
    names = [c["name"] for c in body["countries"]]
    assert names[:3] == ["Netherlands", "Ireland", "Germany"]
    assert {c["source"] for c in body["countries"][:3]} == {"profile"}
    assert len(names) == len({n.casefold() for n in names})
    assert [layout["balance_cv_pages"] for layout in body["layouts"]] == [False, True]


def test_work_rule_follows_the_profile_and_never_hard_codes(client):
    nl = client.get(url("new/work-rule?country=Netherlands")).json()
    assert nl["kind"] == "override" and "EU Blue Card holder" in nl["cv"]
    assert "no immigration or sponsorship" in nl["letter"] and nl["requires_employer_support"] is False
    assert nl["basis"] == "Blue Card issued 2025" and nl["guidance"].startswith("Mention")
    ie = client.get(url("new/work-rule?country=IE")).json()
    assert ie["kind"] == "override" and "no immigration text" in ie["cv"] and "sponsorship and permit support" in ie["letter"]
    de = client.get(url("new/work-rule?country=Germany")).json()
    assert de["kind"] == "home" and "no immigration" in de["letter"]
    us = client.get(url("new/work-rule?country=United States")).json()
    assert us["kind"] == "other" and "Work permit required" in us["cv"] and "sponsorship" in us["letter"]
    none = client.get(url("new/work-rule")).json()
    assert none["kind"] == "unspecified"


def test_work_rule_for_a_profile_without_rules_invents_no_label(tmp_path, monkeypatch):
    folder = tmp_path / "store" / "profiles" / PROFILE
    folder.mkdir(parents=True)
    shutil.copy2(PROFILES / "synthetic_analyst.yaml", folder / "profile.yaml")
    monkeypatch.setenv("CVTAILOR_STORE", str(tmp_path / "store"))
    with TestClient(main.app, base_url=BASE) as c:
        body = c.get(url("new/work-rule?country=France")).json()
    assert body["kind"] == "other" and "no immigration text" in body["cv"]


def test_routes_are_fail_closed_on_the_profile(client):
    assert client.get(url("new/options", profile="nobody")).status_code == 404
    assert client.get(url("spend", profile="..%2Fx")).status_code in (400, 404)
    assert client.post(url("new/parse"), json={"job_description": POSTING}).status_code == 403  # no client header


# --- spend ----------------------------------------------------------------------------------


def _manifest(outputs: Path, job: str, created: str, cost, **extra):
    source = outputs / job / "source"
    source.mkdir(parents=True)
    data = {"created_at": created, "token_usage": {"estimated_cost_usd": cost}, **extra}
    (source / "generation_result.json").write_text(json.dumps(data), encoding="utf-8")


def test_spend_summary_counts_this_month_and_names_this_run(tmp_path):
    out = tmp_path / "outputs"
    _manifest(out, "a", "2026-11-03T10:00:00+00:00", 0.21)
    _manifest(out, "b", "2026-11-20T10:00:00+00:00", 0.19)
    _manifest(out, "old", "2026-10-31T23:59:00+00:00", 5.0)
    _manifest(out, "hit", "2026-11-21T10:00:00+00:00", 0.0, cache_hit=True)
    (out / "junk").mkdir()
    (out / "junk" / "source").mkdir()
    (out / "junk" / "source" / "generation_result.json").write_text("{not json", encoding="utf-8")
    now = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)
    result = spend_summary.spend_summary(out, job_id="b", now=now)
    assert result["month_label"] == "November" and result["month_spend_usd"] == pytest.approx(0.40)
    assert result["run_cost_usd"] == pytest.approx(0.19) and result["run_job_id"] == "b"
    missing = spend_summary.spend_summary(out, job_id="nope", now=now)
    assert missing["run_cost_usd"] is None and missing["run_job_id"] is None


def test_spend_summary_falls_back_to_recorded_calls_and_skips_cache_hits():
    assert spend_summary.manifest_cost({"calls": [{"cost_usd": 0.1}, {"cost_usd": 0.05}]}) == pytest.approx(0.15)
    assert spend_summary.manifest_cost({"cache_hit": True, "calls": [{"cost_usd": 0.1}]}) == 0.0
    assert spend_summary.manifest_cost({}) == 0.0
    assert spend_summary.manifest_cost({"token_usage": {"estimated_cost_usd": True}}) == 0.0


def test_spend_summary_ignores_symlinked_folders(tmp_path):
    out = tmp_path / "outputs"
    _manifest(out, "a", "2026-11-03T10:00:00+00:00", 1.0)
    elsewhere = tmp_path / "elsewhere"
    _manifest(tmp_path, "elsewhere", "2026-11-03T10:00:00+00:00", 9.0)
    (out / "link").symlink_to(elsewhere, target_is_directory=True)
    result = spend_summary.spend_summary(out, now=datetime(2026, 11, 29, tzinfo=timezone.utc))
    assert result["month_spend_usd"] == pytest.approx(1.0)


def test_spend_route_reads_the_store(client, store):
    now = datetime.now(timezone.utc)
    _manifest(store / "outputs" / PROFILE, "job1", now.isoformat(), 0.25)
    body = client.get(url("spend?job_id=job1")).json()
    assert body["month_spend_usd"] == pytest.approx(0.25) and body["run_cost_usd"] == pytest.approx(0.25)
    assert client.get(url("spend?job_id=..")).status_code == 400
    empty = client.get(url("spend")).json()
    assert empty["run_cost_usd"] is None


def test_new_estimate_prices_the_chosen_model_and_refuses_an_uncurated_one(client):
    body = {"job_description": POSTING * 2, "work_country": "Germany"}
    ok = client.post(url("new/estimate"), json=body, headers={"X-CV-Tailor": "1"})
    assert ok.status_code == 200
    data = ok.json()
    assert data["cost_usd"]["low"] <= data["cost_usd"]["high"] and data["cache"]["hit"] is False
    assert data["provider"] == "openrouter" and data["models"]["cv"]
    bad = client.post(url("new/estimate"), json={**body, "model": "not/curated"}, headers={"X-CV-Tailor": "1"})
    assert bad.status_code == 400
    short = client.post(url("new/estimate"), json={"job_description": "tiny"}, headers={"X-CV-Tailor": "1"})
    assert short.status_code == 400
