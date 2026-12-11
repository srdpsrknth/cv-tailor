"""A run keeps a valid CV when its cover letter fails, and the letter can be drafted later.

Regression for a real run (2026-11-30): the CV validated, the letter failed its checks
three times, and the whole run was marked failed, so the candidate had no usable CV.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from services import tailor_service as service
from services import cover_letter_draft as letters
from services.paid_call_log import read_paid_calls
from support import make_blank_pdf

NORDWIND = 'Nordwind Analytics GmbH'
ROLE = 'Analytical Engineer'


def _bad_letter(analyst_session) -> str:
    """A letter that always fails its checks: it states a gap."""
    data = json.loads(analyst_session.step_text('cover_letter'))
    letter = data.get('cover_letter', data)
    letter['paragraphs'][0] = 'I have no prior experience with site monitoring. ' + letter['paragraphs'][0]
    return json.dumps(data)


def _cv_only_run(analyst_session, analyst_profile, offline_service, stub_renderers):
    offline = offline_service([analyst_session.step_text('cv_draft')] + [_bad_letter(analyst_session)] * 3)
    stub_renderers([2])
    result = service.tailor_documents(
        analyst_session.job_description_text, analyst_profile, company_name=NORDWIND, role_title=ROLE,
    )
    return result, offline


class _Recording:
    """An offline service that also keeps ``call_records``, as ``LLMService`` does."""

    def __init__(self, texts):
        from support import OfflineGemini

        self.offline = OfflineGemini(texts, 100, 20)
        self.call_records: list[dict] = []

    def _call_provider(self, prompt, *args, **kwargs):
        reply = self.offline._call_provider(prompt, *args, **kwargs)
        self.call_records.append({
            'requested_model': 'offline', 'input_tokens': 100, 'output_tokens': 20,
            'cost_source': 'estimated', 'cost_usd': 0.001,
        })
        return reply

    def __getattr__(self, name):
        return getattr(self.offline, name)


def _config(project_root: Path):
    from config import Config

    return Config.from_env(load_env_file=False, overrides={'project_root': project_root})


def test_a_failed_letter_keeps_the_valid_cv(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    result, offline = _cv_only_run(analyst_session, analyst_profile, offline_service, stub_renderers)

    assert offline.call_count == 4, 'one CV call and three letter attempts'
    assert result.cv_path and Path(result.cv_path).exists()
    assert result.cover_letter_path is None and result.cl_pdf_path is None
    assert 'after three attempts' in result.cover_letter_error
    assert 'no cover letter yet' in result.message

    folder = Path(result.source_path).parent.parent
    content = json.loads((folder / 'source' / 'content.json').read_text(encoding='utf-8'))
    manifest = json.loads((folder / 'source' / 'generation_result.json').read_text(encoding='utf-8'))
    assert content['cv'] and content['cover_letter'] is None
    assert manifest['status'] == 'success' and manifest['cover_letter_error'] == result.cover_letter_error
    assert letters.letter_status(folder) == {'missing': True, 'reason': result.cover_letter_error}

    # An incomplete generation is never stored: the next identical request drafts both again.
    from services.cache_store import GenerationCache
    assert GenerationCache(isolated_service / 'cache' / 'analyst_a').count() == 0


def test_the_library_calls_it_cv_only(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    from services.application_review import load_application_summary

    result, _ = _cv_only_run(analyst_session, analyst_profile, offline_service, stub_renderers)
    summary = load_application_summary(_config(isolated_service), 'analyst_a', result.job_id)
    assert summary['status'] == 'CV only'


def test_a_failed_cv_still_fails_the_run(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session,
):
    """Only the letter may fail softly: an invalid CV still stops the run, with no letter call."""
    bad = json.loads(analyst_session.step_text('cv_draft'))
    bad['cv']['experience'] = bad['cv']['experience'][:-1]
    offline = offline_service([json.dumps(bad)] * 3)
    stub_renderers([2])
    with pytest.raises(ValueError, match='after three attempts'):
        service.tailor_documents(
            analyst_session.job_description_text, analyst_profile, company_name=NORDWIND, role_title=ROLE,
        )
    assert offline.call_count == 3


@pytest.fixture
def one_page_letters(monkeypatch):
    """The real letter renderer needs LibreOffice/TeX; a blank one-page PDF stands in."""
    import renderers
    from unittest.mock import Mock

    pages = {'n': 1}

    def factory(outputs_dir, **_kwargs):
        def render(letter, profile, job_position=None):
            folder = Path(outputs_dir)
            docx = folder / 'cover_letter.docx'
            docx.write_bytes(b'docx')
            return str(docx), make_blank_pdf(folder / 'cover_letter.pdf', pages['n'])

        renderer = Mock()
        renderer.render_cover_letter.side_effect = render
        return renderer

    monkeypatch.setattr(renderers, 'create_docx_renderer', factory)
    return pages


def test_the_missing_letter_can_be_drafted_on_its_own(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session, one_page_letters,
):
    result, _ = _cv_only_run(analyst_session, analyst_profile, offline_service, stub_renderers)
    folder = Path(result.source_path).parent.parent
    cv_before = json.loads((folder / 'source' / 'content.json').read_text(encoding='utf-8'))['cv']
    config = _config(isolated_service)

    estimate = letters.estimate_letter(config, 'analyst_a', result.job_id)
    assert estimate['calls'] == {'min': 1, 'max': 3} and estimate['cost_usd']['low'] <= estimate['cost_usd']['high']

    offline = _Recording([_bad_letter(analyst_session), analyst_session.step_text('cover_letter')])
    drafted = letters.draft_letter(config, 'analyst_a', result.job_id, service=offline)

    assert drafted['cover_letter_page_count'] == 1 and drafted['calls'] == 2
    content = json.loads((folder / 'source' / 'content.json').read_text(encoding='utf-8'))
    manifest = json.loads((folder / 'source' / 'generation_result.json').read_text(encoding='utf-8'))
    assert content['cover_letter']['paragraphs'] and content['cv'] == cv_before, 'the CV is never changed'
    assert manifest['cover_letter_error'] is None and (folder / manifest['cl_pdf_path']).exists()
    assert manifest['cover_letter_drafted_separately']['previous_error'] == result.cover_letter_error
    assert letters.letter_status(folder)['missing'] is False
    # Both calls are counted in the month's spend, including the one whose reply failed.
    paid = read_paid_calls(folder / 'source')
    assert [row['kind'] for row in paid] == ['cover_letter_draft', 'cover_letter_draft']

    with pytest.raises(ValueError, match='already has a cover letter'):
        letters.draft_letter(config, 'analyst_a', result.job_id, service=offline)


def test_a_letter_that_still_fails_saves_nothing_but_counts_the_calls(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session, one_page_letters,
):
    result, _ = _cv_only_run(analyst_session, analyst_profile, offline_service, stub_renderers)
    folder = Path(result.source_path).parent.parent
    offline = _Recording([_bad_letter(analyst_session)] * 3)

    with pytest.raises(ValueError, match='after three attempts'):
        letters.draft_letter(_config(isolated_service), 'analyst_a', result.job_id, service=offline)
    assert letters.letter_status(folder)['missing'] is True
    assert len(read_paid_calls(folder / 'source')) == 3


def test_a_letter_over_one_page_is_not_saved(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session, one_page_letters,
):
    result, _ = _cv_only_run(analyst_session, analyst_profile, offline_service, stub_renderers)
    folder = Path(result.source_path).parent.parent
    one_page_letters['n'] = 2
    offline = _Recording([analyst_session.step_text('cover_letter')])

    with pytest.raises(ValueError, match='one page'):
        letters.draft_letter(_config(isolated_service), 'analyst_a', result.job_id, service=offline)
    assert letters.letter_status(folder)['missing'] is True
    assert not (folder / 'cover_letter.pdf').exists()


def test_the_cli_shows_the_estimate_and_needs_confirmation(
    isolated_service, offline_service, stub_renderers, analyst_profile, analyst_session, monkeypatch, capsys,
):
    from cli.context import EXIT_OK, EXIT_USAGE
    from cli.main import main

    result, _ = _cv_only_run(analyst_session, analyst_profile, offline_service, stub_renderers)
    folder = Path(result.source_path).parent.parent
    drafted = []
    monkeypatch.setattr(letters, 'draft_letter', lambda config, profile_id, job_id: drafted.append(job_id) or {
        'job_id': job_id, 'cover_letter_page_count': 1, 'cover_letter_words': 300,
        'files': ['letter.docx', 'letter.pdf'], 'cost_usd': 0.004, 'calls': 1,
    })

    # No terminal to confirm in, and no --yes: refused before any paid call.
    monkeypatch.setattr('sys.stdin', None)
    assert main(['--profile-id', 'analyst_a', 'letter', 'draft', result.job_id]) == EXIT_USAGE
    assert drafted == [] and letters.letter_status(folder)['missing'] is True
    assert 'Estimated $' in capsys.readouterr().out

    assert main(['--profile-id', 'analyst_a', 'letter', 'draft', result.job_id, '--yes']) == EXIT_OK
    assert drafted == [result.job_id]
    assert 'Saved: 1 page, 300 words' in capsys.readouterr().out
