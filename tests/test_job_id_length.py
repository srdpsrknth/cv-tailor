"""New job ids are capped so the deepest path fits under Windows' 260 with OneDrive (F10, S6)."""
from __future__ import annotations

import re

import pytest

from services.application_store import (
    MAX_STORE_RELATIVE_PATH, _ARTIFACT_NAME_RESERVE, make_job_id, max_job_id_length,
)
from utils.text import slugify

REVISION_ID = "1765360000000000000-0123456789"  # time_ns + 10 hex, as the renderers write it
JOB_ID = re.compile(r"\d{4}_[a-z0-9_]+_\d{13}")


def deepest(profile_id: str, job_id: str) -> str:
    artifact = "x" * _ARTIFACT_NAME_RESERVE
    return f"outputs/{profile_id}/{job_id}/source/render_revisions/{REVISION_ID}/{artifact}"


@pytest.mark.parametrize("profile_id", ["analyst_a", "a", "sixteen_char_id_"])
def test_the_deepest_path_of_a_new_application_stays_within_the_budget(profile_id):
    job_id = make_job_id("Nordwind Analytics und Beratung GmbH & Co. KG " * 3,
                         "Senior Principal Analytics Engineering Lead, Data Platform " * 3,
                         slugify, profile_id)

    assert JOB_ID.fullmatch(job_id)
    assert len(job_id) <= max_job_id_length(profile_id)
    assert len(deepest(profile_id, job_id)) <= MAX_STORE_RELATIVE_PATH


def test_one_posting_gets_the_same_slug_for_every_candidate():
    slug = lambda job_id: job_id.rsplit("_", 1)[0]  # noqa: E731
    long_name = "Nordwind Analytics und Beratung GmbH " * 3
    assert slug(make_job_id(long_name, "Analyst", slugify, "a")) == slug(
        make_job_id(long_name, "Analyst", slugify, "a_much_longer_profile_id"))


def test_ordinary_names_are_unchanged():
    job_id = make_job_id("Shared Posting Ltd", "Data Analyst", slugify, "analyst_a")
    assert re.fullmatch(r"\d{4}_shared_posting_ltd_data_analyst_\d{13}", job_id)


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
