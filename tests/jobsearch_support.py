"""Synthetic payloads and helpers for the job-search engine tests (R25).

Every board, employer and posting here is invented. Nothing reaches the network:
requests go through :class:`services.job_http.RecordingTransport`.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from jobsearch.config import endpoint_for_source, parse_source_spec
from services.job_http import HttpResponse, RecordingTransport


def lever_entry(token="sample-board", **options):
    return parse_source_spec("lever", token, **options)


def greenhouse_entry(token="sample-greenhouse", **options):
    return parse_source_spec("greenhouse", token, **options)


def personio_entry(tenant="sample-team", **options):
    return parse_source_spec("personio", tenant, **options)


def arbeitnow_entry():
    return parse_source_spec("arbeitnow")


def lever_posting(posting_id, title, *, description="", country="DE", city="Berlin",
                  workplace=None, created=1764500000000):
    record = {
        "id": posting_id,
        "text": title,
        "hostedUrl": f"https://jobs.lever.co/sample-board/{posting_id}",
        "categories": {"location": city, "commitment": "Full-time"},
        "country": country,
        "descriptionPlain": description,
        "createdAt": created,
    }
    if workplace:
        record["workplaceType"] = workplace
    return record


def greenhouse_posting(posting_id, title, *, content="", location="Dublin, Ireland",
                       updated="2026-11-20T10:00:00Z"):
    return {
        "id": posting_id,
        "title": title,
        "absolute_url": f"https://boards.greenhouse.io/sample/jobs/{posting_id}",
        "location": {"name": location},
        "content": content,
        "updated_at": updated,
    }


def personio_xml(*positions):
    body = []
    for position_id, name, office, description in positions:
        body.append(
            "<position>"
            f"<id>{position_id}</id><name>{name}</name><office>{office}</office>"
            "<subcompany>Sample GmbH</subcompany>"
            "<createdAt>2026-11-25T09:00:00+01:00</createdAt>"
            "<jobDescriptions><jobDescription><name>Role</name>"
            f"<value><![CDATA[<p>{description}</p>]]></value></jobDescription></jobDescriptions>"
            "</position>"
        )
    return "<workzag-jobs>" + "".join(body) + "</workzag-jobs>"


def arbeitnow_page(*records, has_next=True):
    data = [
        {"slug": slug, "title": title, "company_name": "Sample AG", "location": location,
         "remote": False, "description": f"<p>{description}</p>", "url":
         f"https://www.arbeitnow.com/jobs/{slug}", "created_at": 1764400000, "job_types": []}
        for slug, title, location, description in records
    ]
    return {"data": data, "links": {"next": "next" if has_next else None}}


def transport_for(mapping, *, robots=False):
    """Return recorded payloads and optional robots rules for those fixture paths."""
    responses = {}
    allowed_paths = {}
    for key, value in mapping.items():
        url = key if isinstance(key, str) else endpoint_for_source(key)
        responses[url] = value
        if robots and url:
            parts = urlsplit(url)
            robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
            if parts.path != "/robots.txt":
                target = f"{parts.path}?{parts.query}" if parts.query else parts.path
                allowed_paths.setdefault(robots_url, set()).add(target)
    for url, paths in allowed_paths.items():
        rules = ["User-agent: *", "Disallow: /", *(f"Allow: {path}$" for path in sorted(paths))]
        responses.setdefault(url, "\n".join(rules) + "\n")
    return RecordingTransport(responses)


def status(code, body=b"", headers=None):
    return HttpResponse(status=code, body=body, headers=headers or {})
