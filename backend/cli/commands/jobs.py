"""Discover postings and manage profile-scoped job-search settings."""
from __future__ import annotations

import re

from cli.context import CliError, Console, EXIT_FAILED, EXIT_OK, EXIT_USAGE
from services.profile_store import resolve_profile_id

ACTIONS = ("search", "sources", "saved")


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
    raise CliError(f"Unknown jobs action: {action}", EXIT_USAGE,
                   hint=f"Try one of: {', '.join(ACTIONS)}.")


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


def _legacy_sources(entries, args):
    """Adapt compatible configured sources while WP3/WP4 replace this engine."""
    from services.job_connectors import ArbeitnowSource, AtsBoard, AtsSource, PersonioSource, SoftgardenSource
    from services.job_http import JobHttpClient

    request_budget = getattr(args, "max_requests", None)
    if request_budget is None:
        request_budget = 60
    if request_budget < 1:
        raise CliError("--max-requests must be at least 1.", EXIT_USAGE)
    client = JobHttpClient(request_budget=request_budget, min_interval=0.5)
    tenants = {"softgarden": [], "personio": []}
    boards = []
    sources = []
    unavailable = []
    for entry in entries:
        if entry.family == "arbeitnow":
            sources.append(ArbeitnowSource(client=client))
        elif entry.family == "softgarden" or (entry.family == "personio" and entry.region == "de"):
            tenants[entry.family].append(entry.tenant)
        elif entry.family == "greenhouse" or (entry.family == "lever" and entry.region == "global"):
            boards.append(AtsBoard(platform=entry.family, token=entry.token, company=entry.company or ""))
        else:
            unavailable.append(entry.source_id)
    if tenants["softgarden"]:
        sources.append(SoftgardenSource(tenants["softgarden"], client=client))
    if tenants["personio"]:
        sources.append(PersonioSource(
            tenants["personio"], client=client,
            tenant_url_builder=lambda tenant, pid: f"https://{tenant}.jobs.personio.de/job/{pid}",
        ))
    if boards:
        sources.append(AtsSource(boards, client=client))
    return sources, unavailable


def list_sources(args, console: Console, config) -> int:
    """Show which sources are available and what each can do."""
    from services.job_connectors import ArbeitnowSource, AtsSource, PersonioSource, SoftgardenSource

    sources = [SoftgardenSource([]), PersonioSource([]), AtsSource([]), ArbeitnowSource()]
    rows = []
    for source in sources:
        caps = source.capabilities
        rows.append({
            "name": source.name,
            "search": source.capabilities.server_side_keywords,
            "enumerable": caps.enumerable,
            "posted_at": caps.provides_posted_at,
            "credentials": caps.requires_credentials,
            "verified": caps.verified_on or "-",
        })

    if console.as_json:
        console.json({"sources": rows})
        return EXIT_OK

    console.out("Job sources (all free; no credentials required)")
    console.out("")
    console.table(
        [[row["name"], "yes" if row["enumerable"] else "no",
          "yes" if row["posted_at"] else "no",
          "yes" if row["credentials"] else "no", row["verified"]]
         for row in rows],
        ["source", "full corpus", "posted date", "needs key", "verified"],
    )
    console.out("")
    console.out("None of these can filter by keyword at the source, so a keyword")
    console.out("search fetches the corpus and filters locally. That is reported")
    console.out("in the results rather than hidden.")
    console.out("")
    console.out("Not built, on the operator's own terms: StepStone, Indeed and")
    console.out("LinkedIn (their robots.txt disallow the paths needed), and")
    console.out("SmartRecruiters (its API host disallows all crawlers).")
    return EXIT_OK


def search(args, console: Console, config) -> int:
    """Run a search, deduplicate, rank, and report the outcome."""
    from models.job import SearchQuery
    from models.profile import JobSearchDefaults
    from services.job_match import MatchPreferences
    from services.job_search import search_jobs, summarise

    from jobsearch.config import load_sources
    from jobsearch.saved import load_saved_searches

    standalone = bool(getattr(args, "profile_path", None))
    saved_id = getattr(args, "saved_search", None)
    explicit_sources = any(getattr(args, field, None) for field in
                           ("only_source", "ats", "personio_tenant", "softgarden_tenant"))
    if standalone and saved_id:
        raise CliError("A saved search requires --profile-id.", EXIT_USAGE)
    profile_id = None if standalone else resolve_profile_id(config, getattr(args, "profile_id", None))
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

    defaults = profile.job_search or JobSearchDefaults()
    search_defaults = defaults.model_dump()
    if saved_id:
        filters = definition.filters.model_dump(exclude_none=True)
        unsupported = filters.keys() - {"country", "city", "remote_only", "limit"}
        if unsupported:
            raise CliError(
                f"The current search engine cannot apply these saved filters: {', '.join(sorted(unsupported))}.",
                EXIT_USAGE,
            )
        search_defaults.update(filters)
        if definition.query is not None:
            search_defaults["keywords"] = definition.query
    fields = {
        name: getattr(args, name) if getattr(args, name, None) is not None else search_defaults[name]
        for name in ("keywords", "country", "city")
    }
    remote = getattr(args, "remote", None)
    if remote is None:
        remote = search_defaults["remote_only"]
    limit = getattr(args, "limit", None)
    if limit is None:
        limit = search_defaults.get("limit", 10)
    if limit < 1:
        raise CliError("--limit must be at least 1.", EXIT_USAGE)
    query = SearchQuery(
        **{name: value.strip() or None for name, value in fields.items()},
        remote=True if remote else None,
        limit=limit,
    )
    if fields["country"].strip() and query.country is None:
        raise CliError("Unknown search country. Supply a supported country name or code.", EXIT_USAGE)

    preferences = MatchPreferences.from_profile(
        profile, keywords=tuple((query.keywords or "").split()),
    )
    selected = _source_selection(args, entries, standalone=standalone)
    sources, unavailable = _legacy_sources(selected, args)

    if not console.as_json:
        console.out(f"Searching for {profile_id or 'standalone profile'}: {query.describe()}")
        if unavailable:
            console.warn(f"Unavailable in the current search engine: {', '.join(unavailable)}.")
        if not sources:
            console.out("No enabled job sources for this search. Use jobs sources list to check the configuration.")
        console.out(f"Sources: {', '.join(source.name for source in sources)}")
        console.out("")

    outcome = search_jobs(
        sources, profile, query,
        preferences=preferences,
        # WP5 replaces the legacy family-level sweep before scoped searches write expiry.
        store_root=None,
        profile_id=profile_id,
    )

    if console.as_json:
        payload = outcome.as_dict()
        if unavailable:
            payload["unavailable_source_ids"] = unavailable
        console.json(payload)
        return EXIT_OK

    for note in outcome.notes:
        console.warn(note)

    if not outcome.results:
        console.out("No matching jobs.")
        if outcome.failures:
            for name, message in outcome.failures.items():
                console.out(f"  {name} failed: {message}")
        console.out("")
        console.out("Try a broader keyword, or drop --country/--city.")
        return EXIT_OK

    for position, result in enumerate(outcome.results, start=1):
        job = result.job
        place = job.city.value or (job.country.value if job.country.is_verified else None)
        flags = []
        if job.is_dach:
            flags.append("DACH")
        remote = job.resolved_remote().value
        if remote != "unknown":
            flags.append(remote)
        if result.eligibility.value == "uncertain":
            flags.append("CHECK")
        suffix = f"  [{', '.join(flags)}]" if flags else ""
        console.out(f"{position:2}. {job.title}{suffix}")
        console.out(f"    {job.company or '(company not stated)'}"
                    f"{'  --  ' + place if place else ''}")
        console.out(f"    {job.source}  {job.url}")
        for line in result.explanation():
            console.out(f"      {line}")
        console.out("")

    console.out(summarise(outcome))
    return EXIT_OK
