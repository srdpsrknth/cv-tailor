"""Offline R8 and R10 normalization regressions (synthetic postings)."""
from __future__ import annotations

import pytest

from jobsearch.config import parse_source_spec
from jobsearch.normalize import (
    LANGUAGE_DETECTOR_VERSION,
    annotate,
    detect_posting_language,
    extract_language_requirements,
    infer_country,
)
from models.job import FieldSource, Job, JobField


def posting(**fields):
    return Job("personio:example-board", "123", "https://example.test/jobs/123",
               "Example Posting", **fields)


@pytest.mark.parametrize(("fields", "expected"), [
    ({"city": JobField.structured("München"), "region": JobField.structured("Bayern")}, "DE"),
    ({"location_raw": "Frankfurt an der Oder, Brandenburg"}, "DE"),
    ({"location_raw": "Dublin, County Dublin"}, "IE"),
    ({"location_raw": "Zürich, Kanton Zürich"}, "CH"),
    ({"location_raw": "Linz, Upper Austria"}, "AT"),
    ({"location_raw": "Hamburg, DE-HH", "city": JobField.structured("Hamburg, DE-HH")}, "DE"),
    ({"postal_code": JobField.structured("D02 X285")}, "IE"),
    ({"location_raw": "Munich — DE-80331"}, "DE"),
    ({"postal_code": JobField.structured("CH-8001")}, "CH"),
    ({"postal_code": JobField.structured("A-1010")}, "AT"),
])
def test_r8_country_requires_a_confirming_region_or_distinctive_postal_format(fields, expected):
    original = posting(**fields)
    result = infer_country(original)
    assert original.country.source is FieldSource.ABSENT
    assert result.country.value == expected and result.country.source is FieldSource.INFERRED
    assert result.country.note and not result.is_dach


@pytest.mark.parametrize("fields", [
    {},
    {"location_raw": "Hamburg"},
    {"location_raw": "Frankfurt"},
    {"location_raw": "Dublin, Ohio"},
    {"location_raw": "Berlin / Dublin, County Dublin"},
    {"location_raw": "Dublin, County Dublin", "postal_code": JobField.structured("D-10115")},
    {"location_raw": "Dublin, County Dublin", "city": JobField.structured("Munich"),
     "region": JobField.structured("Bavaria")},
    {"location_raw": "Berlin", "postal_code": JobField.structured("10115")},
    {"location_raw": "Global Remote"},
    {"location_raw": "Global Remote", "postal_code": JobField.structured("D-10115")},
    {"location_raw": "Frankfurt, NY"},
    {"postal_code": JobField.structured("1234")},
])
def test_r8_unscoped_board_hints_or_ambiguous_evidence_stay_unknown(fields):
    board = parse_source_spec("personio", "example-board", region="de", country_hint="DE")
    assert infer_country(posting(**fields), board).country.source is FieldSource.ABSENT


def test_r8_preserves_explicit_country_when_other_signals_conflict():
    original = posting(country=JobField.structured("IE"), location_raw="Munich, Bayern",
                       postal_code=JobField.structured("DE-80331"))
    assert infer_country(original) is original
    assert original.country.is_verified


@pytest.mark.parametrize("countries", [("IE",), ("DE", "IE")])
def test_r8_leaves_explicit_location_selection_to_the_engine(countries):
    original = posting(location_raw="Munich, Bayern", location_countries=countries)
    assert infer_country(original) is original
    assert original.country.source is FieldSource.ABSENT


@pytest.mark.parametrize(("text", "expected"), [
    ("We are looking for you to work with our product team. You will build analytics.",
     "en"),
    ("Wir suchen eine Kollegin, die mit uns für unsere Kunden arbeitet. Du hast Erfahrung.",
     "de"),
    ("We are looking for you to work with our product team. "
     "Wir suchen dich und du arbeitest mit unserem Team für unsere Kunden.", "mixed"),
    ("Nous vous proposons un poste dans notre équipe. Vous participez aux missions "
     "avec les autres membres. Votre expérience et vos compétences sont essentielles.", "other"),
    ("数据分析师将与我们的业务团队合作完成分析报告并向客户提供清晰的解释。", "other"),
    ("the " * 80, "unknown"),
    ("nonsensical portfolio lexical gibberish " * 50, "unknown"),
    ("Data Analyst (m/w/d)", "unknown"),
])
def test_r10_detection_uses_affirmative_language_evidence(text, expected):
    assert LANGUAGE_DETECTOR_VERSION == 2
    assert detect_posting_language(text) == expected
    assert detect_posting_language(text) == detect_posting_language(text.upper())


@pytest.mark.parametrize(("text", "expected"), [
    ("English C1 and German B2 required.",
     {("English", "C1", "required"), ("German", "B2", "required")}),
    ("Deutsch und Englisch erforderlich.",
     {("German", None, "required"), ("English", None, "required")}),
    ("English or German required.", set()),
    ("English required, or German required.", set()),
    ("Deutsch oder Englisch erforderlich.", set()),
    ("Either English (C1) or German (B2) is required.", set()),
    ("English/German required.", set()),
    ("C1 English and German required.",
     {("English", "C1", "required"), ("German", None, "required")}),
    ("English (C1) and German (B2) preferred.",
     {("English", "C1", "preferred"), ("German", "B2", "preferred")}),
    ("German B2 is required and English C1 is preferred.",
     {("German", "B2", "required"), ("English", "C1", "preferred")}),
    ("English is required, but German is not required.", {("English", None, "required")}),
    ("B2-level German is essential.", {("German", "B2", "required")}),
    ("Fluent English and basic German required.",
     {("English", "C1", "required"), ("German", "A2", "required")}),
    ("Deutsch (mindestens b2) erforderlich.", {("German", "B2", "required")}),
    ("Verhandlungssichere Deutschkenntnisse sind erforderlich.", {("German", "C1", "required")}),
    ("Very good written and spoken German is required.", {("German", "C1", "required")}),
    ("German B2–C1 required.", {("German", None, "required")}),
    ("German B2–C1 and English C2 required.",
     {("German", None, "required"), ("English", "C2", "required")}),
    ("German B2 required. German C1 required.", {("German", None, "required")}),
    ("Conversational German is required.", {("German", None, "required")}),
    ("German is not required.", set()),
    ("Not fluent in German?", set()),
    ("German training is offered to B2.", set()),
    ("Studying for the German B2 exam is encouraged.", set()),
    ("Experience in the German market is required. English-speaking team.", set()),
])
def test_r10_extracts_language_specific_levels_and_excerpts(text, expected):
    requirements = extract_language_requirements(text)
    assert {(item.language, item.level, item.strength) for item in requirements} == expected
    assert all(item.evidence in text for item in requirements)


def test_r8_r10_annotate_reports_independent_country_language_and_requirements():
    original = posting(
        location_raw="Cork, County Cork",
        description="We are looking for you to work with our team. German C1 is preferred.",
    )
    job, annotations = annotate(original)
    assert job.country.value == "IE" and not job.country.is_verified
    assert annotations.posting_language == "en"
    assert annotations.requirements[0].language == "German"
