"""Discover postings and manage profile-scoped job-search settings."""
from __future__ import annotations

import re

from cli.context import CliError, Console, EXIT_FAILED, EXIT_OK, EXIT_USAGE
from services.profile_store import resolve_profile_id

ACTIONS = ("search", "sources", "saved", "import-url")


def run(args, console: Console, config) -> int:
    """Dispatch a ``jobs`` subcommand."""
    action = getattr(args, "jobs_action", None) or "search"
    if action == "sources":
        from cli.commands.job_search_config import sources
        if getattr(args, "job_sources_action", None):
            return sources(args, console, config)
        return list_sources(args, console, config)
    if action == "saved":
        from cli.commands.job_search_config import saved
        return saved(args, console, config)
    if action == "search":
        return search(args, console, config)
    if action == "import-url":
        return import_url(args, console, config)
    raise CliError(f"Unknown jobs action: {action}", EXIT_USAGE,
                   hint=f"Try one of: {', '.join(ACTIONS)}.")


def import_url(args, console: Console, config) -> int:
    """Read one posting page the user names, under the importer's safety rules (R20, R21)."""
    from pathlib import Path

    from jobsearch import service
    from jobsearch.importer import ImportRefused

    resolve_profile_id(config, getattr(args, "profile_id", None))  # ADR 0003: explicit profile
    out = Path(args.out) if getattr(args, "out", None) else None
    if out is not None and out.exists():
        raise CliError(f"{out} already exists.", EXIT_USAGE, hint="Choose a new file name.")
    try:
        data = service.import_posting(args.url)
    except ImportRefused as refusal:
        raise CliError(refusal.message, EXIT_FAILED) from None
    except Exception:  # noqa: BLE001 - a clean message, never a traceback
        from jobsearch.importer import MESSAGES
        raise CliError(MESSAGES["failed"], EXIT_FAILED) from None
    if out is not None:
        out.write_text(data["description"] + "\n", encoding="utf-8")
    if console.as_json:
        console.json(data)
        return EXIT_OK
    provenance = data["provenance"]
    for label, value in (("Title", data["title"]), ("Company", data["company"]),
                         ("Location", data["location"]), ("Employment", data["employment_type"]),
                         ("Salary", data["salary"]), ("Posted", data["date_posted"]),
                         ("Closes", data["valid_through"]), ("URL", provenance["url"]),
                         ("Source", provenance["source"])):
        if value:
            console.out(f"{label}: {value}")
    read_from = {"json-ld": "the page's JobPosting data", "json-ld+text": "JobPosting data and the page text",
                 "text": "the page text"}.get(data["method"], data["method"])
    console.out(f"Read from: {read_from}")
    for note in data["notes"]:
        console.warn(note)
    console.out("")
    console.out(data["description"])
    if out is not None:
        console.out("")
        console.out(f"Posting text written to {out}.")
    return EXIT_OK


def _source_selection(args, entries, *, standalone=False):
    """Apply validated, temporary CLI overrides to the configured entries."""
    from jobsearch.config import SourceConfig, parse_source_spec, preview_legacy_sources

    families = {"lever", "greenhouse", "ashby"}
    overrides = (
        (families, [f"ats:{spec}" for spec in (getattr(args, "ats", None) or [])]),
        ({"softgarden"}, [f"softgarden:{tenant}" for tenant in
                          (getattr(args, "softgarden_tenant", None) or [])]),
        ({"personio"}, [f"personio:{tenant}" for tenant in
                        (getattr(args, "personio_tenant", None) or [])]),
    )
    entries = [entry for entry in entries if entry.enabled]
    for replaced, lines in overrides:
        if not lines:
            continue
        if any(re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", line) for line in lines):
            raise CliError("Each source override must fit on a single line.", EXIT_USAGE)
        preview = preview_legacy_sources("\n".join(lines))
        if preview.issues:
            flag = "ATS board" if replaced == families else f"{lines[0].partition(':')[0]} tenant"
            raise CliError(
                f"Invalid {flag} override. {preview.issues[0].message}",
                EXIT_USAGE,
                hint="Use --ats platform:token[:Company] for ATS boards.",
            )
        entries = [entry for entry in entries if entry.family not in replaced]
        entries.extend(preview.config.sources)

    only = {item.strip().lower() for item in (getattr(args, "only_source", None) or [])}
    if only:
        known = families | {"ats", "personio", "softgarden", "arbeitnow"} | {e.family for e in entries}
        if not only <= known:
            raise CliError(
                f"No known source matches {', '.join(sorted(only - known))}.",
                EXIT_USAGE,
                hint="Use a family name such as lever or personio. Run `cvtailor jobs sources list` to see the configuration.",
            )
        entries = [entry for entry in entries if entry.family in only
                   or ("ats" in only and entry.family in families)]
        if standalone and "arbeitnow" in only:
            entries.append(parse_source_spec("arbeitnow"))
    return SourceConfig(sources=entries).sources


def list_sources(args, console: Console, config) -> int:
    """Show which sources are available and what each can do."""
    from jobsearch.registry import SOURCE_REGISTRY

    rows = [
        {"name": source.family, "status": source.status, "auth": source.auth,
         "verified": source.verified_on.isoformat(), "terms": source.terms,
         "robots": source.robots, "evidence_url": source.evidence_url,
         "official_rate_limit": source.official_rate_limit,
         "enumerable": source.capabilities.full_inventory,
         "credentials": source.capabilities.requires_key,
         "server_filters": sorted(source.capabilities.server_filters),
         "local_filters": sorted(source.local_filters)}
        for source in SOURCE_REGISTRY.values()
    ]
    if console.as_json:
        console.json({"sources": rows})
    else:
        console.table([[row["name"], row["status"], row["auth"], row["verified"], row["robots"]]
                       for row in rows], ["family", "status", "auth", "checked", "robots evidence"])
    return EXIT_OK


def _request_budget(args) -> int | None:
    budget = getattr(args, "max_requests", None)
    if budget is not None and budget < 1:
        raise CliError("--max-requests must be at least 1.", EXIT_USAGE)
    return budget


def search(args, console: Console, config) -> int:
    """Run one search through the shared job-search service (R6, R21)."""
    from dataclasses import replace

    from jobsearch import service
    from jobsearch.config import load_sources
    from jobsearch.fetch import FetchPolicy
    from jobsearch.query import QueryError
    from jobsearch.rank import CursorError
    from jobsearch.saved import load_saved_searches

    standalone = bool(getattr(args, "profile_path", None))
    saved_id = getattr(args, "saved_search", None)
    explicit_sources = any(getattr(args, field, None) for field in
                           ("only_source", "ats", "personio_tenant", "softgarden_tenant"))
    if standalone and saved_id:
        raise CliError("A saved search requires --profile-id.", EXIT_USAGE)
    limit = getattr(args, "limit", None)
    if limit is not None and limit < 1:
        raise CliError("--limit must be at least 1.", EXIT_USAGE)
    budget = _request_budget(args)
    profile_id = None if standalone else resolve_profile_id(config, getattr(args, "profile_id", None))
    definition = None
    try:
        if standalone:
            profile = config.load_profile()
            entries = ()
        else:
            profile = config.store.load(profile_id)
            source_config = load_sources(profile_id, store=config.store).config
            entries = source_config.sources
            if saved_id:
                definition = load_saved_searches(profile_id, store=config.store).config.get(saved_id)
                if definition.source_ids is not None and not explicit_sources:
                    missing = definition.missing_source_ids(source_config)
                    if missing:
                        raise ValueError(f"Saved search has missing source IDs: {', '.join(missing)}.")
                    entries = tuple(entry for entry in entries if entry.source_id in definition.source_ids)
    except Exception as error:
        raise CliError(str(error), EXIT_FAILED,
                       hint="Check the profile, sources and saved searches.") from error

    remote = getattr(args, "remote", None)
    try:
        request = service.resolve_request(
            defaults=profile.job_search, saved=definition,
            query=getattr(args, "keywords", None),
            title_only=getattr(args, "title_only", None),
            country=getattr(args, "country", None),
            city=getattr(args, "city", None),
            remote_only=remote,
            english_only=getattr(args, "english_only", None),
            include_uncertain_locations=getattr(args, "include_uncertain_locations", None),
            include_uncertain_eligibility=getattr(args, "include_uncertain_eligibility", None),
            show_ineligible=getattr(args, "show_ineligible", None),
            seniority=tuple(getattr(args, "seniority", None) or ()) or None,
            limit=limit,
            cursor=getattr(args, "cursor", None),
            refresh=getattr(args, "refresh", None),
        )
    except ValueError as error:
        raise CliError(str(error), EXIT_USAGE) from error
    # The CLI has already applied the saved selection and any temporary overrides.
    request = replace(request, source_ids=None)
    selected = _source_selection(args, entries, standalone=standalone)

    policy = FetchPolicy(request_budget=budget) if budget else FetchPolicy()
    cache = None if standalone else service.profile_feed_cache(profile_id, config.store, policy)
    if not console.as_json:
        console.out(f"Searching for {profile_id or 'standalone profile'}"
                    f"{': ' + request.query if request.query else ''}")
        if not selected:
            console.out("No enabled job sources for this search. Use jobs sources list to check the configuration.")
        else:
            console.out(f"Sources: {', '.join(entry.source_id for entry in selected)}")
        console.out("")
    try:
        result = service.search(request, profile=profile, sources=selected,
                                policy=policy, cache=cache)
    except (QueryError, CursorError) as error:
        raise CliError(str(error), EXIT_USAGE) from error

    if console.as_json:
        console.json(result.as_dict())
        return EXIT_OK
    _print_result(result, console)
    return EXIT_OK


def _print_result(result, console: Console) -> None:
    for card in result.link_cards:
        console.out(f"{card['label']} careers: {card['url']}")
    problems = [status for status in result.boards if status.state.value not in ("ok", "cached", "link_only")]
    for status in problems:
        detail = f": {status.message}" if status.message else ""
        console.warn(f"{status.source_id} {status.state.value.replace('_', ' ')}{detail}")
    for note in result.notes:
        console.warn(note)

    if not result.items:
        console.out("No matching jobs.")
    for item in result.items:
        job = item.job
        flags = []
        if item.location_confidence != "verified" and job.country.value:
            flags.append(f"{job.country.value}?")
        elif job.country.value:
            flags.append(job.country.value)
        remote = job.resolved_remote().value
        if remote != "unknown":
            flags.append(remote)
        if item.assessment.eligibility.value != "eligible":
            flags.append(item.assessment.eligibility.label.upper())
        suffix = f"  [{', '.join(flags)}]" if flags else ""
        place = job.city.value or job.location_raw
        console.out(f"{item.rank:2}. {job.title}{suffix}")
        console.out(f"    {job.company or '(company not stated)'}{'  --  ' + place if place else ''}")
        console.out(f"    {job.source}  {job.url or '(no public link)'}")
        for variant in item.variants:
            location = f" ({variant.location_raw})" if variant.location_raw else ""
            console.out(f"      Also listed: {variant.source}:{variant.source_id}{location}"
                        f"  {variant.url or '(no public link)'}")
        for signal in item.signals:
            console.out(f"      + {signal.name.replace('_', ' ')}: {signal.detail}")
        for finding in item.assessment.findings:
            console.out(f"      ! {finding.detail}")
        console.out("")

    funnel = result.funnel
    hidden = ", ".join(f"{count} {reason.replace('_', ' ')}"
                       for reason, count in funnel.exclusions.items() if count)
    console.out(f"Read {funnel.normalized} postings from {len(result.boards)} boards "
                f"({funnel.duplicates_merged} duplicates merged). {funnel.ranked} shown in "
                f"ranking ({funnel.eligible} eligible, {funnel.check} check, "
                f"{funnel.ineligible} ineligible).")
    if hidden:
        console.out(f"Hidden: {hidden}.")
    if result.next_cursor:
        console.out(f"More results: --cursor {result.next_cursor}")
