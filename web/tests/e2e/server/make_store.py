"""Build a disposable, fully synthetic CV Tailor store for the web UI's end-to-end tests.

Usage: python web/tests/e2e/server/make_store.py <empty-folder>

Everything here is fixture data (the repository's ``synthetic_analyst`` profile and
invented postings); nothing comes from a real candidate. The CV PDF is rendered with
the real LaTeX renderer, so it carries the layout metadata the workspace readout uses.
No model or network call is made.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

PROFILE_ID = "analyst_a"
OTHER_ID = "marketer_b"
JOB_ID = "20261127_nordwind_analytics"
SECOND_JOB = "20261121_contoso_metrics"

POSTING = """Analytics Engineer, Nordwind Analytics GmbH (Berlin, hybrid)

Nordwind runs marketing attribution for 40 retail brands. Our modelling layer is moving from
hand-written SQL jobs to a tested dbt project, and we need an engineer to own it.

What you will do
- Own our dbt project on Snowflake, including tests and CI on every merge
- Define eligible cohorts and attribution windows with the marketing science team
- Train analysts to self-serve in Looker
- Work with the platform team on Airflow orchestration

What you bring
- 3+ years in analytics or data engineering
- Strong SQL and dbt; experience with Snowflake
- Clear communication with non-technical stakeholders
- German is a plus, not a requirement
"""

LETTER = [
    "I am applying for the Analytics Engineer role at Nordwind Analytics because the move from "
    "hand-written SQL jobs to a tested dbt project is the work I have done for the last two years. "
    "At Northwind Analytics GmbH I own the batch pipelines from ingestion through warehouse "
    "transformations to the datasets that reporting reads, and I would like to bring that to a team "
    "where attribution is the core product rather than a side report. I enjoy working with analysts and engineers on a shared set of definitions, and I would bring the same care for documentation and review to your team from the first week.",
    "In my current role I documented reusable SQL models across the landing and aggregated layers, "
    "so that business logic lives in one place instead of in each dashboard. I also rebuilt our "
    "traffic-source attribution with incremental enrichment pipelines and validated the new model "
    "against production output with controlled backfills before anyone relied on it. Each change went through review so that colleagues could follow the reasoning.",
    "Before that, at Contoso Metrics, I built reporting models across marketing and revenue and "
    "replaced manual refreshes with scheduled ones. That taught me to write definitions that analysts "
    "can read and question, which matters when a model's numbers are quoted in planning meetings and "
    "budget reviews with people who never open the SQL. I also learned to ask stakeholders what decision a number supports before writing any query for them.",
    "I would welcome the chance to discuss how I could help Nordwind's modelling layer grow with its "
    "brands. I am based in Germany and can start after a one-month notice period. Thank you for your "
    "time and for considering my application. I look forward to hearing from you and to learning more about the team's priorities for the coming year.",
]

CLAIMS = [
    {"requirement": "dbt tests and CI on every merge",
     "proposed_text": "Added dbt tests and a CI check that runs on every merge to the analytics repository.",
     "rationale": "The profile mentions dbt and version control but not tests or CI.",
     "attach_to": {"type": "experience", "company": "Northwind Analytics GmbH"}},
    {"requirement": "Define eligible cohorts and attribution windows",
     "proposed_text": "Applied inclusion and exclusion criteria to define eligible cohorts from source records.",
     "rationale": "The attribution project implies cohort rules, but the profile does not state them.",
     "attach_to": {"type": "experience_project", "company": "Northwind Analytics GmbH",
                   "project": "Attribution Rebuild"}},
    {"requirement": "Train analysts to self-serve in Looker",
     "proposed_text": "Looker self-service training",
     "rationale": "Looker appears only at Contoso Metrics; training is not mentioned.",
     "attach_to": {"type": "skill", "category": "collaboration"}},
    {"requirement": "Snowflake cost awareness (nice to have)",
     "proposed_text": "Snowflake warehouse sizing",
     "rationale": "The profile lists Snowflake but nothing about cost or sizing.",
     "attach_to": {"type": "skill", "category": "data_engineering"}},
]


#: Extra synthetic roles and projects, so the CV runs to two pages like a real one.
EXTRA_ROLES = [
    {"company": "Tailspin Logistics GmbH", "location": "Sampletown, Germany", "role": "Data Analyst",
     "start_date": "2018-09", "end_date": "2020-05",
     "bullets": [
         "Built weekly depot throughput reports in SQL that replaced four hand-maintained spreadsheets for the planning team.",
         "Defined on-time delivery and dwell-time metrics with route planners at five depots and documented each definition.",
         "Automated the monthly carrier scorecard with Python and scheduled refreshes, cutting preparation from three days to one.",
         "Analysed seasonal volume patterns to support peak-period staffing decisions for the operations managers.",
     ],
     "selected_projects": [], "technologies": ["PostgreSQL", "Python", "Metabase"]},
    {"company": "Litware Research Institute", "location": "Sampletown, Germany", "role": "Research Assistant",
     "start_date": "2016-10", "end_date": "2018-08",
     "bullets": [
         "Prepared survey panel data for quarterly reports, including weighting checks that flagged unbalanced waves before release.",
         "Maintained the institute's data dictionary and reporting templates for twenty recurring client studies.",
         "Wrote reproducible analysis notebooks in R that the team reused for later survey waves.",
     ],
     "selected_projects": [], "technologies": ["R", "SQL"]},
]
EXTRA_PROJECTS = [
    {"name": "Freight Calendar", "bullets": [
        "Published a small open-source Python package of public-holiday calendars for logistics planning in three countries.",
        "Added tests and a release workflow so each calendar update ships with a changelog."]},
    {"name": "Metric Definitions Handbook", "bullets": [
        "Wrote a versioned catalogue of forty operational metrics with owners, SQL and worked examples for weekly reviews."]},
]


#: Country rules for the New application tests (`main(..., rules=True)`): invented, like everything here.
COUNTRY_RULES = {
    "visa_label": "Work permit required",
    "home_countries": ["Germany"],
    "country_overrides": {
        "Netherlands": {
            "work_authorization": "EU Blue Card holder",
            "requires_employer_support": False,
            "authorization_basis": "Blue Card issued 2025 (synthetic)",
            "tailoring_guidance": "Mention the Blue Card in the letter only.",
        },
        "Ireland": {"work_authorization": "", "requires_employer_support": True},
    },
}


def _profile_text(fixture: str, rules: bool = False) -> str:
    """The fixture profile; the analyst also gets the extra roles and projects above."""
    import yaml

    data = yaml.safe_load((ROOT / "tests" / "fixtures" / "profiles" / f"{fixture}.yaml").read_text(encoding="utf-8"))
    if fixture == "synthetic_analyst":
        data["experience"] = data["experience"] + EXTRA_ROLES
        data["standalone_projects"] = EXTRA_PROJECTS
        if rules:
            data["rules"] = COUNTRY_RULES
    header = "# SYNTHETIC FIXTURE for the web UI's end-to-end tests. Not a real person.\n"
    return header + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=1000)


def _profile(store: Path, profile_id: str):
    from services.profile_loader import load_profile

    return load_profile(str(store / "profiles" / profile_id / "profile.yaml"))


def _application(store: Path, profile_id: str, fixture: str, job_id: str, *, company: str,
                 created: str, claims: list, render: bool) -> None:
    from models.tailored_output import TailoredCV
    from services import suggested_claims

    profile = _profile(store, profile_id)
    folder = store / "outputs" / profile_id / job_id
    source = folder / "source"
    source.mkdir(parents=True)
    content = json.loads((ROOT / "tests/fixtures/content/valid_content.json").read_text(encoding="utf-8"))
    content["company_name"] = company
    content["cover_letter"]["company_name"] = company
    content["cover_letter"]["paragraphs"] = LETTER
    if fixture == "synthetic_analyst":
        roles = content["cv"]["experience"]
        extra = [{k: r[k] for k in ("company", "role", "start_date", "end_date", "bullets")} | {"projects": []}
                 for r in EXTRA_ROLES]
        content["cv"]["experience"] = roles + extra
        content["cv"]["standalone_projects"] = [p["name"] for p in EXTRA_PROJECTS]
    (source / "content.json").write_text(json.dumps(content, indent=2), encoding="utf-8")
    (source / "profile_snapshot.json").write_text(profile.model_dump_json(), encoding="utf-8")
    (source / "job_description.txt").write_text(POSTING, encoding="utf-8")
    manifest = {
        "status": "success",
        "created_at": created,
        "cache_hit": False,
        "models": {"cv": "synthetic-model-a", "cover_letter": "synthetic-model-a"},
        "calls": [{"step": "Draft CV", "cost_usd": 0.0}],
    }
    if render:
        from services.application_render import render_cv_documents

        step = render_cv_documents(TailoredCV.model_validate(content["cv"]), profile, folder,
                                   content["role_title"], timezone_name="Europe/Berlin")
        manifest.update(step.result)
    (source / "generation_result.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if claims:
        kept, dropped = suggested_claims.validate_suggestions(claims, profile)
        if dropped:
            raise SystemExit(f"synthetic claims were dropped: {dropped}")
        suggested_claims.save_suggestions(source, kept, [])


#: Answers-only applications for the portal-answers tests (found by company, since ids carry a random suffix).
ANSWERS_COMPANIES = ["Harbourline Logistics", "Quillon Freight", "Marlow Stores", "Sync Conflict Co", "Layout Check Ltd",
                     "Ferrow Analytics", "Ashdown Analytics"]


def _answers_only(store: Path) -> None:
    import os

    from config import Config
    from services.answers_only_application import create_answers_only_application

    os.environ["CVTAILOR_STORE"] = str(store)
    config = Config.from_env()
    for company in ANSWERS_COMPANIES:
        job_id = create_answers_only_application(config, PROFILE_ID, POSTING, company=company, role="Analytics Engineer")
        if company == "Ferrow Analytics":
            # WP12: a legacy answers-only application with saved answers and provenance, to get a first CV.
            from services.portal_answer_editor import save_editor
            from services.posting import clean_posting_provenance, write_posting_provenance

            save_editor(config, PROFILE_ID, job_id, expected_revision=None,
                        questions=[{"id": "q1", "text": "Why Ferrow Analytics?"}, {"id": "q2", "text": "Notice period?"}],
                        answers={"q1": "Their attribution work matches my dbt experience.", "q2": ""})
            write_posting_provenance(store / "outputs" / PROFILE_ID / job_id / "source", clean_posting_provenance({
                "url": "https://jobs.example.org/ferrow/analytics-engineer", "source": "Example board",
                "posted_at": "2026-11-18"}))
        if company == "Sync Conflict Co":
            history = store / "outputs" / PROFILE_ID / job_id / "source" / "portal_answers"
            history.mkdir(parents=True)
            (history / "1700000000000000000-abc.sync-conflict-20261129-101500.json").write_text("{}", encoding="utf-8")


def main(target: str, rules: bool = False, answers: bool = False) -> None:
    store = Path(target)
    if store.exists() and any(store.iterdir()):
        raise SystemExit(f"{store} is not empty")
    for profile_id, fixture in ((PROFILE_ID, "synthetic_analyst"), (OTHER_ID, "synthetic_marketer")):
        folder = store / "profiles" / profile_id
        folder.mkdir(parents=True)
        (folder / "profile.yaml").write_text(_profile_text(fixture, rules), encoding="utf-8")
    _application(store, PROFILE_ID, "synthetic_analyst", JOB_ID, company="Nordwind Analytics GmbH",
                 created="2026-11-27T16:40:00+00:00", claims=CLAIMS, render=True)
    _application(store, PROFILE_ID, "synthetic_analyst", SECOND_JOB, company="Contoso Metrics Ltd",
                 created="2026-11-21T09:05:00+00:00", claims=[], render=False)
    if answers:
        _answers_only(store)  # WP9: its own server, so the library tests see a fixed set
    from make_library_store import add_library_applications  # WP8: more applications in mixed states

    os.environ["CVTAILOR_STORE"] = str(store)
    add_library_applications(store)
    (store / "preferences").mkdir(exist_ok=True)
    (store / "preferences" / "gui.json").write_text(json.dumps({"last_profile_id": PROFILE_ID}), encoding="utf-8")
    print(f"synthetic store ready: {store}")


if __name__ == "__main__":
    main(sys.argv[1])
