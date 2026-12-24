"""One look at the messages nobody has understood, and one at the questions
nobody has answered, from the intent reader's side.

The intent reader finds its work on the incident record rather than in the event
log: a message is the agent's to understand until the record says what it
meant, and a question its to answer until the record says it was answered, so
the record is what it asks - for what is due at the moment it looks, oldest
first. The two looks differ only in what they ask for and do, so each case here
is asked of both.

Each is put off before it is done - marked as not due for a while - so that
where nothing can be written no model is asked: a model asked first is asked
again by every look for as long as writes are refused. One no longer owed what
the look found it for is left alone, and one with enough failures already
counted against it is given up on without being done again.

A message that could not be understood, or a question that could not be
answered, is said, kept as failed - counted where the failure is held against
it, which a question's is not where a newer Argus wrote what it met - to be
tried again a while later, and the look goes on to the next: one message failing
never stops the reader at every other, and the record holds back what must wait
behind it. One that has failed for long enough is given up
on (`message_intent.retrying` says when). What cannot be written - that a
message is put off, that it failed, that it is given up on - is raised, and ends
the look: nothing here can mend it, and what was put off waits its time.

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
    PutOff,
    answer_once,
    look_forever,
    side_by_side,
    status_from,
    watch_once,
)
from postgres import StoreError, StoreUnavailable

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

# What a message put off is said to have counted against it, where nothing has
# failed.
NONE_COUNTED = 0

# One look taken, beside the pauses in what a loop did.
LOOKED = "looked"

# Where the reader's loops say what they met.
THE_READER = "message_intent.watching"


class _Look(Protocol):
    """`watch_once` or `answer_once`: the same look over different work."""

    def __call__(self,
                 found: Callable[[datetime, int], list[ThreadMessage]],
                 put_off: PutOff,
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
        .when(lambda: look(_found(first, second), _nothing_counted, done.append,
                           _kept_into([], FAILED_ONCE), _dont_care_give_up,
                           now=_at_some_now)) \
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
        .when(lambda: look(_found(first, second), _nothing_counted, the_first_fails,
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
        .when(lambda: look(_found(written), _nothing_counted, fails, _kept_into(kept, FAILED_ONCE),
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
        .when(lambda: look(_found(written), _nothing_counted, meets_a_newer_row,
                           _kept_into(kept, FAILED_ONCE), _dont_care_give_up,
                           now=_at_some_now)) \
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
        .when(lambda: look(_found(written), _nothing_counted, _failing, _kept_into([], so_far),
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
        .when(lambda: look(_found(_a_person_writing("some words")), _nothing_counted, _failing,
                           _kept_into([], so_far), given_up_on.append, now=_at_some_now)) \
        .then(all_of(
            _it_answers(0),
            _these_were_done(given_up_on, [])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_failure_that_could_not_be_kept_is_raised_and_nothing_is_given_up_on(
        look: _Look, dont_care_failing: str) -> None:
    # What to do about it is the loop's: a database out of reach is slept off,
    # and anything else is a fault somebody has to see.
    given_up_on: list[ThreadMessage] = []

    Scenario() \
        .when(attempting(lambda: look(_found(_a_person_writing("some words")),
                                      _nothing_counted, _failing,
                                      _keeping_fails, given_up_on.append,
                                      now=_at_some_now))) \
        .then(all_of(
            an_error_was_raised(StoreError),
            _these_were_done(given_up_on, [])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_message_that_could_not_be_given_up_on_is_raised(look: _Look,
                                                           dont_care_failing: str) -> None:
    # Still owed, and put off: the look that finds it due again gives up on it
    # before anything else.
    Scenario() \
        .when(attempting(lambda: look(_found(_a_person_writing("some words")),
                                      _nothing_counted, _failing,
                                      _kept_into([], FailedSoFar(counted=MOST_COUNTED_FAILURES,
                                                                 since=SOME_NOW)),
                                      _the_store_refuses, now=_at_some_now))) \
        .then(an_error_was_raised(StoreError))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_message_is_put_off_for_a_while_before_it_is_done(look: _Look,
                                                            dont_care_failing: str) -> None:
    written = _a_person_writing("some words")
    happened: list[object] = []

    def put_off(message: Reference, until: datetime) -> int | None:
        happened.append((message, until))

        return NONE_COUNTED

    Scenario() \
        .when(lambda: look(_found(written), put_off, happened.append,
                           _kept_into([], FAILED_ONCE), _dont_care_give_up,
                           now=_at_some_now)) \
        .then(_this_happened(happened, [(written.message, tried_again_at(SOME_NOW)), written]))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_message_that_cannot_be_put_off_is_not_done_and_the_refusal_is_raised(
        look: _Look, dont_care_failing: str) -> None:
    # What it is owed is a model's answer, paid for and then lost: where this
    # write is refused, the one that keeps the answer would be too.
    done: list[ThreadMessage] = []

    def refused(message: Reference, until: datetime) -> int | None:
        raise StoreError("the write was refused", sqlstate=None)

    Scenario() \
        .when(attempting(lambda: look(_found(_a_person_writing("some words")), refused,
                                      done.append, _kept_into([], FAILED_ONCE),
                                      _dont_care_give_up, now=_at_some_now))) \
        .then(all_of(
            an_error_was_raised(StoreError),
            _these_were_done(done, [])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_message_already_counted_out_is_given_up_on_without_being_done_again(
        look: _Look, dont_care_failing: str, caplog: pytest.LogCaptureFixture) -> None:
    # Giving up on it was refused after its last failure. Done again first, it
    # would be paid for on every try for as long as giving up is refused.
    written = _a_person_writing("some words")
    done: list[ThreadMessage] = []
    given_up_on: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: look(_found(written), _put_off_with(MOST_COUNTED_FAILURES), done.append,
                           _kept_into([], FAILED_ONCE), given_up_on.append,
                           now=_at_some_now)) \
        .then(all_of(
            _it_answers(1),
            _these_were_done(done, []),
            _these_were_done(given_up_on, [written]),
            one_record_was_logged(caplog, THE_READER, logging.WARNING, "given up",
                                  values={"failures": MOST_COUNTED_FAILURES})
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_message_one_failure_short_of_counted_out_is_done(look: _Look,
                                                            dont_care_failing: str) -> None:
    written = _a_person_writing("some words")
    done: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: look(_found(written), _put_off_with(MOST_COUNTED_FAILURES - 1),
                           done.append, _kept_into([], FAILED_ONCE), _dont_care_give_up,
                           now=_at_some_now)) \
        .then(_these_were_done(done, [written]))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_message_no_longer_owed_anything_as_it_is_put_off_is_left_alone(
        look: _Look, dont_care_failing: str) -> None:
    # Understood, or answered, by somebody else since the look found it.
    done: list[ThreadMessage] = []
    given_up_on: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: look(_found(_a_person_writing("some words")), _put_off_with(None),
                           done.append, _kept_into([], FAILED_ONCE), given_up_on.append,
                           now=_at_some_now)) \
        .then(all_of(
            _it_answers(0),
            _these_were_done(done, []),
            _these_were_done(given_up_on, [])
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
        .when(lambda: look(_found(*some_messages), _nothing_counted, lambda _: None,
                           _kept_into([], FAILED_ONCE), _dont_care_give_up,
                           now=_at_some_now)) \
        .then(_it_answers(done))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "dont_care_failing"), EACH_LOOK)
def test_a_message_that_failed_is_not_counted(look: _Look, dont_care_failing: str) -> None:
    # A look whose only message failed found nothing it could do, and waits
    # before trying again rather than spinning on it.
    given_up_on: list[ThreadMessage] = []

    Scenario() \
        .when(lambda: look(_found(_a_person_writing("first")), _nothing_counted, _failing,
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
        .when(lambda: look(_asking_into(asked_for), _nothing_counted, lambda _: None,
                           _kept_into([], FAILED_ONCE), _dont_care_give_up,
                           now=_at_some_now, batch=some_batch)) \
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
    """The record, refusing the write as a failure is kept."""
    raise StoreError("the write was refused", sqlstate=None)


def _the_store_refuses(_written: ThreadMessage) -> None:
    """The record, refusing the write as a message is given up on."""
    raise StoreError("the write was refused", sqlstate=None)


def _nothing_counted(_message: Reference, _until: datetime) -> int | None:
    """The record, putting off a message nothing has failed at."""
    return NONE_COUNTED


def _put_off_with(counted: int | None) -> PutOff:
    """The record, putting off whatever it is asked to and saying so many
    failures are `counted` against it - or `None`, that nothing is owed it."""
    def put_off(_message: Reference, _until: datetime) -> int | None:
        return counted

    return put_off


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


def _this_happened(happened: list[object], expected: list[object]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if happened != expected:
            raise AssertionError(f"Expected {expected} in that order, got {happened}.")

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
