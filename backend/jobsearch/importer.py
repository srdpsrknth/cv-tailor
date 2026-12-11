"""Fetch one posting page that the user asked for, safely, and read it (R19, R20).

ADR 0033 §9. One user-started operation reads at most one page (plus the robots.txt of
each origin on the way). It never crawls, runs scripts or polls. The rules, each with
its own test in ``tests/test_jobsearch_importer.py``:

* **Address.** ``http`` or ``https`` only, a host name, no user name or password, the
  default port of the scheme (80 or 443), at most 2,048 characters.
* **Public destinations only.** The host is resolved **once** per operation. Every
  address it resolves to must be public: loopback, private, link-local, carrier-grade
  NAT, multicast, reserved, unspecified and documentation ranges are refused for IPv4
  and IPv6, including IPv4-mapped, IPv4-compatible, NAT64, 6to4 and Teredo forms that
  embed one. The connection is made to that checked address (the TLS check still uses
  the host name), so a second DNS answer can never redirect the request (DNS rebinding).
* **Redirects** are not followed automatically. Each hop (at most 5) is checked again:
  address rules, a fresh resolution for a new host, robots.txt for a new origin. An
  ``https`` page never redirects to ``http``.
* **robots.txt** is read with the honest User-Agent (``services.job_http.build_user_agent``)
  before the page, per RFC 9309: a 4xx means no rules; a 5xx, an unreachable file or an
  HTML page in its place stops the import.
* **Limits.** 10 seconds per request and 25 seconds for the operation; 3 MiB of body;
  only ``text/html`` or ``application/xhtml+xml``; compressed bodies are expanded only up
  to the same cap.

Every refusal is an :class:`ImportRefused` with a stable ``code`` and a message the user
can act on. The manual form stays usable whatever happens (the UI shows the message and
keeps the paste box).

Network seams are injectable: ``resolver(host, port) -> [ip, ...]`` and a
:class:`Connector`. Tests pass fakes; nothing here touches the network in a test.
"""
from __future__ import annotations

import codecs
import http.client
import io
import ipaddress
import re
import socket
import ssl
import time
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Optional, Protocol
from urllib.parse import quote, urljoin, urlsplit

from jobsearch.extract import EXTRACTOR_VERSION, NoPostingFound, extract_posting
from jobsearch.fetch import _RobotsRules
from services.job_http import build_user_agent

MAX_URL_LENGTH = 2048
MAX_REDIRECTS = 5
REQUEST_TIMEOUT = 10.0
OPERATION_TIMEOUT = 25.0
MAX_BODY_BYTES = 3 * 1024 * 1024
MAX_ROBOTS_BYTES = 512 * 1024
HTML_TYPES = ("text/html", "application/xhtml+xml")
DEFAULT_PORTS = {"http": 80, "https": 443}

#: Messages for the user. Every refusal leaves the paste box ready, so each says what to do.
MESSAGES = {
    "invalid_url": "This is not a web address CV Tailor can read. Check the link, or paste the posting text instead.",
    "scheme": "Only http and https links can be read. Paste the posting text instead.",
    "credentials": "Links with a user name or password are not read. Paste the posting text instead.",
    "port": "Only links on the standard web ports can be read. Paste the posting text instead.",
    "dns_failed": "The site's address could not be found. Check the link, or paste the posting text instead.",
    "private_address": "This link points to a private or local network address, which is never read. Paste the posting text instead.",
    "robots_disallowed": "This site does not allow automated reading of this page. Copy the text from the posting instead.",
    "robots_unavailable": "The site's rules for automated reading could not be checked, so the page was not read. Copy the text from the posting instead.",
    "too_many_redirects": "The link redirected too many times. Open it in your browser and copy the posting text instead.",
    "redirect_blocked": "The link redirected somewhere that is not read automatically. Open it in your browser and copy the posting text instead.",
    "wrong_type": "The link is not a web page (for example a PDF or an image). Copy the posting text instead.",
    "too_large": "The page is too large to read. Copy the posting text instead.",
    "timeout": "The site took too long to answer. Try again later, or paste the posting text instead.",
    "unreachable": "The site could not be reached. Check your connection, or paste the posting text instead.",
    "tls": "The site's security certificate could not be verified, so the page was not read. Paste the posting text instead.",
    "not_found": "The page was not found; the posting may have closed. Paste the text if you still have it.",
    "blocked": "This site does not allow automated reading. Copy the text from the posting instead.",
    "rate_limited": "The site asked to slow down. Try again in a few minutes, or paste the posting text instead.",
    "http_status": "The site answered with an error. Try again later, or paste the posting text instead.",
    "no_posting": "No job posting could be read from this page. Copy the posting text instead.",
    "failed": "The page could not be read. Copy the posting text instead.",
}

#: Hosts of the platforms people paste most, for a provenance label in words.
PLATFORMS = (
    ("greenhouse.io", "Greenhouse"), ("lever.co", "Lever"), ("personio.de", "Personio"),
    ("personio.com", "Personio"), ("myworkdayjobs.com", "Workday"), ("workday.com", "Workday"),
    ("smartrecruiters.com", "SmartRecruiters"), ("recruitee.com", "Recruitee"),
    ("teamtailor.com", "Teamtailor"), ("workable.com", "Workable"), ("ashbyhq.com", "Ashby"),
    ("softgarden.io", "softgarden"), ("join.com", "JOIN"), ("dvinci-hr.com", "d.vinci"),
    ("successfactors.com", "SAP SuccessFactors"), ("linkedin.com", "LinkedIn"),
    ("stepstone.de", "StepStone"), ("indeed.com", "Indeed"), ("arbeitnow.com", "Arbeitnow"),
)


class ImportRefused(Exception):
    """The page was not read. ``code`` is stable; ``message`` is for the user."""

    def __init__(self, code: str, message: Optional[str] = None):
        self.code = code
        self.message = message or MESSAGES.get(code, MESSAGES["http_status"])
        super().__init__(self.message)


@dataclass(frozen=True)
class RawResponse:
    status: int
    headers: dict
    body: bytes


class Connector(Protocol):
    def request(self, *, scheme: str, host: str, port: int, ip: str, target: str,
                headers: dict, timeout: float, max_bytes: int) -> RawResponse:
        """One GET to ``ip``, presenting ``host`` (Host header and TLS name). No redirects."""


# --- addresses --------------------------------------------------------------------------------

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_V4_COMPATIBLE = ipaddress.ip_network("::/96")


#: Deprecated 6to4 relay anycast (RFC 7526); not a place a posting lives.
_DENIED_V4 = (ipaddress.ip_network("192.88.99.0/24"),)


def _public_v4(address: ipaddress.IPv4Address) -> bool:
    if any(address in network for network in _DENIED_V4):
        return False
    return (address.is_global and not address.is_multicast and not address.is_reserved
            and not address.is_private and not address.is_loopback and not address.is_link_local
            and not address.is_unspecified)


def is_public_address(value: str) -> bool:
    """True only for a globally routable unicast address; embedded IPv4 is checked too."""
    if "%" in value:  # a zone id means a link-local scope
        return False
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv4Address):
        return _public_v4(address)
    if address.ipv4_mapped is not None:
        return _public_v4(address.ipv4_mapped)
    if address in _V4_COMPATIBLE:
        return False
    if address in _NAT64:
        return _public_v4(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))
    if address.sixtofour is not None:
        return _public_v4(address.sixtofour)
    if address.teredo is not None:
        server, client = address.teredo
        return _public_v4(server) and _public_v4(client)
    return (address.is_global and not address.is_multicast and not address.is_reserved
            and not address.is_private and not address.is_loopback and not address.is_link_local
            and not address.is_unspecified and not address.is_site_local)


def system_resolver(host: str, port: int) -> list:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise ImportRefused("dns_failed") from None
    return [info[4][0] for info in infos]


# --- URLs -------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Target:
    scheme: str
    host: str
    port: int
    path: str  # path and query, as sent

    @property
    def origin(self) -> str:
        default = DEFAULT_PORTS[self.scheme] == self.port
        return f"{self.scheme}://{self.host}" + ("" if default else f":{self.port}")

    @property
    def url(self) -> str:
        return self.origin + self.path


def parse_target(url: str) -> Target:
    """Check a posting address against the address rules (no network)."""
    if not isinstance(url, str):
        raise ImportRefused("invalid_url")
    text = url.strip()
    if not text or len(text) > MAX_URL_LENGTH or any(ord(c) < 33 for c in text):
        raise ImportRefused("invalid_url")
    if "://" not in text and re.match(r"^[\w.-]+\.[a-z]{2,}(/|$)", text, re.I):
        text = "https://" + text
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise ImportRefused("invalid_url") from None
    scheme = parts.scheme.lower()
    if scheme not in DEFAULT_PORTS:
        raise ImportRefused("scheme")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ImportRefused("credentials")
    host = (parts.hostname or "").rstrip(".")
    if not host:
        raise ImportRefused("invalid_url")
    if port is not None and port != DEFAULT_PORTS[scheme]:
        raise ImportRefused("port")
    if not _is_ip_literal(host):
        try:
            host = host.encode("idna").decode("ascii").lower()
        except UnicodeError:
            raise ImportRefused("invalid_url") from None
        if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)*", host):
            raise ImportRefused("invalid_url")
    # Non-ASCII in the path or query is percent-encoded (existing escapes are kept), so the
    # request line is always ASCII; this applies to redirect targets too.
    path = quote(parts.path or "/", safe=_PATH_SAFE)
    if parts.query:
        path += "?" + quote(parts.query, safe=_QUERY_SAFE)
    return Target(scheme, host, DEFAULT_PORTS[scheme], path)


_PATH_SAFE = "/%:@!$&'()*+,;=-._~"
_QUERY_SAFE = _PATH_SAFE + "?"


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _header(headers: dict, name: str) -> str:
    for key, value in (headers or {}).items():
        if key.lower() == name:
            return str(value)
    return ""


# --- the operation ----------------------------------------------------------------------------

@dataclass
class FetchedPage:
    requested_url: str
    final_url: str
    text: str
    redirects: int
    #: Every request made, as ``(url, ip)``, for tests and diagnostics (never logged).
    requests: list = field(default_factory=list)


class _Operation:
    def __init__(self, resolver, connector, clock, agent: str, address_check: Callable[[str], bool]):
        self.resolver = resolver
        self.address_check = address_check
        self.connector = connector
        self.clock = clock
        self.agent = agent
        self.product = agent.split("/", 1)[0]
        self.deadline = clock() + OPERATION_TIMEOUT
        self.addresses: dict = {}
        self.robots: dict = {}
        self.requests: list = []

    def addresses_for(self, target: Target) -> list:
        """Resolve once per host and check every answer; later hops reuse the checked answers."""
        if target.host in self.addresses:
            return self.addresses[target.host]
        if _is_ip_literal(target.host):
            answers = [target.host]
        else:
            answers = [str(answer) for answer in (self.resolver(target.host, target.port) or [])]
        if not answers:
            raise ImportRefused("dns_failed")
        if not all(self.address_check(answer) for answer in answers):
            raise ImportRefused("private_address")
        unique = list(dict.fromkeys(answers))
        self.addresses[target.host] = unique
        return unique

    def send(self, target: Target, *, max_bytes: int, accept: str) -> RawResponse:
        """One GET, trying each checked address in turn while time is left (never a new lookup)."""
        headers = {"User-Agent": self.agent, "Accept": accept, "Accept-Encoding": "gzip, deflate"}
        last = ImportRefused("unreachable")
        for ip in self.addresses_for(target):
            remaining = self.deadline - self.clock()
            if remaining <= 0:
                raise ImportRefused("timeout")
            self.requests.append((target.url, ip))
            try:
                response = self.connector.request(
                    scheme=target.scheme, host=target.host, port=target.port, ip=ip, target=target.path,
                    headers=headers, timeout=min(REQUEST_TIMEOUT, remaining), max_bytes=max_bytes)
            except ImportRefused as refusal:
                if refusal.code != "unreachable":
                    raise
                last = refusal
                continue
            if len(response.body) > max_bytes:
                raise ImportRefused("too_large")
            return response
        raise last

    def follow(self, start: Target, *, max_bytes: int, accept: str, robots: bool) -> tuple:
        current, hops = start, 0
        while True:
            if robots:
                self.require_robots(current)
            response = self.send(current, max_bytes=max_bytes, accept=accept)
            if response.status not in (301, 302, 303, 307, 308):
                return current, response, hops
            location = _header(response.headers, "location")
            if not location:
                raise ImportRefused("redirect_blocked")
            if hops >= MAX_REDIRECTS:
                raise ImportRefused("too_many_redirects")
            try:
                following = parse_target(urljoin(current.url, location))
            except ImportRefused:
                raise ImportRefused("redirect_blocked") from None
            if current.scheme == "https" and following.scheme == "http":
                raise ImportRefused("redirect_blocked")
            current, hops = following, hops + 1

    def require_robots(self, target: Target) -> None:
        origin = target.origin
        if origin not in self.robots:
            self.robots[origin] = self._load_robots(target)
        rules = self.robots[origin]
        if rules is not None and not rules.can_fetch(self.product, target.url):
            raise ImportRefused("robots_disallowed")

    def _load_robots(self, target: Target):
        robots = Target(target.scheme, target.host, target.port, "/robots.txt")
        try:
            _, response, _ = self.follow(robots, max_bytes=MAX_ROBOTS_BYTES,
                                         accept="text/plain, */*;q=0.1", robots=False)
        except ImportRefused as refusal:
            if refusal.code in ("private_address", "dns_failed", "timeout"):
                raise
            raise ImportRefused("robots_unavailable") from None
        if 400 <= response.status < 500:
            return None  # RFC 9309 §2.3.1.3: unavailable means no rules
        if response.status != 200:
            raise ImportRefused("robots_unavailable")
        body = _decode_body(response, MAX_ROBOTS_BYTES)
        content_type = _header(response.headers, "content-type").lower()
        preview = body.lstrip()[:256].lower()
        if "text/html" in content_type or preview.startswith((b"<!doctype html", b"<html")):
            raise ImportRefused("robots_unavailable")
        return _RobotsRules.parse(body)


def _decode_body(response: RawResponse, max_bytes: int) -> bytes:
    encoding = _header(response.headers, "content-encoding").strip().lower()
    if encoding in ("", "identity"):
        return response.body
    if encoding not in ("gzip", "x-gzip", "deflate"):
        raise ImportRefused("wrong_type")
    wbits = 16 + zlib.MAX_WBITS if "gzip" in encoding else zlib.MAX_WBITS
    try:
        inflater = zlib.decompressobj(wbits)
        data = inflater.decompress(response.body, max_bytes + 1)
    except zlib.error:
        raise ImportRefused("http_status") from None
    if len(data) > max_bytes or inflater.unconsumed_tail:
        raise ImportRefused("too_large")
    return data


def _charset(content_type: str, body: bytes) -> str:
    match = re.search(r"charset=[\"']?([\w.:-]+)", content_type, re.I)
    if not match:
        match = re.search(rb"<meta[^>]+charset=[\"']?([\w.:-]+)", body[:4096], re.I)
        name = match.group(1).decode("ascii", "replace") if match else "utf-8"
    else:
        name = match.group(1)
    try:
        info = codecs.lookup(name)
    except (LookupError, UnicodeError, ValueError):
        return "utf-8"
    # Only real text encodings (not, for example, rot13 or zlib codecs).
    return info.name if getattr(info, "_is_text_encoding", True) else "utf-8"


def fetch_page(url: str, *, resolver: Callable = system_resolver, connector: Optional[Connector] = None,
               clock: Callable[[], float] = time.monotonic, agent: Optional[str] = None,
               address_check: Callable[[str], bool] = is_public_address) -> FetchedPage:
    """One user-started fetch of a posting page under the rules in the module docstring.

    ``address_check`` exists only so a test can reach a local server; production code
    never passes it.
    """
    target = parse_target(url)
    operation = _Operation(resolver, connector or PinnedConnector(), clock, agent or build_user_agent(),
                           address_check)
    final, response, hops = operation.follow(
        target, max_bytes=MAX_BODY_BYTES, accept="text/html, application/xhtml+xml;q=0.9", robots=True)
    status = response.status
    if status in (404, 410):
        raise ImportRefused("not_found")
    if status in (401, 403, 451):
        raise ImportRefused("blocked")
    if status == 429:
        raise ImportRefused("rate_limited")
    if status != 200:
        raise ImportRefused("http_status")
    body = _decode_body(response, MAX_BODY_BYTES)
    content_type = _header(response.headers, "content-type").lower()
    media = content_type.split(";", 1)[0].strip()
    if media not in HTML_TYPES:
        sniffed = body.lstrip()[:64].lower()
        if media or not sniffed.startswith((b"<!doctype html", b"<html")):
            raise ImportRefused("wrong_type")
    try:
        text = body.decode(_charset(content_type, body), "replace")
    except (LookupError, UnicodeError, ValueError):
        text = body.decode("utf-8", "replace")
    return FetchedPage(url.strip(), final.url, text, hops, list(operation.requests))


# --- the real connector -----------------------------------------------------------------------

class _DeadlineReader(io.RawIOBase):
    """Socket reads that share one wall-clock deadline.

    Every receive gets only the time left, so a server that drips one byte just inside
    the socket timeout still cannot stretch a request past its deadline (headers or body).
    """

    def __init__(self, sock, deadline: float):
        self.sock = sock
        self.deadline = deadline

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        self.sock.settimeout(_left(self.deadline))
        return self.sock.recv_into(buffer)


def _left(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("deadline")
    return max(0.01, remaining)


class _DeadlineSocket:
    """What ``http.client`` needs from a socket, with the deadline applied to every step."""

    def __init__(self, sock, deadline: float):
        self.sock = sock
        self.deadline = deadline

    def sendall(self, data) -> None:
        self.sock.settimeout(_left(self.deadline))
        self.sock.sendall(data)

    def makefile(self, mode="rb", *args, **kwargs):
        return io.BufferedReader(_DeadlineReader(self.sock, self.deadline), 8192)

    def settimeout(self, value) -> None:
        pass  # the deadline governs

    def close(self) -> None:
        self.sock.close()


class PinnedConnector:
    """``http.client`` over a socket opened to the checked IP. TLS verifies the host name.

    One deadline covers connect, the TLS handshake, sending, the status line, the headers
    and the body (``timeout`` seconds from the start of the request).
    """

    def __init__(self, context: Optional[ssl.SSLContext] = None):
        self.context = context or ssl.create_default_context()

    def request(self, *, scheme, host, port, ip, target, headers, timeout, max_bytes) -> RawResponse:
        deadline = time.monotonic() + timeout
        connection = http.client.HTTPConnection(host, port, timeout=timeout)
        raw = None
        try:
            raw = socket.create_connection((ip, port), timeout=_left(deadline))
            if scheme == "https":
                raw.settimeout(_left(deadline))  # CPython bounds the whole handshake by this
                raw = self.context.wrap_socket(raw, server_hostname=host)
            connection.sock = _DeadlineSocket(raw, deadline)
            # The default port is never written into Host (it would read `host:443`).
            default = DEFAULT_PORTS.get(scheme) == port
            sent = {**headers, "Host": host if default else f"{host}:{port}"}
            connection.request("GET", target, headers=sent)
            response = connection.getresponse()
            declared = response.getheader("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise ImportRefused("too_large")
            chunks, size = [], 0
            while True:
                chunk = response.read1(8192)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise ImportRefused("too_large")
                chunks.append(chunk)
            return RawResponse(response.status, dict(response.getheaders()), b"".join(chunks))
        except ImportRefused:
            raise
        except (socket.timeout, TimeoutError):
            raise ImportRefused("timeout") from None
        except (ssl.SSLError, ssl.CertificateError):
            raise ImportRefused("tls") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise ImportRefused("unreachable") from None
        finally:
            connection.close()
            if raw is not None:
                try:
                    raw.close()
                except OSError:
                    pass


# --- import: fetch and extract ----------------------------------------------------------------

def source_label_for(url: str) -> str:
    """Where a pasted posting came from, in words: the platform or the site's host."""
    host = (urlsplit(url).hostname or "").lower()
    for suffix, name in PLATFORMS:
        if host == suffix or host.endswith("." + suffix):
            return f"{name} (pasted link)"
    return f"{host} (pasted link)" if host else "Pasted link"


def import_posting(url: str, *, resolver: Callable = system_resolver, connector: Optional[Connector] = None,
                   clock: Callable[[], float] = time.monotonic,
                   now: Optional[Callable[[], datetime]] = None) -> dict:
    """Fetch and read one posting for New application. Raises :class:`ImportRefused`.

    Returns the extracted fields, ``provenance`` in the ``GenerationRequest`` shape
    (``url``, ``source``, ``posted_at``, ``transferred_at``), ``method``, ``notes`` and
    the page's ``final_url``.
    """
    page = fetch_page(url, resolver=resolver, connector=connector, clock=clock)
    try:
        posting = extract_posting(page.text, page.final_url)
    except NoPostingFound:
        raise ImportRefused("no_posting") from None
    except (RecursionError, ValueError):
        raise ImportRefused("no_posting") from None
    when = (now or (lambda: datetime.now(timezone.utc)))()
    # The page's own JSON-LD may name its posting on another host; provenance keeps the
    # address that was actually read then, and the stated one stays in ``url``.
    link = page.final_url
    if posting.url and (urlsplit(posting.url).hostname or "").lower() == (urlsplit(page.final_url).hostname or "").lower():
        link = posting.url
    data = posting.as_dict()
    data.update({
        "final_url": page.final_url,
        "redirects": page.redirects,
        "extractor_version": EXTRACTOR_VERSION,
        "provenance": {
            "url": link,
            "source": source_label_for(page.final_url),
            "posted_at": posting.date_posted,
            "transferred_at": when.isoformat(timespec="seconds"),
        },
    })
    return data

