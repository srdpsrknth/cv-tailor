"""Profile edits (WP2): validated, backed up, atomic, comment-preserving. Offline, synthetic."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from services import profile_edit as pe  # noqa: E402
from services.profile_edit import ProfileEditError  # noqa: E402
from services.profile_store import (  # noqa: E402
    InvalidProfileIdError, ProfileStore, UnknownProfileError,
)
from services import app_bridge as bridge  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "profiles" / "synthetic_analyst.yaml"
OTHER = ROOT / "tests" / "fixtures" / "profiles" / "synthetic_marketer.yaml"
NOW = datetime(2026, 11, 29, 10, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def store(tmp_path):
    for profile_id, source in (("analyst_a", FIXTURE), ("marketer_b", OTHER)):
        folder = tmp_path / "profiles" / profile_id
        folder.mkdir(parents=True)
        shutil.copy2(source, folder / "profile.yaml")
    return ProfileStore.at(tmp_path)


@pytest.fixture
def config(store):
    return SimpleNamespace(store=store, profile_path=None, profile_id=None)


def path_of(store, profile_id="analyst_a"):
    return store.profile_path(profile_id)


def text_of(store, profile_id="analyst_a"):
    return path_of(store, profile_id).read_text(encoding="utf-8")


def data_of(store, profile_id="analyst_a"):
    return yaml.safe_load(text_of(store, profile_id))


def backups(store, profile_id="analyst_a"):
    return sorted(path_of(store, profile_id).parent.glob("profile.backup-*.yaml"))


def apply(store, ops, **kwargs):
    return pe.apply_profile_edit(store, "analyst_a", ops, now=NOW, **kwargs)


# --------------------------------------------------------------------------- round trip


def test_scalar_edit_keeps_comments_quoting_and_every_other_line(store):
    before = text_of(store)
    result = apply(store, [{"op": "set", "path": ["experience", 0, "role"], "value": "Lead Engineer"}])
    after = text_of(store)
    assert result.written and result.plan.approach == "targeted-edit"
    assert '    role: "Lead Engineer"' in after
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
    assert len(changed) == 1 and len(before.splitlines()) == len(after.splitlines())
    assert "# SYNTHETIC FIXTURE" in after and "# Deliberately has no bullets" in after
    assert pe.Profile(**yaml.safe_load(after)).experience[0].role == "Lead Engineer"


def test_job_search_defaults_preserve_legacy_serialization_and_accept_explicit_preferences():
    legacy = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    legacy["job_search"] = {"keywords": "clinical data", "country": "DE", "city": "", "remote_only": False}
    profile = pe.validate_profile_data(legacy)
    assert profile.model_dump()["languages"] == legacy["languages"]
    assert profile.model_dump()["job_search"] == legacy["job_search"]
    assert [language.cefr for language in profile.languages] == [None, None]
    saved = profile.job_search
    assert saved.seniority_preferences == []
    assert saved.include_uncertain_locations and saved.include_uncertain_eligibility
    assert not saved.english_only and not saved.show_ineligible

    legacy["job_search"].update({
        "seniority_preferences": ["werkstudent", "junior"],
        "english_only": True,
        "include_uncertain_locations": False,
        "include_uncertain_eligibility": False,
        "show_ineligible": True,
    })
    assert pe.validate_profile_data(legacy).model_dump()["job_search"] == legacy["job_search"]


@pytest.mark.parametrize(("path", "value"), [
    (["languages", 0, "cefr"], "C3"),
    (["job_search", "seniority_preferences"], ["director"]),
    (["job_search", "seniority_preferences"], ["junior", "junior"]),
])
def test_invalid_job_search_preferences_are_refused(store, path, value):
    before = text_of(store)
    with pytest.raises(ProfileEditError):
        apply(store, [{"op": "set", "path": path, "value": value}])
    assert text_of(store) == before
    assert not backups(store)


def test_cefr_suggestions_require_individual_confirmation_and_preserve_legacy_text(store):
    profile_path = path_of(store)
    before = text_of(store).replace('name: "German"\n    proficiency: "Basic"',
                                    'name: "Deutsch"\n    proficiency: "Basic (A2)"  # preserve')
    profile_path.write_text(before, encoding="utf-8")
    legacy = data_of(store)["languages"]
    assert pe.validate_profile_data(data_of(store)).languages[1].canonical_name == "German"
    operations = [{"op": "set", "path": ["identity", "tagline"], "value": "Synthetic candidate"}]

    plan = pe.plan_profile_edit(store, "analyst_a", operations)
    assert text_of(store) == before
    assert "cefr:" not in plan.diff
    suggestions = plan.as_dict()["language_cefr_suggestions"]
    assert [(item["name"], item["canonical_name"], item["cefr"]) for item in suggestions] == [
        ("Deutsch", "German", "A2"),
    ]
    apply(store, operations, expected_base_sha256=plan.base_sha256)
    assert data_of(store)["languages"] == legacy

    confirmation = [suggestions[0]["operation"]]
    confirmed_plan = pe.plan_profile_edit(store, "analyst_a", confirmation)
    result = apply(store, confirmation, expected_base_sha256=confirmed_plan.base_sha256)
    assert result.written and result.plan.approach == "targeted-edit"
    assert 'proficiency: "Basic (A2)"  # preserve' in text_of(store)
    languages = data_of(store)["languages"]
    assert languages == [legacy[0], {**legacy[1], "cefr": "A2"}]
    assert pe.validate_profile_data(data_of(store)).languages[1].cefr == "A2"
    assert result.plan.language_cefr_suggestions == []


def test_ambiguous_proficiency_stays_unknown():
    data = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    data["languages"] = [
        {"name": "English", "proficiency": "B2–C1"},
        {"name": "Deutsch", "proficiency": "Native"},
        {"name": "Französisch", "proficiency": "Upper-intermediate"},
    ]
    suggestions = pe.language_cefr_suggestions(pe.validate_profile_data(data))
    assert [(item["index"], item["canonical_name"], item["cefr"]) for item in suggestions] == [
        (2, "French", "B2"),
    ]


@pytest.mark.parametrize(("proficiency", "expected"), [
    ("b2", "B2"),
    ("Current CEFR level: B1", "B1"),
    ("Intermediate (B1)", "B1"),
    ("A2 (basic)", "A2"),
    ("Studying toward B2", None),
    ("Intermediate (target B2)", None),
    ("C1 exam prep", None),
    ("C1 (exam prep)", None),
    ("Not yet B2", None),
    ("I have not reached B2", None),
    ("B2 (not yet)", None),
])
def test_cefr_suggestions_require_a_present_proficiency(proficiency, expected):
    data = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    data["languages"] = [{"name": "Deutsch", "proficiency": proficiency}]
    suggestions = pe.language_cefr_suggestions(pe.validate_profile_data(data))
    assert [item["cefr"] for item in suggestions] == ([] if expected is None else [expected])


def test_trailing_comment_survives_a_scalar_edit(store):
    path = path_of(store)
    path.write_text(path.read_text(encoding="utf-8").replace('role: "Analytical Engineer"',
                                             'role: "Analytical Engineer"  # keep'), encoding="utf-8")
    apply(store, [{"op": "set", "path": ["experience", 0, "role"], "value": "Lead"}])
    assert 'role: "Lead"  # keep' in text_of(store)


def test_insert_remove_and_move_preserve_comments(store):
    ops = [
        {"op": "insert", "path": ["experience", 1, "bullets"], "value": "A new confirmed bullet.", "index": 1},
        {"op": "insert", "path": ["skills", "collaboration"], "value": "Mentoring"},
        {"op": "remove", "path": ["certifications", 0]},
        {"op": "move", "path": ["experience"], "from": 1, "to": 0},
    ]
    result = apply(store, ops)
    after = text_of(store)
    assert result.plan.approach == "targeted-edit" and result.plan.warnings == []
    assert "# SYNTHETIC FIXTURE" in after
    assert "# Deliberately has no bullets" in after  # the comment travels with its entry
    data = data_of(store)
    assert [e["company"] for e in data["experience"]][:2] == ["Contoso Metrics Ltd", "Northwind Analytics GmbH"]
    assert data["experience"][0]["bullets"][1] == "A new confirmed bullet."
    assert data["skills"]["collaboration"][-1] == "Mentoring"
    assert data["certifications"] == ["Synthetic Reporting Qualification"]


def test_new_entries_and_missing_sections_are_added_in_place(store):
    ops = [
        {"op": "insert", "path": ["experience"], "value": {
            "company": "Example Co", "role": "Analyst", "start_date": "2019-01", "end_date": "2019-12"}},
        {"op": "insert", "path": ["publications"], "value": "A synthetic citation."},
        {"op": "set", "path": ["skills", "new_category"], "value": ["Item one", "Item two"]},
        {"op": "set", "path": ["letter", "sign_off"], "value": "Kind regards,"},
    ]
    result = apply(store, ops)
    assert result.plan.approach == "targeted-edit"
    data = data_of(store)
    assert data["experience"][-1]["company"] == "Example Co"
    assert data["publications"] == ["A synthetic citation."]
    assert data["skills"]["new_category"] == ["Item one", "Item two"]
    assert data["letter"] == {"sign_off": "Kind regards,"}
    assert "# SYNTHETIC FIXTURE" in text_of(store)


def test_section_order_and_visibility_and_rules(store):
    ops = pe.section_order_operations(order=["skills", "experience"], hidden=["languages", "summary"])
    ops.append({"op": "set", "path": ["rules", "country_overrides", "DE"], "value": {
        "work_authorization": "Synthetic permit", "requires_employer_support": False}})
    ops.append({"op": "set", "path": ["rules", "banned_tools"], "value": ["Fortran"]})
    apply(store, ops)
    profile = pe.Profile(**data_of(store))
    assert profile.visible_cv_sections()[:2] == ("skills", "experience")
    assert "languages" not in profile.visible_cv_sections()
    assert profile.rules.country_overrides["DE"].requires_employer_support is False
    assert profile.rules.banned_tools == ["Fortran"]
    # reorder again and unhide: lists shrink and change in place
    apply(store, pe.section_order_operations(order=["education"], hidden=[]))
    profile = pe.Profile(**data_of(store))
    assert profile.cv_hidden_sections == [] and profile.cv_section_order == ["education"]


def test_editing_an_entry_while_inserting_another_keeps_its_place(store):
    ops = [
        {"op": "set", "path": ["experience", 1, "role"], "value": "Senior BI Analyst"},
        {"op": "insert", "path": ["experience"], "index": 0, "value": {
            "company": "Example Co", "role": "Analyst", "start_date": "2019-01", "end_date": "2019-12"}},
    ]
    result = apply(store, ops)
    assert result.plan.approach == "targeted-edit"
    companies = [e["company"] for e in data_of(store)["experience"]]
    assert companies[:3] == ["Example Co", "Northwind Analytics GmbH", "Contoso Metrics Ltd"]
    assert "# Deliberately has no bullets" in text_of(store)


def test_unhandled_shapes_fall_back_to_full_dump_with_a_warning(store):
    path = path_of(store)
    path.write_text(path.read_text(encoding="utf-8").replace('role: "Analytical Engineer"',
                                             'role: >-\n      Analytical\n      Engineer'), encoding="utf-8")
    result = apply(store, [{"op": "set", "path": ["experience", 0, "role"], "value": "Lead"}])
    assert result.plan.approach == "full-dump" and "drops comments" in result.plan.warnings[0]
    assert data_of(store)["experience"][0]["role"] == "Lead"
    assert len(backups(store)) == 1 and "# SYNTHETIC FIXTURE" in backups(store)[0].read_text(encoding="utf-8")


@pytest.mark.parametrize("newline", ["\r\n"])
def test_crlf_files_stay_crlf(store, newline):
    path = path_of(store)
    path.write_bytes(path.read_text(encoding="utf-8").replace("\n", newline).encode())
    result = apply(store, [
        {"op": "insert", "path": ["experience", 0, "bullets"], "value": "Another confirmed bullet."},
        {"op": "set", "path": ["experience", 0, "role"], "value": "Lead"},
    ])
    raw = path.read_bytes()
    assert result.plan.approach == "targeted-edit"
    assert raw.count(b"\r\n") == raw.count(b"\n")
    assert b"Another confirmed bullet." in raw


def test_bom_is_preserved(store):
    path = path_of(store)
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    apply(store, [{"op": "set", "path": ["identity", "tagline"], "value": "New tagline"}])
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert data_of(store)["identity"]["tagline"] == "New tagline"


@pytest.mark.parametrize("ops", [
    [{"op": "set", "path": ["identity", "location"], "value": "Elsewhere"}],
    [{"op": "remove", "path": ["identity", "phone"]}],
    [{"op": "remove", "path": ["experience", 1]}, {"op": "remove", "path": ["experience", 0, "bullets", 0]}],
    [{"op": "set", "path": ["experience", 0, "bullets"], "value": []}],
    [{"op": "set", "path": ["experience", 2, "bullets"], "value": ["Now has one."]}],
    [{"op": "set", "path": ["skills", "core_analytics"], "value": ["Only one"]}],
    [{"op": "move", "path": ["skills", "core_analytics"], "from": 0, "to": 3}],
    [{"op": "remove", "path": ["skills", "collaboration"]}],
    [{"op": "set", "path": ["education", 0, "end_year"], "value": 2021}],
    [{"op": "set", "path": ["education", 0, "ongoing"], "value": True},
     {"op": "remove", "path": ["education", 0, "end_year"]}],
    [{"op": "set", "path": ["summary_base"], "value": ["One.", "Two."]}],
])
def test_every_edit_round_trips_to_exactly_the_intended_data(store, ops):
    expected = data_of(store)
    for number, op in enumerate(ops, 1):
        pe._apply_operation(expected, op, number)
    apply(store, ops)
    assert data_of(store) == expected
    pe.Profile(**data_of(store))


# --------------------------------------------------------------------------- dry run


def test_plan_describes_the_exact_change_and_writes_nothing(store):
    before = path_of(store).read_bytes()
    plan = pe.plan_profile_edit(store, "analyst_a", [
        {"op": "set", "path": ["experience", 0, "role"], "value": "Lead"},
        {"op": "insert", "path": ["certifications"], "value": "New certificate"},
    ])
    assert path_of(store).read_bytes() == before and backups(store) == []
    assert not list(path_of(store).parent.glob("*.tmp"))
    assert plan.changed and plan.base_sha256 == hashlib.sha256(before).hexdigest()
    kinds = {(c["path"], c["kind"]) for c in plan.changes}
    assert ("experience[0].role", "changed") in kinds and ("certifications[2]", "added") in kinds
    assert '+    role: "Lead"' in plan.diff and "-    role:" in plan.diff
    json.dumps(plan.as_dict())  # JSON-ready for the API


def test_no_op_edit_writes_no_file_and_no_backup(store):
    before = path_of(store).read_bytes()
    result = apply(store, [{"op": "set", "path": ["identity", "location"], "value": "Sampletown, Germany"}])
    assert not result.written and not result.plan.changed
    assert path_of(store).read_bytes() == before and backups(store) == []


# --------------------------------------------------------------------------- backup and rollback


def test_backup_is_written_first_with_the_original_bytes(store):
    original = path_of(store).read_bytes()
    result = apply(store, [{"op": "set", "path": ["identity", "tagline"], "value": "T"}])
    assert result.backup.name == "profile.backup-20261129-100000.yaml"
    assert result.backup.read_bytes() == original
    second = apply(store, [{"op": "set", "path": ["identity", "tagline"], "value": "U"}])
    assert second.backup != result.backup and second.backup.exists()  # same second: never overwritten
    assert len(backups(store)) == 2


def test_failed_validation_after_write_restores_the_original(store, monkeypatch):
    original = path_of(store).read_bytes()
    import services.profile_loader as loader

    def broken(path):
        raise ValueError("simulated reload failure")

    monkeypatch.setattr(loader, "load_profile", broken)
    with pytest.raises(ProfileEditError, match="original was restored"):
        apply(store, [{"op": "set", "path": ["identity", "tagline"], "value": "T"}])
    assert path_of(store).read_bytes() == original
    assert len(backups(store)) == 1 and not list(path_of(store).parent.glob("*.tmp"))


def test_failed_replace_leaves_the_profile_untouched(store, monkeypatch):
    original = path_of(store).read_bytes()
    real = os.replace
    calls = []

    def flaky(src, dst):
        calls.append(dst)
        if len(calls) == 1:
            raise OSError("disk full")
        return real(src, dst)

    monkeypatch.setattr(pe.os, "replace", flaky)
    with pytest.raises(ProfileEditError, match="restored"):
        apply(store, [{"op": "set", "path": ["identity", "tagline"], "value": "T"}])
    assert path_of(store).read_bytes() == original
    assert not list(path_of(store).parent.glob("*.tmp"))


def test_a_changed_file_since_the_plan_is_refused(store):
    plan = pe.plan_profile_edit(store, "analyst_a", [{"op": "set", "path": ["identity", "tagline"], "value": "T"}])
    path = path_of(store)
    path.write_text(path.read_text(encoding="utf-8") + "\n# edited elsewhere\n", encoding="utf-8")
    with pytest.raises(ProfileEditError, match="changed since"):
        apply(store, [{"op": "set", "path": ["identity", "tagline"], "value": "T"}],
              expected_base_sha256=plan.base_sha256)
    assert "# edited elsewhere" in text_of(store) and backups(store) == []


# --------------------------------------------------------------------------- refusals


@pytest.mark.parametrize("op, message", [
    ({"op": "set", "path": ["identity", "nickname"], "value": "x"}, "does not exist in the profile format"),
    ({"op": "set", "path": ["experience", 0, "end_date"], "value": None}, "experience[0].end_date"),
    ({"op": "remove", "path": ["identity", "email"]}, "identity.email"),
    ({"op": "set", "path": ["cv_section_order"], "value": ["skills", "skills"]}, "must not repeat"),
    ({"op": "set", "path": ["cv_section_order"], "value": ["summary"]}, "cv_section_order"),
    ({"op": "set", "path": ["rules", "country_overrides", "DE"], "value": {"made_up": 1}}, "does not exist"),
    ({"op": "set", "path": ["version"], "value": "9"}, "cannot be edited"),
    ({"op": "set", "path": ["favourite_colour"], "value": "blue"}, "not a profile field"),
    ({"op": "set", "path": ["experience", 9, "role"], "value": "x"}, "out of range"),
    ({"op": "insert", "path": ["experience", 0, "bullets"], "value": "x", "index": 99}, "outside 0.."),
    ({"op": "insert", "path": ["identity"], "value": "x"}, "not a list"),
    ({"op": "move", "path": ["experience"], "from": 0, "to": 7}, "'to'"),
    ({"op": "remove", "path": ["skills", "nope"]}, "does not exist"),
    ({"op": "delete", "path": ["skills"]}, "'op' must be one of"),
    ({"op": "set", "path": [], "value": 1}, "non-empty list"),
    ({"op": "set", "path": ["identity", "tagline"]}, "needs a value"),
    ({"op": "set", "path": ["identity", "tagline"], "value": {1: 2}}, "must be text"),
    ({"op": "set", "path": ["identity", "tagline"], "value": object()}, "unsupported value"),
    ({"op": "insert", "path": ["standalone_projects"], "value": {"name": "P"}}, None),
])
def test_invalid_edits_are_refused_with_a_clear_message_and_nothing_written(store, op, message):
    before = path_of(store).read_bytes()
    if message is None:  # valid on its own; a duplicate name is the refusal
        apply(store, [op])
        before = path_of(store).read_bytes()
        message = "unique"
    with pytest.raises(ProfileEditError, match=message.replace("[", r"\[").replace("]", r"\]")) as error:
        apply(store, [op])
    assert error.value.problems and all("message" in p for p in error.value.problems)
    assert path_of(store).read_bytes() == before
    assert len(backups(store)) <= 1  # only the setup edit of the duplicate case may have one


def test_problems_name_the_field_for_inline_display(store):
    with pytest.raises(ProfileEditError) as error:
        pe.plan_profile_edit(store, "analyst_a", [
            {"op": "set", "path": ["experience", 0, "start_date"], "value": None},
            {"op": "set", "path": ["education", 0, "end_year"], "value": None},
        ])
    paths = {p["path"] for p in error.value.problems}
    assert "experience[0].start_date" in paths and "education[0]" in paths


def test_no_operations_is_refused(store):
    with pytest.raises(ProfileEditError, match="No edits"):
        pe.plan_profile_edit(store, "analyst_a", [])


def test_a_broken_profile_can_be_repaired_but_the_edit_must_fix_it(store):
    path = path_of(store)
    path.write_text(path.read_text(encoding="utf-8").replace('    end_date: "present"\n', ""), encoding="utf-8")
    with pytest.raises(ProfileEditError):
        pe.plan_profile_edit(store, "analyst_a", [{"op": "set", "path": ["identity", "tagline"], "value": "T"}])
    plan = pe.plan_profile_edit(store, "analyst_a", [
        {"op": "set", "path": ["experience", 0, "end_date"], "value": "present"}])
    assert plan.changed and "did not validate before" in plan.warnings[0]


# --------------------------------------------------------------------------- profile ids


@pytest.mark.parametrize("bad", [None, "", "   ", "../analyst_a", "Analyst_A", "a/b"])
def test_service_refuses_missing_or_malformed_ids(store, bad):
    with pytest.raises(InvalidProfileIdError):
        pe.plan_profile_edit(store, bad, [{"op": "set", "path": ["identity", "tagline"], "value": "T"}])


def test_unknown_profile_is_refused_and_nothing_is_created(store):
    with pytest.raises(UnknownProfileError):
        pe.apply_profile_edit(store, "ghost", [{"op": "set", "path": ["identity", "tagline"], "value": "T"}])
    assert not (store.profiles_dir / "ghost").exists()


def test_other_candidates_are_never_touched(store):
    other = path_of(store, "marketer_b").read_bytes()
    apply(store, [{"op": "set", "path": ["identity", "tagline"], "value": "T"}])
    assert path_of(store, "marketer_b").read_bytes() == other and backups(store, "marketer_b") == []


# --------------------------------------------------------------------------- sidecar status


def voice_path(store):
    return path_of(store).with_name("writing_style.json")


def guidance_path(store):
    return path_of(store).with_name("candidate_guidance.json")


def test_status_absent(config):
    status = pe.profile_sidecar_status(config, "analyst_a")
    for key in ("writing_voice", "candidate_guidance"):
        assert status[key]["state"] == "absent" and status[key]["present"] is False
        assert status[key]["valid"] is None and status[key]["problem"] is None


def test_status_valid_has_a_summary_without_the_text(config, store):
    voice_path(store).write_text(json.dumps({
        "version": 1, "tone": "SECRET-TONE-WORDING", "preferences": ["a", "b"], "avoid": ["c"],
        "sign_off": "Best"}), encoding="utf-8")
    guidance_path(store).write_text(json.dumps({
        "version": 1, "cv": ["x"], "cover_letter": ["y", "z"], "acronyms": ["SQL"]}), encoding="utf-8")
    status = pe.profile_sidecar_status(config, "analyst_a")
    assert status["writing_voice"]["state"] == "valid" and status["writing_voice"]["valid"] is True
    assert "2 preference(s)" in status["writing_voice"]["summary"]
    assert "2 cover letter" in status["candidate_guidance"]["summary"]
    assert "SECRET" not in json.dumps(status)


def test_status_invalid_reports_why(config, store):
    voice_path(store).write_text('{"version": 2}', encoding="utf-8")
    guidance_path(store).write_text("not json", encoding="utf-8")
    status = pe.profile_sidecar_status(config, "analyst_a")
    assert status["writing_voice"]["state"] == "invalid" and status["writing_voice"]["valid"] is False
    assert "version 1" in status["writing_voice"]["problem"]
    assert status["candidate_guidance"]["state"] == "invalid" and status["candidate_guidance"]["problem"]


def test_status_is_read_only_and_per_profile(config, store):
    voice_path(store).write_text('{"version": 1, "tone": "calm"}', encoding="utf-8")
    pe.profile_sidecar_status(config, "analyst_a")
    assert pe.profile_sidecar_status(config, "marketer_b")["writing_voice"]["state"] == "absent"
    assert sorted(p.name for p in path_of(store).parent.iterdir()) == ["profile.yaml", "writing_style.json"]


@pytest.mark.parametrize("bad", [None, "", "../x"])
def test_status_fails_closed(config, bad):
    with pytest.raises(InvalidProfileIdError):
        pe.profile_sidecar_status(config, bad)
    with pytest.raises(UnknownProfileError):
        pe.profile_sidecar_status(config, "ghost")


# --------------------------------------------------------------------------- bridge


def test_bridge_plan_apply_status(config, store):
    ops = [{"op": "set", "path": ["identity", "tagline"], "value": "Via the bridge"}]
    plan = bridge.plan_profile_edit(config, "analyst_a", ops)
    assert plan.changed and data_of(store)["identity"]["tagline"] != "Via the bridge"
    result = bridge.apply_profile_edit(config, "analyst_a", ops, expected_base_sha256=plan.base_sha256)
    assert result.written and data_of(store)["identity"]["tagline"] == "Via the bridge"
    assert bridge.profile_sidecar_status(config, "analyst_a")["writing_voice"]["state"] == "absent"


@pytest.mark.parametrize("bad", [None, "", "  ", "../analyst_a"])
def test_bridge_never_falls_back_to_a_configured_profile(config, store, bad):
    config.profile_id = "analyst_a"
    ops = [{"op": "set", "path": ["identity", "tagline"], "value": "T"}]
    for call in (bridge.plan_profile_edit, bridge.apply_profile_edit):
        with pytest.raises(InvalidProfileIdError):
            call(config, bad, ops)
    with pytest.raises(InvalidProfileIdError):
        bridge.profile_sidecar_status(config, bad)
    assert backups(store) == []


def test_bridge_unknown_profile(config):
    with pytest.raises(UnknownProfileError):
        bridge.plan_profile_edit(config, "ghost", [{"op": "set", "path": ["identity", "tagline"], "value": "T"}])


def test_module_imports_no_ui_framework():
    source = (ROOT / "backend" / "services" / "profile_edit.py").read_text(encoding="utf-8")
    for name in ("fastapi", "starlette"):
        assert f"import {name}" not in source and f"from {name}" not in source
