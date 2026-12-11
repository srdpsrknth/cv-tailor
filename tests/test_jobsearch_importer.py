"""R19, R20: the safe posting fetch (ADR 0033 §9). One test per refusal path.

Offline: a fake resolver and a fake connector stand in for DNS and sockets. The
connector records which IP each request went to, so DNS binding is checked directly.
"""
from __future__ import annotations

import gzip
from datetime import datetime, timezone
from pathlib import Path

import pytest

from jobsearch import importer
from services.job_http import build_user_agent
from jobsearch.importer import (
    MAX_BODY_BYTES,
    ImportRefused,
    RawResponse,
    fetch_page,
    import_posting,
    is_public_address,
    parse_target,
    source_label_for,
)

FIXTURES = Path(__file__).parent / "fixtures" / "job_import"
PUBLIC = "93.184.216.34"
PUBLIC_2 = "151.101.1.69"
HTML = {"Content-Type": "text/html; charset=utf-8"}
ROBOTS_OK = RawResponse(200, {"Content-Type": "text/plain"}, b"User-agent: *\nAllow: /\n")


class FakeDNS:
    def __init__(self, answers: dict):
        self.answers = answers
        self.calls: list = []

    def __call__(self, host, port):
        self.calls.append(host)
        value = self.answers.get(host)
        if value is None:
            raise ImportRefused("dns_failed")
        if callable(value):
            return value()
        return value


class FakeConnector:
    def __init__(self, routes: dict):
        self.routes = routes
        self.sent: list = []

    def request(self, *, scheme, host, port, ip, target, headers, timeout, max_bytes):
        url = f"{scheme}://{host}{target}"
        self.sent.append({"url": url, "ip": ip, "headers": headers, "timeout": timeout})
        response = self.routes.get(url)
        if response is None:
            return RawResponse(404, {}, b"")
        if isinstance(response, Exception):
            raise response
        return response


def page_response(name="greenhouse.html", headers=HTML):
    return RawResponse(200, dict(headers), (FIXTURES / name).read_bytes())


def run(url, routes, answers=None, **kwargs):
    dns = FakeDNS(answers or {"jobs.example": [PUBLIC]})
    connector = FakeConnector(routes)
    page = fetch_page(url, resolver=dns, connector=connector, **kwargs)
    return page, dns, connector


def refused(url, routes, answers=None) -> str:
    with pytest.raises(ImportRefused) as error:
        run(url, routes, answers)
    assert error.value.message  # every refusal has a message for the user
    return error.value.code


# --- success -----------------------------------------------------------------------------------

def test_reads_page_after_robots_with_honest_user_agent():
    page, dns, connector = run("https://jobs.example/p/1", {
        "https://jobs.example/robots.txt": ROBOTS_OK,
        "https://jobs.example/p/1": page_response(),
    })
    assert page.final_url == "https://jobs.example/p/1"
    assert "Senior Data Analyst" in page.text
    assert [s["url"] for s in connector.sent] == ["https://jobs.example/robots.txt", "https://jobs.example/p/1"]
    agent = connector.sent[0]["headers"]["User-Agent"]
    assert agent == build_user_agent()
    assert all(s["headers"]["User-Agent"] == agent for s in connector.sent)
    assert dns.calls == ["jobs.example"]


def test_robots_404_means_no_rules():
    page, _, _ = run("https://jobs.example/p/1", {"https://jobs.example/p/1": page_response()})
    assert "Senior Data Analyst" in page.text


def test_import_posting_returns_fields_and_provenance_in_words():
    dns = FakeDNS({"boards.greenhouse.io": [PUBLIC]})
    connector = FakeConnector({"https://boards.greenhouse.io/acme/jobs/1": page_response()})
    data = import_posting("https://boards.greenhouse.io/acme/jobs/1", resolver=dns, connector=connector,
                          now=lambda: datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc))
    assert data["title"] == "Senior Data Analyst" and data["method"] == "json-ld"
    assert data["provenance"] == {
        "url": "https://boards.greenhouse.io/acme/jobs/1", "source": "Greenhouse (pasted link)",
        "posted_at": "2026-11-28", "transferred_at": "2026-12-10T12:00:00+00:00",
    }


def test_gzip_body_is_expanded():
    body = gzip.compress((FIXTURES / "lever.html").read_bytes())
    page, _, _ = run("https://jobs.example/p", {
        "https://jobs.example/p": RawResponse(200, {**HTML, "Content-Encoding": "gzip"}, body)})
    assert "Analytics Engineer" in page.text


def test_bare_host_gets_https():
    assert parse_target("jobs.example/p/1").url == "https://jobs.example/p/1"


# --- address rules -----------------------------------------------------------------------------

@pytest.mark.parametrize("url, code", [
    ("ftp://jobs.example/p", "scheme"),
    ("file:///etc/passwd", "scheme"),
    ("javascript:alert(1)", "scheme"),
    ("https://user:pw@jobs.example/p", "credentials"),
    ("https://jobs.example:8443/p", "port"),
    ("http://jobs.example:22/", "port"),
    ("https://", "invalid_url"),
    ("https://jobs exa mple/", "invalid_url"),
    ("https://jobs.example/" + "a" * 3000, "invalid_url"),
])
def test_address_rules(url, code):
    with pytest.raises(ImportRefused) as error:
        parse_target(url)
    assert error.value.code == code


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.1.1", "169.254.169.254", "100.64.0.1",
    "0.0.0.0", "224.0.0.1", "240.0.0.1", "255.255.255.255", "192.0.2.1", "198.18.0.1",
    "::1", "::", "fe80::1", "fe80::1%en0", "fc00::1", "fd12::1", "ff02::1", "fec0::1",
    "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::127.0.0.1", "64:ff9b::a00:1", "2002:7f00:1::",
    "2001:db8::1", "2001:0:4136:e378:8000:63bf:f5ff:fffe",
])
def test_non_public_addresses_are_refused(address):
    assert not is_public_address(address)


@pytest.mark.parametrize("address", [PUBLIC, "2606:4700:4700::1111", "::ffff:93.184.216.34", "64:ff9b::5db8:d822"])
def test_public_addresses_are_allowed(address):
    assert is_public_address(address)


def test_host_resolving_to_private_ip_is_refused_before_connecting():
    connector = FakeConnector({})
    with pytest.raises(ImportRefused) as error:
        fetch_page("https://intranet.example/p", resolver=FakeDNS({"intranet.example": ["10.1.2.3"]}),
                   connector=connector)
    assert error.value.code == "private_address"
    assert connector.sent == []


def test_host_with_any_private_answer_is_refused():
    assert refused("https://jobs.example/p", {}, {"jobs.example": [PUBLIC, "127.0.0.1"]}) == "private_address"


@pytest.mark.parametrize("literal", ["http://127.0.0.1/", "http://[::1]/", "http://169.254.169.254/latest/meta-data",
                                     "http://[::ffff:7f00:1]/"])
def test_ip_literal_urls_to_private_addresses_are_refused(literal):
    connector = FakeConnector({})
    with pytest.raises(ImportRefused) as error:
        fetch_page(literal, resolver=FakeDNS({}), connector=connector)
    assert error.value.code == "private_address"
    assert connector.sent == []


def test_unknown_host_is_dns_failed():
    assert refused("https://nowhere.example/p", {}, {}) == "dns_failed"


def test_dns_rebinding_cannot_change_the_address_within_one_operation():
    answers = iter([[PUBLIC], ["127.0.0.1"], ["127.0.0.1"]])
    dns = FakeDNS({"jobs.example": lambda: next(answers)})
    connector = FakeConnector({
        "https://jobs.example/robots.txt": ROBOTS_OK,
        "https://jobs.example/a": RawResponse(302, {"Location": "/b"}, b""),
        "https://jobs.example/b": page_response(),
    })
    fetch_page("https://jobs.example/a", resolver=dns, connector=connector)
    assert dns.calls == ["jobs.example"]  # resolved once
    assert {sent["ip"] for sent in connector.sent} == {PUBLIC}  # every connection to the checked IP


# --- redirects ---------------------------------------------------------------------------------

def test_redirect_to_private_address_is_refused():
    connector = FakeConnector({"https://jobs.example/p": RawResponse(301, {"Location": "https://evil.example/x"}, b"")})
    dns = FakeDNS({"jobs.example": [PUBLIC], "evil.example": ["192.168.0.10"]})
    with pytest.raises(ImportRefused) as error:
        fetch_page("https://jobs.example/p", resolver=dns, connector=connector)
    assert error.value.code == "private_address"
    assert [sent["url"] for sent in connector.sent if "evil" in sent["url"]] == []


def test_redirect_to_private_literal_is_refused():
    assert refused("https://jobs.example/p", {
        "https://jobs.example/p": RawResponse(302, {"Location": "http://127.0.0.1:80/admin"}, b"")}) in (
        "private_address", "redirect_blocked")


def test_redirect_to_another_scheme_or_port_is_refused():
    assert refused("https://jobs.example/p", {
        "https://jobs.example/p": RawResponse(302, {"Location": "gopher://jobs.example/"}, b"")}) == "redirect_blocked"
    assert refused("https://jobs.example/p", {
        "https://jobs.example/p": RawResponse(302, {"Location": "https://jobs.example:6379/"}, b"")}) == "redirect_blocked"


def test_https_never_downgrades_to_http():
    assert refused("https://jobs.example/p", {
        "https://jobs.example/p": RawResponse(302, {"Location": "http://jobs.example/p"}, b"")}) == "redirect_blocked"


def test_redirects_are_bounded():
    routes = {f"https://jobs.example/{i}": RawResponse(302, {"Location": f"/{i + 1}"}, b"") for i in range(10)}
    assert refused("https://jobs.example/0", routes) == "too_many_redirects"


def test_redirect_to_new_host_checks_its_robots():
    dns = FakeDNS({"jobs.example": [PUBLIC], "careers.example": [PUBLIC_2]})
    connector = FakeConnector({
        "https://jobs.example/p": RawResponse(301, {"Location": "https://careers.example/job/9"}, b""),
        "https://careers.example/robots.txt": RawResponse(200, {}, b"User-agent: *\nDisallow: /job/\n"),
    })
    with pytest.raises(ImportRefused) as error:
        fetch_page("https://jobs.example/p", resolver=dns, connector=connector)
    assert error.value.code == "robots_disallowed"
    assert "https://careers.example/job/9" not in [sent["url"] for sent in connector.sent]


def test_redirect_without_location_is_refused():
    assert refused("https://jobs.example/p", {"https://jobs.example/p": RawResponse(302, {}, b"")}) == "redirect_blocked"


# --- robots ------------------------------------------------------------------------------------

def test_robots_disallow_stops_before_the_page():
    connector = FakeConnector({
        "https://jobs.example/robots.txt": RawResponse(200, {}, b"User-agent: *\nDisallow: /\n"),
        "https://jobs.example/p": page_response(),
    })
    with pytest.raises(ImportRefused) as error:
        fetch_page("https://jobs.example/p", resolver=FakeDNS({"jobs.example": [PUBLIC]}), connector=connector)
    assert error.value.code == "robots_disallowed"
    assert "does not allow automated reading" in error.value.message
    assert [sent["url"] for sent in connector.sent] == ["https://jobs.example/robots.txt"]


def test_robots_group_for_our_agent_is_applied():
    robots = b"User-agent: *\nAllow: /\n\nUser-agent: cv-tailor\nDisallow: /jobs/\n"
    assert refused("https://jobs.example/jobs/1", {
        "https://jobs.example/robots.txt": RawResponse(200, {}, robots),
        "https://jobs.example/jobs/1": page_response()}) == "robots_disallowed"


@pytest.mark.parametrize("response", [
    RawResponse(503, {}, b""),
    RawResponse(200, {"Content-Type": "text/html"}, b"<html>challenge</html>"),
    ConnectionError("boom"),
])
def test_robots_unavailable_stops_the_import(response):
    error = ImportRefused("unreachable") if isinstance(response, Exception) else response
    assert refused("https://jobs.example/p", {
        "https://jobs.example/robots.txt": error, "https://jobs.example/p": page_response()}) == "robots_unavailable"


# --- type, size, status ------------------------------------------------------------------------

@pytest.mark.parametrize("content_type", ["application/pdf", "image/png", "application/json", "text/plain"])
def test_wrong_content_type_is_refused(content_type):
    assert refused("https://jobs.example/p", {
        "https://jobs.example/p": RawResponse(200, {"Content-Type": content_type}, b"%PDF-1.7")}) == "wrong_type"


def test_oversize_body_is_refused():
    big = RawResponse(200, HTML, b"<html>" + b"x" * (MAX_BODY_BYTES + 1))
    assert refused("https://jobs.example/p", {"https://jobs.example/p": big}) == "too_large"


def test_compressed_bomb_is_refused():
    bomb = gzip.compress(b"<html>" + b" " * (MAX_BODY_BYTES + 10))
    assert refused("https://jobs.example/p", {
        "https://jobs.example/p": RawResponse(200, {**HTML, "Content-Encoding": "gzip"}, bomb)}) == "too_large"


@pytest.mark.parametrize("status, code", [(404, "not_found"), (410, "not_found"), (403, "blocked"),
                                          (429, "rate_limited"), (500, "http_status")])
def test_error_statuses(status, code):
    assert refused("https://jobs.example/p", {"https://jobs.example/p": RawResponse(status, HTML, b"")}) == code


def test_operation_deadline():
    ticks = iter([0.0, 30.0, 30.0, 30.0])
    with pytest.raises(ImportRefused) as error:
        run("https://jobs.example/p", {"https://jobs.example/p": page_response()}, clock=lambda: next(ticks))
    assert error.value.code == "timeout"


def test_request_timeout_is_bounded():
    _, _, connector = run("https://jobs.example/p", {"https://jobs.example/p": page_response()})
    assert all(0 < sent["timeout"] <= importer.REQUEST_TIMEOUT for sent in connector.sent)


def test_page_without_posting_is_no_posting():
    dns = FakeDNS({"jobs.example": [PUBLIC]})
    connector = FakeConnector({"https://jobs.example/p": RawResponse(200, HTML, b"<html><body>Hi</body></html>")})
    with pytest.raises(ImportRefused) as error:
        import_posting("https://jobs.example/p", resolver=dns, connector=connector)
    assert error.value.code == "no_posting"


def test_source_labels_are_words():
    assert source_label_for("https://jobs.lever.co/acme/1") == "Lever (pasted link)"
    assert source_label_for("https://acme.wd3.myworkdayjobs.com/x") == "Workday (pasted link)"
    assert source_label_for("https://careers.acme.example/j") == "careers.acme.example (pasted link)"


# --- the real connector, without a network --------------------------------------------------------

class _FakeSocket:
    def __init__(self, reply: bytes):
        import io
        self.reply = reply
        self.stream = io.BytesIO(reply)
        self.sent = b""

    def recv_into(self, buffer):
        data = self.stream.read(len(buffer))
        buffer[:len(data)] = data
        return len(data)

    def sendall(self, data):
        self.sent += data

    def makefile(self, mode, *args, **kwargs):
        import io
        return io.BytesIO(self.reply)

    def settimeout(self, value):
        pass

    def close(self):
        pass


def test_pinned_connector_connects_to_the_checked_ip_and_sends_the_host_name(monkeypatch):
    fake = _FakeSocket(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 6\r\n\r\n<html>")
    calls = []

    def create_connection(address, timeout=None):
        calls.append(address)
        return fake

    monkeypatch.setattr(importer.socket, "create_connection", create_connection)
    response = importer.PinnedConnector().request(
        scheme="http", host="jobs.example", port=80, ip=PUBLIC, target="/p?x=1",
        headers={"User-Agent": "ua"}, timeout=5, max_bytes=100)
    assert calls == [(PUBLIC, 80)]
    assert fake.sent.startswith(b"GET /p?x=1 HTTP/1.1\r\n")
    assert b"Host: jobs.example\r\n" in fake.sent and b"Host: jobs.example:" not in fake.sent
    assert response.status == 200 and response.body == b"<html>"


def test_pinned_connector_refuses_declared_oversize(monkeypatch):
    fake = _FakeSocket(b"HTTP/1.1 200 OK\r\nContent-Length: 999999\r\n\r\n")
    monkeypatch.setattr(importer.socket, "create_connection", lambda address, timeout=None: fake)
    with pytest.raises(ImportRefused) as error:
        importer.PinnedConnector().request(scheme="http", host="jobs.example", port=80, ip=PUBLIC,
                                           target="/", headers={}, timeout=5, max_bytes=100)
    assert error.value.code == "too_large"


def test_pinned_connector_never_writes_the_default_port_into_host(monkeypatch):
    fake = _FakeSocket(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
    monkeypatch.setattr(importer.socket, "create_connection", lambda address, timeout=None: fake)

    class _Context:
        def wrap_socket(self, sock, server_hostname):
            assert server_hostname == "jobs.example"
            return sock
    importer.PinnedConnector(context=_Context()).request(
        scheme="https", host="jobs.example", port=443, ip=PUBLIC, target="/", headers={}, timeout=5, max_bytes=10)
    assert b"Host: jobs.example\r\n" in fake.sent


def test_each_checked_address_is_tried_in_turn_without_a_new_lookup():
    class Flaky(FakeConnector):
        def request(self, **kwargs):
            if kwargs["ip"] == PUBLIC:
                self.sent.append({"url": "x", "ip": PUBLIC, "headers": {}, "timeout": 1})
                raise ImportRefused("unreachable")
            return super().request(**kwargs)
    dns = FakeDNS({"jobs.example": [PUBLIC, PUBLIC_2]})
    connector = Flaky({"https://jobs.example/p": page_response()})
    page = fetch_page("https://jobs.example/p", resolver=dns, connector=connector)
    assert "Senior Data Analyst" in page.text
    assert dns.calls == ["jobs.example"]
    assert [sent["ip"] for sent in connector.sent][-1] == PUBLIC_2


def test_unreachable_on_every_address_is_unreachable():
    class Down(FakeConnector):
        def request(self, **kwargs):
            raise ImportRefused("unreachable")
    with pytest.raises(ImportRefused) as error:
        fetch_page("https://jobs.example/p", resolver=FakeDNS({"jobs.example": [PUBLIC, PUBLIC_2]}), connector=Down({}))
    assert error.value.code == "robots_unavailable"  # robots.txt is the first request, and fails closed


# --- review fixes: encoding, charset, 6to4 relay, provenance host ---------------------------------

def test_non_ascii_path_and_query_are_percent_encoded():
    assert parse_target("http://a.example/é?q=ü").path == "/%C3%A9?q=%C3%BC"
    assert parse_target("http://a.example/a%20b?x=%2F").path == "/a%20b?x=%2F"  # escapes kept


def test_non_ascii_redirect_target_is_encoded():
    _, _, connector = run("https://jobs.example/p", {
        "https://jobs.example/p": RawResponse(302, {"Location": "/stellen/büro"}, b""),
        "https://jobs.example/stellen/b%C3%BCro": page_response(),
    })
    assert connector.sent[-1]["url"] == "https://jobs.example/stellen/b%C3%BCro"


@pytest.mark.parametrize("content_type", ["text/html; charset=undefined", "text/html; charset=rot13",
                                          "text/html; charset=zlib", "text/html; charset=x-nonsense"])
def test_unusable_charset_falls_back_to_utf8(content_type):
    page, _, _ = run("https://jobs.example/p", {
        "https://jobs.example/p": RawResponse(200, {"Content-Type": content_type}, (FIXTURES / "lever.html").read_bytes())})
    assert "Analytics Engineer" in page.text


def test_6to4_relay_anycast_is_refused():
    assert not is_public_address("192.88.99.1")


def test_provenance_keeps_the_read_address_when_json_ld_names_another_host():
    dns = FakeDNS({"jobs.example": [PUBLIC]})
    connector = FakeConnector({"https://jobs.example/p": page_response("lever.html")})
    data = import_posting("https://jobs.example/p", resolver=dns, connector=connector)
    assert data["url"] == "https://jobs.lever.example/examplemed/2f1c"  # what the page states
    assert data["provenance"]["url"] == "https://jobs.example/p"  # what was read


def test_provenance_uses_the_stated_url_on_the_same_host():
    dns = FakeDNS({"jobs.lever.example": [PUBLIC]})
    connector = FakeConnector({"https://jobs.lever.example/examplemed/2f1c?src=x": page_response("lever.html")})
    data = import_posting("https://jobs.lever.example/examplemed/2f1c?src=x", resolver=dns, connector=connector)
    assert data["provenance"]["url"] == "https://jobs.lever.example/examplemed/2f1c"
