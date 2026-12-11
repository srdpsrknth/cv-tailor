"""Safe writes into the synced store folders (ONEDRIVE_SYNC_PLAN S3, F5, F9).

Crash simulations: a failure between writing and replacing, or in the middle of a render, leaves
no partial file in the synced folders and loses nothing. Runs on plain and linked stores.
Offline and synthetic; the renderers are stubbed.
"""
from __future__ import annotations

import errno
import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from config import Config
from services import application_render as render
from services import safe_files
from services.application_store import write_json
from support import load_profile, make_blank_pdf

ROOT = Path(__file__).resolve().parents[1]
PROFILE = "analyst_a"
JOB = "job1"
STEM = "2026_CV_alex_sample_analytical_engineer"


def tree(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture
def application(any_store_layout):
    config = Config.from_env(load_env_file=False, overrides={"profile_store_dir": any_store_layout, "profile_id": PROFILE})
    folder = config.store.outputs_dir(PROFILE) / JOB
    source = folder / "source"
    source.mkdir(parents=True)
    (source / "profile_snapshot.json").write_text(load_profile("synthetic_analyst").model_dump_json(), encoding="utf-8")
    shutil.copy2(ROOT / "tests/fixtures/content/valid_content.json", source / "content.json")
    (source / "generation_result.json").write_text(json.dumps({"status": "success"}), encoding="utf-8")
    make_blank_pdf(folder / f"{STEM}.pdf", 2)
    return config, folder


@pytest.fixture
def stub_renderers(monkeypatch):
    def cv(cv, profile, folder, role, **kwargs):
        Path(folder, f"{STEM}.pdf").write_bytes(b"%PDF " + role.encode())
        return render.RenderStep(pages=2)

    def letter(cl, profile, folder, role, **kwargs):
        Path(folder, "letter.docx").write_bytes(b"PK letter")
        return render.RenderStep(cover_letter_words=300, cover_letter_pdf_pages=None)

    monkeypatch.setattr(render, "render_cv_documents", cv)
    monkeypatch.setattr(render, "render_cover_letter_documents", letter)


def leftovers(folder: Path) -> list:
    return [p.name for p in folder.rglob("*") if safe_files.is_staging_leftover(p.name)]


# --- atomic files ------------------------------------------------------------------------------

def test_a_crash_between_write_and_replace_keeps_the_old_file(application, monkeypatch):
    config, folder = application
    content = folder / "source" / "content.json"
    before = content.read_bytes()

    def crash(*args):
        raise OSError("power cut")

    monkeypatch.setattr(safe_files.os, "replace", crash)
    with pytest.raises(OSError, match="power cut"):
        write_json(content, {"cv": "half"})
    monkeypatch.undo()
    assert content.read_bytes() == before
    assert leftovers(folder) == []


def test_a_crash_during_the_write_keeps_the_old_manifest(application, monkeypatch):
    config, folder = application
    manifest = folder / "source" / "generation_result.json"
    before = manifest.read_bytes()
    real = safe_files.os.fsync

    def crash(descriptor):
        raise OSError("disk full")

    monkeypatch.setattr(safe_files.os, "fsync", crash)
    with pytest.raises(OSError):
        render.update_manifest(manifest, {"cv_path": "x.pdf"}, folder)
    monkeypatch.setattr(safe_files.os, "fsync", real)
    assert manifest.read_bytes() == before
    assert leftovers(folder) == []
    render.update_manifest(manifest, {"cv_path": "x.pdf"}, folder)
    assert json.loads(manifest.read_text(encoding="utf-8"))["cv_path"] == "x.pdf"


def test_temporary_names_are_short_and_not_conflicts_or_documents():
    from services.sync_conflicts import match

    name = safe_files.temporary_name()
    assert safe_files.is_temporary(name) and len(name) == 17
    assert match(name, {"content.json", name}) is None
    assert not name.endswith((".pdf", ".docx", ".txt", ".json"))


# --- staging -----------------------------------------------------------------------------------

def test_a_render_is_staged_outside_the_synced_folder_and_moved_in_whole(application, stub_renderers, monkeypatch):
    config, folder = application
    seen = {}
    real = safe_files.publish_folder

    def spy(stage, destination):
        seen["stage"] = Path(stage)
        real(stage, destination)

    monkeypatch.setattr(render, "publish_folder", spy)
    record = render.save_render_revision(config, PROFILE, JOB, edits={"role_title": "Analytics Engineer"})
    staging = safe_files.staging_root(config.store.root)
    assert seen["stage"].is_relative_to(staging)
    revision = folder / "source" / "render_revisions" / record["id"]
    assert (revision / "revision.json").is_file() and (revision / "cv.pdf").is_file()
    assert record["display_names"]["cv.pdf"] == f"{STEM}.pdf"
    assert list(staging.iterdir()) == []
    assert leftovers(folder) == []


def test_a_render_that_fails_midway_leaves_the_synced_folder_untouched(application, stub_renderers, monkeypatch):
    config, folder = application
    before = tree(folder)

    def broken(cl, profile, stage, role, **kwargs):
        Path(stage, "letter.docx").write_bytes(b"PK half")
        raise RuntimeError("renderer crashed")

    monkeypatch.setattr(render, "render_cover_letter_documents", broken)
    with pytest.raises(RuntimeError):
        render.save_render_revision(config, PROFILE, JOB, edits={"role_title": "Analytics Engineer"})
    after = tree(folder)
    assert after == before
    assert list(safe_files.staging_root(config.store.root).iterdir()) == []


def test_a_move_across_volumes_is_copied_verified_and_renamed(tmp_path, monkeypatch):
    stage = tmp_path / "stage"
    (stage / "source").mkdir(parents=True)
    (stage / "a.pdf").write_bytes(b"%PDF data")
    (stage / "source" / "content.json").write_text("{}", encoding="utf-8")
    destination = tmp_path / "synced" / "rev"
    destination.parent.mkdir()
    real_rename = os.rename
    calls = []

    def rename(source, target):
        calls.append(Path(source).name)
        if Path(source) == stage:
            raise OSError(errno.EXDEV, "cross-device link")
        real_rename(source, target)

    monkeypatch.setattr(safe_files.os, "rename", rename)
    safe_files.publish_folder(stage, destination)
    assert (destination / "a.pdf").read_bytes() == b"%PDF data"
    assert (destination / "source" / "content.json").read_text(encoding="utf-8") == "{}"
    assert not stage.exists()
    assert [p.name for p in destination.parent.iterdir()] == ["rev"]
    assert safe_files.is_temporary(calls[-1])


def test_a_failed_copy_across_volumes_leaves_nothing_in_the_synced_folder(tmp_path, monkeypatch):
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "a.pdf").write_bytes(b"%PDF data")
    destination = tmp_path / "synced" / "rev"
    destination.parent.mkdir()
    monkeypatch.setattr(safe_files.os, "rename", lambda s, t: (_ for _ in ()).throw(OSError(errno.EXDEV, "x")))
    monkeypatch.setattr(safe_files, "_same_tree", lambda a, b: False)
    with pytest.raises(OSError, match="does not match"):
        safe_files.publish_folder(stage, destination)
    assert list(destination.parent.iterdir()) == []
    assert (stage / "a.pdf").is_file()


def test_publishing_never_replaces_an_existing_folder(tmp_path):
    stage, destination = tmp_path / "stage", tmp_path / "rev"
    stage.mkdir()
    destination.mkdir()
    (destination / "keep").write_text("old", encoding="utf-8")
    with pytest.raises(FileExistsError):
        safe_files.publish_folder(stage, destination)
    assert (destination / "keep").read_text(encoding="utf-8") == "old"


def test_an_answers_only_application_is_staged_locally(any_store_layout):
    from services.answers_only_application import create_answers_only_application

    config = Config.from_env(load_env_file=False, overrides={"profile_store_dir": any_store_layout, "profile_id": PROFILE})
    job_id = create_answers_only_application(config, PROFILE, "Nordwind Analytics is hiring an analyst. " * 3,
                                             company="Nordwind", role="Analyst")
    outputs = config.store.outputs_dir(PROFILE)
    assert (outputs / job_id / "source" / "generation_result.json").is_file()
    assert leftovers(outputs) == []
    assert list(safe_files.staging_root(any_store_layout).iterdir()) == []


# --- orphan clean-up ---------------------------------------------------------------------------

def test_old_orphans_are_cleaned_and_recent_ones_kept(application):
    config, folder = application
    root = config.store.root
    revisions = folder / "source" / "render_revisions"
    revisions.mkdir()
    old_draft = revisions / ".draft-abc123"
    (old_draft / "revision").mkdir(parents=True)
    old_answers = folder.parent / ".answers-only x1y2"
    old_answers.mkdir()
    old_temp = folder / "source" / safe_files.temporary_name()
    old_temp.write_text("half", encoding="utf-8")
    fresh_temp = folder / safe_files.temporary_name()
    fresh_temp.write_text("in use", encoding="utf-8")
    old_stage = safe_files.staging_root(root) / "render-1"
    old_stage.mkdir(parents=True)
    real = folder / "source" / "content.json"
    stamp = time.time() - 3 * 24 * 3600
    for path in (old_draft, old_answers, old_temp, old_stage, real):
        os.utime(path, (stamp, stamp))

    assert safe_files.clean_orphans(root) == 4
    assert not old_draft.exists() and not old_answers.exists() and not old_temp.exists()
    assert not old_stage.exists()
    assert fresh_temp.exists() and real.exists()


# --- profile backups ---------------------------------------------------------------------------

def test_profile_backups_are_local_and_capped(any_store_layout):
    from services.claim_acceptance import _write_backup, find_backup

    config = Config.from_env(load_env_file=False, overrides={"profile_store_dir": any_store_layout, "profile_id": PROFILE})
    profile = config.store.profile_path(PROFILE)
    made = [_write_backup(profile, datetime(2026, 12, 1, 10, 0, i, tzinfo=timezone.utc)) for i in range(25)]
    folder = config.store.root / ".backups" / PROFILE
    assert all(p.parent == folder for p in made)
    kept = sorted(p.name for p in folder.iterdir())
    assert len(kept) == safe_files.KEEP_BACKUPS and kept[-1] == made[-1].name and made[0].name not in kept
    assert not list(profile.parent.glob("profile.backup-*"))
    assert not folder.resolve().is_relative_to((any_store_layout / "profiles").resolve())
    # A backup an older version wrote beside the profile is still found (undo).
    legacy = profile.with_name("profile.backup-20251201-000000.yaml")
    legacy.write_bytes(profile.read_bytes())
    assert find_backup(profile, legacy.name) == legacy
    assert find_backup(profile, made[-1].name) == made[-1]
