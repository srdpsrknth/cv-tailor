"""Seven more synthetic applications in mixed states, for the Library and Desk end-to-end tests (WP8).

Called from make_store.main. Everything is fixture data; PDFs are blank pages (the health route only
counts pages), and no model, renderer or network call is made.

| job id                      | status       | health        | what it exercises                         |
|-----------------------------|--------------|---------------|-------------------------------------------|
| 20261119_fernhill_logistics | Generated    | current       | two suggested additions to review         |
| 20261113_halden_grid        | Generated    | check failed  | the letter runs to two pages              |
| 20261106_lumen_payments     | Generated    | current       | a one-page CV                             |
| 20261030_oostkade_energy    | Generated    | stale         | profile changed; one unanswered question  |
| 20261022_corvid_maps        | Generated    | check failed  | the saved content has no cover letter     |
| 20261009_tessel_studio      | Failed       | not checked   | a failed run                              |
| 20260930_brightwater_health | Answers only | not checked   | portal answers without documents          |
"""
from __future__ import annotations

import json
from pathlib import Path

import make_store as base


def _blank_pdf(path: Path, pages: int) -> None:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=595, height=842)
    with path.open("wb") as stream:
        writer.write(stream)


def _edit_json(path: Path, change) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _make(store: Path, job_id: str, company: str, created: str, *, country: str, cost: float | None,
          cv_pages: int | None, letter_pages: int | None, claims=(), role: str = "Analytics Engineer") -> Path:
    base._application(store, base.PROFILE_ID, "synthetic_analyst", job_id, company=company, created=created,
                      claims=list(claims), render=False)
    folder = store / "outputs" / base.PROFILE_ID / job_id
    source = folder / "source"

    valid = json.loads((base.ROOT / "tests/fixtures/content/valid_content.json").read_text(encoding="utf-8"))

    def content(data):
        # make_store's own letter is short of today's word limit; these applications keep a letter that passes.
        data["cover_letter"]["paragraphs"] = valid["cover_letter"]["paragraphs"]
        data["work_country"] = country
        data["role_title"] = role
        data["cover_letter"]["role_title"] = role

    _edit_json(source / "content.json", content)

    def manifest(data):
        data["token_usage"] = {"estimated_cost_usd": cost} if cost is not None else {}

    _edit_json(source / "generation_result.json", manifest)
    if cv_pages:
        _blank_pdf(folder / f"{job_id}_CV.pdf", cv_pages)
    if letter_pages:
        _blank_pdf(folder / f"{job_id}_cover_letter.pdf", letter_pages)
    return folder


def add_library_applications(store: Path) -> None:
    _make(store, "20261119_fernhill_logistics", "Fernhill Logistics", "2026-11-19T10:15:00+00:00",
          country="Netherlands", cost=0.21, cv_pages=2, letter_pages=1, claims=base.CLAIMS[:2],
          role="Senior Analytics Engineer")
    _make(store, "20261113_halden_grid", "Halden Grid", "2026-11-13T08:30:00+00:00",
          country="Norway", cost=0.22, cv_pages=2, letter_pages=2, role="BI Engineer")
    _make(store, "20261106_lumen_payments", "Lumen Payments", "2026-11-06T14:00:00+00:00",
          country="Ireland", cost=0.18, cv_pages=1, letter_pages=1)

    stale = _make(store, "20261030_oostkade_energy", "Oostkade Energy", "2026-10-30T09:00:00+00:00",
                  country="Netherlands", cost=0.19, cv_pages=2, letter_pages=1, role="Analytics Engineer, Grid Data")
    _edit_json(stale / "source" / "profile_snapshot.json", lambda d: d["identity"].__setitem__("location", "Elsewhere"))
    from config import Config
    from services import portal_answer_editor

    portal_answer_editor.save_editor(
        Config.from_env(), base.PROFILE_ID, stale.name, expected_revision=None,
        questions=[{"id": "q1", "text": "Why do you want to work at Oostkade?"},
                   {"id": "q2", "text": "What is your expected salary?", "manual_only": True}],
        answers={"q1": "I want to apply my attribution work to grid data."}, public_sources=[],
    )

    broken = _make(store, "20261022_corvid_maps", "Corvid Maps", "2026-10-22T11:45:00+00:00",
                   country="Netherlands", cost=0.15, cv_pages=2, letter_pages=1, role="Senior Data Analyst")
    _edit_json(broken / "source" / "content.json", lambda d: d.pop("cover_letter"))

    failed = store / "outputs" / base.PROFILE_ID / "20261009_tessel_studio"
    (failed / "source").mkdir(parents=True)
    (failed / "source" / "generation_result.json").write_text(
        json.dumps({"status": "failed", "created_at": "2026-10-09T16:20:00+00:00", "error": "The provider stopped replying."}),
        encoding="utf-8")

    answers = store / "outputs" / base.PROFILE_ID / "20260930_brightwater_health"
    (answers / "source").mkdir(parents=True)
    (answers / "source" / "generation_result.json").write_text(
        json.dumps({"status": "answers_only", "created_at": "2026-09-30T09:10:00+00:00"}), encoding="utf-8")
