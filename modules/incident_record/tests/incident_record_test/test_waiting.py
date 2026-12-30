"""A walk waiting on a person who said the incident was over.

Argus asked them to confirm. Until they answer - or until they have had long
enough to - a step started is work they may be about to make pointless, so the
walk starts none. A step already running is not cut off; the wait is asked
between steps, and this is what is asked.

What is asked of is the incident's record of what people wrote, never the event
log: an account that could hold a walk would be a participant. Which offers
expire, and when, is decided here; that an expiry is kept and told in one
commit is a claim about rows (`component/test_waiting`).

The clock and the sleep are handed in, so every case here runs on a clock that
moves only when the wait sleeps on it, and none of them waits on a real one.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, one_record_was_logged
from conversation_contract import Meaning, Offer, ThreadMessage
from core import new_id
from core.models import IncidentStatus, Reference
from incident_record.ending import EndedByAPerson
from incident_record.waiting import (
    HOW_LONG_A_PERSON_IS_WAITED_FOR,
    WaitForPeople,
    accepts_what_was_asked,
    waiting_for_people,
)

from incident_record_test.framework.assertions import the_walk_is_told_to_ask_again
from incident_record_test.framework.builders import a_message_written
from incident_record_test.framework.clock import AClock

SOME_MOMENT = datetime(2026, 10, 10, 9, 0, tzinfo=UTC)
SOME_MESSAGE = Reference(source="some-chat", kind="chat-message", value="C1/1.000001")
ANOTHER_MESSAGE = Reference(source="some-chat", kind="chat-message", value="C1/1.000002")


@dataclass(frozen=True)
class _OfferExpired:
    """An offer the wait expired, and the incident it was made in."""

    incident_id: str
    message: Reference


@pytest.mark.unit
def test_an_incident_nobody_wrote_about_is_not_waited_on() -> None:
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(_reading([]), a_clock, happened)(new_id())) \
        .then(all_of(_it_did_not_wait(a_clock), _nothing_was_expired(happened),
                     the_walk_is_told_to_ask_again(expected=False)))


@pytest.mark.unit
@pytest.mark.parametrize("meaning", [Meaning.QUESTION, Meaning.INFORMATION, Meaning.OTHER])
def test_a_message_that_asks_for_no_ending_is_not_waited_on(meaning: Meaning) -> None:
    # Nothing was offered, so there is nothing for anybody to answer. A walk
    # that stopped for "thanks" would be a walk any message could stall.
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([_understood(some_incident, SOME_MESSAGE, meaning, at=SOME_MOMENT)]),
            a_clock, happened
        )(some_incident)) \
        .then(all_of(_it_did_not_wait(a_clock), _nothing_was_expired(happened),
                     the_walk_is_told_to_ask_again(expected=False)))


@pytest.mark.unit
def test_a_message_not_yet_classified_is_waited_on_until_it_is() -> None:
    # Stored, and not yet read for what it means. The walk does not get to
    # pass the moment between a message arriving and its offer being made: it
    # waits from the message, not from the button.
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([a_message_written(some_incident, SOME_MESSAGE, at=SOME_MOMENT)],
                     [_understood(some_incident, SOME_MESSAGE, Meaning.QUESTION,
                                  at=SOME_MOMENT)]),
            a_clock, happened
        )(some_incident)) \
        .then(all_of(_it_waited(a_clock), _nothing_was_expired(happened),
                     the_walk_is_told_to_ask_again(expected=True)))


@pytest.mark.unit
@pytest.mark.parametrize("ending", [IncidentStatus.RESOLVED, IncidentStatus.WITHDRAWN])
def test_an_offer_is_waited_on_until_a_person_ends_the_incident(ending: IncidentStatus) -> None:
    # The press is the answer, and it reaches the walk as the incident's
    # ending. So does anybody else's ending meanwhile: an incident somebody
    # withdrew is no longer waiting on a confirmation either.
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([_offered_on(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, happened,
            ended_by_a_person=_ended_after(2, ending)
        )(some_incident)) \
        .then(all_of(_it_waited(a_clock), _nothing_was_expired(happened),
                     the_walk_is_told_to_ask_again(expected=True)))


@pytest.mark.unit
def test_a_request_to_stand_down_is_waited_on_until_the_person_withdraws_the_incident() -> None:
    # A step started while somebody is about to withdraw the incident is a
    # change they will watch Argus put back a minute later.
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([_withdrawal_offered_on(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, happened,
            ended_by_a_person=_ended_after(2, IncidentStatus.WITHDRAWN)
        )(some_incident)) \
        .then(all_of(_it_waited(a_clock), _nothing_was_expired(happened),
                     the_walk_is_told_to_ask_again(expected=True)))


@pytest.mark.unit
def test_a_withdrawal_offer_nobody_pressed_expires_as_a_resolution_offer_does() -> None:
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([_withdrawal_offered_on(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, happened
        )(some_incident)) \
        .then(all_of(
            _these_were_expired(happened, some_incident, [SOME_MESSAGE]),
            _the_clock_reads_no_earlier_than(a_clock,
                                             SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR),
            the_walk_is_told_to_ask_again(expected=True)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("asked_for", "status"), [
    ("withdrawal-offered", IncidentStatus.MITIGATED),
    ("withdrawal-not-offered", IncidentStatus.MITIGATED),
    ("resolution-not-offered", IncidentStatus.DISPROVEN)
])
def test_a_message_asking_for_an_ending_the_incident_no_longer_accepts_is_not_waited_on(
        asked_for: str, status: IncidentStatus) -> None:
    # Code-Fix finished with the incident mitigated, and the walk has its
    # write-up still to do. Nobody can confirm a withdrawal of a mitigated
    # incident, so a wait for the press is five minutes spent on a button that
    # does nothing - offered or not, since an offer the agent declined to make
    # is no more answerable than one it made too early.
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()
    askings = {
        "withdrawal-offered": _withdrawal_offered_on(some_incident, SOME_MESSAGE,
                                                     at=SOME_MOMENT),
        "withdrawal-not-offered": _understood(some_incident, SOME_MESSAGE, Meaning.WITHDRAW,
                                              at=SOME_MOMENT),
        "resolution-not-offered": _understood(some_incident, SOME_MESSAGE, Meaning.RESOLVE,
                                              at=SOME_MOMENT)
    }
    asking = askings[asked_for]

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(_reading([asking]), a_clock, happened,
                              status=status)(some_incident)) \
        .then(all_of(_it_did_not_wait(a_clock), _nothing_was_expired(happened),
                     the_walk_is_told_to_ask_again(expected=False)))


@pytest.mark.unit
def test_a_resolution_offer_on_a_mitigated_incident_is_still_waited_on() -> None:
    # Mitigated still accepts a resolution - a person who finished the job is
    # reporting exactly that - so the offer can still be confirmed, and is
    # waited on, while a withdrawal offer beside it would not be.
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([_offered_on(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, happened, status=IncidentStatus.MITIGATED
        )(some_incident)) \
        .then(all_of(_it_waited(a_clock),
                     _these_were_expired(happened, some_incident, [SOME_MESSAGE])))


@pytest.mark.unit
def test_an_offer_nobody_pressed_expires_once_the_person_has_had_long_enough() -> None:
    # Counted from the message: that is when the person said it, and a slow
    # classification is Argus's delay, not theirs to make up.
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([_offered_on(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, happened
        )(some_incident)) \
        .then(all_of(
            _these_were_expired(happened, some_incident, [SOME_MESSAGE]),
            _the_clock_reads_no_earlier_than(a_clock,
                                             SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR),
            the_walk_is_told_to_ask_again(expected=True)
        ))


@pytest.mark.unit
def test_a_later_message_puts_every_offer_s_expiry_off() -> None:
    # Somebody said it again, or somebody else said it too. The question is
    # being asked afresh, so the walk waits afresh - and the offers expire
    # together, as one decision to carry on.
    # Written while the first offer still stands, so it is the later message
    # and not the clock that decides when both expire.
    the_last_message_at = SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR - timedelta(minutes=1)
    a_clock = AClock(the_last_message_at)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([_offered_on(some_incident, SOME_MESSAGE, at=SOME_MOMENT),
                      _offered_on(some_incident, ANOTHER_MESSAGE, at=the_last_message_at)]),
            a_clock, happened
        )(some_incident)) \
        .then(all_of(
            _these_were_expired(happened, some_incident, [SOME_MESSAGE, ANOTHER_MESSAGE]),
            _the_clock_reads_no_earlier_than(
                a_clock, the_last_message_at + HOW_LONG_A_PERSON_IS_WAITED_FOR)
        ))


@pytest.mark.unit
def test_an_offer_that_already_expired_is_not_waited_on_again() -> None:
    # The walk carried on without it once. Every step after that would stop
    # for it again otherwise, and a walk that carried on would never get far.
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([_an_expired_offer_on(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, happened
        )(some_incident)) \
        .then(all_of(_it_did_not_wait(a_clock), _nothing_was_expired(happened),
                     the_walk_is_told_to_ask_again(expected=False)))


@pytest.mark.unit
def test_a_message_never_classified_in_time_is_carried_on_from_and_expires_nothing() -> None:
    # The intent reader is down. There is no offer to take away, so nothing is
    # said to have expired - but the walk does not wait on it for ever.
    a_clock = AClock(SOME_MOMENT)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([a_message_written(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, happened
        )(some_incident)) \
        .then(all_of(
            _nothing_was_expired(happened),
            _the_clock_reads_no_earlier_than(a_clock,
                                             SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR)
        ))


@pytest.mark.unit
def test_another_message_nobody_has_read_does_not_put_the_wait_off() -> None:
    # The intent reader is down and people go on writing. Nobody has read the
    # second message either, so it says nothing the first did not, and a wait
    # that began again at each would hold the walk for as long as they write.
    the_second_at = SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR - timedelta(minutes=1)
    a_clock = AClock(the_second_at)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([a_message_written(some_incident, SOME_MESSAGE, at=SOME_MOMENT),
                      a_message_written(some_incident, ANOTHER_MESSAGE, at=the_second_at)]),
            a_clock, happened
        )(some_incident)) \
        .then(all_of(
            _nothing_was_expired(happened),
            _the_walk_carried_on_at(a_clock, SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR)
        ))


@pytest.mark.unit
def test_a_later_message_that_asks_puts_the_wait_off_beside_one_nobody_has_read() -> None:
    # Somebody asked for the incident to end after a message nobody has read
    # yet. They are owed their whole five minutes, whatever the other one says.
    the_one_that_asks_at = SOME_MOMENT + HOW_LONG_A_PERSON_IS_WAITED_FOR - timedelta(minutes=1)
    a_clock = AClock(the_one_that_asks_at)
    happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(a_clock) \
        .when(lambda: _a_wait(
            _reading([a_message_written(some_incident, SOME_MESSAGE, at=SOME_MOMENT),
                      _offered_on(some_incident, ANOTHER_MESSAGE, at=the_one_that_asks_at)]),
            a_clock, happened
        )(some_incident)) \
        .then(all_of(
            _these_were_expired(happened, some_incident, [ANOTHER_MESSAGE]),
            _the_walk_carried_on_at(
                a_clock, the_one_that_asks_at + HOW_LONG_A_PERSON_IS_WAITED_FOR)
        ))


@pytest.mark.unit
def test_waiting_on_a_person_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # The longest a walk ever stands still on purpose, so it is said once,
    # as it starts - an operator watching a walk go quiet finds why here.
    a_clock = AClock(SOME_MOMENT)
    dont_care_happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(calling(lambda: caplog.set_level(logging.INFO))) \
        .when(lambda: _a_wait(
            _reading([_offered_on(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, dont_care_happened
        )(some_incident)) \
        .then(one_record_was_logged(caplog, "incident_record.waiting", logging.INFO,
                                    "waiting for a person", values={"messages": 1}))


@pytest.mark.unit
def test_carrying_on_without_an_answer_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    a_clock = AClock(SOME_MOMENT)
    dont_care_happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(calling(lambda: caplog.set_level(logging.INFO))) \
        .when(lambda: _a_wait(
            _reading([_offered_on(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, dont_care_happened
        )(some_incident)) \
        .then(one_record_was_logged(caplog, "incident_record.waiting", logging.INFO,
                                    "offers not confirmed in time", values={"offers": 1}))


@pytest.mark.unit
def test_carrying_on_where_nothing_was_offered_says_nothing_of_offers(
    caplog: pytest.LogCaptureFixture
) -> None:
    # A message nobody understood in time was never offered anything, so there is no
    # offer that went unconfirmed.
    a_clock = AClock(SOME_MOMENT)
    dont_care_happened: list[object] = []
    some_incident = new_id()

    Scenario() \
        .given(calling(lambda: caplog.set_level(logging.INFO))) \
        .when(lambda: _a_wait(
            _reading([a_message_written(some_incident, SOME_MESSAGE, at=SOME_MOMENT)]),
            a_clock, dont_care_happened
        )(some_incident)) \
        .then(_nothing_was_logged_saying(caplog, "offers not confirmed in time"))


@pytest.mark.unit
@pytest.mark.parametrize(("meaning", "status", "accepted"), [
    (Meaning.RESOLVE, IncidentStatus.MITIGATED, True),
    (Meaning.RESOLVE, IncidentStatus.RESOLVED, False),
    (Meaning.WITHDRAW, IncidentStatus.FIXING, True),
    (Meaning.WITHDRAW, IncidentStatus.MITIGATED, False),
    (Meaning.QUESTION, IncidentStatus.INVESTIGATING, False),
    (Meaning.INFORMATION, IncidentStatus.INVESTIGATING, False),
    (Meaning.OTHER, IncidentStatus.INVESTIGATING, False)
])
def test_what_a_person_asked_for_is_accepted_only_where_its_ending_still_is(
        meaning: Meaning, status: IncidentStatus, *, accepted: bool) -> None:
    # A message that asks for an ending asks the question that ending asks of
    # the status - a resolution's of a mitigated incident gets a yes, a
    # withdrawal's a no - and one that asks for no ending is accepted nowhere,
    # so nothing is ever offered for it or waited on.
    Scenario() \
        .given(
            status
        ) \
        .when(
            lambda: accepts_what_was_asked(status, meaning)
        ) \
        .then(
            _it_is_accepted(expected=accepted)
        )


def _a_wait(messages_of: Callable[[str], list[ThreadMessage]],
            clock: AClock,
            happened: list[object],
            ended_by_a_person: EndedByAPerson | None = None,
            status: IncidentStatus = IncidentStatus.INVESTIGATING) -> WaitForPeople:
    """The wait over these reads, on an incident Argus is still working on
    unless `status` says otherwise, noting each offer it expires in `happened`."""
    return waiting_for_people(messages_of,
                              ended_by_a_person or _ended_after(None, None),
                              lambda _incident_id: status,
                              lambda incident_id, message: happened.append(
                                  _OfferExpired(incident_id, message)
                              ),
                              now=clock.now,
                              sleep=clock.sleep)


def _reading(*snapshots: list[ThreadMessage]) -> Callable[[str], list[ThreadMessage]]:
    """The incident's messages, one snapshot per look, the last one for good."""
    remaining = list(snapshots)

    def messages_of(_incident_id: str) -> list[ThreadMessage]:
        return remaining.pop(0) if len(remaining) > 1 else remaining[0]

    return messages_of


def _ended_after(looks: int | None, ending: IncidentStatus | None) -> EndedByAPerson:
    """Nobody's ending for `looks` questions, then `ending` - or never, for `None`."""
    asked = 0

    def ended_by_a_person(_incident_id: str, /) -> IncidentStatus | None:
        nonlocal asked
        asked += 1

        return ending if looks is not None and asked > looks else None

    return ended_by_a_person


def _nothing_was_logged_saying(caplog: pytest.LogCaptureFixture,
                               message: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        said = [record.getMessage() for record in caplog.records]

        if message in said:
            raise AssertionError(f"Expected nothing logged saying [{message}], got {said}")

        return True

    return assertion


def _understood(incident_id: str,
                message: Reference,
                meaning: Meaning,
                at: datetime) -> ThreadMessage:
    return a_message_written(incident_id, message, at).model_copy(update={"meaning": meaning})


def _offered_on(incident_id: str, message: Reference, at: datetime) -> ThreadMessage:
    """A person saying it is over, read as such, and asked to confirm."""
    return _understood(incident_id, message, Meaning.RESOLVE, at).model_copy(update={
        "offer": Offer(ending=IncidentStatus.RESOLVED)
    })


def _an_expired_offer_on(incident_id: str, message: Reference, at: datetime) -> ThreadMessage:
    """A person saying it is over, asked to confirm, and the walk carried on
    without an answer."""
    return _understood(incident_id, message, Meaning.RESOLVE, at).model_copy(update={
        "offer": Offer(ending=IncidentStatus.RESOLVED, expired=True)
    })


def _withdrawal_offered_on(incident_id: str, message: Reference, at: datetime) -> ThreadMessage:
    """A person telling Argus to stand down, read as such, and asked to confirm."""
    return _understood(incident_id, message, Meaning.WITHDRAW, at).model_copy(update={
        "offer": Offer(ending=IncidentStatus.WITHDRAWN)
    })


def _it_is_accepted(*, expected: bool) -> Assertion[bool]:
    def assertion(accepts: object) -> bool:
        if accepts is not expected:
            raise AssertionError(
                f"Expected what was asked {'' if expected else 'not '}to be accepted, "
                f"got [{accepts!r}]."
            )

        return True

    return assertion


def _it_waited(clock: AClock) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if clock.sleeps == 0:
            raise AssertionError("Expected the walk to wait, it went straight on.")

        return True

    return assertion


def _it_did_not_wait(clock: AClock) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if clock.sleeps != 0:
            raise AssertionError(
                f"Expected the walk to go straight on, it slept {clock.sleeps} time(s)."
            )

        return True

    return assertion


def _nothing_was_expired(happened: list[object]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if happened:
            raise AssertionError(f"Expected no offer expired, got {happened}.")

        return True

    return assertion


def _these_were_expired(happened: list[object],
                        incident_id: str,
                        messages: list[Reference]) -> Assertion[object]:
    """Each of these offers expired once, in the incident it was made in, and
    nothing else."""
    def assertion(_: object) -> bool:
        wanted = [_OfferExpired(incident_id, message) for message in messages]

        if sorted(happened, key=str) != sorted(wanted, key=str):
            raise AssertionError(f"Expected these offers expired: {wanted}, got {happened}.")

        return True

    return assertion


def _the_walk_carried_on_at(clock: AClock, moment: datetime) -> Assertion[object]:
    """The wait ended at `moment`, or at the first look after it."""
    def assertion(_: object) -> bool:
        if not moment <= clock.reading < moment + timedelta(minutes=1):
            raise AssertionError(
                f"Expected the walk to carry on at [{moment}], it did at [{clock.reading}]."
            )

        return True

    return assertion


def _the_clock_reads_no_earlier_than(clock: AClock, moment: datetime) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if clock.reading < moment:
            raise AssertionError(
                f"Expected the walk to wait until [{moment}], it stopped at [{clock.reading}]."
            )

        return True

    return assertion
