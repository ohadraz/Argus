"""One look at the messages nobody has understood, and one at the questions
nobody has answered, from the intent reader's side.

The intent reader finds its work on the incident record rather than in the event
log: a message is the agent's to understand until the record says what it
meant, and a question its to answer until the record says it was answered, so
the record is what it asks. Each look takes the oldest first.

A message that could not be understood - the model unreachable, the database
gone - stops the look where it is. The next look finds it again, because a
person's words skipped are words Argus never took in, and the messages behind
it wait rather than being understood out of order: one understood out of order
can be offered after a later one that changed it. A question that could not be
answered is passed over instead: it stays owed and the next look tries it
again, but no answer depends on another's, so the questions behind it are not
kept waiting on it.

The two looks run side by side, each on a thread of its own, and the first to
stop takes the process down with it - a process understanding and no longer
answering would leave questions unanswered and say nothing of it.

The record is stood in for: it is `incident_record`' and tested there.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import NoReturn

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    one_record_was_logged,
)
from core import new_id
from core.models import ThreadMessage, a_chat_message
from message_intent.watching import answer_once, side_by_side, watch_once

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

SOME_INCIDENT = new_id()
SOME_TIME = datetime(2026, 10, 11, 1, 0, tzinfo=UTC)


@pytest.fixture
def released() -> Iterator[threading.Event]:
    """What lets a loop that never stops of its own accord stop once the test
    is done, so no thread outlives the test that started it."""
    release = threading.Event()

    yield release

    release.set()


@pytest.mark.unit
def test_each_message_nobody_has_understood_is_understood_in_the_order_found() -> None:
    first, second = _a_person_writing("first"), _a_person_writing("second")
    understood: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: watch_once(_found(first, second), understood.append)) \
        .then(_these_were_done(understood, [first, second]))


@pytest.mark.unit
def test_a_message_that_could_not_be_understood_stops_the_look_in_front_of_it(
        caplog: pytest.LogCaptureFixture) -> None:
    first, second = _a_person_writing("first"), _a_person_writing("second")
    tried: list[ThreadMessage] = []

    def understanding_fails(written: ThreadMessage) -> None:
        tried.append(written)
        raise ConnectionError("the model could not be reached")

    Scenario() \
        .when(lambda: watch_once(_found(first, second), understanding_fails)) \
        .then(all_of(
            _these_were_done(tried, [first]),
            one_record_was_logged(caplog, "message_intent.watching", logging.WARNING,
                                  "message not understood", failure=ConnectionError)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("waiting", "understood"), [(0, 0), (3, 3)])
def test_a_look_says_how_many_messages_it_understood(waiting: int, understood: int) -> None:
    # What the process waits on: a look that found nothing waits before the
    # next, and one that found something looks again at once.
    some_messages = [_a_person_writing(f"message {n}") for n in range(waiting)]

    Scenario() \
        .when(lambda: watch_once(_found(*some_messages), lambda _: None)) \
        .then(_it_answers(understood))


@pytest.mark.unit
def test_a_message_that_could_not_be_understood_is_not_counted() -> None:
    # A look whose only message failed found nothing it could do, and waits
    # before trying it again rather than spinning on it.
    def understanding_fails(_written: ThreadMessage) -> None:
        raise ConnectionError("the model could not be reached")

    Scenario() \
        .when(lambda: watch_once(_found(_a_person_writing("first")), understanding_fails)) \
        .then(_it_answers(0))


@pytest.mark.unit
def test_a_look_asks_for_no_more_than_a_batch() -> None:
    # A few looks to catch up after a restart, never an hour of messages in
    # memory at once.
    asked_for: list[int] = []
    some_batch = 7

    Scenario() \
        .when(lambda: watch_once(_asking_into(asked_for), lambda _: None, batch=some_batch)) \
        .then(_it_asked_for(asked_for, [some_batch]))


@pytest.mark.unit
def test_each_question_awaiting_its_answer_is_answered_in_the_order_found() -> None:
    first, second = _a_person_writing("first?"), _a_person_writing("second?")
    answered: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: answer_once(_found(first, second), answered.append)) \
        .then(_these_were_done(answered, [first, second]))


@pytest.mark.unit
def test_a_question_that_could_not_be_answered_is_said_and_the_ones_behind_it_answered(
        caplog: pytest.LogCaptureFixture) -> None:
    # It stays owed, and the next look tries it again; the questions behind it
    # depend on nothing it says, so they are not kept waiting on it.
    first, second = _a_person_writing("first?"), _a_person_writing("second?")
    tried: list[ThreadMessage] = []

    def the_first_fails(question: ThreadMessage) -> None:
        tried.append(question)

        if question is first:
            raise ConnectionError("the model could not be reached")

    Scenario() \
        .when(lambda: answer_once(_found(first, second), the_first_fails)) \
        .then(all_of(
            _these_were_done(tried, [first, second]),
            one_record_was_logged(caplog, "message_intent.watching", logging.WARNING,
                                  "question not answered yet", failure=ConnectionError)
        ))


@pytest.mark.unit
def test_an_answering_look_says_how_many_it_answered_and_counts_none_that_failed() -> None:
    # What the process waits on, as for understanding: a look that only failed
    # waits before trying again rather than spinning on it.
    some_answered, some_failing = _a_person_writing("answered?"), _a_person_writing("failing?")

    def only_one_is_answered(question: ThreadMessage) -> None:
        if question is some_failing:
            raise ConnectionError("the model could not be reached")

    Scenario() \
        .when(lambda: answer_once(_found(some_failing, some_answered), only_one_is_answered)) \
        .then(_it_answers(1))


@pytest.mark.unit
def test_an_answering_look_asks_for_no_more_than_a_batch() -> None:
    asked_for: list[int] = []
    some_batch = 7

    Scenario() \
        .when(lambda: answer_once(_asking_into(asked_for), lambda _: None, batch=some_batch)) \
        .then(_it_asked_for(asked_for, [some_batch]))


@pytest.mark.unit
def test_side_by_side_raises_what_the_first_to_stop_raised(released: threading.Event) -> None:
    # None of them returns, so one that stops has failed - and the process goes
    # down with it rather than understanding without answering, or the other
    # way about.
    def stops_at_once() -> NoReturn:
        raise ConnectionError("the database could not be reached")

    def goes_on_until_the_test_is_done() -> NoReturn:
        released.wait()

        raise _TheTestIsDone

    Scenario() \
        .when(attempting(lambda: side_by_side(goes_on_until_the_test_is_done, stops_at_once))) \
        .then(an_error_was_raised(ConnectionError))


class _TheTestIsDone(Exception):
    """What a loop raises once its test lets it go - read by nobody, since the
    test has its answer by then."""


def _a_person_writing(words: str) -> ThreadMessage:
    return ThreadMessage(incident_id=SOME_INCIDENT,
                         message=a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", words),
                         person_id="U-some-person",
                         text=words,
                         written_at=SOME_TIME)


def _found(*messages: ThreadMessage) -> Callable[[int], list[ThreadMessage]]:
    """The record, holding `messages` for a look to find, oldest first."""
    def found(limit: int) -> list[ThreadMessage]:
        return list(messages)[:limit]

    return found


def _asking_into(asked_for: list[int]) -> Callable[[int], list[ThreadMessage]]:
    """The record, holding nothing, and keeping how many a look asked for."""
    def found(limit: int) -> list[ThreadMessage]:
        asked_for.append(limit)
        return []

    return found


def _these_were_done(done: list[ThreadMessage],
                     expected: list[ThreadMessage]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if done != expected:
            raise AssertionError(
                f"Expected {[w.text for w in expected]} taken in that order, "
                f"took {[w.text for w in done]}."
            )

        return True

    return assertion


def _it_answers(expected: int) -> Assertion[int]:
    def assertion(looked_at: int) -> bool:
        if looked_at != expected:
            raise AssertionError(f"Expected {expected} messages done, got {looked_at}.")

        return True

    return assertion


def _it_asked_for(asked_for: list[int], expected: list[int]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if asked_for != expected:
            raise AssertionError(f"Expected the look to ask for {expected}, got {asked_for}.")

        return True

    return assertion
