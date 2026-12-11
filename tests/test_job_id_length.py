"""New job ids are capped so the deepest path fits under Windows' 260 with OneDrive (F10, S6)."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.application_store import MAX_STORE_RELATIVE_PATH, make_job_id, max_job_id_length
from utils.text import slugify

REVISION_ID = "1765360000000000000-0123456789"  # time_ns + 10 hex, as the renderers write it
JOB_ID = re.compile(r"\d{4}_[a-z0-9_]+_\d{13}")
LONG_COMPANY = "Nordwind Analytics und Beratung GmbH & Co. KG " * 3
LONG_ROLE = "Senior Principal Analytics Engineering Lead, Data Platform " * 3
LONG_NAME = "Alexandra Maximiliane von Musterhausen-Beispielstein"


@pytest.fixture
def longest_document_name(tmp_path, analyst_profile) -> str:
    """The longest file name the real renderers give a long candidate, company and role."""
    from models.tailored_output import TailoredCV
    from renderers.docx_renderer import DocxRenderer
    from renderers.upload_cv import render_upload_cv

    profile = analyst_profile.model_copy(update={"identity": analyst_profile.identity.model_copy(
        update={"full_name": LONG_NAME})})
    uploads = render_upload_cv(TailoredCV(), profile, tmp_path, LONG_ROLE)
    letter = DocxRenderer(outputs_dir=str(tmp_path))._format_filename(LONG_COMPANY, LONG_ROLE)
    return max([Path(path).name for path in uploads.values()] + [letter], key=len)


def test_renderers_cap_document_names(longest_document_name):
    from utils.text import LONGEST_DOCUMENT_NAME

    assert len(longest_document_name) <= LONGEST_DOCUMENT_NAME


def test_the_latex_cv_name_uses_the_same_caps():
    source = (Path(__file__).resolve().parents[1] / "backend" / "renderers" / "latex_renderer.py"
              ).read_text(encoding="utf-8")
    assert "filename_part(profile.identity.full_name or \"applicant\", NAME_PART_MAX)" in source
    assert "filename_part(job_pos, ROLE_PART_MAX)" in source


def _render_revision(folder: Path, document: str, number: int = 99, label: str = "restored") -> dict:
    """A render revision on disk whose file has its short name and records the readable one."""
    from services.application_render import revision_file_name

    short = revision_file_name(document)
    revision = folder / "source" / "render_revisions" / REVISION_ID
    revision.mkdir(parents=True)
    (revision / short).write_bytes(b"x")
    return {"number": number, "label": label, "store": "render", "id": REVISION_ID,
            "artifacts": [short], "display_names": {short: document}}


@pytest.mark.parametrize("profile_id", ["analyst_a", "a", "sixteen_char_id_"])
def test_the_deepest_path_of_a_new_application_stays_within_the_budget(profile_id, longest_document_name,
                                                                         tmp_path):
    """F10: every deep file a new application can hold, with real names, is within 150 of the store."""
    from services.application_render import revision_file_name
    from services.revision_files import revision_file_names

    job_id = make_job_id(LONG_COMPANY, LONG_ROLE, slugify, profile_id)
    app = f"outputs/{profile_id}/{job_id}"
    copies = revision_file_names(tmp_path, _render_revision(tmp_path, longest_document_name, 99, "suggestion"))
    deepest = [
        f"{app}/{longest_document_name}",
        *(f"{app}/Revisions/{name}" for name in copies),
        f"{app}/source/render_revisions/{REVISION_ID}/{revision_file_name(longest_document_name)}",
        f"{app}/source/render_revisions/{REVISION_ID}/source/profile_snapshot.json",
        f"{app}/source/cv_revisions/{REVISION_ID}/source/profile_snapshot.json",
    ]

    assert MAX_STORE_RELATIVE_PATH == 150
    assert JOB_ID.fullmatch(job_id)
    assert len(job_id) <= max_job_id_length(profile_id)
    assert max(len(path) for path in deepest) <= MAX_STORE_RELATIVE_PATH, max(deepest, key=len)


def test_revisions_copies_keep_the_readable_name_and_are_capped(longest_document_name, tmp_path):
    from services.application_store import REVISION_COPY_MAX
    from services.revision_files import revision_file_names

    [name] = revision_file_names(tmp_path, _render_revision(tmp_path, longest_document_name, 12, "suggestion"))
    assert name.startswith(longest_document_name[:12]) and name.endswith("_rev12_suggestion" +
                                                                         Path(longest_document_name).suffix)
    assert len(name) <= REVISION_COPY_MAX


def test_an_existing_long_copy_keeps_its_name(longest_document_name, tmp_path):
    from services.revision_files import revision_file_names

    row = _render_revision(tmp_path, longest_document_name, 3, "suggestion")
    full = f"{Path(longest_document_name).stem}_rev03_suggestion{Path(longest_document_name).suffix}"
    (tmp_path / "Revisions").mkdir()
    (tmp_path / "Revisions" / full).write_bytes(b"x")
    assert revision_file_names(tmp_path, row) == [full]


def test_revision_folders_use_short_document_names():
    from services.application_render import revision_file_name

    assert revision_file_name("2026_CV_alex_sample_analytical_engineer.pdf") == "cv.pdf"
    assert revision_file_name("2026_CV_alex_sample_analytical_engineer_upload.docx") == "cv_upload.docx"
    assert revision_file_name("2026_CV_alex_sample_analytical_engineer_upload.txt") == "cv_upload.txt"
    assert revision_file_name("2026_cover_letter_acme_analyst.docx") == "cover_letter.docx"
    assert revision_file_name("2026_cover_letter_acme_analyst.pdf") == "cover_letter.pdf"


def test_one_posting_gets_the_same_slug_for_every_candidate():
    slug = lambda job_id: job_id.rsplit("_", 1)[0]  # noqa: E731
    long_name = "Nordwind Analytics und Beratung GmbH " * 3
    assert slug(make_job_id(long_name, "Analyst", slugify, "a")) == slug(
        make_job_id(long_name, "Analyst", slugify, "a_much_longer_profile_id"))


def test_ordinary_names_keep_a_readable_start():
    job_id = make_job_id("Shared Posting Ltd", "Data Analyst", slugify, "analyst_a")
    assert re.fullmatch(r"\d{4}_shared_post\w*_data_anal\w*_\d{13}", job_id)
    assert len(job_id) <= max_job_id_length("analyst_a")


def test_short_names_are_unchanged():
    job_id = make_job_id("Acme", "Data Analyst", slugify, "analyst_a")
    assert re.fullmatch(r"\d{4}_acme_data_analyst_\d{13}", job_id)


def test_both_names_keep_a_readable_part_when_shortened():
    job_id = make_job_id("Company " * 20, "Role " * 20, slugify, "analyst_a")
    _, company_and_role = job_id.split("_", 1)
    assert company_and_role.startswith("company_")
    assert "_role" in company_and_role
    assert "__" not in job_id


def test_a_long_company_leaves_the_full_role_when_it_fits():
    job_id = make_job_id("Company " * 20, "Analyst", slugify, "analyst_a")
    assert job_id.split("_")[-2] == "analyst"


def test_reserve_keeps_room_for_a_suffix():
    job_id = make_job_id("Company " * 20, "Role " * 20, slugify, "analyst_a", reserve=17)
    assert len(job_id) + 17 <= max_job_id_length("analyst_a")


def test_a_very_long_profile_id_still_gets_a_minimal_readable_id():
    profile_id = "p" * 120
    job_id = make_job_id("Company", "Role", slugify, profile_id)
    assert JOB_ID.fullmatch(job_id)
    assert len(job_id) <= max_job_id_length(profile_id)


def test_existing_long_ids_still_resolve(tmp_path):
    """Capping applies to new ids only: a saved application keeps its long folder name."""
    from services.application_store import ApplicationStore

    long_id = "2025_" + "x" * 120 + "_1700000000000"
    store = ApplicationStore(outputs_root=tmp_path, job_id=long_id, profile_id="analyst_a")
    assert store.job_folder.name == long_id
