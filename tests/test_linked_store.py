"""The store works the same when its synced folders are links (OneDrive, F1-F3, F11).

Each behaviour runs twice through ``any_store_layout``: once over plain folders and once
with ``profiles/``, ``outputs/`` and ``applications/`` linked to differently named folders
outside the store root (symlinks; directory junctions on Windows). Offline and synthetic.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
import yaml

from config import Config
from services import app_bridge as bridge
from services import suggested_claims as claims_service
from support import load_profile, make_blank_pdf

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "analyst_a"
OTHER = "marketer_b"
JOB = "job1"
RENDER_ID = "1764374500000000000-abcdef0123"
POSTING = "Nordwind Analytics GmbH is hiring an Analytics Engineer to build dbt models and SQL pipelines."
CLAIM_TEXT = "Applied inclusion and exclusion criteria to define eligible cohorts from source records."


def config_for(root: Path) -> Config:
    return Config.from_env(load_env_file=False, overrides={"profile_store_dir": root, "profile_id": PROFILE})


def add_application(config, profile_id=PROFILE, job_id=JOB) -> Path:
    """A saved application in the layout a generation writes, built through the store."""
    folder = config.store.outputs_dir(profile_id) / job_id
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
def config(any_store_layout):
    return config_for(any_store_layout)


def test_the_linked_layout_really_points_outside_the_store(linked_store):
    for name in ("profiles", "outputs", "applications"):
        folder = linked_store / name
        assert folder.is_dir()
        assert not folder.resolve().is_relative_to(linked_store.resolve()), name
        assert folder.resolve().name != name, "targets are named differently on purpose"


# --- profiles ---------------------------------------------------------------------------


def test_profiles_are_listed_and_loaded(config):
    store = config.store
    assert store.list_ids() == [PROFILE, OTHER]
    assert store.exists(PROFILE) and not store.exists("nobody")
    assert store.load(PROFILE).model_dump() == load_profile("synthetic_analyst").model_dump()


def test_writing_voice_and_candidate_guidance_load(config):
    from services.candidate_guidance import load_candidate_guidance
    from services.writing_voice import writing_voice_context

    directory = config.store.profile_dir(PROFILE)
    (directory / "writing_style.json").write_text(
        json.dumps({"version": 1, "tone": "Warm and direct"}), encoding="utf-8")
    (directory / "candidate_guidance.json").write_text(
        json.dumps({"version": 1, "cv": ["Lead with the data platform work."]}), encoding="utf-8")
    assert "Warm and direct" in writing_voice_context(config, PROFILE)
    assert load_candidate_guidance(config, PROFILE).cv == ("Lead with the data platform work.",)


# --- Library, health and review (F1) -----------------------------------------------------


def test_library_lists_the_application_with_its_files(config):
    add_application(config)
    listed = bridge.list_applications(config, PROFILE)
    assert [row["job_id"] for row in listed] == [JOB]
    assert {a["name"] for a in listed[0]["artifacts"]} >= {"Analyst_CV.pdf", "Analyst_cover_letter.pdf"}
    assert [row["job_id"] for row in bridge.application_library(config, PROFILE)] == [JOB]
    assert bridge.application_library(config, OTHER) == []


def test_document_files_are_found_from_the_stores_own_folder(config):
    from services.application_review import _document_files

    folder = add_application(config)
    names = {path.name for path in _document_files(folder)}
    assert names == {"Analyst_CV.pdf", "Analyst_cover_letter.pdf", "Analyst_cover_letter.docx"}


def test_health_reports_a_stale_pdf_after_its_content_changed(config):
    """F1: the freshness check must see the PDFs, or a stale one reads as current."""
    from services.artifact_provenance import record_artifact_provenance

    folder = add_application(config)
    source = folder / "source"
    content = json.loads((source / "content.json").read_text(encoding="utf-8"))
    snapshot = json.loads((source / "profile_snapshot.json").read_text(encoding="utf-8"))
    provenance = record_artifact_provenance(
        config.project_root, content, [(folder / "Analyst_CV.pdf", "cv")], profile_snapshot=snapshot)
    (source / "generation_result.json").write_text(
        json.dumps({"status": "success", "artifact_provenance": provenance}), encoding="utf-8")
    row, = bridge.library_health(config, PROFILE)
    assert row["health"] == "current", row

    content["cv"]["summary"] = ["Edited after the PDF was rendered."]
    (source / "content.json").write_text(json.dumps(content), encoding="utf-8")
    row, = bridge.library_health(config, PROFILE)
    assert row["health"] == "stale"
    assert "Analyst_CV.pdf: Saved editable content changed since rendering" in row["stale_reasons"]


def test_review_opens_the_application_and_tracks_its_pdf(config):
    folder = add_application(config)

    def fingerprint():
        return bridge.load_application(config, PROFILE, JOB)["quality_fingerprint"]

    detail = bridge.load_application(config, PROFILE, JOB)
    assert {a["name"] for a in detail["artifacts"]} >= {"Analyst_CV.pdf"}
    before = fingerprint()
    (folder / "Analyst_CV.pdf").write_bytes(b"%PDF-1.4 replaced")
    assert fingerprint() != before
    with pytest.raises(ValueError, match="not found"):
        bridge.load_application(config, OTHER, JOB)


def test_spend_summary_counts_the_linked_applications(config):
    from services.spend_summary import spend_summary

    folder = add_application(config)
    (folder / "source" / "generation_result.json").write_text(
        json.dumps({"status": "success", "token_usage": {"estimated_cost_usd": 0.21}}), encoding="utf-8")
    summary = spend_summary(config.store.outputs_dir(PROFILE), job_id=JOB)
    assert summary["applications_counted"] == 1
    assert summary["run_cost_usd"] == 0.21


def test_digest_of_the_synced_tree_is_unchanged_by_reads(config):
    """The Library, review and health reads write nothing into the synced folders."""
    add_application(config)
    outputs = config.store.outputs_dir(PROFILE)

    def digest():
        hasher = hashlib.sha256()
        for path in sorted(outputs.rglob("*")):
            hasher.update(path.relative_to(outputs).as_posix().encode())
            if path.is_file():
                hasher.update(path.read_bytes())
        return hasher.hexdigest()

    before = digest()
    bridge.application_library(config, PROFILE)
    bridge.library_health(config, PROFILE)
    bridge.load_application(config, PROFILE, JOB)
    assert digest() == before


# --- re-render and revisions -------------------------------------------------------------


def add_render(folder: Path) -> Path:
    root = folder / "source" / "render_revisions" / RENDER_ID
    (root / "source").mkdir(parents=True)
    names = ["Analyst_CV.pdf", "Analyst_cover_letter.pdf"]
    for name in names:
        (root / name).write_bytes(b"edited " + name.encode())
    (root / "revision.json").write_text(
        json.dumps({"id": RENDER_ID, "source_id": "c" * 64, "artifacts": names}), encoding="utf-8")
    (root / "source" / "content.json").write_text(json.dumps({"cv": {"summary": "edited"}}), encoding="utf-8")
    (root / "source" / "profile_snapshot.json").write_text("{}", encoding="utf-8")
    return root


def test_render_revisions_are_listed_read_and_published(config):
    from services import application_render, revision_files

    folder = add_application(config)
    add_render(folder)
    assert [row["id"] for row in application_render.list_render_revisions(config, PROFILE, JOB)] == [RENDER_ID]
    assert application_render.read_render_artifact(
        config, PROFILE, JOB, RENDER_ID, "Analyst_CV.pdf") == b"edited Analyst_CV.pdf"
    row, = revision_files.list_revisions(config, PROFILE, JOB)  # backfills the Revisions copies
    assert row["id"] == RENDER_ID and len(row["files"]) == 2
    assert all((folder / "Revisions" / name).is_file() for name in row["files"])
    assert revision_files.read_revision_content(config, PROFILE, JOB, RENDER_ID)["content"] == {
        "cv": {"summary": "edited"}}


# --- portal answers -----------------------------------------------------------------------


def test_portal_answers_round_trip(config):
    from models.portal_answers import AnswerEdit, AnswerQuestion
    from services.portal_answer_store import load_answer_sheet, save_answer_sheet

    add_application(config)
    target = {"profile_id": PROFILE, "job_id": JOB}
    questions = [AnswerQuestion(id="q", text="Why join?", max_characters=100)]
    saved = save_answer_sheet(config, **target, expected_revision=None, questions=questions,
                              edits=[AnswerEdit(question_id="q", text="First draft.")])
    assert load_answer_sheet(config, **target) == saved


# --- claims and their owner guard (F3) ----------------------------------------------------


def add_suggestions(folder: Path) -> Path:
    kept, _ = claims_service.validate_suggestions([
        {"requirement": "Cohort definition", "proposed_text": CLAIM_TEXT, "rationale": "Plausible.",
         "attach_to": {"type": "experience_project", "company": "Northwind Analytics GmbH",
                       "project": "Attribution Rebuild"}},
    ], load_profile("synthetic_analyst"))
    claims_service.save_suggestions(folder / "source", kept, [])
    return folder / "source" / "content.json"


def test_claims_can_be_planned_for_the_owner(config):
    add_suggestions(add_application(config))
    plan = bridge.plan_claims(config, PROFILE, JOB, [1])
    assert plan.dry_run and [change.description for change in plan.changes]


@pytest.mark.parametrize("content_kind", ["store path", "resolved path"])
def test_another_candidates_application_is_refused(config, content_kind):
    """F3: the owner comes from the store's outputs folder, never from a folder's name."""
    from services import claim_acceptance as acceptance

    content = add_suggestions(add_application(config))
    if content_kind == "resolved path":
        content = content.resolve()
    assert acceptance.application_profile_id(content, config.store) == PROFILE
    before = config.store.profile_path(OTHER).read_bytes()
    with pytest.raises(acceptance.ClaimError, match="belongs to profile 'analyst_a'"):
        acceptance.accept_suggestions(
            content, config.store.profile_path(OTHER), [1], expected_profile_id=OTHER, dry_run=True)
    with pytest.raises(acceptance.ClaimError, match="belongs to profile 'analyst_a'"):
        acceptance.accept_suggestions(content, config.store.profile_path(OTHER), [1], expected_profile_id=OTHER)
    assert config.store.profile_path(OTHER).read_bytes() == before


# --- guidance scripts (F2) ----------------------------------------------------------------


def declare_rules(config, profile_id=PROFILE) -> Path:
    path = config.store.profile_path(profile_id)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["rules"] = {"employers": {}, "banned_tools": [], "summary_forbidden_verbs": None,
                     "visa_label": None, "home_countries": [], "local_permit_countries": []}
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path.parent


def alias_another_candidate(config) -> str:
    """A candidate folder that is a link to another candidate's folder."""
    from linked_store_support import link_directory

    link_directory(config.store.profile_dir("alias"), config.store.profile_dir(PROFILE).resolve())
    return "alias"


def test_capture_candidate_policy_runs_on_the_store(config):
    from scripts.capture_candidate_policy import capture

    directory = declare_rules(config)
    capture(config.store.root, PROFILE)
    assert (directory / "candidate_guidance_snapshot.json").is_file()


def test_capture_candidate_policy_refuses_an_alias_of_another_candidate(config):
    from scripts.capture_candidate_policy import capture

    directory = declare_rules(config)
    with pytest.raises(ValueError, match="outside the store"):
        capture(config.store.root, alias_another_candidate(config))
    assert not (directory / "candidate_guidance_snapshot.json").exists()


def test_migrate_candidate_guidance_runs_on_the_store(config, monkeypatch):
    from scripts import migrate_candidate_guidance as migration

    directory = declare_rules(config)
    (directory / "candidate_guidance_snapshot.json").write_text('{"version": 1}', encoding="utf-8")
    monkeypatch.setattr(migration, "convert", lambda archive, profile: {"version": 1})
    assert migration.migrate(config.store.root, PROFILE, check=True) == "ready"


def test_migrate_candidate_guidance_refuses_an_alias_of_another_candidate(config):
    from scripts import migrate_candidate_guidance as migration

    directory = declare_rules(config)
    (directory / "candidate_guidance_snapshot.json").write_text('{"version": 1}', encoding="utf-8")
    with pytest.raises(ValueError, match="alias"):
        migration.migrate(config.store.root, alias_another_candidate(config), check=True)
