"""ADR 0031, decision 2: the web UI holds no business rules of its own (WP12).

Page limits, word budgets, character limits, pricing and work-authorization wording come
from the API. ``web/src`` only displays them. Like ``test_pricing``'s "no second pricing
table" test, this scans the source, because a behavioural test would still pass while a
copied number quietly drifted from the server's.

What is scanned: every ``.ts``, ``.svelte`` and ``.js`` file in ``web/src`` with comments
removed, **except** the fixture mock (``web/src/api/*mock*.ts`` and ``web/src/api/fixtures``)
and the generated API types. The mock stands in for the server in tests and design work, so
it has to carry example values; it is never used against a real store.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WEB_SRC = ROOT / "web" / "src"


def _is_scanned(path: Path) -> bool:
    relative = path.relative_to(WEB_SRC).as_posix()
    if relative.startswith("api/fixtures/") or relative == "api/generated.ts":
        return False
    if relative.startswith("api/") and "mock" in path.stem:
        return False
    return path.suffix in (".ts", ".svelte", ".js")


def _blank(match) -> str:
    """A comment's text replaced by its newlines, so line numbers still point at the source."""
    return "\n" * match.group(0).count("\n") or " "


def _without_comments(text: str) -> str:
    text = re.sub(r"<!--.*?-->", _blank, text, flags=re.S)
    text = re.sub(r"/\*.*?\*/", _blank, text, flags=re.S)
    # Line comments, but not "//" inside a string such as "https://".
    return re.sub(r"(?m)(^|[^:'\"`\\])//[^\n]*", r"\1", text)


#: Lines that contain one of the limits' numbers by coincidence, with the reason.
ALLOWED_NUMBERS = {
    # The job search's "Maximum results" field starts at 50 until the profile's saved default
    # arrives; it is a search option, not a document rule.
    ("web/src/screens/Jobs.svelte",
     "let values = $state<FormValues>({ keywords: '', country: '', city: '', remote: false, limit: '50', includeIneligible: false });"),
    ("web/src/screens/Jobs.svelte", "limit: values.limit === '50' ? String(d.limit) : values.limit,"),
}


@pytest.fixture(scope="module")
def sources() -> dict:
    found = {
        path.relative_to(ROOT).as_posix(): _without_comments(path.read_text(encoding="utf-8"))
        for path in sorted(WEB_SRC.rglob("*"))
        if path.is_file() and _is_scanned(path)
    }
    assert len(found) > 50, "web/src was not found or is unexpectedly small"
    return found


def _hits(sources: dict, pattern: str, flags=0) -> list:
    rx = re.compile(pattern, flags)
    return [
        f"{name}:{text.count(chr(10), 0, match.start()) + 1}: {match.group(0)!r}"
        for name, text in sources.items()
        for match in rx.finditer(text)
    ]


def test_the_scan_sees_the_mock_exclusion_only(sources):
    assert not any("mock" in Path(name).stem and "/api/" in name for name in sources)
    assert "web/src/lib/newapp.svelte.ts" in sources and "web/src/screens/Workspace.svelte" in sources


def test_no_word_budget_or_character_limit_is_written_into_web_src(sources):
    from services.application_render import COVER_LETTER_WORDS
    from services.claim_acceptance import MAX_CONFIRMED_TEXT
    from services.posting import MIN_JOB_DESCRIPTION
    from services.suggested_claims import MAX_BULLET_CHARS

    numbers = sorted({*COVER_LETTER_WORDS, MAX_BULLET_CHARS, MAX_CONFIRMED_TEXT, MIN_JOB_DESCRIPTION})
    pattern = r"(?<![\w.#-])(?:" + "|".join(str(n) for n in numbers) + r")(?![\w.%])"
    hits = []
    for name, text in sources.items():
        for number, line in enumerate(text.splitlines(), 1):
            # Layout widths (container zones, breakpoints) are design values, not product limits.
            if re.search(pattern, line) and not re.search(r"width|zone|px\b|breakpoint|min-|max-", line, re.I):
                if (name, line.strip()) not in ALLOWED_NUMBERS:
                    hits.append(f"{name}:{number}: {line.strip()}")
    assert not hits, f"a limit from the services is hard-coded in web/src: {hits}"


def test_no_page_limit_is_compared_in_web_src(sources):
    from services.application_health import PAGE_LIMITS

    small = "|".join(str(n) for n in sorted(set(PAGE_LIMITS.values())))
    # "pages > 2", "limit: 2", "maxPages = 1" … but not pluralising ("=== 1 ? 'page'").
    pattern = (r"\b\w*(?:pages?|Pages?|limit|Limit)\w*\s*(?:<=|>=|<|>|!==|===|==|=|:)\s*(?:" + small
               + r")\b(?!\s*\?\s*['\"`]page)")
    # A two-page spread needs two sheets to show: a layout fact about spreads, not the CV's limit.
    allowed = {"web/src/lib/zones.ts: 'cvPages >= 2'"}
    hits = [hit for hit in _hits(sources, pattern) if re.sub(r":\d+:", ":", hit) not in allowed]
    assert not hits, f"a page limit is hard-coded in web/src: {hits}"


def test_no_pricing_table_or_price_arithmetic_in_web_src(sources):
    from services import pricing

    models = sorted({model for _, model in pricing.PRICING})
    assert models, "the pricing table is empty"
    named = _hits(sources, "|".join(re.escape(model) for model in models))
    assert not named, f"web/src names priced models (a second price table?): {named}"
    rates = _hits(sources, r"\b(?:input|output)_per_1m\s*[:=]\s*\d")
    math = _hits(sources, r"\b(?:input|output)_?(?:tokens|per_1m)\b[^;\n]{0,40}[*/]\s*[\d(]")
    assert not rates and not math, f"web/src prices tokens itself: {rates + math}"


def test_no_work_authorization_wording_in_web_src(sources):
    phrases = [
        r"authori[sz]ed to work", r"eligible to work", r"right to work", r"work permit",
        r"(?:requires?|need|needs|without)\s+(?:visa\s+)?sponsorship", r"visa sponsorship", r"blue card",
        r"permanent resident", r"settled status", r"no sponsorship",
    ]
    generic = _hits(sources, "|".join(phrases), re.I)
    # And none of the synthetic profiles' own rule wording, word for word.
    wording = set()
    for path in (ROOT / "tests" / "fixtures" / "profiles").glob("*.yaml"):
        rules = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("rules") or {}
        for value in [rules.get("visa_label"), *[(o or {}).get("work_authorization")
                                                 for o in (rules.get("country_overrides") or {}).values()]]:
            if isinstance(value, str) and len(value.strip()) > 12:
                wording.add(value.strip())
    copied = [hit for text in wording for hit in _hits(sources, re.escape(text))]
    assert not generic and not copied, f"work-authorization wording belongs to the profile rules: {generic + copied}"


def test_the_scans_catch_planted_rules():
    """The scans are only worth something if they fire: plant each kind of rule and look."""
    planted = {
        "web/src/lib/a.ts": _without_comments("const ok = words >= 290 && words <= 310;\n"),
        "web/src/lib/b.ts": "if (pages > 2) warn();\n",
        "web/src/lib/c.ts": "const PRICES = { 'x': { input_per_1m: 0.3 } };\nconst usd = input_tokens * 0.3 / 1e6;\n",
        "web/src/lib/d.ts": "const line = 'Requires visa sponsorship';\n",
        "web/src/lib/e.ts": _without_comments("// 290 words in a comment is fine\nconst url = 'https://example.org/';\n"),
    }
    assert _hits(planted, r"(?<![\w.#-])290(?![\w.%])") == ["web/src/lib/a.ts:1: '290'"]
    with pytest.raises(AssertionError):
        test_no_page_limit_is_compared_in_web_src(planted)
    with pytest.raises(AssertionError):
        test_no_pricing_table_or_price_arithmetic_in_web_src(planted)
    with pytest.raises(AssertionError):
        test_no_work_authorization_wording_in_web_src(planted)
