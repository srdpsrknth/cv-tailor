"""Local-only guard for ``/api/v2`` (ADR 0031, decision 4).

The API reads and writes the private store, so it must answer only the CV Tailor UI
running on this machine. ``scripts/start.py`` binds uvicorn to ``127.0.0.1``; that stops
other machines but not a web page in the user's own browser. Three checks run on every
``/api/v2`` request, before any route code:

1. **Host header** must name a loopback host: ``localhost``, ``127.0.0.1`` or ``[::1]``
   (any port). This defeats DNS rebinding, where an attacker's domain is re-pointed at
   127.0.0.1 so the browser treats the local API as same-origin with the attacker's page:
   the browser still sends the attacker's host name, which is refused here.
2. **Cross-site browser requests are refused.** If the browser sends ``Sec-Fetch-Site``,
   it must be ``same-origin`` or ``none`` (typed into the address bar). If it sends
   ``Origin``, the origin must be exactly this server's own scheme, host and port. Another
   site, or another local port (Streamlit, a dev server), is refused.
3. **State-changing methods need a client header.** ``POST``, ``PUT``, ``PATCH`` and
   ``DELETE`` must carry ``X-CV-Tailor: 1``. A cross-origin page cannot add a custom
   header without a CORS preflight, and no CORS headers are ever sent, so even an old
   browser that omits ``Origin`` cannot forge a write (CSRF). ``GET`` stays plain so the
   UI can use ``EventSource`` and ordinary download links.

The ``/app/`` UI is served from the same origin, so it satisfies all three with one
header on writes. There is no per-launch token: the checks above are sufficient for a
loopback-only server and need nothing passed from ``start.py`` to the page. If the
server is ever reachable from another host, this guard is not an authentication scheme
and ADR 0031 must be revisited first.

No CORS middleware is installed, deliberately.
"""
from __future__ import annotations

from typing import Optional
from urllib.parse import urlsplit

from fastapi import Request

from .errors import api_error

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
CLIENT_HEADER = "X-CV-Tailor"
CLIENT_HEADER_VALUE = "1"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
ALLOWED_FETCH_SITES = frozenset({"same-origin", "none"})


def split_host(value: str) -> tuple[Optional[str], Optional[str]]:
    """``(hostname, port)`` from a Host header, or ``(None, None)`` if malformed."""
    value = (value or "").strip().lower()
    if not value or any(c in value for c in "/\\@ \t?#"):
        return None, None
    if value.startswith("["):
        end = value.find("]")
        if end < 0:
            return None, None
        host, rest = value[1:end], value[end + 1:]
        if rest and not rest.startswith(":"):
            return None, None
        port = rest[1:] or None
    else:
        if value.count(":") > 1:
            return None, None
        host, _, port = value.partition(":")
        port = port or None
    if port is not None and not port.isdigit():
        return None, None
    return host, port


def _origin_matches(origin: str, host: str, port: Optional[str], scheme: str) -> bool:
    try:
        parts = urlsplit(origin)
        origin_port = parts.port
    except ValueError:
        return False
    if parts.scheme != scheme or (parts.hostname or "").lower() != host:
        return False
    default = {"http": 80, "https": 443}.get(scheme)
    expected = int(port) if port else default
    return (origin_port or default) == expected


def local_only(request: Request) -> None:
    """Router dependency: refuse anything that is not the local UI (see module docstring)."""
    host, port = split_host(request.headers.get("host", ""))
    if host not in LOOPBACK_HOSTS:
        raise api_error(403, "forbidden_host", "This API only answers requests addressed to localhost.")

    site = request.headers.get("sec-fetch-site")
    if site is not None and site.lower() not in ALLOWED_FETCH_SITES:
        raise api_error(403, "cross_origin", "Cross-site requests to the local API are refused.")

    origin = request.headers.get("origin")
    if origin is not None and not _origin_matches(origin, host, port, request.url.scheme):
        raise api_error(403, "cross_origin", "Cross-origin requests to the local API are refused.")

    if request.method.upper() in UNSAFE_METHODS:
        if request.headers.get(CLIENT_HEADER) != CLIENT_HEADER_VALUE:
            raise api_error(
                403, "missing_client_header",
                f"Write requests must carry the {CLIENT_HEADER} header.",
            )
