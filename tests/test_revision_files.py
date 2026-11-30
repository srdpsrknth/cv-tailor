"""The human-friendly ``Revisions`` folder: naming, numbering, backfill and isolation.

Offline and synthetic. Revisions are written by hand in the layout the save functions
produce, so no renderer runs.
"""
import json

import pytest

from config import Config
from services import revision_files as files
from support import make_blank_pdf
from services import app_bridge as bridge

PROFILE = "analyst_a"
JOB = "synthetic-job"
STEM = "2026_CV_alex_sample_analytical_engineer"
LETTER = "2026_Cover_Letter_alex_cover_letter"
CLAIM_ID = "1764374400000000000-0123456789"
RENDER_ID = "1764374500000000000-abcdef0123"
EARLY_RENDER_ID = "1764374300000000000-fedcba9876"
UNKNOWN_ID = "0" * 19 + "-" + "a" * 10


@pytest.fixture
def application(tmp_path):
    config = Config.from_env().with_overrides(profile_store_dir=tmp_path)
    folder = config.store.outputs_dir(PROFILE) / JOB
    (folder / "source").mkdir(parents=True)
    make_blank_pdf(folder / f"{STEM}.pdf", 2)
    make_blank_pdf(folder / f"{LETTER}.pdf", 1)
    (folder / f"{STEM}_upload.docx").write_bytes(b"PK original word")
    (folder / "source" / "content.json").write_text("{}", encoding="utf-8")
    return config, folder


def add_claim(folder, revision=CLAIM_ID, claim=1):
    root = folder / "source" / "cv_revisions" / revision
    (root / "source").mkdir(parents=True)
    (root / "revision.json").write_text(json.dumps({"id": revision, "claim": claim, "pages": 2}), encoding="utf-8")
    (root / "cv.pdf").write_bytes(b"%PDF claim")
    (root / "cv.docx").write_bytes(b"PK claim word")
    (root / "cv.txt").write_bytes(b"claim text")
    (root / "source" / "content.json").write_text(json.dumps({"cv": {"summary": ["claim"]}}), encoding="utf-8")
    (root / "source" / "profile_snapshot.json").write_text(json.dumps({"identity": {}}), encoding="utf-8")
    return root


def add_render(folder, revision=RENDER_ID):
    root = folder / "source" / "render_revisions" / revision
    (root / "source").mkdir(parents=True)
    names = [f"{STEM}.pdf", f"{STEM}_upload.docx", f"{STEM}_upload.txt", f"{LETTER}.docx", f"{LETTER}.pdf"]
    for name in names:
        (root / name).write_bytes(b"edited " + name.encode())
    (root / "revision.json").write_text(
        json.dumps({"id": revision, "source_id": "c" * 64, "artifacts": sorted(names)}), encoding="utf-8")
    (root / "source" / "content.json").write_text(json.dumps({"cv": {"summary": ["edited"]}}), encoding="utf-8")
    (root / "source" / "profile_snapshot.json").write_text("{}", encoding="utf-8")
    return root


def revision_names(folder):
    return sorted(p.name for p in (folder / "Revisions").iterdir())


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_a_claim_revision_is_published_under_the_originals_names(application):
    config, folder = application
    add_claim(folder)
    assert bridge.claim_cv_revisions(config, PROFILE, JOB)[0]["id"] == CLAIM_ID  # listing backfills
    assert revision_names(folder) == [
        f"{STEM}_rev01_with-S1.pdf", f"{STEM}_upload_rev01_with-S1.docx", f"{STEM}_upload_rev01_with-S1.txt"]
    assert (folder / "Revisions" / f"{STEM}_rev01_with-S1.pdf").read_bytes() == b"%PDF claim"


def test_publish_one_revision_copies_only_that_revision(application):
    config, folder = application
    add_claim(folder)
    add_render(folder)
    names = files.publish_revision(config, PROFILE, JOB, RENDER_ID)
    assert names and all("_rev02_edited" in n for n in names)
    assert not any("rev01" in n for n in revision_names(folder))
    assert files.publish_revision(config, PROFILE, JOB, UNKNOWN_ID) == []


def test_numbering_follows_creation_time_across_both_kinds(application):
    config, folder = application
    add_claim(folder)
    add_render(folder)
    add_render(folder, EARLY_RENDER_ID)
    files.sync_revision_files(config, PROFILE, JOB)
    names = revision_names(folder)
    assert f"{STEM}_rev01_edited.pdf" in names
    assert f"{STEM}_rev02_with-S1.pdf" in names
    assert f"{STEM}_rev03_edited.pdf" in names
    assert f"{LETTER}_rev03_edited.docx" in names  # letter files travel too
    assert names == sorted(names)
    timeline = files.list_revisions(config, PROFILE, JOB)
    assert [(r["number"], r["kind"], r["label"]) for r in timeline] == [
        (3, "render", "edited"), (2, "claim", "with-S1"), (1, "render", "edited")]
    assert timeline[1]["claim"] == 1 and timeline[0]["claim"] is None
    assert timeline[1]["saved_at"].startswith("2025-11-29T00:00:00")


def test_sync_is_idempotent_and_never_overwrites_or_deletes(application):
    config, folder = application
    add_claim(folder)
    assert files.sync_revision_files(config, PROFILE, JOB) == 3
    before = snapshot(folder)
    assert files.sync_revision_files(config, PROFILE, JOB) == 0
    assert snapshot(folder) == before
    # An owner's edit to a copy, and a file of their own, survive a later sync.
    mine = folder / "Revisions" / f"{STEM}_rev01_with-S1.pdf"
    mine.write_bytes(b"edited by the owner")
    (folder / "Revisions" / "notes.txt").write_text("keep me", encoding="utf-8")
    add_render(folder)
    assert files.sync_revision_files(config, PROFILE, JOB) == 5
    assert mine.read_bytes() == b"edited by the owner"
    assert (folder / "Revisions" / "notes.txt").read_text(encoding="utf-8") == "keep me"
    assert not list((folder / "Revisions").glob(".*"))  # no half-written scratch files left


def test_the_internal_copies_and_originals_are_never_touched(application):
    config, folder = application
    add_claim(folder)
    add_render(folder)
    before = snapshot(folder)
    files.sync_revision_files(config, PROFILE, JOB)
    after = snapshot(folder)
    assert {k: v for k, v in after.items() if k in before} == before
    assert all(k.startswith("Revisions/") for k in after.keys() - before.keys())


def test_revisions_is_not_an_artifact_and_does_not_reach_the_document_checks(application):
    config, folder = application
    add_claim(folder)
    files.sync_revision_files(config, PROFILE, JOB)
    listed = {a["name"] for a in bridge.list_artifacts(folder)}
    assert listed == {f"{STEM}.pdf", f"{LETTER}.pdf", f"{STEM}_upload.docx"}
    from services.application_review import _document_files

    assert not any("rev01" in p.name for p in _document_files(folder.resolve()))


def test_a_failed_copy_never_fails_the_save(application, monkeypatch):
    config, folder = application
    add_claim(folder)

    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(files.shutil, "copy2", broken)
    files.publish_revision_quietly(config, PROFILE, JOB, CLAIM_ID)  # no exception
    assert not (folder / "Revisions").exists() or not revision_names(folder)


def test_a_symlinked_revisions_folder_is_refused(application, tmp_path):
    config, folder = application
    add_claim(folder)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (folder / "Revisions").symlink_to(elsewhere, target_is_directory=True)
    files.sync_revision_files(config, PROFILE, JOB)
    assert list(elsewhere.iterdir()) == []


def test_revision_content_is_read_from_the_saved_revision(application):
    config, folder = application
    add_claim(folder)
    add_render(folder)
    claim = files.read_revision_content(config, PROFILE, JOB, CLAIM_ID)
    assert claim["content"]["cv"]["summary"] == ["claim"]
    assert files.read_revision_content(config, PROFILE, JOB, RENDER_ID)["content"]["cv"]["summary"] == ["edited"]
    with pytest.raises(ValueError):
        files.read_revision_content(config, PROFILE, JOB, UNKNOWN_ID)
