"""``cvtailor store doctor`` -- read-only checks of a store synced through OneDrive (S6).

A separate command rather than more lines in ``cvtailor doctor``: it walks every file in
the synced folders (slow on a large store), it is only useful on a synced machine, and
its default output names folders in words where ``cvtailor doctor`` prints paths. The
main doctor points here when it sees a linked store folder.
"""
from __future__ import annotations

from cli.context import CliError, Console, EXIT_USAGE


def run(args, console: Console, config) -> int:
    action = getattr(args, "store_action", None)
    if action != "doctor":
        raise CliError("Choose an action: cvtailor store doctor", EXIT_USAGE)

    from services.store_doctor import FAIL, WARN, format_report, run_checks

    show_paths = bool(getattr(args, "show_paths", False))
    checks = run_checks(config.store.root, config.project_root, show_paths=show_paths)
    failed = [c for c in checks if c.status == FAIL]
    warned = [c for c in checks if c.status == WARN]

    if console.as_json:
        console.json({
            "ok": not failed,
            "failed": len(failed),
            "warnings": len(warned),
            "checks": [c.as_dict(show_paths) for c in checks],
        })
        return 1 if failed else 0

    for line in format_report(checks, show_paths):
        console.out(line)
    console.out("")
    if failed:
        console.out(f"{len(failed)} check(s) failed. Fix the items marked FAIL above.")
    elif warned:
        console.out(f"No failures ({len(warned)} warning(s)).")
    else:
        console.out("The store looks good.")
    if not show_paths:
        console.out("Folders are named in words. Add --show-paths to see the exact paths.")
    return 1 if failed else 0
