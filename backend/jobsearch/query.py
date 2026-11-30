"""The query language and the one shared matcher (R13, D6).

Grammar (ADR 0033 §5)::

    query  := group ("OR" group)*
    group  := clause (["AND"] clause)*
    clause := ["-"] ["title:"] (WORD | "quoted phrase")

``OR`` and ``AND`` are operators only in upper case; ``or`` is an ordinary word.
Conjunction binds tighter than ``OR``. A ``-`` clause excludes; a ``title:``
clause matches the title only. A whole query can also be title-only.

Matching is on token boundaries after Unicode case-folding, and the tokenizer
keeps ``c++``, ``c#`` and ``.net`` intact. A phrase matches consecutive tokens.
Malformed queries raise :class:`QueryError` before anything is fetched.

This is the only matcher. Connectors never prefilter by keyword, so the CLI, the
API and the UI see the same matches.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

#: A token: optional leading dot, word characters, inner dots, trailing + or #.
_TOKEN_RE = re.compile(r"\.?\w+(?:\.\w+)*[+#]*", re.UNICODE)


class QueryError(ValueError):
    """A malformed query. The message is safe to show to the user."""


def normalise_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").casefold()


def tokenize(text: str) -> tuple:
    """Case-folded tokens, keeping ``c++``, ``c#``, ``.net`` and ``node.js``."""
    return tuple(_TOKEN_RE.findall(normalise_text(text)))


def _token_forms(token: str) -> set:
    """A dotted token also answers for its parts, so ``.net`` finds ``asp.net``."""
    forms = {token}
    if "." in token.strip("."):
        parts = token.split(".")
        forms.update(part for part in parts if part)
        forms.update("." + part for part in parts[1:] if part)
    return forms


@dataclass(frozen=True)
class Term:
    """One clause: a word or a phrase, possibly negated or title-only."""

    tokens: tuple
    text: str
    negated: bool = False
    title_only: bool = False

    @property
    def is_phrase(self) -> bool:
        return len(self.tokens) > 1

    def describe(self) -> str:
        shown = f'"{self.text}"' if self.is_phrase else self.text
        return f"{'-' if self.negated else ''}{'title:' if self.title_only else ''}{shown}"


@dataclass(frozen=True)
class Query:
    """A parsed query: OR of AND-groups. An empty query matches everything."""

    groups: tuple = ()
    title_only: bool = False
    source: str = ""

    @property
    def is_empty(self) -> bool:
        return not self.groups

    def positive_terms(self) -> tuple:
        seen, terms = set(), []
        for group in self.groups:
            for term in group:
                if not term.negated and term.text not in seen:
                    seen.add(term.text)
                    terms.append(term)
        return tuple(terms)

    def describe(self) -> str:
        return " OR ".join(" ".join(term.describe() for term in group)
                           for group in self.groups)


_LEX_RE = re.compile(r'\s+|(-?(?:title:)?"[^"]*"?)|(\S+)', re.UNICODE)


def _lex(text: str) -> list:
    pieces = []
    position = 0
    while position < len(text):
        match = _LEX_RE.match(text, position)
        if match is None:  # pragma: no cover - the pattern matches any character
            raise QueryError("The query could not be read.")
        position = match.end()
        piece = match.group(1) or match.group(2)
        if piece:
            pieces.append(piece)
    return pieces


def _parse_clause(raw: str) -> Term:
    negated = raw.startswith("-")
    body = raw[1:] if negated else raw
    title_only = False
    if body.lower().startswith("title:"):
        title_only, body = True, body[len("title:"):]
    if body.startswith('"'):
        if len(body) < 2 or not body.endswith('"'):
            raise QueryError("A quoted phrase is missing its closing quote.")
        body = body[1:-1]
    if negated and not body:
        raise QueryError("A '-' must be followed by a word or a quoted phrase.")
    if not body:
        raise QueryError("'title:' must be followed by a word or a quoted phrase.")
    tokens = tokenize(body)
    if not tokens:
        raise QueryError(f"{raw!r} contains no searchable word.")
    return Term(tokens=tokens, text=" ".join(tokens), negated=negated, title_only=title_only)


def parse_query(text: Optional[str], *, title_only: bool = False) -> Query:
    """Parse ``text`` or raise :class:`QueryError`."""
    text = (text or "").strip()
    if not text:
        return Query(title_only=title_only)
    if text.count('"') % 2:
        raise QueryError("A quoted phrase is missing its closing quote.")
    groups, current, expect_clause = [], [], False
    for piece in _lex(text):
        if piece == "OR":
            if not current:
                raise QueryError("'OR' needs a search term on both sides.")
            groups.append(tuple(current))
            current, expect_clause = [], True
            continue
        if piece == "AND":
            if not current:
                raise QueryError("'AND' needs a search term on both sides.")
            expect_clause = True
            continue
        current.append(_parse_clause(piece))
        expect_clause = False
    if expect_clause or not current:
        raise QueryError("The query ends with an operator.")
    groups.append(tuple(current))
    return Query(groups=tuple(groups), title_only=title_only, source=text)


@dataclass(frozen=True)
class Haystack:
    """Tokens of one posting's title and text, prepared once."""

    title: tuple
    body: tuple
    title_forms: frozenset
    body_forms: frozenset

    @classmethod
    def of(cls, title: str, text: str) -> "Haystack":
        title_tokens, body_tokens = tokenize(title), tokenize(text)
        return cls(
            title=title_tokens, body=body_tokens,
            title_forms=frozenset(f for token in title_tokens for f in _token_forms(token)),
            body_forms=frozenset(f for token in body_tokens for f in _token_forms(token)),
        )


def contains(tokens: tuple, forms: frozenset, term: Term) -> bool:
    """Whether ``term`` occurs in one tokenized field."""
    if not term.is_phrase:
        return term.tokens[0] in forms
    width = len(term.tokens)
    return any(tokens[index:index + width] == term.tokens
               for index in range(len(tokens) - width + 1))


@dataclass(frozen=True)
class QueryMatch:
    """Whether a posting matched, and the evidence for it."""

    matched: bool
    title_terms: tuple = ()
    text_terms: tuple = ()
    excluded_by: Optional[str] = None


def match_query(query: Query, haystack: Haystack) -> QueryMatch:
    """Evaluate ``query`` against one posting. The single matcher (R13)."""
    if query.is_empty:
        return QueryMatch(matched=True)
    first_exclusion = None
    for group in query.groups:
        title_hits, text_hits, ok = [], [], True
        for term in group:
            in_title = contains(haystack.title, haystack.title_forms, term)
            in_text = (not term.title_only and not query.title_only
                       and contains(haystack.body, haystack.body_forms, term))
            found = in_title or in_text
            if term.negated:
                if found:
                    ok = False
                    first_exclusion = first_exclusion or term.describe()
                    break
                continue
            if not found:
                ok = False
                break
            (title_hits if in_title else text_hits).append(term.text)
        if ok:
            return QueryMatch(matched=True, title_terms=tuple(title_hits),
                              text_terms=tuple(text_hits))
    return QueryMatch(matched=False, excluded_by=first_exclusion)
