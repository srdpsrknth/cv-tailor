"""Lexicons behind R10, R12, R14 and D14: language, seniority and sponsorship wording."""
from __future__ import annotations

import pytest

from jobsearch.match import detect_seniority, sponsorship_stance
from jobsearch.normalize import detect_posting_language, extract_language_requirements


@pytest.mark.parametrize("text, stance", [
    ("We offer visa sponsorship and relocation.", "offered"),
    ("Visa sponsorship is available.", "offered"),
    ("Wir unterstützen dich beim Visum.", "offered"),
    ("Unfortunately we cannot offer visa sponsorship.", "refused"),
    ("We are not able to sponsor visas.", "refused"),
    ("No visa sponsorship.", "refused"),
    ("Sponsorship is not available for this role.", "refused"),
    ("You must already have the right to work in Ireland.", "refused"),
    ("Eine gültige Arbeitserlaubnis ist erforderlich.", "refused"),
    ("Questions about your work permit are welcome.", None),
])
def test_d14_sponsorship_stance_tells_offers_from_refusals(text, stance):
    assert sponsorship_stance(text)[0] == stance


@pytest.mark.parametrize("title, levels", [
    ("Lead Generation Manager", ()),
    ("Lead-Generation Specialist", ()),
    ("Leading Analyst", ()),
    ("Team Lead Data", ("lead",)),
    ("Lead Data Analyst", ("lead",)),
    ("Head of Clinical Data", ("lead",)),
    ("Teamleiter Controlling", ("lead",)),
    ("Senior Analyst", ("senior",)),
    ("Sr. Engineer", ("senior",)),
    ("Junior Data Engineer", ("junior",)),
    ("Werkstudent Data (m/w/d)", ("werkstudent",)),
    ("Working Student Marketing Analytics", ("werkstudent",)),
    ("Praktikum Biostatistik", ("intern",)),
    ("Masterarbeit Clinical Data", ("thesis",)),
    ("Graduate Programme Analytics", ("entry",)),
    ("Berufseinsteiger Data Science", ("entry",)),
    ("Mid-Level Analytics Engineer", ("mid",)),
    ("Data Analyst", ()),
])
def test_d7_r14_seniority_lexicon(title, levels):
    assert detect_seniority(title)[0] == levels


@pytest.mark.parametrize("text, expected", [
    ("Fluent English and German (C1) required.",
     {("English", "C1", "required"), ("German", "C1", "required")}),
    ("Sehr gute Deutsch- und Englischkenntnisse setzen wir voraus.",
     {("German", "C1", "required"), ("English", "C1", "required")}),
    ("German is a plus.", {("German", None, "preferred")}),
    ("Business-fluent German is essential; French is nice to have.",
     {("German", "C1", "required"), ("French", None, "preferred")}),
    ("Native-level English.", {("English", "C2", "required")}),
    ("Basic German is required.", {("German", "A2", "required")}),
    ("Experience in the German market required.", set()),
    ("We are an English-speaking team.", set()),
])
def test_r10_r12_language_requirements(text, expected):
    found = {(r.language, r.level, r.strength) for r in extract_language_requirements(text)}
    assert found == expected


def test_r10_posting_language_detection_is_deterministic():
    assert detect_posting_language(
        "We are looking for a data analyst to join our team. You will work with the "
        "product team and you have experience with SQL.") == "en"
    assert detect_posting_language(
        "Wir suchen eine Datenanalystin für unser Team. Du hast Erfahrung mit SQL und "
        "bist neugierig auf die Daten.") == "de"
    assert detect_posting_language("Data Analyst") == "unknown"
    mixed = ("We are looking for you and our team. Wir suchen dich für unser Team und "
             "die Aufgaben. You will work with the data and the tools.")
    assert detect_posting_language(mixed) == "mixed"
