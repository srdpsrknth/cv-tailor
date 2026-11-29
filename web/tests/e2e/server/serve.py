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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--newapp", action="store_true", help="add country rules to the analyst and stub the paid run (New application tests)")
    args = parser.parse_args()

    scratch = Path(tempfile.mkdtemp(prefix="cvtailor-e2e-"))
    # Playwright stops the server with SIGTERM: turn that into a normal exit so the store is removed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    atexit.register(shutil.rmtree, scratch, True)
    store = scratch / "store"
    import make_store

    make_store.main(str(store), rules=args.newapp)
    os.environ["CVTAILOR_STORE"] = str(store)
    os.environ.pop("CVTAILOR_PROFILE_ID", None)
    os.environ["CVTAILOR_PROVIDER"] = "openrouter"
    for key in ("OPENROUTER_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        os.environ[key] = ""

    import uvicorn
    import main as backend
    import stub_provider

    stub_provider.install_answers_provider()  # drafting returns canned text; no key, no cost
    if args.newapp:
        os.environ["CVTAILOR_MAX_COST_USD"] = "2"
        stub_provider.install_generation_run()  # no provider is ever built: the run is scripted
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
