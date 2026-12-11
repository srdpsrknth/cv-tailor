"""The cumulative revision chain (ADR 0032): parents, branching, legacy records, restore, the folder.

Offline and synthetic. Records are written by hand in the layout the save functions produce, and
the render path stubs the two renderers (a real compile is covered in ``test_wp0_services``).
"""
import json
import shutil
from pathlib import Path

import pytest

from config import Config
from services import application_render as render
from services import revision_files as files
from support import make_blank_pdf
from services import app_bridge as bridge

ROOT = Path(__file__).parent
PROFILE = "analyst_a"
JOB = "synthetic-job"
STEM = "2026_CV_alex_sample_analytical_engineer"
CLAIM_ID = "1764374400000000000-0123456789"
RENDER_ID = "1764374500000000000-abcdef0123"
LATER_RENDER_ID = "1764374600000000000-0a0a0a0a0a"


@pytest.fixture
def application(tmp_path, profile_store, analyst_profile):
    config = Config.from_env().with_overrides(profile_store_dir=tmp_path)
    path = config.store.profile_path(PROFILE)
    path.parent.mkdir(parents=True)
    path.write_bytes(profile_store.profile_path(PROFILE).read_bytes())
    folder = config.store.outputs_dir(PROFILE) / JOB
    source = folder / "source"
    source.mkdir(parents=True)
    (source / "profile_snapshot.json").write_text(analyst_profile.model_dump_json(), encoding="utf-8")
    shutil.copy2(ROOT / "fixtures/content/valid_content.json", source / "content.json")
    make_blank_pdf(folder / f"{STEM}.pdf", 2)
    return config, folder


@pytest.fixture
def stub_renderers(monkeypatch):
    """Stand in for LaTeX and the Word renderer: each writes small marker files and reports 2 pages."""

    def cv(cv, profile, folder, role, **kwargs):
        Path(folder, f"{STEM}.pdf").write_bytes(b"%PDF " + role.encode())
        Path(folder, f"{STEM}_upload.docx").write_bytes(b"PK " + role.encode())
        return render.RenderStep(pages=2)

    def letter(cl, profile, folder, role, **kwargs):
        Path(folder, "letter.docx").write_bytes(b"PK letter")
        return render.RenderStep(cover_letter_words=300, cover_letter_pdf_pages=None)

    monkeypatch.setattr(render, "render_cv_documents", cv)
    monkeypatch.setattr(render, "render_cover_letter_documents", letter)


def write_claim(folder, revision=CLAIM_ID, claim=1, **record):
    root = folder / "source" / "cv_revisions" / revision
    (root / "source").mkdir(parents=True)
    (root / "revision.json").write_text(json.dumps({"id": revision, "claim": claim, "pages": 2, **record}), encoding="utf-8")
    for name in ("cv.pdf", "cv.docx", "cv.txt"):
        (root / name).write_bytes(b"claim " + name.encode())
    (root / "source" / "content.json").write_text(json.dumps({"cv": {"summary": ["claim"]}}), encoding="utf-8")
    (root / "source" / "profile_snapshot.json").write_text("{}", encoding="utf-8")


def write_render(folder, revision=RENDER_ID, **record):
    root = folder / "source" / "render_revisions" / revision
    (root / "source").mkdir(parents=True)
    names = [f"{STEM}.pdf", f"{STEM}_upload.docx"]
    for name in names:
        (root / name).write_bytes(b"edited " + name.encode())
    (root / "revision.json").write_text(
        json.dumps({"id": revision, "source_id": "c" * 64, "artifacts": names, "cv_pages": 2, **record}), encoding="utf-8")
    (root / "source" / "content.json").write_text(json.dumps({"cv": {"summary": ["edited"]}}), encoding="utf-8")
    (root / "source" / "profile_snapshot.json").write_text("{}", encoding="utf-8")


def tree(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def rows(config):
    return {r["number"]: r for r in files.list_revisions(config, PROFILE, JOB)}


# --- the chain from legacy records -----------------------------------------------------------

def test_legacy_records_read_as_a_chain_without_rewriting_any_file(application):
    config, folder = application
    write_claim(folder)                                   # v1: built on the original draft
    write_render(folder, RENDER_ID)                       # v2: no base_revision, so the original
    write_claim(folder, "1764374550000000000-1111111111", claim=2)  # v3: after the claim v1
    write_render(folder, LATER_RENDER_ID, base_revision=RENDER_ID)  # v4: names its base
    before = {k: v for k, v in tree(folder).items() if not k.startswith("Revisions/")}
    listed = rows(config)
    assert [(n, r["parent_number"]) for n, r in sorted(listed.items())] == [(1, None), (2, None), (3, 1), (4, 2)]
    assert listed[3]["parent"] == CLAIM_ID and listed[1]["parent"] is None
    assert [r["number"] for r in files.list_revisions(config, PROFILE, JOB)] == [4, 3, 2, 1]  # newest first
    assert listed[1]["summary"] == "Added suggested addition S1 to the CV"
    assert listed[2]["summary"] == "Edited and re-rendered"
    # Reading migrates in memory only: no record was rewritten.
    assert {k: v for k, v in tree(folder).items() if not k.startswith("Revisions/")} == before


def test_a_parent_that_no_longer_exists_reads_as_the_original_draft(application):
    config, folder = application
    write_render(folder, base_revision="1764374000000000000-ffffffffff")
    assert rows(config)[1]["parent"] is None and rows(config)[1]["parent_number"] is None


def test_recorded_parent_and_summary_win_over_the_legacy_guess(application):
    config, folder = application
    write_claim(folder)
    write_render(folder, RENDER_ID, parent=None, kind="render", summary="Edited CV wording")
    write_claim(folder, "1764374550000000000-1111111111", claim=2, parent=None, summary="Added S2 to the CV")
    listed = rows(config)
    assert listed[3]["parent"] is None  # a recorded "no parent" is not replaced by the legacy guess
    assert listed[2]["summary"] == "Edited CV wording" and listed[3]["summary"] == "Added S2 to the CV"


def test_numbers_and_folder_names_do_not_change_for_legacy_applications(application):
    config, folder = application
    write_claim(folder)
    write_render(folder)
    files.sync_revision_files(config, PROFILE, JOB)
    assert sorted(p.name for p in (folder / "Revisions").iterdir()) == [
        f"{STEM}_rev01_with-S1.pdf", f"{STEM}_rev02_edited.pdf",
        f"{STEM}_upload_rev01_with-S1.docx", f"{STEM}_upload_rev01_with-S1.txt", f"{STEM}_upload_rev02_edited.docx"]


# --- building on the newest version, or on an older one --------------------------------------

def test_a_new_revision_is_built_on_the_newest_version_and_carries_its_changes(application, stub_renderers):
    config, folder = application
    first = bridge.render_revision(config, PROFILE, JOB, edits={"role_title": "Role One"})
    second = bridge.render_revision(
        config, PROFILE, JOB, edits={"cv": {"title": "Chain Title"}},
        expected_source_id=bridge.render_source_id(config, PROFILE, JOB))
    assert first["parent"] is None and first["kind"] == "render" and first["summary"] == "Edited job title"
    assert second["parent"] == first["id"] == second["base_revision"]
    assert second["summary"] == "Edited CV wording"
    content = bridge.revision_content(config, PROFILE, JOB, second["id"])["content"]
    assert content["role_title"] == "Role One" and content["cv"]["title"] == "Chain Title"
    listed = rows(config)
    assert (listed[2]["parent_number"], listed[1]["parent_number"]) == (1, None)


def test_a_claim_revision_is_built_on_the_newest_version_of_either_kind(application, monkeypatch):
    from services import claim_cv_revision as claim

    config, folder = application
    write_render(folder, RENDER_ID)
    seen = {}

    def fake_sources(config, profile_id, job_id, number, base_revision=None):
        row = files.resolve_base(config, profile_id, job_id, base_revision)
        seen["base"] = row["id"] if row else None
        return None, "src", {}, {}, None, ["a"], {}, {}, seen["base"]

    monkeypatch.setattr(claim, "_sources", fake_sources)
    assert claim.claim_cv_options(config, PROFILE, JOB, 1) == ("src", ["a"])
    assert seen["base"] == RENDER_ID  # the newest version, though it is not a claim revision
    claim.claim_cv_options(config, PROFILE, JOB, 1, "original")
    assert seen["base"] is None


def test_building_on_an_older_version_forks_the_history(application, stub_renderers):
    config, _ = application
    v1 = bridge.render_revision(config, PROFILE, JOB, edits={"role_title": "Role One"})
    v2 = bridge.render_revision(config, PROFILE, JOB, edits={"cv": {"title": "Second"}})
    v3 = bridge.render_revision(config, PROFILE, JOB, edits={"cv": {"title": "Branch"}}, base_revision=v1["id"])
    assert (v3["parent"], v3["base_revision"]) == (v1["id"], v1["id"])
    content = bridge.revision_content(config, PROFILE, JOB, v3["id"])["content"]
    assert content["role_title"] == "Role One" and content["cv"]["title"] == "Branch"  # v2's change is not in it
    listed = rows(config)
    assert [(n, listed[n]["parent_number"]) for n in (1, 2, 3)] == [(1, None), (2, 1), (3, 1)]
    # The branch is now the latest, so the next default revision builds on it, not on v2.
    v4 = bridge.render_revision(config, PROFILE, JOB, edits={})
    assert v4["parent"] == v3["id"] and v4["summary"] == "Re-rendered with no changes"
    assert v2["id"] != v4["parent"]


def test_the_original_draft_can_be_the_base_and_unknown_bases_are_refused(application, stub_renderers):
    config, _ = application
    bridge.render_revision(config, PROFILE, JOB, edits={"role_title": "Role One"})
    fresh = bridge.render_revision(config, PROFILE, JOB, edits={}, base_revision="original")
    assert fresh["parent"] is None
    assert bridge.revision_content(config, PROFILE, JOB, fresh["id"])["content"]["role_title"] == "Analytical Engineer"
    with pytest.raises(ValueError, match="base revision"):
        bridge.render_revision(config, PROFILE, JOB, edits={}, base_revision="1" * 19 + "-" + "a" * 10)


def test_the_source_id_follows_the_base(application, stub_renderers):
    config, _ = application
    original_id = bridge.render_source_id(config, PROFILE, JOB)
    first = bridge.render_revision(config, PROFILE, JOB, edits={"role_title": "Role One"})
    assert bridge.render_source_id(config, PROFILE, JOB) == first["source_id"] != original_id
    assert bridge.render_source_id(config, PROFILE, JOB, "original") == original_id
    with pytest.raises(ValueError, match="changed"):  # an edit made on the old latest is refused
        bridge.render_revision(config, PROFILE, JOB, edits={}, expected_source_id=original_id)


# --- restore -------------------------------------------------------------------------------

def test_restoring_a_revision_adds_a_copy_and_changes_nothing_else(application):
    config, folder = application
    write_claim(folder)
    write_render(folder)
    files.sync_revision_files(config, PROFILE, JOB)
    before = tree(folder)
    record = bridge.restore_revision(config, PROFILE, JOB, CLAIM_ID)
    after = tree(folder)
    assert {k: v for k, v in after.items() if k in before} == before  # nothing overwritten or deleted
    assert record["kind"] == "restore" and record["parent"] == CLAIM_ID
    listed = rows(config)
    assert listed[3]["id"] == record["id"] and listed[3]["label"] == "restored"
    assert listed[3]["parent_number"] == 1 and listed[3]["summary"] == "Restored version 1"
    saved = bridge.revision_content(config, PROFILE, JOB, record["id"])
    assert saved["content"] == {"cv": {"summary": ["claim"]}}
    # A claim revision's cv.* files come back under the application's own names, and are served.
    # F10: inside the revision folder they have short names; the readable names are recorded.
    assert sorted(record["artifacts"]) == ["cv.pdf", "cv_upload.docx", "cv_upload.txt"]
    assert record["display_names"]["cv.pdf"] == f"{STEM}.pdf"
    assert bridge.render_revision_artifact(config, PROFILE, JOB, record["id"], "cv.pdf") == b"claim cv.pdf"
    assert bridge.render_revision_artifact_name(config, PROFILE, JOB, record["id"], "cv.pdf") == f"{STEM}.pdf"
    assert (folder / "Revisions" / f"{STEM}_rev03_restored.pdf").read_bytes() == b"claim cv.pdf"


def test_restore_then_edit_builds_on_the_restored_copy(application, stub_renderers):
    config, _ = application
    v1 = bridge.render_revision(config, PROFILE, JOB, edits={"role_title": "Role One"})
    bridge.render_revision(config, PROFILE, JOB, edits={"role_title": "Role Two"})
    restored = bridge.restore_revision(config, PROFILE, JOB, v1["id"])
    assert restored["parent"] == v1["id"]
    nxt = bridge.render_revision(config, PROFILE, JOB, edits={})
    assert nxt["parent"] == restored["id"]
    assert bridge.revision_content(config, PROFILE, JOB, nxt["id"])["content"]["role_title"] == "Role One"


def test_restoring_the_original_draft_re_renders_it_as_a_new_revision(application, stub_renderers):
    config, folder = application
    bridge.render_revision(config, PROFILE, JOB, edits={"role_title": "Role One"})
    original_before = tree(folder / "source")["content.json"]
    record = bridge.restore_revision(config, PROFILE, JOB, "original")
    assert record["kind"] == "restore" and record["parent"] is None
    assert record["summary"] == "Restored the original draft"
    assert rows(config)[2]["label"] == "restored"
    assert tree(folder / "source")["content.json"] == original_before
    assert bridge.revision_content(config, PROFILE, JOB, record["id"])["content"]["role_title"] == "Analytical Engineer"


def test_restoring_an_unknown_version_is_refused(application):
    config, _ = application
    with pytest.raises(ValueError, match="could not be found"):
        bridge.restore_revision(config, PROFILE, JOB, "1" * 19 + "-" + "a" * 10)


# --- the Revisions folder action ---------------------------------------------------------------

def test_open_revisions_folder_launches_the_file_manager_on_that_folder(application, monkeypatch):
    config, folder = application
    write_render(folder)
    opened = []
    monkeypatch.setattr(files, "_launch_file_manager", opened.append)
    assert bridge.open_revisions_folder(config, PROFILE, JOB) == "Revisions"
    assert opened == [folder / "Revisions"]


def test_open_revisions_folder_says_so_when_there_is_nothing_to_open(application, monkeypatch):
    config, _ = application
    monkeypatch.setattr(files, "_launch_file_manager", lambda path: pytest.fail("must not launch"))
    with pytest.raises(ValueError, match="no Revisions folder"):
        bridge.open_revisions_folder(config, PROFILE, JOB)


def test_open_revisions_folder_reports_a_launcher_failure_in_plain_words(application, monkeypatch):
    config, folder = application
    write_render(folder)

    def broken(path):
        raise OSError("no desktop")

    monkeypatch.setattr(files, "_launch_file_manager", broken)
    with pytest.raises(ValueError, match="could not be opened"):
        bridge.open_revisions_folder(config, PROFILE, JOB)


@pytest.mark.parametrize("platform, expected", [("darwin", "open"), ("linux", "xdg-open")])
def test_the_launcher_uses_the_platform_command_without_a_shell(platform, expected, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(files.sys, "platform", platform)
    monkeypatch.setattr(files.subprocess, "Popen", lambda args, **kw: calls.append((args, kw)))
    files._launch_file_manager(tmp_path)
    assert calls[0][0] == [expected, str(tmp_path)] and not calls[0][1].get("shell")


def test_the_launcher_uses_startfile_on_windows(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(files.sys, "platform", "win32")
    monkeypatch.setattr(files.os, "startfile", started.append, raising=False)
    files._launch_file_manager(tmp_path)
    assert started == [str(tmp_path)]
