"""R20, ADR 0033 §9: one wall-clock deadline bounds a posting fetch (review of WP6).

These tests start a real server on 127.0.0.1 that drips its answer, because a fake socket
cannot show what a blocking read does. Nothing leaves the machine. Loopback is reachable
only because the test passes ``address_check`` and a connector that maps the standard port
to the test server's port; production code never does either.
"""
from __future__ import annotations

import socket
import threading
import time

import pytest

from jobsearch import importer
from jobsearch.importer import ImportRefused, PinnedConnector, fetch_page

HEAD = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 100000\r\n\r\n"


class DripServer:
    """Accepts connections and sends ``payload`` one byte every ``interval`` seconds."""

    def __init__(self, payload: bytes, interval: float):
        self.payload = payload
        self.interval = interval
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.listener.settimeout(0.2)
        self.port = self.listener.getsockname()[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while not self.stop.is_set():
            try:
                client, _ = self.listener.accept()
            except (socket.timeout, OSError):
                continue
            threading.Thread(target=self._drip, args=(client,), daemon=True).start()

    def _drip(self, client: socket.socket) -> None:
        try:
            client.settimeout(0.5)
            try:
                request = client.recv(65536)
            except OSError:
                request = b""
            if b"GET /robots.txt" in request:
                client.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            for index in range(len(self.payload)):
                if self.stop.wait(self.interval):
                    break
                client.sendall(self.payload[index:index + 1])
            self.stop.wait(30)
        except OSError:
            pass
        finally:
            client.close()

    def close(self) -> None:
        self.stop.set()
        self.listener.close()
        self.thread.join(1)


@pytest.fixture
def drip():
    servers = []

    def start(payload: bytes, interval: float) -> DripServer:
        server = DripServer(payload, interval)
        servers.append(server)
        return server

    yield start
    for server in servers:
        server.close()


def _request(server: DripServer, timeout: float) -> float:
    started = time.monotonic()
    with pytest.raises(ImportRefused) as error:
        PinnedConnector().request(scheme="http", host="jobs.example", port=server.port, ip="127.0.0.1",
                                  target="/", headers={}, timeout=timeout, max_bytes=1_000_000)
    assert error.value.code == "timeout"
    return time.monotonic() - started


@pytest.mark.parametrize("payload", [
    HEAD,                          # status line and headers dripped
    HEAD + b"<html>" + b"x" * 1000,  # the body dripped after the headers
    b"",                           # connected, then silent
], ids=["dripped-headers", "dripped-body", "silent"])
def test_connector_deadline_covers_headers_and_body(drip, payload):
    server = drip(payload, 0.1)
    elapsed = _request(server, timeout=1.0)
    assert elapsed < 1.6


def test_a_byte_just_inside_the_socket_timeout_cannot_stretch_the_request(drip):
    # Each byte arrives after 0.6 s, inside a 1 s per-read timeout; the deadline still ends it.
    server = drip(HEAD, 0.6)
    elapsed = _request(server, timeout=1.0)
    assert elapsed < 1.6


def test_the_operation_deadline_bounds_the_whole_import(drip, monkeypatch):
    server = drip(HEAD, 0.1)
    # A generous per-request limit: only the operation deadline can stop this one.
    monkeypatch.setattr(importer, "REQUEST_TIMEOUT", 10.0)
    monkeypatch.setattr(importer, "OPERATION_TIMEOUT", 1.0)

    class ToTestPort(PinnedConnector):
        def request(self, **kwargs):
            return super().request(**{**kwargs, "port": server.port})

    started = time.monotonic()
    with pytest.raises(ImportRefused) as error:
        fetch_page("http://jobs.example/p", resolver=lambda host, port: ["127.0.0.1"],
                   connector=ToTestPort(), address_check=lambda ip: True)
    elapsed = time.monotonic() - started
    # robots.txt answers 404 at once (no rules); the dripped page is cut at the 1 s operation deadline.
    assert error.value.code == "timeout"
    assert elapsed < 1.6
