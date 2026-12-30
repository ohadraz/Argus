"""The one way an adapter opens the client it asks its vendor through.

What a kept connection does is asked of a server on loopback, since a stand-in transport
holds no connection. What is sent is read off a stand-in, which is handed each request as
it would leave.
"""

from __future__ import annotations

import socket
from collections.abc import Generator
from contextlib import contextmanager
from threading import Event, Thread
from typing import Any, Final

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from http_applying import open_client

SOME_ADDRESS: Final = "http://vendor.invalid"
SOME_SECONDS: Final = 7.0
DONT_CARE_SECONDS: Final = 10.0

# How long a case waits for the server before it is taken to hang. No case comes near it.
_LONG_PAST_ANY_ANSWER_SECONDS: Final = 30.0

_AN_ANSWER: Final = b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"
_THE_END_OF_A_REQUEST: Final = b"\r\n\r\n"


@pytest.mark.unit
def test_requests_one_after_another_share_a_connection() -> None:
    with _a_server() as server, open_client(timeout=DONT_CARE_SECONDS) as client:
        Scenario() \
            .given(client) \
            .when(lambda: [client.get(server.address).status_code for _ in range(3)]) \
            .then(all_of(the_answer_was([200, 200, 200]), _the_connections_were(server, 1)))


@pytest.mark.unit
def test_a_connection_its_server_closed_is_not_asked_on_again() -> None:
    # Servers close a connection nobody has used for a while. The next request is a
    # request like any other, and is not failed over it.
    with (_a_server(closes_once_it_answered=True) as server,
          open_client(timeout=DONT_CARE_SECONDS) as client):
        Scenario() \
            .given(client.get(server.address)) \
            .given(server.closed.wait(_LONG_PAST_ANY_ANSWER_SECONDS)) \
            .when(lambda: client.get(server.address).status_code) \
            .then(all_of(the_answer_was(200), _the_connections_were(server, 2)))


@pytest.mark.unit
@pytest.mark.parametrize("sets_it_on", [
    pytest.param("/an-answer", id="an-answer"),
    pytest.param("/a-redirect", id="a-redirect")
])
def test_a_cookie_an_answer_sets_is_never_sent(sets_it_on: str) -> None:
    # A client a request never sent one, and one two requests share would tie them
    # together at the vendor.
    asked: list[httpx2.Request] = []
    client = open_client(timeout=DONT_CARE_SECONDS, transport=_a_vendor_setting_a_cookie(asked))

    Scenario() \
        .given(client.get(f"{SOME_ADDRESS}{sets_it_on}", follow_redirects=True)) \
        .when(lambda: client.get(f"{SOME_ADDRESS}/next")) \
        .then(lambda dont_care: _no_request_bore(asked, "cookie"))


@pytest.mark.unit
@pytest.mark.parametrize(("named", "expected"), [
    pytest.param({}, DONT_CARE_SECONDS, id="none-named"),
    pytest.param({"timeout": SOME_SECONDS}, SOME_SECONDS, id="one-of-its-own")
])
def test_a_request_is_bounded_by_its_own_time_or_by_the_client_s(
    named: dict[str, Any], expected: float
) -> None:
    client = open_client(timeout=DONT_CARE_SECONDS, transport=httpx2.MockTransport(
        lambda request: httpx2.Response(200, json=request.extensions["timeout"])
    ))

    Scenario() \
        .given(client) \
        .when(lambda: client.get(SOME_ADDRESS, **named).json()) \
        .then(the_answer_was(dict.fromkeys(("connect", "read", "write", "pool"), expected)))


@pytest.mark.unit
def test_every_request_carries_what_the_client_was_opened_with() -> None:
    some_header, some_value = "x-some-header", "some-value"
    client = open_client(
        timeout=DONT_CARE_SECONDS,
        base_url=f"{SOME_ADDRESS}/api",
        headers={some_header: some_value},
        transport=httpx2.MockTransport(lambda request: httpx2.Response(
            200, json=[str(request.url), request.headers[some_header]]
        ))
    )

    Scenario() \
        .given(client) \
        .when(lambda: client.get("/things").json()) \
        .then(the_answer_was([f"{SOME_ADDRESS}/api/things", some_value]))


class _Server:
    """An HTTP server on loopback, counting its connections. It keeps each open until its
    client goes or, where `closes_once_it_answered`, closes it after one answer without
    saying so, as a server does with one left idle, and then sets `closed`."""

    def __init__(self, listening: socket.socket, *, closes_once_it_answered: bool) -> None:
        self.address = f"http://127.0.0.1:{listening.getsockname()[1]}"
        self.connections = 0
        self.closed = Event()
        self._listening = listening
        self._closes_once_it_answered = closes_once_it_answered

    def serve(self) -> None:
        while True:
            try:
                connection, _ = self._listening.accept()
            except OSError:
                return

            self.connections += 1
            Thread(target=self._answer_on, args=(connection,), daemon=True).start()

    def _answer_on(self, connection: socket.socket) -> None:
        with connection:
            while _a_request_arrived_on(connection):
                connection.sendall(_AN_ANSWER)

                if self._closes_once_it_answered:
                    break

        self.closed.set()


def _a_request_arrived_on(connection: socket.socket) -> bool:
    read = b""

    while not read.endswith(_THE_END_OF_A_REQUEST):
        try:
            more = connection.recv(65536)
        except OSError:
            return False

        if not more:
            return False

        read += more

    return True


@contextmanager
def _a_server(*, closes_once_it_answered: bool = False) -> Generator[_Server]:
    with socket.create_server(("127.0.0.1", 0)) as listening:
        server = _Server(listening, closes_once_it_answered=closes_once_it_answered)
        Thread(target=server.serve, daemon=True).start()

        yield server


def _a_vendor_setting_a_cookie(asked: list[httpx2.Request]) -> httpx2.MockTransport:
    """A vendor that sets a cookie with every answer, redirects `/a-redirect`, and keeps
    in `asked` what it was asked."""
    sets_one = {"Set-Cookie": "some-session=1; Path=/"}

    def answer(request: httpx2.Request) -> httpx2.Response:
        asked.append(request)

        if request.url.path == "/a-redirect":
            return httpx2.Response(302, headers={**sets_one, "Location": "/landed"})

        return httpx2.Response(200, headers=sets_one)

    return httpx2.MockTransport(answer)


def _the_connections_were(server: _Server, expected: int) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if server.connections != expected:
            raise AssertionError(
                f"Expected [{expected}] connections, got [{server.connections}]."
            )

        return True

    return assertion


def _no_request_bore(asked: list[httpx2.Request], header: str) -> bool:
    bore = [str(request.url) for request in asked if header in request.headers]

    if bore:
        raise AssertionError(f"Expected no request with [{header}], got one on {bore}.")

    return True
