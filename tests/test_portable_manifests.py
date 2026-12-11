"""Portable manifests across macOS and Windows (ONEDRIVE_SYNC_PLAN S4, F6, F7).

New manifests store artifact paths relative to the application folder; old manifests from either
OS still read correctly on the other. A renderer change that comes only from another app version is
advisory, not stale. Offline and synthetic.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from services import artifact_provenance as provenance
from services import manifest_paths as mp
from services.application_health import _scope
from services.application_review import _quality_fingerprint

CV = "2026_CV_alex_sample_analytics_engineer.pdf"
WINDOWS = rf"C:\Users\Alex\OneDrive\CV Tailor\outputs\analyst_a\2026_job\{CV}"
UNC = rf"\\nas\share\outputs\analyst_a\2026_job\{CV}"
POSIX = f"/Users/alex/Library/CloudStorage/OneDrive-Personal/CV Tailor/outputs/analyst_a/2026_job/{CV}"


@pytest.mark.parametrize("value", [WINDOWS, UNC, POSIX, CV, f"./{CV}",
                                   WINDOWS.replace("\\", "/")])
def test_artifact_names_read_the_same_from_either_os(value):
    assert mp.artifact_name(value) == CV


@pytest.mark.parametrize("value", [None, "", "   ", 3])
def test_empty_values_have_no_name(value):
    assert mp.artifact_name(value) is None


def test_new_manifests_store_paths_relative_to_the_folder(tmp_path):
    folder = tmp_path / "outputs" / "analyst_a" / "2026_job"
    folder.mkdir(parents=True)
    written = mp.portable({"cv_path": str(folder / CV), "cl_pdf_path": WINDOWS, "status": "success",
                           "cover_letter_path": None}, folder)
    assert written["cv_path"] == CV
    assert written["cl_pdf_path"] == CV  # another machine's absolute path keeps only its name
    assert written["status"] == "success" and written["cover_letter_path"] is None


def test_the_application_store_and_render_write_relative_paths(tmp_path):
    from services.application_render import update_manifest
    from services.application_store import ApplicationStore

    store = ApplicationStore(tmp_path / "outputs", "2026_job", "analyst_a")
    store.create({}, "posting")
    store.save_manifest({"cv_path": str(store.job_folder / CV), "status": "success"}, [2])
    path = store.source_folder / "generation_result.json"
    assert json.loads(path.read_text(encoding="utf-8"))["cv_path"] == CV
    update_manifest(path, {"cl_pdf_path": str(store.job_folder / "letter.pdf")}, store.job_folder)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["cl_pdf_path"] == "letter.pdf" and saved["cv_path"] == CV


@pytest.mark.parametrize("recorded", [WINDOWS, POSIX, CV])
def test_health_scope_matches_a_manifest_from_either_os(tmp_path, recorded):
    assert _scope(tmp_path / CV, {"cv_path": recorded}) == "cv"
    letter = tmp_path / "Letter.pdf"
    assert _scope(letter, {"cl_pdf_path": recorded.replace(CV, "Letter.pdf")}) == "cover_letter"


def test_the_quality_fingerprint_is_the_same_on_both_devices(tmp_path):
    pdf = tmp_path / CV
    pdf.write_bytes(b"%PDF synthetic")
    mac = _quality_fingerprint([pdf], {"cv": {}}, {}, {"cv_path": POSIX})
    windows = _quality_fingerprint([pdf], {"cv": {}}, {}, {"cv_path": WINDOWS})
    new = _quality_fingerprint([pdf], {"cv": {}}, {}, {"cv_path": CV})
    assert mac == windows == new


@pytest.mark.parametrize("recorded", [WINDOWS, POSIX])
def test_revision_copies_take_the_original_name_from_either_os(tmp_path, recorded):
    from services.revision_files import _original_stem

    (tmp_path / "source").mkdir()
    (tmp_path / CV).write_bytes(b"%PDF")
    (tmp_path / "2026_CV_alex_sample_analytics_engineer_layout_preview.pdf").write_bytes(b"%PDF")
    (tmp_path / "source" / "generation_result.json").write_text(json.dumps({"cv_path": recorded}), encoding="utf-8")
    assert _original_stem(tmp_path) == Path(CV).stem


# --- F7: rendering dependencies from another app version ---------------------------------------

@pytest.fixture
def rendered(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    pdf = tmp_path / CV
    pdf.write_bytes(b"%PDF synthetic")
    content = {"cv": {"summary": ["x"]}, "role_title": "Analyst"}
    monkeypatch.setattr(provenance, "_app_version", lambda project_root: "aaaaaaaaaaaa")
    rows = provenance.record_artifact_provenance(root, content, [(pdf, "cv")], profile_snapshot={})
    return root, pdf, content, rows


def check(rendered):
    root, pdf, content, rows = rendered
    return provenance.artifact_freshness(root, content, [pdf], rows, profile_snapshot={})[pdf.name]


def test_a_render_records_the_app_version(rendered):
    assert rendered[3][CV]["app_version"] == "aaaaaaaaaaaa"
    assert check(rendered)["status"] == "current"


def test_renderer_code_from_another_version_is_advisory(rendered, monkeypatch):
    rendered[3][CV]["rendering_sha256"] = "0" * 64
    monkeypatch.setattr(provenance, "_app_version", lambda project_root: "bbbbbbbbbbbb")
    row = check(rendered)
    assert row["status"] == provenance.ADVISORY
    assert row["reasons"] == ["Rendered by another app version"]


def test_an_unrecorded_version_with_other_renderer_code_is_advisory(rendered):
    del rendered[3][CV]["app_version"]
    rendered[3][CV]["rendering_sha256"] = "0" * 64
    assert check(rendered)["status"] == provenance.ADVISORY


def test_renderer_code_changed_under_the_same_version_is_stale(rendered):
    rendered[3][CV]["rendering_sha256"] = "0" * 64
    assert check(rendered)["status"] == "stale"


def test_a_real_content_change_stays_stale_whatever_the_version(rendered, monkeypatch):
    rendered[3][CV]["rendering_sha256"] = "0" * 64
    rendered[2]["cv"]["summary"] = ["changed"]
    monkeypatch.setattr(provenance, "_app_version", lambda project_root: "bbbbbbbbbbbb")
    row = check(rendered)
    assert row["status"] == "stale"
    assert "Saved editable content changed since rendering" in row["reasons"]
