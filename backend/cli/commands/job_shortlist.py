"""``cvtailor jobs shortlist``: the profile's saved, applied and dismissed postings (R18, R21).

The same state operations as the web UI (``jobsearch.state``). A posting is named by
the key ``jobs search`` prints. A posting not on the shortlist yet is looked up on its
board, from the ten-minute feed cache when it is still fresh.
"""
from __future__ import annotations

import argparse

from cli.context import CliError, Console, EXIT_FAILED, EXIT_OK, EXIT_USAGE
from services.profile_store import ProfileStoreError, resolve_profile_id

ACTIONS = {"save": "saved", "applied": "applied", "dismiss": "dismissed", "remove": None}


def register_shortlist_actions(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="shortlist_action", metavar="<action>", required=True)
    listing = actions.add_parser("list", help="List the shortlist with each posting's freshness.")
    listing.add_argument("--status", choices=("saved", "applied", "dismissed"))
    for action, text in (("save", "Save a posting."), ("dismiss", "Dismiss a posting: hidden from later searches."),
                         ("applied", "Mark a posting applied."), ("remove", "Take a posting off the shortlist.")):
        command = actions.add_parser(action, help=text)
        command.add_argument("key", help="The posting key that `jobs search` prints.")
        if action == "applied":
            command.add_argument("--application-id", help="The saved application's job id.")


def _lookup(profile_id: str, key: str, config):
    """Find ``key`` on its own board (feed cache first). Returns ``(job, label, aliases)``."""
    from jobsearch import service
    from jobsearch.config import load_sources

    entries = [entry for entry in load_sources(profile_id, store=config.store).config.sources
               if entry.enabled and key.startswith(entry.source_id + ":")]
    if not entries:
        return None, None, []
    result = service.search_profile(profile_id, store=config.store, source_ids=tuple(e.source_id for e in entries),
                                    show_dismissed=True, show_ineligible=True, include_uncertain_locations=True,
                                    include_uncertain_eligibility=True, query="", country="", city="",
                                    remote_only=False, english_only=False, seniority=())
    for outcome in result.snapshot.boards:
        for job in outcome.jobs:
            if job.key == key:
                return job, outcome.entry.label, []
    return None, None, []


def run(args, console: Console, config) -> int:
    from jobsearch import state

    if getattr(args, "profile_path", None):
        raise CliError("The shortlist belongs to a stored profile.", EXIT_USAGE, hint="Select it with --profile-id.")
    try:
        profile_id = resolve_profile_id(config, getattr(args, "profile_id", None))
        action = args.shortlist_action
        if action == "list":
            view = state.shortlist_view(profile_id, store=config.store, status=args.status)
            if console.as_json:
                console.json({"profile_id": profile_id, **view})
            elif not view["entries"]:
                console.out("The shortlist is empty.")
            else:
                console.table([[row["status"], row["posting"].get("title") or "", row["posting"].get("company") or "",
                                row["freshness"]["state"], row["key"]] for row in view["entries"]],
                              ["status", "title", "company", "freshness", "key"])
            return EXIT_OK
        status = ACTIONS[action]
        key = state.valid_key(args.key)
        known = state.load_shortlist(profile_id, store=config.store, strict=True).entry_for([key])
        job = label = None
        if status is not None and known is None:
            job, label, _ = _lookup(profile_id, key, config)
        _, entry = state.set_status(profile_id, key, status, store=config.store, job=job, label=label,
                                    application_id=getattr(args, "application_id", None))
    except state.UnknownPosting as error:
        raise CliError(str(error), EXIT_FAILED, hint="Copy the key from `cvtailor jobs search`.") from error
    except (ValueError, ProfileStoreError, OSError) as error:
        raise CliError(str(error), EXIT_USAGE) from error
    if console.as_json:
        console.json({"profile_id": profile_id, "key": key, "entry": entry})
    elif entry is None:
        console.out(f"Removed {key} from the shortlist." if known else f"{key} was not on the shortlist.")
    else:
        console.out(f"{entry['status'].capitalize()}: {entry.get('posting', {}).get('title') or key}")
    return EXIT_OK
