"""WP0: logic moved out of the Streamlit files into services and the bridge.

Offline and synthetic. The re-render revision tests that compile PDFs are marked
``requires_latex``; the rest stub the renderers.
"""
import json
import re
import shutil
from pathlib import Path

import pytest

from config import Config
from services import application_render as render
from services.portal_answer_editor import (
    AnswerEditorError, add_public_source, can_use_snapshot, load_editor, parse_confirmed_facts,
    save_editor, split_pasted_questions,
)
from services.text_diff import word_diff
from ui import services_bridge as bridge

ROOT = Path(__file__).parent
PROFILE = "analyst_a"
JOB = "synthetic-job"


# --- word diff ---------------------------------------------------------------------------

def test_word_diff_segments_reproduce_both_texts():
    before, after = "Built reporting  dashboards daily", "Built weekly reporting dashboards"
    segments = word_diff(before, after)
    assert "".join(s["before"] for s in segments) == before
    assert "".join(s["after"] for s in segments) == after
    assert {s["op"] for s in segments} <= {"equal", "delete", "insert", "replace"}
    assert any(s["op"] != "equal" for s in segments)
    assert word_diff("same text", "same text") == [{"op": "equal", "before": "same text", "after": "same text"}]


def test_word_diff_is_plain_text_not_markup():
    segments = bridge.diff_words("<script>old</script>", "<b>new</b>")
    assert all("<ins>" not in s["after"] and "<del>" not in s["before"] for s in segments)
    assert segments[0]["before"] == "<script>old</script>"


# --- portal answer editor -----------------------------------------------------------------

@pytest.fixture
def application(tmp_path, profile_store, analyst_profile):
    config = Config.from_env().with_overrides(profile_store_dir=tmp_path)
    for profile_id in (PROFILE,):
        path = config.store.profile_path(profile_id)
        path.parent.mkdir(parents=True)
        path.write_bytes(profile_store.profile_path(profile_id).read_bytes())
    source = config.store.outputs_dir(PROFILE) / JOB / "source"
    source.mkdir(parents=True)
    (source / "profile_snapshot.json").write_text(analyst_profile.model_dump_json(), encoding="utf-8")
    shutil.copy2(ROOT / "fixtures/content/valid_content.json", source / "content.json")
    return config, source.parent


def test_split_and_parse_helpers():
    assert split_pasted_questions("Why?\nBe specific.\n\n  \nSalary?\r\n\r\nLast") == [
        "Why?\nBe specific.", "Salary?", "Last"]
    assert parse_confirmed_facts(" one \n\n two\n") == ("one", "two")


def test_public_source_is_validated_and_plain():
    assert add_public_source(" https://example.com/about ", " Excerpt ") == {
        "url": "https://example.com/about", "snippet": "Excerpt"}
    with pytest.raises(ValueError):
        add_public_source("ftp://example.com", "text")


def test_snapshot_usability(analyst_profile):
    assert can_use_snapshot(analyst_profile.model_dump())
    assert not can_use_snapshot({"summary_base": ["x"]})


def test_editor_save_and_reload_round_trip(application):
    config, _ = application
    empty = load_editor(config, PROFILE, JOB)
    assert empty["questions"] == [] and empty["revision"] is None
    questions = [
        {"id": "q1", "text": "Why us?", "max_characters": 500, "max_words": None, "notes": "n",
         "confirmed_facts": ("a fact",), "manual_only": False},
        {"id": "q2", "text": "Salary?", "manual_only": True},
    ]
    saved = save_editor(
        config, PROFILE, JOB, expected_revision=None, questions=questions,
        answers={"q1": "My answer", "q2": "   "},
        public_sources=[{"url": "https://example.com", "snippet": "Public"}],
    )
    assert saved["revision"] and saved["warnings"] == []
    again = load_editor(config, PROFILE, JOB)
    assert again["revision"] == saved["revision"]
    first, second = again["questions"]
    assert (first["id"], first["answer"], first["confirmed_facts"]) == ("q1", "My answer", ["a fact"])
    assert (second["answer"], second["manual_only"]) == ("", True)  # blank answers are not stored
    assert again["public_sources"] == [{"url": "https://example.com", "snippet": "Public"}]
    json.dumps(again)  # plain data


def test_editor_save_rejects_a_stale_revision(application):
    config, _ = application
    question = [{"id": "q1", "text": "Why?"}]
    save_editor(config, PROFILE, JOB, expected_revision=None, questions=question, answers={})
    with pytest.raises(ValueError, match="changed"):
        save_editor(config, PROFILE, JOB, expected_revision=None,
                    questions=[{"id": "q1", "text": "Changed"}], answers={})


def test_draft_wraps_provider_errors_in_a_displayable_error(application, monkeypatch):
    from services import provider as provider_module

    config, _ = application
    monkeypatch.setattr(provider_module, "build_provider",
                        lambda cfg: (_ for _ in ()).throw(provider_module.ProviderError("no key")))
    with pytest.raises(AnswerEditorError, match="no key"):
        bridge.answers_draft(config, PROFILE, JOB, [{"id": "q1", "text": "Why?"}])


def test_draft_returns_plain_data(application, monkeypatch):
    from services import provider as provider_module

    config, _ = application

    class Fake(provider_module.Provider):
        name = "openrouter"

        def generate(self, prompt, *, schema=None, max_tokens=None, model=None):
            return provider_module.ProviderResponse(
                json.dumps({"answers": [{"question_id": "q1", "text": "Drafted.",
                                         "evidence_ids": ["posting"], "missing_facts": []}]}),
                10, 5, reported_cost_usd=0.001, reported_model="fake")

    monkeypatch.setattr(provider_module, "build_provider", lambda cfg: Fake())
    (application[1] / "source" / "job_description.txt").write_text("Build dashboards.", encoding="utf-8")
    batch = bridge.answers_draft(config, PROFILE, JOB, [{"id": "q1", "text": "Why?"}])
    json.dumps(batch)
    assert batch["drafts"][0]["question_id"] == "q1"
    assert batch["usage"]["cost_source"] in ("reported", "estimated")


# --- layout preview rows ------------------------------------------------------------------

def test_layout_comparison_rows_put_existing_rules_first():
    report = {"page_count": 2, "blank_tails_mm": [36, 29],
              "baseline": {"page_count": 3, "blank_tails_mm": None}}
    assert bridge.layout_comparison_rows(report) == [
        {"label": "Existing layout rules", "page_count": 3, "blank_tails_mm": []},
        {"label": "Preview", "page_count": 2, "blank_tails_mm": [36, 29]},
    ]
    assert [r["label"] for r in bridge.layout_comparison_rows({"page_count": 1})] == ["Preview"]


def test_preview_translates_renderer_errors_to_value_error(monkeypatch):
    from renderers import LaTeXRendererError
    from services import application_layout_preview

    def boom(*args):
        raise LaTeXRendererError("compiler missing")

    monkeypatch.setattr(application_layout_preview, "preview_saved_cv_layout", boom)
    with pytest.raises(ValueError, match="compiler missing"):
        bridge.preview_saved_cv_layout(None, PROFILE, JOB)


# --- claims helpers ------------------------------------------------------------------------

def test_claim_limits_follow_the_target_type():
    from services.claim_acceptance import MAX_CONFIRMED_TEXT
    from services.suggested_claims import MAX_BULLET_CHARS, MAX_SKILL_CHARS

    skill, bullet = {"type": "skill"}, {"type": "experience"}
    assert bridge.claim_text_limit(skill) == MAX_SKILL_CHARS
    assert bridge.claim_text_limit(bullet) == MAX_BULLET_CHARS
    assert bridge.claim_profile_entry_limit(skill) == MAX_SKILL_CHARS
    assert bridge.claim_profile_entry_limit(bullet) == MAX_CONFIRMED_TEXT
    assert bridge.claim_cv_formats() == ["PDF", "Word", "Text"]
    assert bridge.claim_cv_filename("PDF") == "cv.pdf"


# --- render service: limits and edits (no renderer needed) ---------------------------------

def test_limit_warnings_match_the_cli_wording():
    assert render.cv_page_warning(2) is None
    assert "CV is 3 pages; the target is two." in render.cv_page_warning(3)
    assert render.cover_letter_page_warning(1) is None
    assert render.cover_letter_page_warning(2) == "Cover letter is 2 pages; the target is one."
    assert render.cover_letter_text_warning(4, 300) is None
    assert render.cover_letter_text_warning(3, 300) == "Cover letter target is four paragraphs of 290-310 words."
    assert render.cover_letter_text_warning(4, 311)


def test_edits_reject_unknown_documents_and_bad_shapes():
    with pytest.raises(ValueError, match="Cannot edit"):
        render._apply_edits({"cv": {}}, {"company_name": "x"})
    with pytest.raises(ValueError, match="object"):
        render._apply_edits({"cv": {}}, {"cv": "text"})
    original = {"cv": {"summary": ["a"], "skills": {}}}
    edited = render._apply_edits(original, {"cv": {"summary": ["b"]}, "role_title": "R"})
    assert edited["cv"] == {"summary": ["b"], "skills": {}} and edited["role_title"] == "R"
    assert original == {"cv": {"summary": ["a"], "skills": {}}}  # input untouched


def _snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_invalid_edit_raises_and_writes_nothing(application):
    config, folder = application
    before = _snapshot(folder)
    with pytest.raises(ValueError):
        bridge.render_revision(config, PROFILE, JOB, edits={"cv": {"summary": 5}})
    assert _snapshot(folder) == before and not (folder / "source" / render.REVISION_DIR).exists()


def test_validator_failures_are_reported_together_and_write_nothing(application, monkeypatch):
    config, folder = application
    monkeypatch.setattr(render, "validate_content", lambda data, profile: ["CV: invented skill"])
    before = _snapshot(folder)
    with pytest.raises(render.RenderValidationError) as caught:
        render.save_render_revision(config, PROFILE, JOB, edits={})
    assert caught.value.messages == ["CV: invented skill"]
    assert _snapshot(folder) == before


def test_stale_source_id_is_rejected(application):
    config, _ = application
    with pytest.raises(ValueError, match="changed"):
        render.save_render_revision(config, PROFILE, JOB, expected_source_id="not-current")
    assert bridge.render_source_id(config, PROFILE, JOB) == render.render_source_id(config, PROFILE, JOB)


def test_unknown_base_revision_is_rejected(application):
    config, _ = application
    with pytest.raises(ValueError, match="base revision"):
        render.save_render_revision(config, PROFILE, JOB, base_revision="1" * 19 + "-" + "a" * 10)


@pytest.mark.requires_latex
def test_revision_is_saved_beside_untouched_originals(application):
    config, folder = application
    (folder / "cv.pdf").write_bytes(b"original pdf")
    before = _snapshot(folder)
    source_id = bridge.render_source_id(config, PROFILE, JOB)
    record = bridge.render_revision(
        config, PROFILE, JOB, expected_source_id=source_id,
        edits={"role_title": "Analytical Engineer II"}, layout_preset="auto",
    )
    after = _snapshot(folder)
    assert {k: v for k, v in after.items() if k in before} == before  # originals byte-identical
    created = {k for k in after if k not in before}
    # The revision itself, plus human-friendly copies of its documents in Revisions/.
    assert all(k.startswith((f"source/{render.REVISION_DIR}/{record['id']}/", "Revisions/")) for k in created)
    copies = {k for k in created if k.startswith("Revisions/")}
    assert copies and all("_rev01_edited" in k for k in copies)
    assert record["base_source_id"] == source_id and record["source_id"] != source_id
    assert record["cv_pages"] in (1, 2) and record["artifacts"]
    assert bridge.render_revisions(config, PROFILE, JOB)[0]["id"] == record["id"]
    name = next(n for n in record["artifacts"] if n.endswith(".pdf"))
    assert bridge.render_revision_artifact(config, PROFILE, JOB, record["id"], name).startswith(b"%PDF")
    with pytest.raises(ValueError):
        bridge.render_revision_artifact(config, PROFILE, JOB, record["id"], "../../content.json")
    # the next edit is built on the newest version by default, and names it as its parent
    chained = bridge.render_revision(config, PROFILE, JOB, expected_source_id=record["source_id"], edits={})
    assert chained["base_revision"] == chained["parent"] == record["id"]
    # naming an older version forks the history from it
    forked = bridge.render_revision(config, PROFILE, JOB, base_revision=record["id"], edits={})
    assert forked["parent"] == record["id"]
    assert bridge.revision_timeline(config, PROFILE, JOB)[0]["id"] == forked["id"]


# --- no UI framework in the new modules ----------------------------------------------------

def test_new_modules_import_no_ui_framework():
    backend = ROOT.parent / "backend" / "services"
    for name in ("text_diff", "portal_answer_editor", "application_render"):
        source = (backend / f"{name}.py").read_text(encoding="utf-8")
        for framework in ("streamlit", "nicegui", "gradio", "flask", "fastapi"):
            assert not re.search(rf"^\s*(import|from) {framework}\b", source, re.M), (name, framework)
