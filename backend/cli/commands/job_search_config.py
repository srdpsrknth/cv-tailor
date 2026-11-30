"""CLI adapters for profile-scoped job sources and saved searches."""
from __future__ import annotations

import argparse
from pathlib import Path
from uuid import uuid4

from cli.context import CliError, Console, EXIT_FAILED, EXIT_OK, EXIT_USAGE
from jobsearch.config import SourceConfig, load_sources, parse_source_spec, preview_legacy_sources, save_sources
from jobsearch.saved import SavedSearch, SavedSearchFilters, SavedSearches, load_saved_searches, save_saved_searches
from jobsearch.storage import RevisionConflict
from services.profile_store import ProfileStoreError, resolve_profile_id


def register_source_actions(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="job_sources_action", metavar="<action>")
    actions.add_parser("list", help="List configured sources for a profile.")
    add = actions.add_parser("add", help="Add one validated source.")
    add.add_argument("family")
    add.add_argument("identifier", nargs="?")
    add.add_argument("--company")
    add.add_argument("--country-hint")
    add.add_argument("--region")
    add.add_argument("--careers-url")
    add.add_argument("--instance")
    add.add_argument("--site")
    add.add_argument("--opt-in", action="store_true", help="Record a Workday listing opt-in.")
    remove = actions.add_parser("remove", help="Remove a configured source by ID.")
    remove.add_argument("source_id")
    actions.add_parser("validate", help="Check the configured sources offline.")
    import_sources = actions.add_parser("import", help="Preview or import a legacy board list.")
    import_sources.add_argument("file", type=Path)
    import_sources.add_argument("--apply", action="store_true", help="Save a valid preview.")


def register_saved_actions(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="saved_search_action", metavar="<action>", required=True)
    actions.add_parser("list", help="List saved searches for a profile.")
    for action, help_text in (("add", "Create a saved search."), ("update", "Update a saved search.")):
        edit = actions.add_parser(action, help=help_text)
        if action == "add":
            edit.add_argument("name")
            edit.add_argument("--id", dest="search_id")
        else:
            edit.add_argument("search_id")
            edit.add_argument("--name")
        edit.add_argument("--keywords", dest="query")
        edit.add_argument("--source", dest="source_ids", action="append", metavar="SOURCE_ID")
        edit.add_argument("--all-sources", action="store_true", help="Use every enabled source.")
        edit.add_argument("--country")
        edit.add_argument("--city")
        edit.add_argument("--limit", type=int)
        edit.add_argument("--seniority", action="append")
        for flag, dest in (
            ("remote", "remote_only"),
            ("english-only", "english_only"),
            ("include-uncertain-locations", "include_uncertain_locations"),
            ("include-uncertain-eligibility", "include_uncertain_eligibility"),
            ("show-ineligible", "show_ineligible"),
        ):
            edit.add_argument(f"--{flag}", dest=dest, action=argparse.BooleanOptionalAction, default=None)
    remove = actions.add_parser("remove", help="Remove a saved search by ID.")
    remove.add_argument("search_id")


def _configured_profile(args, config) -> str:
    if getattr(args, "profile_path", None):
        raise CliError(
            "Profile-scoped job settings require a stored profile.",
            EXIT_USAGE,
            hint="Select it with --profile-id.",
        )
    return resolve_profile_id(config, getattr(args, "profile_id", None))


def sources(args, console: Console, config) -> int:
    try:
        return _sources(args, console, config)
    except RevisionConflict as error:
        raise CliError(str(error), EXIT_FAILED, hint="Reload the source list and retry.") from error
    except (ValueError, ProfileStoreError, OSError) as error:
        raise CliError(str(error), EXIT_USAGE) from error


def _sources(args, console: Console, config) -> int:
    profile_id = _configured_profile(args, config)
    store = config.store
    snapshot = load_sources(profile_id, store=store)
    action = args.job_sources_action
    updated = snapshot.config
    issues = ()
    if action == "add":
        source = parse_source_spec(
            args.family, args.identifier,
            company=args.company, country_hint=args.country_hint, region=args.region,
            careers_url=args.careers_url, instance=args.instance, site=args.site, opt_in=args.opt_in,
        )
        updated = SourceConfig(sources=(*updated.sources, source))
    elif action == "remove":
        remaining = tuple(source for source in updated.sources if source.source_id != args.source_id)
        if remaining == updated.sources:
            raise ValueError(f"No configured source with ID {args.source_id!r}.")
        updated = SourceConfig(sources=remaining)
    elif action == "import":
        preview = preview_legacy_sources(args.file.read_text(encoding="utf-8-sig"), existing=updated)
        issues = preview.issues
        updated = preview.config

    if action in ("add", "remove") or (action == "import" and args.apply and not issues):
        save_sources(profile_id, updated, expected_revision=snapshot.revision, store=store)
    if console.as_json:
        console.json({
            "profile_id": profile_id,
            "sources": [
                {"id": source.source_id, **source.model_dump(mode="json", exclude_none=True)}
                for source in updated.sources
            ],
            "valid": not issues,
            **({"issues": [
                {"line": issue.line, "code": issue.code, "message": issue.message}
                for issue in issues
            ], "preview": not args.apply or bool(issues)} if action == "import" else {}),
        })
    else:
        if action == "import":
            for issue in issues:
                console.warn(f"Line {issue.line}: {issue.message}")
            if issues or not args.apply:
                console.out("Preview only. Fix any issues and use --apply to save.")
        elif action == "validate":
            console.out("Source configuration is valid.")
        if updated.sources:
            console.table(
                [[source.source_id, source.label, "yes" if source.enabled else "no"]
                 for source in updated.sources],
                ["source ID", "label", "enabled"],
            )
        else:
            console.out("No job sources configured. Use jobs sources add or import.")
    return EXIT_USAGE if issues else EXIT_OK


def saved(args, console: Console, config) -> int:
    try:
        return _saved(args, console, config)
    except RevisionConflict as error:
        raise CliError(str(error), EXIT_FAILED, hint="Reload the saved searches and retry.") from error
    except (ValueError, ProfileStoreError, OSError) as error:
        raise CliError(str(error), EXIT_USAGE) from error


def _saved(args, console: Console, config) -> int:
    profile_id = _configured_profile(args, config)
    store = config.store
    snapshot = load_saved_searches(profile_id, store=store)
    source_config = load_sources(profile_id, store=store).config
    searches = snapshot.config.searches
    action = args.saved_search_action

    if action in ("add", "update"):
        if args.all_sources and args.source_ids is not None:
            raise ValueError("Choose either --all-sources or specific --source IDs.")
        if action == "update":
            existing = snapshot.config.get(args.search_id)
        else:
            existing = SavedSearch(id=args.search_id or uuid4().hex, name=args.name)
        data = existing.model_dump()
        for field in ("name", "query", "source_ids"):
            value = getattr(args, field)
            if value is not None:
                data[field] = value
        if args.all_sources:
            data["source_ids"] = None
        for field in SavedSearchFilters.model_fields:
            value = getattr(args, field)
            if value is not None:
                data["filters"][field] = value
        definition = SavedSearch.model_validate(data)
        missing = definition.missing_source_ids(source_config)
        if missing:
            raise ValueError(f"Unknown source IDs: {', '.join(missing)}.")
        if action == "add":
            searches = (*searches, definition)
        else:
            searches = tuple(definition if item.id == definition.id else item for item in searches)
    elif action == "remove":
        snapshot.config.get(args.search_id)
        searches = tuple(item for item in searches if item.id != args.search_id)

    if action != "list":
        updated = SavedSearches(searches=searches)
        save_saved_searches(profile_id, updated, expected_revision=snapshot.revision, store=store)
    rows = [
        {**definition.model_dump(mode="json", exclude_none=True),
         "missing_source_ids": list(definition.missing_source_ids(source_config))}
        for definition in searches
    ]
    if console.as_json:
        console.json({"profile_id": profile_id, "searches": rows})
    elif rows:
        console.table(
            [[row["id"], row["name"], row.get("query") or "", ", ".join(row["missing_source_ids"])]
             for row in rows],
            ["search ID", "name", "query", "missing sources"],
        )
    else:
        console.out("No saved searches. Use jobs saved add to create one.")
    return EXIT_OK
