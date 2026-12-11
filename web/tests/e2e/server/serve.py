"""Serve the real FastAPI app over a fresh synthetic store, for Playwright.

Usage: python web/tests/e2e/server/serve.py --dist <built web UI> --port <port>

The store is created in a new temporary folder on every start (see make_store.py) and
removed on exit, so tests never touch a real store. Provider keys are blanked, so no
paid call is possible even by mistake.
"""
from __future__ import annotations

import argparse
import atexit
import os
import shutil
import signal
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(HERE))


#: A made-up key. The Settings tests search every response and the page for it.
SYNTHETIC_KEY = "sk-or-v1-SYNTHETIC-E2E-KEY-0123456789"


def install_key_stub(backend) -> None:
    """Replace the provider call behind "Verify key (free)" and add a switch for the tests.

    The stub never touches the network. Its failure text deliberately contains the key, to
    prove the API scrubs it before anything reaches the browser.
    """
    from cli.commands import doctor

    state = {"value": "ok"}

    def fake(key: str, fix: str):
        if state["value"] == "fail":
            return doctor.Check("api key", doctor.FAIL, f"OpenRouter key check returned HTTP 401 for {key}", fix)
        return doctor.Check("api key", doctor.OK, "verified with OpenRouter key metadata; key limit remaining: $4.25")

    doctor._check_openrouter_key = fake

    def key_mode(mode: str = "ok"):  # noqa: F811
        state["value"] = "fail" if mode == "fail" else "ok"
        return {"mode": state["value"]}

    backend.app.add_api_route("/__e2e/key-mode", key_mode, methods=["GET"])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--newapp", action="store_true", help="add country rules to the analyst and stub the paid run (New application tests)")
    parser.add_argument("--answers", action="store_true", help="add the answers-only applications the portal-answers tests change")
    parser.add_argument("--stub-key-check", action="store_true",
                        help="Configure a synthetic key and answer the provider key check from a stub "
                             "(no network). GET /__e2e/key-mode?mode=ok|fail switches the answer.")
    args = parser.parse_args()

    # Resolved: macOS links /var to /private/var, and Windows may hand out an 8.3 short name
    # (C:\Users\RUNNER~1\...). The store checks that folders resolve to themselves.
    scratch = Path(tempfile.mkdtemp(prefix="cvtailor-e2e-")).resolve()
    # Playwright stops the server with SIGTERM: turn that into a normal exit so the store is removed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    atexit.register(shutil.rmtree, scratch, True)
    store = scratch / "store"
    import make_store

    make_store.main(str(store), rules=args.newapp, answers=args.answers)
    os.environ["CVTAILOR_STORE"] = str(store)
    # The fixture applications carry fixed 2026 dates; keep them from ageing into the Desk's "Older" group.
    os.environ["CVTAILOR_DESK_OLD_AFTER_DAYS"] = "36500"
    os.environ.pop("CVTAILOR_PROFILE_ID", None)
    os.environ["CVTAILOR_PROVIDER"] = "openrouter"
    for key in ("OPENROUTER_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        os.environ[key] = ""
    if args.stub_key_check:
        os.environ["OPENROUTER_API_KEY"] = SYNTHETIC_KEY

    import uvicorn
    import main as backend
    import stub_provider

    import stub_jobs

    stub_jobs.install(store)  # Job search reads invented, recorded boards; no network (WP7a, R25).
    import stub_import

    stub_import.install()  # Posting links read invented pages; no network (job-search WP6, R25).
    stub_provider.install_answers_provider()  # drafting returns canned text; no key, no cost
    if args.newapp:
        os.environ["CVTAILOR_MAX_COST_USD"] = "2"
    if args.newapp or args.answers:
        # No provider is ever built: the run is scripted. The answers server needs it for
        # "Draft CV and cover letter" on an answers-only application (WP12).
        stub_provider.install_generation_run()
    if args.stub_key_check:
        install_key_stub(backend)
    from web_ui import mount_web_ui

    # Serve the freshly built UI instead of the committed web/dist.
    backend.app.router.routes = [r for r in backend.app.router.routes if getattr(r, "name", "") != "web-ui"]
    if not mount_web_ui(backend.app, Path(args.dist).resolve()):
        raise SystemExit(f"no built UI in {args.dist}")
    try:
        uvicorn.run(backend.app, host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
