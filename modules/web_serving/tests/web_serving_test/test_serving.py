"""How much of a delivery is read.

A signature is over the whole of a body, so what anybody sends is read before it is
known to be theirs - and how much of it is all that stands between whoever finds the
address and the memory of the process. What a sender says of its body's length is its
own word, so what is asked here is a body that never says.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from http import HTTPStatus

import pytest
from argus_testkit import Assertion, Scenario, all_of, attempting, the_answer_was
from fastapi import HTTPException, Request
from starlette.types import Message
from web_serving.serving import LONGEST_DELIVERY, body_of

A_CHUNK = b"x" * 1024 * 1024
CHUNKS_IN_THE_LONGEST = LONGEST_DELIVERY // len(A_CHUNK)


class _ABodySentInChunks:
    """A request's body, arriving a chunk at a time with no length said ahead of it, and
    how many chunks were waited for."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._left = list(chunks)
        self.waited_for = 0

    async def receive(self) -> Message:
        self.waited_for += 1
        chunk = self._left.pop(0)

        return {"type": "http.request", "body": chunk, "more_body": bool(self._left)}


@pytest.mark.unit
def test_a_body_that_never_says_its_length_is_given_up_once_it_is_too_long() -> None:
    # Ten times what is read: given up at the first chunk past the cap, with the rest
    # never waited for.
    an_endless_body = _ABodySentInChunks([A_CHUNK] * CHUNKS_IN_THE_LONGEST * 10)

    Scenario() \
        .when(attempting(_read(an_endless_body))) \
        .then(all_of(
            _it_was_refused_as_too_large(),
            _chunks_were_waited_for(an_endless_body, CHUNKS_IN_THE_LONGEST + 1)
        ))


@pytest.mark.unit
def test_the_longest_delivery_there_is_is_read_whole() -> None:
    the_chunks = [A_CHUNK] * CHUNKS_IN_THE_LONGEST

    Scenario() \
        .given(a_body := _ABodySentInChunks(the_chunks)) \
        .when(lambda: len(_read(a_body)())) \
        .then(the_answer_was(LONGEST_DELIVERY))


@pytest.mark.unit
def test_a_body_is_read_as_it_arrived() -> None:
    # The signature is over these bytes, in this order.
    Scenario() \
        .given(a_body := _ABodySentInChunks([b"some ", b"", b"body"])) \
        .when(_read(a_body)) \
        .then(the_answer_was(b"some body"))


def _read(body: _ABodySentInChunks) -> Callable[[], bytes]:
    a_request = Request({"type": "http", "method": "POST", "headers": []}, body.receive)

    return lambda: asyncio.run(body_of(a_request))


def _it_was_refused_as_too_large() -> Assertion[Exception | None]:
    def assertion(refusal: Exception | None) -> bool:
        status = refusal.status_code if isinstance(refusal, HTTPException) else None

        if status != HTTPStatus.CONTENT_TOO_LARGE:
            raise AssertionError(
                f"Expected the body to be refused with "
                f"[{HTTPStatus.CONTENT_TOO_LARGE.value}], got [{refusal!r}]."
            )

        return True

    return assertion


def _chunks_were_waited_for(body: _ABodySentInChunks,
                            expected: int) -> Assertion[Exception | None]:
    def assertion(_refusal: Exception | None) -> bool:
        if body.waited_for != expected:
            raise AssertionError(
                f"Expected [{expected}] chunks to be waited for, got [{body.waited_for}]."
            )

        return True

    return assertion
