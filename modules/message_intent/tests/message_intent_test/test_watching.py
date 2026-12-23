"""One look at the messages nobody has understood, and one at the questions
nobody has answered, from the intent reader's side.

The intent reader finds its work on the incident record rather than in the event
log: a message is the agent's to understand until the record says what it
meant, and a question its to answer until the record says it was answered, so
the record is what it asks - for what is due at the moment it looks, oldest
first. The two looks differ only in what they ask for and do, so each case here
is asked of both.

A message that could not be understood, or a question that could not be
answered, is said, kept as failed - counted where the failure is held against
it, which a question's is not where a newer Argus wrote what it met - to be
tried again a while later, and the look goes on to the next: one message failing
never stops the reader at every other, and the record holds back what must wait
behind it. One that has failed for long enough is given up
on (`message_intent.retrying` says when). A failure that cannot itself be kept
- the database gone - is said, and the record is left as it was for the next
look to find again.

Each look is taken for as long as the process lives: again at once after one
that did anything, and after a pause after one that did nothing - or one the
database failed, which is said.

The two looks run side by side, each on a thread of its own, and the first to
stop takes the process down with it - a process understanding and no longer
answering would leave questions unanswered and say nothing of it.

The record is stood in for: it is `incident_record`'s and tested there.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import NoReturn, Protocol
from unittest.mock import Mock, create_autospec

import pytest
from agent_runtime import ModelUnavailable, RequestRejected
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    a_sleep_that_ends_the_loop,
    all_of,
    an_error_was_raised,
    attempting,
    dont_care_sleep,
    one_record_was_logged,
    the_answer_was,
    these_were_collected,
)
from conversation_contract import FailedSoFar, ThreadMessage
from core import new_id
from core.models import IncidentStatus, Reference, a_chat_message
from core.stored import NewerShape
from incident_record import IncidentReads, IncidentStanding
from message_intent.retrying import LONGEST_TRIED, MOST_COUNTED_FAILURES, tried_again_at
from message_intent.watching import (
    KeepFailure,
    answer_once,
    look_forever,
    side_by_side,
    status_from,
    watch_once,
)
from postgres import StoreUnavailable

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

SOME_INCIDENT = new_id()
SOME_TIME = datetime(2026, 10, 11, 1, 0, tzinfo=UTC)
# The moment a look is taken at, on the stack's clock.
SOME_NOW = datetime(2026, 10, 11, 2, 0, tzinfo=UTC)
# How a message that has failed once, and is nowhere near given up, has
# failed so far.
FAILED_ONCE = FailedSoFar(counted=1, since=SOME_NOW)

# One look taken, beside the pauses in what a loop did.
LOOKED = "looked"

# Where the reader's loops say what they met.
THE_READER = "message_intent.watching"


class _Look(Protocol):
    """`watch_once` or `answer_once`: the same look over different work."""

    def __call__(self,
                 found: Callable[[datetime, int], list[ThreadMessage]],
                 do: Callable[[ThreadMessage], None],
                 keep_failure: KeepFailure,
                 give_up: Callable[[ThreadMessage], None],
                 /,
                 *,
                 now: Callable[[], datetime] = ...,
                 batch: int = ...) -> int: ...


# Each look, and what it says when what it does fails.
EACH_LOOK = [
    pytest.param(watch_once, "message not understood", id="understanding"),
    pytest.param(answer_once, "question not answered yet", id="answering")
]


@dataclass(frozen=True)
class _Kept:
    """One failure a look kept, as the record was asked to keep it."""

    message: Reference
    counted: bool
    now: datetime
    retry_at: datetime


@pytest.fixture
def released() -> Iterator[threading.Event]:
    """What lets a loop that never stops of its own accord stop once the test
    is done, so no thread outlives the test that started it."""
    release = threading.Event()

    yield release

    release.set()


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_each_message_found_is_done_in_the_order_found(look: _Look,
                                                       dont_care_failing: str) -> None:
    first, second = _a_person_writing("first"), _a_person_writing("second")
    done: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: look(_found(first, second), done.append, _kept_into([], FAILED_ONCE),
                           _dont_care_give_up, now=_at_some_now)) \
        .then(_these_were_done(done, [first, second]))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "failing"), EACH_LOOK)
def test_a_message_that_failed_is_said_kept_and_the_look_goes_on_to_the_next(
        look: _Look, failing: str, caplog: pytest.LogCaptureFixture) -> None:
    # The record holds back what must wait behind it - the messages after it in
    # its own incident - so the look need not stop for anybody else's.
    first, second = _a_person_writing("first"), _a_person_writing("second")
    tried: list[ThreadMessage] = []
    kept: list[_Kept] = []
    given_up_on: list[ThreadMessage] = []

    def the_first_fails(written: ThreadMessage) -> None:
        tried.append(written)

        if written is first:
            raise ConnectionError("the database could not be reached")

    Scenario() \
        .when(lambda: look(_found(first, second), the_first_fails,
                           _kept_into(kept, FAILED_ONCE), given_up_on.append,
                           now=_at_some_now)) \
        .then(all_of(
            _these_were_done(tried, [first, second]),
            _these_were_kept(kept, [first.message]),
            _these_were_done(given_up_on, []),
            one_record_was_logged(caplog, "message_intent.watching", logging.WARNING,
                                  failing, failure=ConnectionError)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
@pytest.mark.parametrize(("failure", "counted"), [
    (ModelUnavailable("overloaded"), False),
    (RequestRejected("401 invalid x-api-key"), False),
    (ConnectionError("the database could not be reached"), True)
], ids=["unavailable", "rejected", "anything-else"])
def test_a_failure_is_kept_counted_unless_the_models_and_to_be_tried_again_a_while_later(
        look: _Look, dont_care_failing: str, failure: Exception, *, counted: bool) -> None:
    written = _a_person_writing("some words")
    kept: list[_Kept] = []
    given_up_on: list[ThreadMessage] = []

    def fails(_written: ThreadMessage) -> None:
        raise failure

    Scenario() \
        .when(lambda: look(_found(written), fails, _kept_into(kept, FAILED_ONCE),
                           given_up_on.append, now=_at_some_now)) \
        .then(all_of(
            _the_failures_kept_are(kept, [_Kept(message=written.message,
                                                counted=counted,
                                                now=SOME_NOW,
                                                retry_at=tried_again_at(SOME_NOW))]),
            _these_were_done(given_up_on, [])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "counted"), [
    pytest.param(watch_once, True, id="understanding"),
    pytest.param(answer_once, False, id="answering")
])
def test_a_newer_row_is_kept_counted_where_a_message_was_being_understood_alone(
        look: _Look, *, counted: bool) -> None:
    # A question waits for the release that can read the account, at no cost. A
    # message is asked of the model before where its incident stands is read,
    # so one tried for a day would be paid for every thirty seconds of it.
    written = _a_person_writing("some words")
    kept: list[_Kept] = []

    def meets_a_newer_row(_written: ThreadMessage) -> None:
        raise NewerShape("event kind [handed-over], which this reader does not know")

    Scenario() \
        .when(lambda: look(_found(written), meets_a_newer_row, _kept_into(kept, FAILED_ONCE),
                           _dont_care_give_up, now=_at_some_now)) \
        .then(_the_failures_kept_are(kept, [_Kept(message=written.message,
                                                  counted=counted,
                                                  now=SOME_NOW,
                                                  retry_at=tried_again_at(SOME_NOW))]))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
@pytest.mark.parametrize("so_far", [
    FailedSoFar(counted=MOST_COUNTED_FAILURES, since=SOME_NOW),
    FailedSoFar(counted=0, since=SOME_NOW - LONGEST_TRIED)
], ids=["counted-enough", "failing-a-day"])
def test_a_message_that_has_failed_for_long_enough_is_given_up_on_and_done_with(
        look: _Look, dont_care_failing: str, so_far: FailedSoFar,
        caplog: pytest.LogCaptureFixture) -> None:
    # Done with: a look that only gave up has still changed the record, and
    # looks again at once rather than waiting.
    written = _a_person_writing("some words")
    given_up_on: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: look(_found(written), _failing, _kept_into([], so_far),
                           given_up_on.append, now=_at_some_now)) \
        .then(all_of(
            _it_answers(1),
            _these_were_done(given_up_on, [written]),
            one_record_was_logged(caplog, "message_intent.watching", logging.WARNING,
                                  "given up", values={"failures": so_far.counted})
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
@pytest.mark.parametrize("so_far", [
    FailedSoFar(counted=MOST_COUNTED_FAILURES - 1, since=SOME_NOW),
    None
], ids=["not-long-enough", "no-longer-owed"])
def test_a_message_is_not_given_up_on_short_of_long_enough_or_once_no_longer_owed(
        look: _Look, dont_care_failing: str, so_far: FailedSoFar | None) -> None:
    # No longer owed: understood, or answered, by somebody else meanwhile, so
    # there is nothing left to give up on.
    given_up_on: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: look(_found(_a_person_writing("some words")), _failing,
                           _kept_into([], so_far), given_up_on.append, now=_at_some_now)) \
        .then(all_of(
            _it_answers(0),
            _these_were_done(given_up_on, [])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_failure_that_could_not_be_kept_is_said_and_nothing_is_given_up_on(
        look: _Look, dont_care_failing: str, caplog: pytest.LogCaptureFixture) -> None:
    # The database gone, most likely: the record is as it was, and the next
    # look finds the message again.
    given_up_on: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: look(_found(_a_person_writing("some words")), _failing,
                           _keeping_fails, given_up_on.append, now=_at_some_now)) \
        .then(all_of(
            _it_answers(0),
            _these_were_done(given_up_on, []),
            one_record_was_logged(caplog, "message_intent.watching", logging.WARNING,
                                  "failure not kept", failure=ConnectionError)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_message_that_could_not_be_given_up_on_is_said_and_not_done_with(
        look: _Look, dont_care_failing: str, caplog: pytest.LogCaptureFixture) -> None:
    # Still owed, and still failed for long enough: the next look that finds it
    # due gives up on it again.
    def giving_up_fails(_written: ThreadMessage) -> None:
        raise ConnectionError("the database could not be reached")

    Scenario() \
        .when(lambda: look(_found(_a_person_writing("some words")), _failing,
                           _kept_into([], FailedSoFar(counted=MOST_COUNTED_FAILURES,
                                                      since=SOME_NOW)),
                           giving_up_fails, now=_at_some_now)) \
        .then(all_of(
            _it_answers(0),
            one_record_was_logged(caplog, "message_intent.watching", logging.WARNING,
                                  "failure not kept", failure=ConnectionError)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
@pytest.mark.parametrize(("waiting", "done"), [(0, 0), (3, 3)])
def test_a_look_says_how_many_it_did(look: _Look, dont_care_failing: str,
                                     waiting: int, done: int) -> None:
    # What the process waits on: a look that found nothing waits before the
    # next, and one that found something looks again at once.
    some_messages = [_a_person_writing(f"message {n}") for n in range(waiting)]

    Scenario() \
        .when(lambda: look(_found(*some_messages), lambda _: None, _kept_into([], FAILED_ONCE),
                           _dont_care_give_up, now=_at_some_now)) \
        .then(_it_answers(done))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_message_that_failed_is_not_counted(look: _Look, dont_care_failing: str) -> None:
    # A look whose only message failed found nothing it could do, and waits
    # before trying again rather than spinning on it.
    given_up_on: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: look(_found(_a_person_writing("first")), _failing,
                           _kept_into([], FAILED_ONCE), given_up_on.append, now=_at_some_now)) \
        .then(all_of(
            _it_answers(0),
            _these_were_done(given_up_on, [])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_look_asks_for_what_is_due_when_it_looks_and_no_more_than_a_batch(
        look: _Look, dont_care_failing: str) -> None:
    # A few looks to catch up after a restart, never an hour of messages in
    # memory at once.
    asked_for: list[tuple[datetime, int]] = []
    some_batch = 7

    Scenario() \
        .when(lambda: look(_asking_into(asked_for), lambda _: None, _kept_into([], FAILED_ONCE),
                           _dont_care_give_up, now=_at_some_now, batch=some_batch)) \
        .then(_it_asked_for(asked_for, [(SOME_NOW, some_batch)]))


@pytest.mark.unit
def test_the_loop_looks_again_at_once_after_doing_something_and_pauses_after_nothing() -> None:
    # A pause after every look would add itself to each batch of a backlog, and
    # no pause at all would ask the database without end while nobody writes.
    some_pause = 2.5
    happened = Kept[str | float]()

    Scenario() \
        .when(attempting(lambda: look_forever(_looks_doing([3, 0], happened), some_pause,
                                              sleep=a_sleep_that_ends_the_loop(happened.take)))) \
        .then(these_were_collected(happened, [LOOKED, LOOKED, some_pause]))


@pytest.mark.unit
def test_a_look_the_database_failed_is_slept_off() -> None:
    # A database that failed a look - a deadlock with whoever was emptying the
    # tables, a restart under the reader - has usually stopped failing by the
    # next. A reader that died of it would leave every message after it
    # ununderstood until something restarted it, and in the e2e stack nothing
    # does.
    some_pause = 2.5
    happened = Kept[str | float]()

    Scenario() \
        .when(attempting(lambda: look_forever(_a_look_the_database_failed, some_pause,
                                              sleep=a_sleep_that_ends_the_loop(happened.take)))) \
        .then(these_were_collected(happened, [some_pause]))


@pytest.mark.unit
def test_a_look_the_database_failed_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A warning rather than an error: nobody has to act. What the look did not
    # do is still on the record for the next.
    dont_care_pause = 2.5

    Scenario() \
        .when(attempting(lambda: look_forever(_a_look_the_database_failed, dont_care_pause,
                                              sleep=a_sleep_that_ends_the_loop(dont_care_sleep)))) \
        .then(one_record_was_logged(caplog, THE_READER, logging.WARNING, "looking failed",
                                    failure=StoreUnavailable))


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


@pytest.mark.unit
@pytest.mark.parametrize(("standing", "expected"), [
    (IncidentStanding(id=SOME_INCIDENT, status=IncidentStatus.INVESTIGATING,
                      created_at=SOME_TIME, ended_at=None), IncidentStatus.INVESTIGATING),
    (None, None)
], ids=["its-alert-cannot-be-read", "no-such-incident"])
def test_where_an_incident_stands_is_asked_without_reading_its_alert(
        standing: IncidentStanding | None, expected: IncidentStatus | None) -> None:
    # Read with its alert, a question about an incident whose alert cannot be
    # read was never answered, nor ever given up on: giving up asks this too.
    reads = create_autospec(IncidentReads, instance=True)
    reads.incident.side_effect = ValueError("the alert cannot be read")
    reads.standing.return_value = standing

    Scenario() \
        .given(reads) \
        .when(lambda: status_from(reads)(SOME_INCIDENT)) \
        .then(all_of(
            the_answer_was(expected),
            _it_was_asked_about(reads, SOME_INCIDENT)
        ))


class _TheTestIsDone(Exception):
    """What a loop raises once its test lets it go - read by nobody, since the
    test has its answer by then."""


def _looks_doing(counts: list[int], happened: Kept[str | float]) -> Callable[[], int]:
    """Looks that did each of `counts` in turn, and fail once there are no more,
    so a loop that never pauses ends too."""
    left = iter(counts)

    def look() -> int:
        did = next(left)
        happened.take(LOOKED)

        return did

    return look


def _a_look_the_database_failed() -> int:
    raise StoreUnavailable("the database could not be reached", sqlstate=None)


def _a_person_writing(words: str) -> ThreadMessage:
    return ThreadMessage(incident_id=SOME_INCIDENT,
                         message=a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", words),
                         person_id="U-some-person",
                         text=words,
                         written_at=SOME_TIME)


def _it_was_asked_about(reads: Mock, incident_id: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        reads.standing.assert_called_once_with(incident_id)

        return True

    return assertion


def _at_some_now() -> datetime:
    """The stack's clock, stopped at SOME_NOW."""
    return SOME_NOW


def _failing(_written: ThreadMessage) -> None:
    """Doing what a message is owed, failing - not the model's failure."""
    raise ConnectionError("the database could not be reached")


def _dont_care_give_up(_written: ThreadMessage) -> None:
    """Giving up, where nothing in the case fails and so nothing reaches it."""


def _keeping_fails(message: Reference,
                   /,
                   *,
                   counted: bool,
                   now: datetime,
                   retry_at: datetime) -> FailedSoFar | None:
    """The record, out of reach as a failure is kept."""
    raise ConnectionError("the database could not be reached")


def _kept_into(kept: list[_Kept], so_far: FailedSoFar | None) -> KeepFailure:
    """The record, keeping each failure into `kept` and saying `so_far` of
    every one."""
    def keep(message: Reference,
             /,
             *,
             counted: bool,
             now: datetime,
             retry_at: datetime) -> FailedSoFar | None:
        kept.append(_Kept(message=message, counted=counted, now=now, retry_at=retry_at))

        return so_far

    return keep


def _found(*messages: ThreadMessage) -> Callable[[datetime, int], list[ThreadMessage]]:
    """The record, holding `messages` for a look to find, oldest first."""
    def found(_now: datetime, limit: int) -> list[ThreadMessage]:
        return list(messages)[:limit]

    return found


def _asking_into(
        asked_for: list[tuple[datetime, int]]
) -> Callable[[datetime, int], list[ThreadMessage]]:
    """The record, holding nothing, and keeping what a look asked for."""
    def found(now: datetime, limit: int) -> list[ThreadMessage]:
        asked_for.append((now, limit))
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


def _these_were_kept(kept: list[_Kept], expected: list[Reference]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        failed = [each.message for each in kept]

        if failed != expected:
            raise AssertionError(f"Expected failures kept for {expected}, kept {failed}.")

        return True

    return assertion


def _the_failures_kept_are(kept: list[_Kept], expected: list[_Kept]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if kept != expected:
            raise AssertionError(f"Expected the failures kept to be {expected}, got {kept}.")

        return True

    return assertion


def _it_answers(expected: int) -> Assertion[int]:
    def assertion(looked_at: int) -> bool:
        if looked_at != expected:
            raise AssertionError(f"Expected {expected} messages done, got {looked_at}.")

        return True

    return assertion


def _it_asked_for(asked_for: list[tuple[datetime, int]],
                  expected: list[tuple[datetime, int]]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if asked_for != expected:
            raise AssertionError(f"Expected the look to ask for {expected}, got {asked_for}.")

        return True

    return assertion
