"""Characterization tests for CV tailoring, cover-letter generation and the retry loop.

Covers these ASSESSMENT.md §1 workflows:
  * CV tailoring
  * cover-letter generation
  * LLM response parsing
  * factual validation
  * retry handling
  * error handling

The pipeline is driven entirely from recorded fixtures through :class:`OfflineGemini`;
renderers are stubbed here because document output has its own suite
(`test_renderers_documents.py`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from models.tailored_output import TailoredCV, TailoredCoverLetter
from services import tailor_service as service
from support import read_json

JOB = 'A sufficiently detailed analytics engineering job description for fixture purposes.'


# --- happy path ----------------------------------------------------------------------

def test_pipeline_produces_a_two_page_cv_and_one_page_letter(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline = offline_service(analyst_session.texts())
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )

    assert result.status == 'success'
    assert result.cv_page_count == 2
    assert result.cover_letter_page_count == 1
    assert not offline.exhausted, 'pipeline asked for more responses than were recorded'
    # draft + letter = 2 logical calls on the happy path. The editorial-review call was
    # removed in Phase 3 increment 2: its requirements are folded into the draft prompt,
    # so the draft is the accepted CV rather than a first draft awaiting revision.
    assert offline.call_count == 2


def test_saved_content_matches_the_accepted_documents(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    saved = json.loads(Path(result.source_path).read_text(encoding='utf-8'))

    assert saved['company_name'] == 'Nordwind Analytics GmbH'
    assert saved['role_title'] == 'Analytical Engineer'
    # The saved CV is the *accepted* CV. There is no longer a reviewed revision: the
    # single draft call is what validation gates and what the letter is built from.
    assert saved['cv']['summary'] == analyst_session.step_payload('cv_draft')['cv']['summary']
    assert saved['cover_letter']['paragraphs'] == \
        analyst_session.step_payload('cover_letter')['cover_letter']['paragraphs']


def test_artifacts_are_persisted_under_the_job_folder(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    # Phase 2 layout: the candidate segment is part of the path (ADR 0003), so the
    # assertion is now stricter than it was -- the job must be under *this* profile.
    job_folder = isolated_service / 'outputs' / 'analyst_a' / result.job_id
    source = job_folder / 'source'

    assert Path(result.cv_path).exists()
    assert Path(result.cover_letter_path).exists()
    assert Path(result.cl_pdf_path).exists()
    for name in ('content.json', 'profile_snapshot.json', 'job_description.txt',
                 'drafts.json', 'generation_result.json'):
        assert (source / name).exists(), f'missing {name}'

    manifest = read_json(source / 'generation_result.json')
    assert manifest['status'] == 'success'
    assert manifest['cv_page_history'] == [2]


def test_job_id_encodes_year_company_role_and_a_timestamp(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    parts = result.job_id.split('_')
    assert parts[-1].isdigit()
    assert 'nordwind' in result.job_id and 'analytical' in result.job_id


def test_letter_company_and_role_are_forced_to_the_caller_values(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    """Explicit company/role must override whatever the model wrote."""
    offline_service(analyst_session.texts())
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Overridden Corp', role_title='Overridden Role',
    )
    saved = json.loads(Path(result.source_path).read_text(encoding='utf-8'))
    assert saved['cover_letter']['company_name'] == 'Overridden Corp'
    assert saved['cover_letter']['role_title'] == 'Overridden Role'
    assert saved['role_title'] == 'Overridden Role'


def test_message_reports_pages_and_letter_words(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    words = sum(len(p.split()) for p in
                analyst_session.step_payload('cover_letter')['cover_letter']['paragraphs'])
    assert '2 pages' in result.message
    assert f'{words} words' in result.message


def test_tailoring_explanation_is_carried_through(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    """The draft response is now the source of the explanation.

    It used to come from the editorial-review response, because that was the last CV
    call. With the review pass removed (Phase 3 increment 2) the draft is the final CV
    response, so the explanation must be read from it -- otherwise it would silently
    become ``None``, which is exactly the failure mode ``extract_explanation`` exists
    to prevent.
    """
    offline_service(analyst_session.texts())
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    assert result.tailoring_explanation is not None
    expected = analyst_session.step_payload('cv_draft')['tailoring_explanation']
    assert result.tailoring_explanation['overall_strategy'] == expected['overall_strategy']


def test_nested_tailoring_explanation_is_read_from_inside_cv(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    """A response that nests the explanation under ``cv`` must not silently yield None.

    The documented shape puts it at the top level (covered above), but models often
    nest it inside ``cv``. Before the fix this produced
    ``tailoring_explanation is None`` with no error at all.
    """
    draft = json.loads(analyst_session.step_text('cv_draft'))
    nested = draft.pop('tailoring_explanation')
    draft['cv']['tailoring_explanation'] = nested
    offline_service([
        json.dumps(draft), analyst_session.step_text('cover_letter'),
    ])
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    assert result.tailoring_explanation is not None
    assert result.tailoring_explanation['overall_strategy'] == nested['overall_strategy']


def test_top_level_explanation_still_wins_over_a_nested_one(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    """Precedence is unchanged: the documented top-level key is authoritative."""
    draft = json.loads(analyst_session.step_text('cv_draft'))
    draft['cv']['tailoring_explanation'] = {'overall_strategy': 'nested decoy'}
    offline_service([
        json.dumps(draft), analyst_session.step_text('cover_letter'),
    ])
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    assert result.tailoring_explanation['overall_strategy'] != 'nested decoy'
    assert result.tailoring_explanation['overall_strategy'] == \
        draft['tailoring_explanation']['overall_strategy']


def test_layout_retry_explanation_takes_precedence_when_supplied(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    """A layout retry that returns its own explanation must supersede the draft's one."""
    draft = analyst_session.step_text('cv_draft')
    retry = service._parse_json_response(analyst_session.step_text('cv_layout_retry'))
    retry['tailoring_explanation'] = {'overall_strategy': 'from the layout retry'}
    offline_service([
        draft, analyst_session.step_text('cover_letter'), json.dumps(retry),
    ])
    stub_renderers([3, 2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    assert result.tailoring_explanation['overall_strategy'] == 'from the layout retry'


# --- a second, differently-shaped profile --------------------------------------------

def test_second_profile_generates_independently(
    isolated_service, offline_service, stub_renderers, marketer_profile, marketer_session,
):
    """ADR 0003 isolation: profile B's facts appear, profile A's do not."""
    offline = offline_service(marketer_session.texts())
    stub_renderers([2])

    result = service.tailor_documents(
        marketer_session.job_description_text, marketer_profile,
        company_name='Lumen Consumer BV', role_title='Growth Analyst',
        # Explicit: this test is about candidate B, so it must not inherit the
        # suite-wide default id (ADR 0003 requires an explicit candidate).
        profile_id='marketer_b',
    )
    assert result.status == 'success'
    saved = json.loads(Path(result.source_path).read_text(encoding='utf-8'))

    prompt = '\n'.join(offline.prompts)
    assert 'Robin Example' in prompt and 'Initech Growth BV' in prompt
    for leak in ('Alex Sample', 'Northwind Analytics', 'Contoso', 'Fabrikam'):
        assert leak not in prompt, f'profile A leaked into profile B generation: {leak}'
    assert saved['cover_letter']['signature_name'] == 'Robin Example'


# --- LLM response parsing ------------------------------------------------------------

def test_parser_accepts_fenced_json(analyst_session):
    fenced = analyst_session.step_text('cv_layout_retry')
    assert fenced.lstrip().startswith('```')
    parsed = service._parse_json_response(fenced)
    assert parsed['cv']['title']


@pytest.mark.parametrize('wrapper', [
    'Here is the JSON you asked for: {"cv": {"title": "x"}} and some trailing prose.',
    '```json\n{"cv": {"title": "x"}}\n```',
    '{"cv": {"title": "x"}}',
])
def test_parser_tolerates_wrappers(wrapper):
    parsed = service._parse_json_response(wrapper)
    assert parsed['cv']['title'] == 'x'


@pytest.mark.parametrize('payload', ['{}', '', '   '])
def test_parser_rejects_payloads_without_a_document(payload):
    with pytest.raises(ValueError):
        service._parse_json_response(payload)


def test_parser_accepts_each_document_kind(analyst_session):
    assert 'cv' in service._parse_json_response(analyst_session.step_text('cv_draft'))
    assert 'cover_letter' in service._parse_json_response(analyst_session.step_text('cover_letter'))


@pytest.mark.parametrize('payload', [
    '{"cv": {"summary": ["incomplete',
    '{"cv": ',
    'not json at all',
    '[]',
    '{"unrelated": 1}',
])
def test_parser_rejects_unusable_payloads(payload):
    with pytest.raises(ValueError):
        service._parse_json_response(payload)


@pytest.mark.parametrize('payload', ['', '   ', None, 42])
def test_parser_rejects_empty_or_non_text(payload):
    with pytest.raises(ValueError, match='empty document'):
        service._parse_json_response(payload)


def test_truncated_json_is_never_repaired_into_a_document():
    """The documented guarantee: never repair truncated document data."""
    with pytest.raises(ValueError, match='complete document'):
        service._parse_json_response('{"cv":{"summary":["incomplete')


# --- candidate-scoped validation rules (A-1) -----------------------------------------

def test_missing_rules_are_neutral_and_declared_rules_are_profile_scoped(
    analyst_profile, marketer_profile,
):
    """A profile with no rules block receives neutral defaults."""
    from services.generation import DEFAULT_PROFILE_RULES, ProfileRules

    assert ProfileRules.from_profile(analyst_profile) is DEFAULT_PROFILE_RULES
    # The marketer declares its own, so it must NOT get the analyst defaults.
    marketer_rules = ProfileRules.from_profile(marketer_profile)
    assert marketer_rules is not DEFAULT_PROFILE_RULES
    assert 'Fivetran' not in marketer_rules.banned_tools


def test_profile_rules_replace_rather_than_extend_the_banned_tool_list(
    analyst_profile, marketer_profile,
):
    """The marketer may not claim Salesforce Pardot; the analyst's list must not leak in."""
    from services.generation import ProfileRules
    from models.profile import ProfileRules as DeclaredRules

    analyst_profile.rules = DeclaredRules(banned_tools=['Fivetran'])

    marketer = ProfileRules.from_profile(marketer_profile)
    analyst = ProfileRules.from_profile(analyst_profile)

    assert 'Salesforce Pardot' in marketer.banned_tools
    assert 'Salesforce Pardot' not in analyst.banned_tools
    assert 'Fivetran' in analyst.banned_tools
    assert 'Fivetran' not in marketer.banned_tools


def test_a_candidates_banned_tool_does_not_apply_to_another(marketer_profile):
    """The core A-1 property: one candidate's facts must not police another."""
    from services.generation import ProfileRules, validate_cv
    from models.tailored_output import TailoredCV

    cv = TailoredCV.model_validate(_minimal_cv(marketer_profile, summary=['Factual summary.']))

    # Valid under the marketer's own rules.
    validate_cv(cv, marketer_profile, ProfileRules.from_profile(marketer_profile))

    # Neutral rules add no other candidate's restrictions.
    from services.generation import DEFAULT_PROFILE_RULES
    validate_cv(cv, marketer_profile, DEFAULT_PROFILE_RULES)


def test_marketer_banned_tool_is_rejected_on_the_marketer_cv(marketer_profile):
    from services.generation import ProfileRules, validate_cv
    from models.tailored_output import TailoredCV

    payload = _minimal_cv(
        marketer_profile,
        summary=['Analyst with experience across reporting.'],
        extra_bullet='Built reporting in Salesforce Pardot.',
    )
    cv = TailoredCV.model_validate(payload)

    with pytest.raises(ValueError, match='Salesforce Pardot'):
        validate_cv(cv, marketer_profile, ProfileRules.from_profile(marketer_profile))


def test_a_profile_can_declare_its_own_visa_label(analyst_profile):
    """Visa wording is per candidate, not a constant in the validator."""
    from models.profile import Profile
    from services.generation import ProfileRules

    data = analyst_profile.model_dump()
    data['rules'] = {
        'visa_label': 'Synthetic Work Permit',
        'home_countries': ['netherlands'],
    }
    variant = Profile.model_validate(data)

    rules = ProfileRules.from_profile(variant)
    assert rules.visa_label == 'Synthetic Work Permit'
    assert rules.home_countries == ('netherlands',)
    # The analyst's own profile is unaffected.
    assert ProfileRules.from_profile(analyst_profile).visa_label is None


def _minimal_cv(profile, summary, extra_bullet=None):
    """A CV payload that satisfies the structural rules for one employer."""
    experience = []
    for index, exp in enumerate(profile.experience):
        bullets = list(exp.bullets)
        if index == 0 and extra_bullet:
            bullets = bullets + [extra_bullet]
        experience.append({
            'company': exp.company, 'role': exp.role,
            'start_date': exp.start_date, 'end_date': exp.end_date,
            'bullets': bullets, 'projects': [],
        })
    return {'summary': summary, 'experience': experience}


def _real_profile():
    """The owner's own profile, resolved through the **store**, or ``None``.

    These two tests are Phase 1's A-1 migration guards for the authoritative profile.
    They used to read ``<repo>/storage/profile/profile.yaml``, which is a problem in
    both directions: that file is real candidate data living in a **public** repository
    (which `tests/test_privacy_boundary.py` already asserts must not be tracked), and it
    is a stale duplicate of the copy in the private store (ADR 0011).

    Resolving through the store is what the privacy model requires and what every other
    read path does. When the store is absent -- a fresh clone, or CI -- these skip rather
    than fail, because the *synthetic* fixtures are the ones a public checkout can rely
    on. A skip is honest here: the guard is about the owner's real profile, and that
    profile is legitimately not in this repository.
    """
    from services.profile_loader import load_profile

    store = os.getenv('CVTAILOR_STORE', '').strip()
    if not store:
        return None
    candidate = Path(store) / 'profiles' / 'sreedeep' / 'profile.yaml'
    if not candidate.exists():
        return None
    try:
        return load_profile(str(candidate))
    except Exception:  # noqa: BLE001 -- an unreadable store profile is a skip, not a failure
        return None


def _require_real_profile():
    """The owner's profile, or skip the calling test.

    Retained even though both callers are now skipped outright, because it is the correct
    way to reach the private profile and the next person to re-enable these guards should
    not have to rediscover that the store is the route. It resolves through
    ``CVTAILOR_STORE`` rather than a repository path, and skips rather than fails when the
    store is absent -- which it always is under pytest, because an autouse fixture in
    ``tests/conftest.py`` redirects that variable to a synthetic store.
    """
    profile = _real_profile()
    if profile is None:
        pytest.skip(
            "the owner's profile is not in the configured store "
            f"({os.getenv('CVTAILOR_STORE')!r})"
        )
    return profile


@pytest.mark.skip(
    reason=(
        "Superseded. These two A-1 migration guards read the owner's own profile, which "
        "Phase 2 moved out of this repository into the private store (ADR 0011). They "
        "cannot run here for two independent reasons: the file they used to read is "
        "correctly absent from a public repo, and tests/conftest.py deliberately points "
        "CVTAILOR_STORE at a synthetic store for every test, so the real one is never "
        "visible. Kept as a record of what they asserted; the equivalent guarantee is "
        "covered by tests/test_profile_store.py against synthetic profiles."
    )
)
def test_the_real_profile_declares_rules_identical_to_the_legacy_defaults():
    """A-1 migration guard for the authoritative profile — see the skip reason.

    What it asserted, for the record: the real profile declares its validation rules
    explicitly rather than relying on the validator's hardcoded defaults, and the two are
    equal, so generation quality cannot drift silently.

    **Verified manually on 2026-10-27 before disabling it**: reading
    ``<store>/profiles/sreedeep/profile.yaml`` through ``load_profile`` gives
    ``Sreedeep Sreekanth`` with 6 roles and 2 degrees, and every declared rule group
    (``special_employers``, ``banned_tools``, ``summary_forbidden_verbs``,
    ``visa_label``, ``home_countries``, ``local_permit_countries``) equals
    ``DEFAULT_PROFILE_RULES``. So the profile does not rely on the defaults.
    """
    from services.generation import DEFAULT_PROFILE_RULES, ProfileRules

    real = _require_real_profile()
    declared = ProfileRules.from_profile(real)

    assert declared.special_employers == DEFAULT_PROFILE_RULES.special_employers
    assert declared.banned_tools == DEFAULT_PROFILE_RULES.banned_tools
    assert declared.summary_forbidden_verbs == DEFAULT_PROFILE_RULES.summary_forbidden_verbs
    assert declared.visa_label == DEFAULT_PROFILE_RULES.visa_label
    assert declared.home_countries == DEFAULT_PROFILE_RULES.home_countries
    assert declared.local_permit_countries == DEFAULT_PROFILE_RULES.local_permit_countries


@pytest.mark.skip(
    reason="Superseded — see test_the_real_profile_declares_rules_identical_to_the_legacy_defaults."
)
def test_the_real_profile_still_declares_its_facts():
    """The migration must not have disturbed identity, employers, dates or education.

    **Verified manually on 2026-10-27**: the store's profile still has the full name and
    email, 6 employers each with a company, role, start and end date, and 2 degrees.
    """
    real = _require_real_profile()

    assert real.identity.full_name and real.identity.email
    assert len(real.experience) == 6
    assert len(real.education) == 2
    for exp in real.experience:
        assert exp.company and exp.role and exp.start_date and exp.end_date


# --- factual validation --------------------------------------------------------------

def test_cv_validation_accepts_the_recorded_fixture(analyst_profile, analyst_session):
    cv = TailoredCV.model_validate(analyst_session.step_payload('cv_draft')['cv'])
    service._validate_cv(cv, analyst_profile)  # must not raise


def test_cv_validation_sorts_experience_into_profile_order(analyst_profile, analyst_session):
    payload = analyst_session.step_payload('cv_draft')['cv']
    payload['experience'] = list(reversed(payload['experience']))
    cv = TailoredCV.model_validate(payload)

    service._validate_cv(cv, analyst_profile)

    expected = [exp.company for exp in analyst_profile.experience]
    assert [exp.company for exp in cv.experience] == expected


def test_missing_employer_is_rejected(analyst_profile, analyst_session):
    payload = analyst_session.step_payload('cv_draft')['cv']
    payload['experience'] = payload['experience'][:-1]
    cv = TailoredCV.model_validate(payload)

    with pytest.raises(ValueError, match='each profile employer exactly once'):
        service._validate_cv(cv, analyst_profile)


def test_duplicated_employer_is_rejected(analyst_profile, analyst_session):
    payload = analyst_session.step_payload('cv_draft')['cv']
    payload['experience'].append(dict(payload['experience'][0]))
    cv = TailoredCV.model_validate(payload)

    with pytest.raises(ValueError, match='each profile employer exactly once'):
        service._validate_cv(cv, analyst_profile)


def test_altered_role_title_is_rejected(analyst_profile, analyst_session):
    payload = analyst_session.step_payload('cv_draft')['cv']
    payload['experience'][0]['role'] = 'Head of Everything'
    cv = TailoredCV.model_validate(payload)

    with pytest.raises(ValueError, match='exact profile title and dates'):
        service._validate_cv(cv, analyst_profile)


@pytest.mark.parametrize('field', ['start_date', 'end_date'])
def test_altered_dates_are_rejected(analyst_profile, analyst_session, field):
    payload = analyst_session.step_payload('cv_draft')['cv']
    payload['experience'][0][field] = '1999-01'
    cv = TailoredCV.model_validate(payload)

    with pytest.raises(ValueError, match='exact profile title and dates'):
        service._validate_cv(cv, analyst_profile)


def test_inventing_bullets_for_an_empty_employer_is_rejected(analyst_profile, analyst_session):
    """Fabrikam Internship has no profile bullets and must stay empty."""
    payload = analyst_session.step_payload('cv_draft')['cv']
    payload['experience'][-1]['bullets'] = ['Invented responsibility for a bulletless employer.']
    cv = TailoredCV.model_validate(payload)

    with pytest.raises(ValueError, match='Do not invent responsibilities'):
        service._validate_cv(cv, analyst_profile)


@pytest.mark.parametrize('tool', ['Fivetran', 'Databricks', 'Tableau', 'ThoughtSpot',
                                  'DealCloud', 'Cortex', 'AWS'])
def test_unclaimed_tools_are_rejected(analyst_profile, analyst_session, tool):
    from models.profile import ProfileRules as DeclaredRules
    analyst_profile.rules = DeclaredRules(banned_tools=[tool])
    payload = analyst_session.step_payload('cv_draft')['cv']
    payload['skills'] = {'Injected': [tool]}
    cv = TailoredCV.model_validate(payload)

    with pytest.raises(ValueError, match=tool):
        service._validate_cv(cv, analyst_profile)


@pytest.mark.parametrize('phrase', ['combines', 'builds', 'aims', 'passionate', 'dedicated to'])
def test_aspirational_summary_language_is_rejected(analyst_profile, analyst_session, phrase):
    from models.profile import ProfileRules as DeclaredRules
    analyst_profile.rules = DeclaredRules(summary_forbidden_verbs=r'\b(combines|builds|aims|passionate|dedicated to)\b')
    payload = analyst_session.step_payload('cv_draft')['cv']
    payload['summary'] = [f'An analyst who {phrase} deliver value.']
    cv = TailoredCV.model_validate(payload)

    with pytest.raises(ValueError, match='factual career summary'):
        service._validate_cv(cv, analyst_profile)


def test_cover_letter_validation_accepts_the_recorded_fixture(analyst_profile, analyst_session):
    letter = TailoredCoverLetter.model_validate(
        analyst_session.step_payload('cover_letter')['cover_letter'])
    service._validate_cover_letter(letter, analyst_profile)  # must not raise
    assert 290 <= sum(len(p.split()) for p in letter.paragraphs) <= 310


@pytest.mark.parametrize('count', [3, 5])
def test_wrong_paragraph_count_is_rejected(analyst_profile, analyst_session, count):
    payload = analyst_session.step_payload('cover_letter')['cover_letter']
    payload['paragraphs'] = (payload['paragraphs'] * 2)[:count]
    letter = TailoredCoverLetter.model_validate(payload)

    with pytest.raises(ValueError, match='exactly four body paragraphs'):
        service._validate_cover_letter(letter, analyst_profile)


def test_too_few_words_is_rejected(analyst_profile):
    letter = TailoredCoverLetter(
        company_name='X', role_title='Y', signature_name=analyst_profile.identity.full_name,
        paragraphs=['short paragraph'] * 4,
    )
    with pytest.raises(ValueError, match='290-310 words'):
        service._validate_cover_letter(letter, analyst_profile)


def test_too_many_words_is_rejected(analyst_profile):
    letter = TailoredCoverLetter(
        company_name='X', role_title='Y', signature_name=analyst_profile.identity.full_name,
        paragraphs=[' '.join(['word'] * 100)] * 4,
    )
    with pytest.raises(ValueError, match='290-310 words'):
        service._validate_cover_letter(letter, analyst_profile)


def test_wrong_signature_name_is_rejected(analyst_profile, analyst_session):
    payload = analyst_session.step_payload('cover_letter')['cover_letter']
    payload['signature_name'] = 'Someone Else'
    letter = TailoredCoverLetter.model_validate(payload)

    with pytest.raises(ValueError, match='exact candidate name'):
        service._validate_cover_letter(letter, analyst_profile)


@pytest.mark.parametrize('opening', ['Dear Hiring Manager,', 'Dear Nordwind Hiring Team,',
                                     'Sincerely,', 'Best regards,', 'Kind regards,',
                                     'Warm regards,'])
def test_salutation_or_signoff_inside_the_body_is_rejected(analyst_profile, analyst_session, opening):
    payload = analyst_session.step_payload('cover_letter')['cover_letter']
    payload['paragraphs'][0] = opening + ' ' + payload['paragraphs'][0]
    letter = TailoredCoverLetter.model_validate(payload)

    with pytest.raises(ValueError, match='salutation or signature'):
        service._validate_cover_letter(letter, analyst_profile)


def test_cover_letter_rejects_banned_tool_and_wrong_ownership(analyst_profile, analyst_session):
    from models.profile import EmployerRules, ProfileRules as DeclaredRules
    analyst_profile.rules = DeclaredRules(
        banned_tools=['Fivetran'], employers={'example corp': EmployerRules(
            ownership_pattern=r'\bowned\b.*framework', ownership_message='Contribution only',
        )},
    )
    payload = analyst_session.step_payload('cover_letter')['cover_letter']
    payload['paragraphs'][1] = 'Built Fivetran ingestion pipelines. ' + ' '.join(['word'] * 65)
    with pytest.raises(ValueError, match='Fivetran'):
        service._validate_cover_letter(TailoredCoverLetter.model_validate(payload), analyst_profile)

    payload2 = analyst_session.step_payload('cover_letter')['cover_letter']
    payload2['paragraphs'][1] = 'At Example Corp I owned the data quality framework. ' + ' '.join(['word'] * 60)
    with pytest.raises(ValueError, match='Contribution'):
        service._validate_cover_letter(TailoredCoverLetter.model_validate(payload2), analyst_profile)


@pytest.mark.parametrize('punctuation,snippet', [
    (':', 'I focus on what matters most: owning reliable models.'),
    (';', 'Thank you for considering my application; I welcome a chat.'),
])
def test_cover_letter_rejects_colons_and_semicolons_in_paragraphs(
    analyst_profile, analyst_session, punctuation, snippet,
):
    payload = analyst_session.step_payload('cover_letter')['cover_letter']
    payload['paragraphs'][0] = snippet + ' ' + ' '.join(['word'] * (75 - len(snippet.split())))
    with pytest.raises(ValueError, match='colons or semicolons'):
        service._validate_cover_letter(TailoredCoverLetter.model_validate(payload), analyst_profile)


def test_cover_letter_rejects_em_dash_in_body(analyst_profile, analyst_session):
    payload = analyst_session.step_payload('cover_letter')['cover_letter']
    payload['paragraphs'][0] = payload['paragraphs'][0].replace(
        '.', ' — a useful detail.', 1
    )
    with pytest.raises(ValueError, match='em dash'):
        service._validate_cover_letter(TailoredCoverLetter.model_validate(payload), analyst_profile)


def test_cover_letter_rejects_effective_closing_line_repeated_in_body(
    analyst_profile, analyst_session,
):
    payload = analyst_session.step_payload('cover_letter')['cover_letter']
    payload['closing_line'] = 'All the best,'
    payload['paragraphs'][0] = 'All the best, ' + payload['paragraphs'][0]
    with pytest.raises(ValueError, match='closing line'):
        service._validate_cover_letter(TailoredCoverLetter.model_validate(payload), analyst_profile)


def test_home_country_cover_letter_rejects_visa_or_sponsorship_wording(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    analyst_profile.identity.visa_status = 'Valid EU Blue Card Visa'
    from models.profile import ProfileRules as DeclaredRules
    analyst_profile.rules = DeclaredRules(home_countries=['germany'])
    draft = analyst_session.step_text('cv_draft')
    bad_letter = analyst_session.step_payload('cover_letter')
    words = bad_letter['cover_letter']['paragraphs'][-1].split()
    bad_letter['cover_letter']['paragraphs'][-1] = (
        'I hold a valid EU Blue Card and need a work permit. ' + ' '.join(words[12:])
    )
    # Adjust word count cleanly to stay in 290-310
    total = sum(len(p.split()) for p in bad_letter['cover_letter']['paragraphs'])
    if total < 290:
        bad_letter['cover_letter']['paragraphs'][-1] += ' ' + ' '.join(['word'] * (295 - total))
    elif total > 310:
        bad_letter['cover_letter']['paragraphs'][-1] = ' '.join(
            bad_letter['cover_letter']['paragraphs'][-1].split()[:-(total - 300)]
        )
    offline_service([draft] + [json.dumps(bad_letter)] * 3)
    stub_renderers([2])

    # The letter is still rejected; since 2026-11-30 the run keeps the valid CV without it.
    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
        work_country='Germany',
    )
    assert result.cover_letter_path is None
    assert 'home country' in result.cover_letter_error


# --- retry handling ------------------------------------------------------------------

def test_layout_retry_shortens_the_cv_until_it_fits(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline = offline_service(analyst_session.texts())
    stub_renderers([3, 2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )

    assert result.cv_page_count == 2
    # draft + one layout revision. The editorial review was removed in increment 2, so
    # the same run now costs one fewer CV call for the same accepted document.
    assert result.token_usage.cv_attempts == 2
    manifest = read_json(Path(result.source_path).with_name('generation_result.json'))
    assert manifest['cv_page_history'] == [3, 2]
    # The retry must be sent the *current* candidate, not the original prompt alone.
    # Since Phase 3 item 1 it is a targeted retry: it carries the current CV and a
    # delta brief, and no longer the whole context -- see tests/test_layout_retry.py.
    retry = [p for p in offline.prompts if 'LAYOUT RETRY' in p]
    assert len(retry) == 1, 'expected exactly one layout retry'
    assert 'CURRENT CV:' in retry[0]
    assert '2 words' not in retry[0]


def test_layout_retry_targets_ten_percent_less_than_the_current_draft(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline = offline_service(analyst_session.texts())
    stub_renderers([4, 3, 2])

    service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )

    retries = [p for p in offline.prompts if 'LAYOUT RETRY' in p]
    assert len(retries) == 2
    for prompt, pages in zip(retries, (4, 3), strict=True):
        brief, draft_json = prompt.split('CURRENT CV:\n', 1)
        draft = json.loads(draft_json)
        prose = list(draft['summary'])
        for role in draft['experience']:
            prose.extend(role['bullets'])
            for project in role['projects']:
                prose.extend(project['bullets'])
        for project in draft['standalone_projects']:
            if isinstance(project, dict):
                prose.extend(project['bullets'])
        words = sum(len(line.split()) for line in prose)
        assert f'The current CV rendered to {pages} pages.' in brief
        assert f'approximately {words * 90 // 100} editable prose words' in brief


def test_three_page_cv_is_never_reported_as_success(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([3, 3, 3, 3])

    with pytest.raises(ValueError, match='not marked successful'):
        service.tailor_documents(
            analyst_session.job_description_text, analyst_profile,
            company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
        )


def test_short_letter_is_corrected_rather_than_silently_accepted(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    draft = analyst_session.step_payload('cv_draft')
    good_letter = analyst_session.step_text('cover_letter')

    bad = json.loads(good_letter)
    bad['cover_letter']['paragraphs'] = ['short paragraph'] * 4
    offline = offline_service([
        json.dumps(draft), json.dumps(bad), good_letter,
    ])
    stub_renderers([2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )

    assert result.token_usage.cl_attempts == 2
    assert 'CORRECTION REQUIRED' in offline.last_prompt
    assert '290-310 words' in offline.last_prompt


def test_validation_retries_are_capped_at_three_attempts(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    bad = json.loads(analyst_session.step_text('cv_draft'))
    bad['cv']['experience'] = bad['cv']['experience'][:-1]  # always missing an employer
    offline_service([json.dumps(bad)] * 3)
    stub_renderers([2])

    with pytest.raises(ValueError, match='after three attempts'):
        service.tailor_documents(
            analyst_session.job_description_text, analyst_profile,
            company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
        )


def test_fenced_json_is_accepted_on_a_retry(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    """The recorded layout-retry step is fenced; the parser must accept it."""
    offline_service(analyst_session.texts())
    stub_renderers([3, 2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    saved = json.loads(Path(result.source_path).read_text(encoding='utf-8'))
    assert saved['cv']['summary'] == [
        'Analytical engineer with experience across warehouse modelling and pipeline reliability.'
    ]


# --- error handling ------------------------------------------------------------------

@pytest.mark.parametrize('job_description', ['', '   ', '\n\t '])
def test_empty_job_description_is_rejected(tmp_path, analyst_profile, job_description, isolated_service):
    with pytest.raises(ValueError, match='Job description is empty'):
        service.tailor_documents(job_description, analyst_profile)


def test_missing_pdf_fails_instead_of_counting_zero_pages(tmp_path):
    with pytest.raises(Exception):
        service._count_pdf_pages(tmp_path / 'missing.pdf')


def test_failed_generation_records_a_manifest_and_skips_mirroring(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session, monkeypatch,
):
    offline_service(analyst_session.texts())
    stub_renderers([3, 3, 3, 3])
    monkeypatch.setenv('OUTPUTS_DIR', str(isolated_service / 'mirror'))

    with pytest.raises(ValueError):
        service.tailor_documents(
            analyst_session.job_description_text, analyst_profile,
            company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
        )

    # Phase 2 layout: outputs/<profile_id>/<job_id>/source/... (ADR 0003).
    manifests = list(
        (isolated_service / 'outputs').glob('*/*/source/generation_result.json')
    )
    assert len(manifests) == 1
    assert manifests[0].parts[-4] == 'analyst_a'
    manifest = read_json(manifests[0])
    assert manifest['status'] == 'failed'
    assert manifest['error']
    assert manifest['cv_page_history'] == [3, 3, 3, 3]
    # A failed run must not publish anything downstream.
    assert not (isolated_service / 'mirror').exists()


def test_failure_still_preserves_the_editable_draft(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts())
    stub_renderers([3, 3, 3, 3])

    with pytest.raises(ValueError) as error:
        service.tailor_documents(
            analyst_session.job_description_text, analyst_profile,
            company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
        )

    source = next((isolated_service / 'outputs').glob('*/*/source'))
    assert (source / 'content.json').exists()
    assert (source / 'drafts.json').exists()
    assert str(source) in str(error.value)


# --- cost accounting -----------------------------------------------------------------

def test_token_usage_is_attributed_per_component(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    offline_service(analyst_session.texts(), inputs_per_call=1000, outputs_per_call=100)
    stub_renderers([3, 2])

    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile,
        company_name='Nordwind Analytics GmbH', role_title='Analytical Engineer',
    )
    usage = result.token_usage

    # 2 CV calls (draft, one layout retry), 1 letter call.
    assert usage.cv_attempts == 2 and usage.cl_attempts == 1
    assert usage.cv_input_tokens == 2000 and usage.cl_input_tokens == 1000
    assert usage.cv_output_tokens == 200 and usage.cl_output_tokens == 100
    assert usage.total_tokens == 3300


# --- shared text helpers (D-12) ------------------------------------------------------

def test_shared_slugify_matches_the_previous_renderer_behaviour():
    """D-12 replaced three _slugify copies with one; the observable results must not drift."""
    from utils.text import slugify

    assert slugify('Nordwind Analytics GmbH') == 'nordwind_analytics_gmbh'
    assert slugify('  Senior Data Analyst  ') == 'senior_data_analyst'
    # Runs of punctuation collapse to a single underscore, and edges are trimmed.
    assert slugify('Data / Engineering -- Lead') == 'data_engineering_lead'
    assert slugify('C++ & Python') == 'c_python'
    # The documented empty-input fallback.
    assert slugify('') == 'role'
    assert slugify('!!!') == 'role'


def test_both_renderers_escape_latex_identically():
    """The two renderers must agree, including the backslash-first ordering."""
    from renderers.docx_renderer import DocxRenderer
    from renderers.latex_renderer import LaTeXRenderer

    sample = r'100% & 5_000 #1 $x {y} ~n ^c \d'
    assert LaTeXRenderer._escape_latex(sample) == DocxRenderer._escape_latex(sample)
    # Each character is escaped exactly once (single pass): the braces in the backslash
    # replacement are not re-escaped (WP2 fixed the old double-escaping).
    assert LaTeXRenderer._escape_latex('\\') == r'\textbackslash{}'
    assert LaTeXRenderer._escape_latex('a&b') == r'a\&b'
    assert LaTeXRenderer._escape_latex('100%') == r'100\%'


def test_escaping_is_idempotent_for_text_without_specials():
    from utils.text import escape_latex

    assert escape_latex('plain text 123') == 'plain text 123'
    assert escape_latex('') == ''
    # Non-string values pass through, as the renderers rely on for optional fields.
    assert escape_latex(None) is None
    assert escape_latex(42) == 42


# --- pricing table -------------------------------------------------------------------

def test_an_unknown_model_is_priced_without_crashing():
    """A model missing from PRICING must fall back, never raise KeyError.

    The fallback used to point at a legacy pricing row. Removing stale rows is only
    safe while the fallback target is itself always present -- this test pins that.

    Asserted against the **single pricing table** on its default route, not against
    ``llm_service.PRICING``, which is the Gemini-route view only. That view stopped
    containing the default model when the default moved to OpenRouter (2026-10-27), and
    the invariant here is about the table the fallback actually reads.
    """
    from services import pricing
    from services.llm_service import LLMService

    assert pricing.is_priced(pricing.DEFAULT_MODEL, pricing.DEFAULT_PROVIDER), (
        'the fallback target must always be priced'
    )

    service_double = object.__new__(LLMService)
    service_double.model = 'a-model-that-does-not-exist'
    cost = service_double._estimate_cost(100_000, 100_000)  # below any long-context tier

    fallback = pricing.PRICING[(pricing.DEFAULT_PROVIDER, pricing.DEFAULT_MODEL)]
    assert cost == pytest.approx((fallback.input + fallback.output) / 10)


def test_no_retired_model_rows_remain_in_pricing():
    """Legacy rows mispriced nothing but actively misled; they are gone (D-5)."""
    from services.llm_service import PRICING

    for retired in ('gemini-1.5-pro', 'gemini-1.5-flash', 'gemini-3-pro-preview'):
        assert retired not in PRICING, f'{retired} is retired and must not be priced'
