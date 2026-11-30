"""``cvtailor letter draft <job_id>`` -- draft the missing cover letter of a CV-only application.

A run keeps the valid CV when its cover letter fails its checks three times, and saves the
application without a letter. This drafts that letter on its own, from the application's
saved posting and profile snapshot, and saves it beside the CV. It is **paid**: the estimate
is shown first and the call needs ``--yes`` or a typed confirmation.
"""
from __future__ import annotations

import sys

from cli.context import EXIT_FAILED, EXIT_OK, EXIT_USAGE, CliError, Console

ACTIONS = ("draft",)


def run(args, console: Console, config) -> int:
    if getattr(args, "letter_action", None) not in ACTIONS:
        raise CliError("Choose an action: draft.", EXIT_USAGE,
                       hint="cvtailor --profile-id <id> letter draft <job_id> [--yes]")
    from services.cover_letter_draft import draft_letter, estimate_letter

    profile_id = config.require_profile_id()
    try:
        estimate = estimate_letter(config, profile_id, args.job_id)
    except ValueError as error:
        raise CliError(str(error), EXIT_USAGE)
    if not console.as_json:
        console.out(f"Cover letter for {args.job_id}: {estimate['label']}")
        console.out(f"It sends your profile and the saved posting to {estimate['provider']} ({estimate['model']}).")
    if not getattr(args, "yes", False):
        if console.as_json or sys.stdin is None or not sys.stdin.isatty():
            raise CliError("Confirmation required: this is a paid call.", EXIT_USAGE,
                           hint="Re-run with --yes to confirm the paid draft.")
        if input("Draft the cover letter now (paid)? [y/N] ").strip().lower() not in ("y", "yes"):
            console.warn("Cancelled. Nothing was called or changed.")
            return EXIT_OK
    try:
        result = draft_letter(config, profile_id, args.job_id)
    except ValueError as error:
        raise CliError(f"{error} Calls already made are billed. The CV is unchanged.", EXIT_FAILED)
    if console.as_json:
        console.json(result)
        return EXIT_OK
    console.out(
        f"Saved: {result['cover_letter_page_count']} page, {result['cover_letter_words']} words "
        f"({', '.join(result['files'])}). Cost ${result['cost_usd']:.4f} in {result['calls']} call(s)."
    )
    return EXIT_OK
