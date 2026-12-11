"""``cvtailor`` entry point: argument parsing and dispatch.

Per ADR 0007 this is ``argparse`` with subcommands plus a small friendliness
layer. Running ``cvtailor`` with no arguments prints a short guided menu rather
than an argparse error, so the tool is usable without memorising commands.
"""
from __future__ import annotations

import argparse
import sys
from typing import Optional

from cli.context import (
    CliError,
    Console,
    EXIT_OK,
    EXIT_USAGE,
    ensure_backend_on_path,
    resolve_project_root,
)

PROG = "cvtailor"
DESCRIPTION = "Tailor a CV and cover letter to a job posting, from the terminal."

GUIDED_MENU = """
cvtailor -- tailor a CV and cover letter from the terminal

  Common flows:

    cvtailor doctor                     Check your setup and what to fix
    cvtailor profile show               Show the profile being used
    cvtailor generate --job-file job.txt
                                        Tailor documents for a posting
    cvtailor render                     Re-render the last saved content
                                        (no API calls, no cost)

  Confirm-first suggestions:

    cvtailor claims list --content <app>/source/content.json
                                        Numbered claims the model asks about
    cvtailor claims accept 1 3          Add TRUE ones to your private profile
    cvtailor applications check         Re-check saved applications against the
                                        current rules (free, offline)

  Discover jobs (Phase 4):

    cvtailor jobs sources               Which job sources are available
    cvtailor jobs search --keywords SQL
                                        Find and rank matching postings
                                        (free: no API key, no LLM call)

  Discover more:

    cvtailor --help                     All commands
    cvtailor <command> --help           Options for one command

  Every command accepts --json for scripting.
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Run `cvtailor` with no arguments for a guided menu.",
    )
    parser.add_argument("--project", help="Project root (defaults to the repository root).")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="Machine-readable output.")
    parser.add_argument("--profile", dest="profile_path",
                        help="Explicit profile YAML, bypassing the store. Rarely needed.")
    parser.add_argument("--profile-id", dest="profile_id", metavar="<id>",
                        help="Which candidate to act for. Required by commands that "
                             "touch a candidate's data; there is no default.")
    parser.add_argument("--store", dest="store_dir",
                        help="Profile store root (defaults to CVTAILOR_STORE or ./storage).")
    parser.add_argument("--quiet", action="store_true", help="Suppress informational output.")

    subparsers = parser.add_subparsers(dest="command", metavar="<command>")

    # --- doctor -----------------------------------------------------------------------
    doctor = subparsers.add_parser("doctor", help="Check the local setup and what to fix.")
    doctor.add_argument("--verify-key", action="store_true",
                        help="Verify the selected provider's key via a metadata request.")

    # --- profile ----------------------------------------------------------------------
    profile = subparsers.add_parser("profile", help="Inspect and manage candidate profiles.")
    profile_sub = profile.add_subparsers(dest="profile_action", metavar="<action>")
    profile_sub.add_parser("list", help="List the profiles in the store.")
    profile_sub.add_parser("show", help="Show one profile, its facts and its rules.")
    new = profile_sub.add_parser("new", help="Create an empty profile to fill in.")
    new.add_argument("profile_id", metavar="<profile-id>", help="Id for the new profile.")
    new.add_argument("--name", help="Full name for the new profile.")
    new.add_argument("--email", help="Email for the new profile.")
    new.add_argument("--force", action="store_true", help="Replace an existing profile.")
    import_ = profile_sub.add_parser(
        "import", help="Copy an existing profile.yaml into the store, preserving it verbatim."
    )
    import_.add_argument("source", metavar="<path>", help="Existing profile.yaml to copy in.")
    import_.add_argument("--profile-id", dest="import_profile_id", metavar="<id>",
                         help="Id to store it under (defaults to the file's directory name).")
    import_.add_argument("--force", action="store_true", help="Replace an existing profile.")
    export = profile_sub.add_parser("export", help="Copy a profile out of the store.")
    export.add_argument("destination", metavar="<path>", help="Where to write the copy.")
    export.add_argument("--force", action="store_true", help="Overwrite the destination.")

    # --- generate ---------------------------------------------------------------------
    generate = subparsers.add_parser("generate", help="Tailor documents for a posting.")
    source = generate.add_mutually_exclusive_group()
    source.add_argument("--job-file", type=str, help="File containing the job description.")
    source.add_argument("--job", type=str, help="Job description as inline text.")
    generate.add_argument("--company", help="Company name (otherwise inferred).")
    generate.add_argument("--role", help="Role title (otherwise inferred).")
    generate.add_argument("--country", help="Actual country of employment.")
    generate.add_argument("--no-cache", action="store_true",
                          help="Re-draft even if an identical validated generation is stored.")
    generate.add_argument("--yes", action="store_true", help="Skip confirmations.")

    # --- render -----------------------------------------------------------------------
    render = subparsers.add_parser("render", help="Re-render saved content. No API calls.")
    render.add_argument("--content", type=str,
                        help="Path to <application>/source/content.json.")
    only = render.add_mutually_exclusive_group()
    only.add_argument("--cv-only", action="store_true", help="Render only the CV.")
    render.add_argument("--layout-preset", choices=("auto", "comfortable", "standard", "compact"),
                        default="auto", help="CV typography; auto compares readable layouts.")
    only.add_argument("--cover-letter-only", action="store_true",
                      help="Render only the cover letter.")
    render.add_argument("--mirror-configured", action="store_true",
                        help="Also copy artifacts to OUTPUTS_DIR.")

    # --- claims (confirm-first suggestions) --------------------------------------------
    claims = subparsers.add_parser(
        "claims",
        help="Review the model's suggested claims for an application (confirm-first).",
        description="The model may ask whether plausible, unconfirmed statements are true of "
                    "you. They never appear in a document by themselves. Accept ONLY "
                    "statements that are TRUE: accepting writes them into your private "
                    "profile (after a timestamped backup), and a regeneration may then use "
                    "them. No API calls are made.",
    )
    claims_sub = claims.add_subparsers(dest="claims_action", metavar="<action>")
    content_help = "Path to <application>/source/content.json (default: newest application)."
    claims_list = claims_sub.add_parser("list", help="Show the numbered suggestions.")
    claims_list.add_argument("--content", type=str, help=content_help)
    claims_accept = claims_sub.add_parser(
        "accept",
        help="Add the chosen suggestions to your profile. Accept only TRUE statements.",
        description="Shows the exact profile changes and asks for confirmation. Add only "
                    "statements that are TRUE of you; an accepted claim becomes a profile "
                    "fact that generated documents may use.",
    )
    claims_accept.add_argument("numbers", nargs="+", type=int, metavar="<number>",
                               help="Suggestion numbers from `claims list` (1-based).")
    claims_accept.add_argument("--content", type=str, help=content_help)
    claims_accept.add_argument("--category", metavar="<name>",
                               help="For skill suggestions: add to this skills category "
                                    "instead, creating it if it does not exist.")
    claims_accept.add_argument("--yes", action="store_true",
                               help="Confirm without prompting: you state these are TRUE.")
    claims_reject = claims_sub.add_parser("reject", help="Mark suggestions as not true or not wanted.")
    claims_reject.add_argument("numbers", nargs="+", type=int, metavar="<number>")
    claims_reject.add_argument("--content", type=str, help=content_help)

    # --- applications -----------------------------------------------------------------
    applications = subparsers.add_parser(
        "applications", help="Check saved applications. Offline: no API calls, no writes."
    )
    applications_sub = applications.add_subparsers(dest="applications_action", metavar="<action>")
    applications_check = applications_sub.add_parser(
        "check",
        help="Re-validate every saved application with the current rules (PASS/FAIL each).",
        description="Runs the current CV and cover-letter validators over every saved "
                    "<store>/outputs/<id>/<job>/source/content.json. Exits non-zero if any "
                    "fails. Never calls the network or an LLM and never modifies the store.",
    )
    applications_check.add_argument(
        "--render", action="store_true",
        help="Also re-render each application into a temporary folder and report page counts.")

    # --- letter: the missing cover letter of a CV-only application -------------------
    letter = subparsers.add_parser(
        "letter", help="Draft the missing cover letter of a CV-only application (paid)."
    )
    letter_sub = letter.add_subparsers(dest="letter_action", metavar="<action>")
    letter_draft = letter_sub.add_parser(
        "draft",
        help="Draft, check and save the cover letter a run could not produce. Paid.",
        description="When a run's cover letter fails its checks, the run keeps the valid CV and "
                    "saves the application without a letter. This drafts the letter from the "
                    "saved posting and profile snapshot and saves it beside the CV.",
    )
    letter_draft.add_argument("job_id", help="The application's job id (its folder name).")
    letter_draft.add_argument("--yes", action="store_true", help="Confirm the paid call without prompting.")

    # --- jobs -------------------------------------------------------------------------
    from cli.commands.job_search_config import register_saved_actions, register_source_actions

    jobs = subparsers.add_parser(
        "jobs", help="Discover and rank postings without a paid generation call."
    )
    jobs_sub = jobs.add_subparsers(dest="jobs_action", metavar="<action>")
    sources = jobs_sub.add_parser("sources", help="List and manage job sources.")
    register_source_actions(sources)
    saved = jobs_sub.add_parser("saved", help="Manage saved searches for a profile.")
    register_saved_actions(saved)
    from cli.commands.job_shortlist import register_shortlist_actions

    shortlist = jobs_sub.add_parser("shortlist", help="Saved, applied and dismissed postings.")
    register_shortlist_actions(shortlist)

    job_search = jobs_sub.add_parser("search", help="Search, deduplicate and rank jobs.")
    job_search.add_argument("--profile", dest="profile_path", default=argparse.SUPPRESS,
                            help="Use a standalone profile YAML for this search.")
    job_search.add_argument("--saved-search", metavar="ID", help="Use a stored search.")
    job_search.add_argument("--keywords", help="Query: words, \"phrases\", OR, -exclude, title:word.")
    job_search.add_argument("--title-only", action=argparse.BooleanOptionalAction, default=None,
                            help="Match the query against titles only.")
    job_search.add_argument("--country", help="Country code or name, e.g. DE or Germany.")
    job_search.add_argument("--city", help="City to prefer and filter on.")
    job_search.add_argument("--remote", action=argparse.BooleanOptionalAction,
                            help="Use --remote for remote only or --no-remote for any work mode.")
    job_search.add_argument("--english-only", action=argparse.BooleanOptionalAction, default=None,
                            help="Only postings detected as written in English.")
    job_search.add_argument("--seniority", action="append",
                            choices=("intern", "werkstudent", "thesis", "entry", "junior",
                                     "mid", "senior", "lead"),
                            help="Keep postings at this level or with no stated level (repeatable).")
    job_search.add_argument("--include-uncertain-locations", action=argparse.BooleanOptionalAction,
                            default=None, help="Include postings with an unknown or inferred country.")
    job_search.add_argument("--include-uncertain-eligibility", action=argparse.BooleanOptionalAction,
                            default=None, help="Include postings whose eligibility needs a check.")
    job_search.add_argument("--show-ineligible", action=argparse.BooleanOptionalAction, default=None,
                            help="Also show postings you are not eligible for.")
    job_search.add_argument("--show-dismissed", action="store_true", default=None,
                            help="Also show postings you dismissed.")
    job_search.add_argument("--limit", type=int,
                            help="Results per page (default 10).")
    job_search.add_argument("--cursor", help="Show the next page of an earlier search.")
    job_search.add_argument("--refresh", action="store_true", default=None,
                            help="Bypass the ten-minute feed cache.")
    job_search.add_argument("--max-requests", type=int,
                            help="Network request ceiling for this run (default 30).")
    job_search.add_argument("--only", dest="only_source", action="append",
                            metavar="<source>",
                            help="Limit to one source (repeatable). See `jobs sources`.")
    job_search.add_argument("--ats", action="append", metavar="platform:token[:Company]",
                            help="An ATS board to read, replacing the samples. "
                                 "Repeatable. Platforms: lever, greenhouse, ashby.")
    job_search.add_argument("--softgarden-tenant", action="append", metavar="<tenant>",
                            help="A softgarden tenant subdomain, replacing the sample.")
    job_search.add_argument("--personio-tenant", action="append", metavar="<tenant>",
                            help="A Personio tenant subdomain, replacing the sample.")

    return parser


def _dispatch(args, console: Console, config) -> int:
    """Route to the command module, importing it lazily."""
    command = args.command
    if command == "doctor":
        from cli.commands import doctor
        return doctor.run(args, console, config)
    if command == "profile":
        from cli.commands import profile
        return profile.run(args, console, config)
    if command == "generate":
        from cli.commands import generate
        return generate.run(args, console, config)
    if command == "render":
        from cli.commands import render
        return render.run(args, console, config)
    if command == "claims":
        from cli.commands import claims
        return claims.run(args, console, config)
    if command == "applications":
        from cli.commands import applications
        return applications.run(args, console, config)
    if command == "letter":
        from cli.commands import letter
        return letter.run(args, console, config)
    if command == "jobs":
        from cli.commands import jobs
        return jobs.run(args, console, config)
    raise CliError(f"Unknown command: {command}", EXIT_USAGE)


def main(argv: Optional[list] = None) -> int:
    """Parse arguments, run the command, and return an exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    # The guided default (ADR 0007 rule 1): no command means "show me what I can do".
    if not args.command:
        if args.as_json:
            print('{"commands": ["doctor", "profile show", "generate", "render"]}')
            return EXIT_OK
        print(GUIDED_MENU)
        return EXIT_OK

    if args.command == "render" and args.cv_only:
        args.only = "cv"
    elif args.command == "render" and args.cover_letter_only:
        args.only = "cover-letter"
    else:
        args.only = None

    console = Console(as_json=args.as_json)

    try:
        root = resolve_project_root(args.project)
        ensure_backend_on_path(root)

        from config import Config

        overrides = {"project_root": root}
        # Only pass what the caller actually gave: an absent flag must stay absent so
        # the environment and then the store decide, rather than this layer inventing
        # a value (ADR 0003).
        if getattr(args, "profile_path", None):
            overrides["profile_path"] = args.profile_path
        if getattr(args, "profile_id", None):
            overrides["profile_id"] = args.profile_id
        if getattr(args, "store_dir", None):
            overrides["profile_store_dir"] = args.store_dir

        config = Config.from_env(env_file=root / ".env", overrides=overrides)
        return _dispatch(args, console, config)

    except CliError as error:
        console.error(error.message, error.hint)
        return error.code
    except KeyboardInterrupt:
        console.error("Interrupted.")
        return 130
    except BrokenPipeError:
        return EXIT_OK
    except Exception as error:  # unexpected: show it, but not as a raw traceback
        if args.as_json:
            console.json({"ok": False, "error": str(error)})
        else:
            console.error(f"Unexpected error: {error}")
        return 1


def run() -> None:
    """Console-script entry point."""
    sys.exit(main())


if __name__ == "__main__":
    run()
