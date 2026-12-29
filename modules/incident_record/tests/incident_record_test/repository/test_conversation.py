"""What people wrote in an incident's thread, kept as part of its record.

The conversation is the one input to an incident Argus did not produce, and
what decides on it - the wait, the press, the agents a lead reaches - reads it
here rather than off the account of it. So what this owes its readers is that a
message written is found again by its own name, whole, and that a message the
chat platform delivers twice is one message. And that a question understood is
owed its answer until one write says it was given - only one, so the person is
told it once. And that a message the intent reader failed at waits its time
before it is found again, holding back only what was written after it in its
own incident, with how it failed so far read back from the write that kept it -
and so does one only put off, as a try at it begins, which has not failed. And
that where two readers are at one message, a try is one reader's, and one write
alone says what the message meant.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    the_answer_was,
)
from conversation_contract import FailedSoFar, Meaning, Offer, Standing, ThreadMessage, Weighing
from core.models import Alert, IncidentStatus, a_chat_message
from core.stored import NewerShape
from incident_record.repository import conversation
from postgres import connect_from_env
from pydantic import ValidationError

from incident_record_test.framework import written_and_rolled_back
from incident_record_test.framework.builders import an_incident_created_for

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

SOME_MESSAGE = a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", "1760000100.000200")
SOME_PERSON = "U-some-person"
SOME_NAME = "Some Person"
SOME_WORDS = "it's the checkout flag, not the other one"
SOME_TIME = datetime(2026, 10, 11, 1, 0, tzinfo=UTC)
# A moment the intent reader looks at, after every message here was written.
SOME_NOW = SOME_TIME + timedelta(hours=1)
SOME_WHILE = timedelta(seconds=30)


@pytest.mark.integration
def test_a_message_written_is_found_by_its_name_with_who_what_and_when() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(calling(lambda: conversation.write(conn, written))) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written))


@pytest.mark.integration
def test_a_first_write_of_a_message_says_it_wrote() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .when(lambda: conversation.write(conn, _a_message_in(some_incident, SOME_WORDS))) \
            .then(_it_wrote(expected=True))


@pytest.mark.integration
def test_a_message_written_again_says_it_wrote_nothing_and_keeps_the_first() -> None:
    # A message the chat platform delivers twice is one message, and the second
    # delivery must know it is the second - or a person's words are read, and
    # offered back to them, twice.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        the_first = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(calling(lambda: conversation.write(conn, the_first))) \
            .when(lambda: conversation.write(
                conn, _a_message_in(some_incident, "some other words")
            )) \
            .then(all_of(
                _it_wrote(expected=False),
                _the_record_holds(conn, the_first)
            ))


@pytest.mark.integration
def test_a_message_nobody_wrote_is_not_found() -> None:
    with connect_from_env() as conn:
        Scenario() \
            .given(SOME_MESSAGE) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(None))


@pytest.mark.integration
def test_a_message_understood_is_found_with_what_it_meant() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.INFORMATION))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written.model_copy(update={
                "meaning": Meaning.INFORMATION
            })))


@pytest.mark.integration
def test_the_first_write_of_a_meaning_says_it_wrote() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(calling(lambda: conversation.write(conn, _a_message_in(some_incident,
                                                                          SOME_WORDS)))) \
            .when(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.RESOLVE)) \
            .then(_it_wrote(expected=True))


@pytest.mark.integration
def test_a_message_understood_again_says_it_wrote_nothing_and_keeps_the_first_meaning() -> None:
    # Only the first write may publish what the message meant, or its writer is
    # offered an ending twice - so the second has to know it is the second.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.RESOLVE))
            ) \
            .when(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.QUESTION)) \
            .then(all_of(
                _it_wrote(expected=False),
                _the_record_holds(conn, written.model_copy(update={"meaning": Meaning.RESOLVE})),
                _nothing_awaits_an_answer(conn)
            ))


@pytest.mark.integration
@pytest.mark.parametrize("named", [SOME_NAME, None], ids=["named", "unnamed"])
def test_a_message_whose_writer_was_named_is_found_with_their_name(named: str | None) -> None:
    # What an ending is credited to and a lead is reported under - which the
    # chat platform may not have given, and the person's id stands in for.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.named(conn, SOME_MESSAGE, named))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written.model_copy(update={"person_name": named})))


@pytest.mark.integration
def test_a_message_offered_is_found_with_the_ending_offered() -> None:
    # What the press confirms, and an offer nobody has let lapse.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.RESOLVE)),
                calling(lambda: conversation.offered(conn, SOME_MESSAGE, IncidentStatus.RESOLVED))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written.model_copy(update={
                "meaning": Meaning.RESOLVE,
                "offer": Offer(ending=IncidentStatus.RESOLVED)
            })))


@pytest.mark.integration
def test_an_offer_that_expired_is_found_expired() -> None:
    # What the wait answers a message by once its five minutes are up, and
    # what a press on it finds: an offer nobody can confirm any more.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.RESOLVE)),
                calling(lambda: conversation.offered(conn, SOME_MESSAGE, IncidentStatus.RESOLVED)),
                calling(lambda: conversation.expired(conn, SOME_MESSAGE))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written.model_copy(update={
                "meaning": Meaning.RESOLVE,
                "offer": Offer(ending=IncidentStatus.RESOLVED, expired=True)
            })))


@pytest.mark.integration
def test_a_stored_offer_of_an_ending_no_press_can_bring_about_is_refused() -> None:
    # Validated on the way out rather than constructed, so a row holding an
    # ending outside the two a person can confirm - written by hand, or by a
    # schema that has since moved on - fails where it is read, and never
    # reaches a press that would act on it.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, _a_message_in(some_incident,
                                                                       SOME_WORDS))),
                calling(lambda: _an_ending_stored_by_hand(conn, IncidentStatus.MITIGATED))
            ) \
            .when(attempting(lambda: conversation.get(conn, SOME_MESSAGE))) \
            .then(an_error_was_raised(ValidationError))


@pytest.mark.integration
def test_an_incidents_messages_are_found_in_the_order_they_were_written() -> None:
    # What the wait reads: everything people wrote in this incident's thread,
    # and nothing written in another's.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        some_other_incident = an_incident_created_for(conn, _an_alert())
        the_earlier = _a_message_at(some_incident, "1.000100", minutes=1)
        the_later = _a_message_at(some_incident, "2.000200", minutes=2)
        written_elsewhere = _a_message_at(some_other_incident, "3.000300", minutes=0)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, the_later)),
                calling(lambda: conversation.write(conn, written_elsewhere)),
                calling(lambda: conversation.write(conn, the_earlier))
            ) \
            .when(lambda: conversation.get_all_by_incident(conn, some_incident)) \
            .then(_the_messages_found_are([the_earlier, the_later]))


@pytest.mark.integration
def test_a_lead_weighed_is_found_with_its_standing_and_why() -> None:
    # What Code-Fix and the postmortem are handed, and what a later
    # investigation is shown it said before.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)
        some_weighing = Weighing(standing=Standing.SUPPORTED,
                                 reason="the checkout flag moved at the onset")

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE,
                                                        Meaning.INFORMATION)),
                calling(lambda: conversation.weighed(conn, SOME_MESSAGE, some_weighing))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written.model_copy(update={
                "meaning": Meaning.INFORMATION,
                "weighing": some_weighing
            })))


@pytest.mark.integration
def test_a_lead_weighed_again_keeps_the_later_weighing() -> None:
    # A walk that came back to the Investigator after a refutation asks again,
    # and what it found the second time is what it knows now.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        the_later = Weighing(standing=Standing.REFUTED, reason="the flag was reverted to no effect")

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, _a_message_in(some_incident,
                                                                       SOME_WORDS))),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE,
                                                        Meaning.INFORMATION)),
                calling(lambda: conversation.weighed(conn, SOME_MESSAGE, Weighing(
                    standing=Standing.UNVERIFIED, reason="nothing read bears on it"
                ))),
                calling(lambda: conversation.weighed(conn, SOME_MESSAGE, the_later))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_weighing_is(the_later))


@pytest.mark.integration
def test_an_incidents_leads_are_what_it_was_told_as_information_in_the_order_written() -> None:
    # A lead is a message understood as information. One not yet understood
    # is not a lead yet, and one asking for an ending never is - nor is one
    # written about another incident.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        some_other_incident = an_incident_created_for(conn, _an_alert())
        the_earlier = _a_message_at(some_incident, "1.000100", minutes=1)
        the_later = _a_message_at(some_incident, "2.000200", minutes=2)
        not_yet_understood = _a_message_at(some_incident, "3.000300", minutes=3)
        asking_for_an_ending = _a_message_at(some_incident, "4.000400", minutes=4)
        about_another_incident = _a_message_at(some_other_incident, "5.000500", minutes=0)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, the_later)),
                calling(lambda: conversation.write(conn, not_yet_understood)),
                calling(lambda: conversation.write(conn, asking_for_an_ending)),
                calling(lambda: conversation.write(conn, about_another_incident)),
                calling(lambda: conversation.write(conn, the_earlier)),
                calling(lambda: _understood_as_information(conn, the_earlier)),
                calling(lambda: _understood_as_information(conn, the_later)),
                calling(lambda: _understood_as_information(conn, about_another_incident)),
                calling(lambda: conversation.understood(conn, asking_for_an_ending.message,
                                                        Meaning.RESOLVE))
            ) \
            .when(lambda: conversation.get_leads_by_incident(conn, some_incident)) \
            .then(_the_messages_found_are([
                written.model_copy(update={"meaning": Meaning.INFORMATION})
                for written in [the_earlier, the_later]
            ]))


@pytest.mark.integration
def test_the_messages_nobody_has_understood_are_found_oldest_first_in_every_incident() -> None:
    # What the intent reader works through: in the order people wrote, because
    # a message understood out of order can be offered after a later one that
    # changed it - and across incidents, because it is one reader of them all.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        some_other_incident = an_incident_created_for(conn, _an_alert())
        the_earliest = _a_message_at(some_other_incident, "1.000100", minutes=1)
        already_understood = _a_message_at(some_incident, "2.000200", minutes=2)
        the_latest = _a_message_at(some_incident, "3.000300", minutes=3)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, the_latest)),
                calling(lambda: conversation.write(conn, already_understood)),
                calling(lambda: conversation.write(conn, the_earliest)),
                calling(lambda: conversation.understood(conn, already_understood.message,
                                                        Meaning.OTHER))
            ) \
            .when(lambda: conversation.get_not_understood(conn, SOME_NOW, 10)) \
            .then(_the_messages_found_are([the_earliest, the_latest]))


@pytest.mark.integration
def test_only_each_incidents_oldest_message_nobody_has_understood_is_found() -> None:
    # The one after it is found once it is understood, so an incident's
    # messages are understood in the order written whatever becomes of each.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        the_earlier = _a_message_at(some_incident, "1.000100", minutes=1)
        the_later = _a_message_at(some_incident, "2.000200", minutes=2)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, the_later)),
                calling(lambda: conversation.write(conn, the_earlier))
            ) \
            .when(lambda: conversation.get_not_understood(conn, SOME_NOW, 10)) \
            .then(_the_messages_found_are([the_earlier]))


@pytest.mark.integration
def test_no_more_messages_nobody_has_understood_are_found_than_were_asked_for() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        some_other_incident = an_incident_created_for(conn, _an_alert())
        the_earliest = _a_message_at(some_incident, "1.000100", minutes=1)
        the_latest = _a_message_at(some_other_incident, "2.000200", minutes=2)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, the_latest)),
                calling(lambda: conversation.write(conn, the_earliest))
            ) \
            .when(lambda: conversation.get_not_understood(conn, SOME_NOW, 1)) \
            .then(_the_messages_found_are([the_earliest]))


@pytest.mark.integration
def test_a_message_waiting_to_be_tried_again_holds_back_its_own_incident_and_no_other() -> None:
    # One message the intent reader keeps failing at must not stop it at every
    # other incident's - and must still stop the messages after it in its own,
    # which would otherwise be understood before it.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        some_other_incident = an_incident_created_for(conn, _an_alert())
        waiting = _a_message_at(some_incident, "1.000100", minutes=1)
        held_back = _a_message_at(some_incident, "2.000200", minutes=2)
        elsewhere = _a_message_at(some_other_incident, "3.000300", minutes=3)

        Scenario() \
            .given(
                calling(lambda: _written(conn, waiting, held_back, elsewhere)),
                calling(lambda: _not_understood_yet(conn, waiting, retry_at=SOME_NOW + SOME_WHILE))
            ) \
            .when(lambda: conversation.get_not_understood(conn, SOME_NOW, 10)) \
            .then(_the_messages_found_are([elsewhere]))


@pytest.mark.integration
def test_a_message_whose_time_to_be_tried_again_has_come_is_found() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _not_understood_yet(conn, written, retry_at=SOME_NOW))
            ) \
            .when(lambda: conversation.get_not_understood(conn, SOME_NOW, 10)) \
            .then(_the_messages_found_are([written]))


@pytest.mark.integration
@pytest.mark.parametrize(("counted", "so_far"), [(True, 1), (False, 0)],
                         ids=["counted", "the-models"])
def test_a_first_failure_to_understand_says_it_is_the_first_and_when_it_was(
        *, counted: bool, so_far: int) -> None:
    # The model's failures are kept - they start the day the message is given
    # up on after - and not counted, since every message meets them alike.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(calling(lambda: conversation.write(conn, _a_message_in(some_incident,
                                                                          SOME_WORDS)))) \
            .when(lambda: conversation.not_understood_yet(conn, SOME_MESSAGE, counted=counted,
                                                          now=SOME_NOW,
                                                          retry_at=SOME_NOW + SOME_WHILE)) \
            .then(_it_failed_so_far(FailedSoFar(counted=so_far, since=SOME_NOW)))


@pytest.mark.integration
def test_a_later_failure_to_understand_adds_to_the_count_and_keeps_when_the_first_was() -> None:
    # Read back from the write itself, so whatever decides on it decides by
    # what the write left rather than by a read taken before it.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)
        the_next_failure = SOME_NOW + SOME_WHILE

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _not_understood_yet(conn, written, retry_at=the_next_failure))
            ) \
            .when(lambda: conversation.not_understood_yet(conn, SOME_MESSAGE, counted=True,
                                                          now=the_next_failure,
                                                          retry_at=the_next_failure + SOME_WHILE)) \
            .then(_it_failed_so_far(FailedSoFar(counted=2, since=SOME_NOW)))


@pytest.mark.integration
def test_a_failure_to_understand_a_message_understood_meanwhile_keeps_nothing() -> None:
    # Understood by the time the failure is kept: there is nothing to try
    # again, and nothing to give up on.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, _a_message_in(some_incident,
                                                                       SOME_WORDS))),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.OTHER))
            ) \
            .when(lambda: conversation.not_understood_yet(conn, SOME_MESSAGE, counted=True,
                                                          now=SOME_NOW,
                                                          retry_at=SOME_NOW + SOME_WHILE)) \
            .then(_it_failed_so_far(None))


@pytest.mark.integration
def test_a_message_put_off_is_not_found_before_its_time() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)
        until = SOME_NOW + SOME_WHILE

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.understanding_put_off(conn, SOME_MESSAGE,
                                                                   now=SOME_NOW, until=until))
            ) \
            .when(lambda: (conversation.get_not_understood(conn, SOME_NOW, 10),
                           conversation.get_not_understood(conn, until, 10))) \
            .then(_found_before_and_at_its_time([], [written]))


@pytest.mark.integration
def test_a_message_put_off_has_not_failed() -> None:
    # The day it is given up after starts at its first failure, and putting it
    # off is not one.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        its_first_failure = SOME_NOW + SOME_WHILE

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, _a_message_in(some_incident,
                                                                       SOME_WORDS))),
                calling(lambda: conversation.understanding_put_off(conn, SOME_MESSAGE,
                                                                   now=SOME_NOW, until=SOME_NOW))
            ) \
            .when(lambda: conversation.not_understood_yet(
                conn, SOME_MESSAGE, counted=True, now=its_first_failure,
                retry_at=its_first_failure + SOME_WHILE)) \
            .then(_it_failed_so_far(FailedSoFar(counted=1, since=its_first_failure)))


@pytest.mark.integration
@pytest.mark.parametrize("failures", [0, 2], ids=["never-failed", "failed-twice"])
def test_putting_a_message_off_says_how_many_failures_are_counted_against_it(
        failures: int) -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _failed_to_understand(conn, written, times=failures))
            ) \
            .when(lambda: conversation.understanding_put_off(conn, SOME_MESSAGE, now=SOME_NOW,
                                                             until=SOME_NOW + SOME_WHILE)) \
            .then(the_answer_was(failures))


@pytest.mark.integration
def test_a_message_understood_meanwhile_is_not_put_off() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, _a_message_in(some_incident,
                                                                       SOME_WORDS))),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.OTHER))
            ) \
            .when(lambda: conversation.understanding_put_off(conn, SOME_MESSAGE, now=SOME_NOW,
                                                             until=SOME_NOW + SOME_WHILE)) \
            .then(the_answer_was(None))


@pytest.mark.integration
def test_a_message_two_readers_found_is_the_first_one_s_to_try() -> None:
    # Two copies of the intent reader run while one replaces the other, and both
    # find it before either tries it. The second is told it is not its own, or
    # the model is asked, and paid for, twice.
    none_counted = 0

    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        until = SOME_NOW + SOME_WHILE

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, _a_message_in(some_incident,
                                                                       SOME_WORDS))),
                calling(lambda: conversation.understanding_put_off(conn, SOME_MESSAGE,
                                                                   now=SOME_NOW, until=until))
            ) \
            .when(lambda: (conversation.understanding_put_off(conn, SOME_MESSAGE, now=SOME_NOW,
                                                              until=until),
                           conversation.understanding_put_off(conn, SOME_MESSAGE, now=until,
                                                              until=until + SOME_WHILE))) \
            .then(the_answer_was((None, none_counted)))


@pytest.mark.integration
def test_a_question_put_off_is_not_found_before_its_time() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)
        until = SOME_NOW + SOME_WHILE

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(lambda: conversation.answer_put_off(conn, SOME_MESSAGE,
                                                            now=SOME_NOW, until=until))
            ) \
            .when(lambda: (conversation.get_awaiting_an_answer(conn, SOME_NOW, 10),
                           conversation.get_awaiting_an_answer(conn, until, 10))) \
            .then(_found_before_and_at_its_time(
                [], [written.model_copy(update={"meaning": Meaning.QUESTION})]
            ))


@pytest.mark.integration
def test_a_question_put_off_has_not_failed() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)
        its_first_failure = SOME_NOW + SOME_WHILE

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(lambda: conversation.answer_put_off(conn, SOME_MESSAGE,
                                                            now=SOME_NOW, until=SOME_NOW))
            ) \
            .when(lambda: conversation.not_answered_yet(
                conn, SOME_MESSAGE, counted=True, now=its_first_failure,
                retry_at=its_first_failure + SOME_WHILE)) \
            .then(_it_failed_so_far(FailedSoFar(counted=1, since=its_first_failure)))


@pytest.mark.integration
@pytest.mark.parametrize("failures", [0, 2], ids=["never-failed", "failed-twice"])
def test_putting_a_question_off_says_how_many_failures_are_counted_against_it(
        failures: int) -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(lambda: _failed_to_answer(conn, written, times=failures))
            ) \
            .when(lambda: conversation.answer_put_off(conn, SOME_MESSAGE, now=SOME_NOW,
                                                      until=SOME_NOW + SOME_WHILE)) \
            .then(the_answer_was(failures))


@pytest.mark.integration
def test_a_question_answered_meanwhile_is_not_put_off() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(lambda: conversation.answered(conn, SOME_MESSAGE))
            ) \
            .when(lambda: conversation.answer_put_off(conn, SOME_MESSAGE, now=SOME_NOW,
                                                      until=SOME_NOW + SOME_WHILE)) \
            .then(the_answer_was(None))


@pytest.mark.integration
def test_a_question_two_readers_found_is_the_first_one_s_to_try() -> None:
    # Its answer is posted once whatever they do, and the model would be paid
    # for two.
    none_counted = 0

    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)
        until = SOME_NOW + SOME_WHILE

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(lambda: conversation.answer_put_off(conn, SOME_MESSAGE,
                                                            now=SOME_NOW, until=until))
            ) \
            .when(lambda: (conversation.answer_put_off(conn, SOME_MESSAGE, now=SOME_NOW,
                                                       until=until),
                           conversation.answer_put_off(conn, SOME_MESSAGE, now=until,
                                                       until=until + SOME_WHILE))) \
            .then(the_answer_was((None, none_counted)))


@pytest.mark.integration
def test_the_questions_awaiting_an_answer_are_found_oldest_first_in_every_incident() -> None:
    # What the intent reader answers: a message understood as a question, in
    # the order people asked, across every incident - and nothing understood as
    # anything else, which is owed no answer.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        some_other_incident = an_incident_created_for(conn, _an_alert())
        the_earliest = _a_message_at(some_other_incident, "1.000100", minutes=1)
        no_question = _a_message_at(some_incident, "2.000200", minutes=2)
        the_latest = _a_message_at(some_incident, "3.000300", minutes=3)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, the_latest)),
                calling(lambda: conversation.write(conn, no_question)),
                calling(lambda: conversation.write(conn, the_earliest)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, the_latest, the_earliest)),
                calling(lambda: _understood_as(conn, Meaning.INFORMATION, no_question))
            ) \
            .when(lambda: conversation.get_awaiting_an_answer(conn, SOME_NOW, 10)) \
            .then(_the_messages_found_are([
                written.model_copy(update={"meaning": Meaning.QUESTION})
                for written in [the_earliest, the_latest]
            ]))


@pytest.mark.integration
def test_no_more_questions_awaiting_an_answer_are_found_than_were_asked_for() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        the_earliest = _a_message_at(some_incident, "1.000100", minutes=1)
        the_latest = _a_message_at(some_incident, "2.000200", minutes=2)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, the_latest)),
                calling(lambda: conversation.write(conn, the_earliest)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, the_latest, the_earliest))
            ) \
            .when(lambda: conversation.get_awaiting_an_answer(conn, SOME_NOW, 1)) \
            .then(_the_messages_found_are([
                the_earliest.model_copy(update={"meaning": Meaning.QUESTION})
            ]))


@pytest.mark.integration
def test_a_question_waiting_to_be_answered_again_holds_back_no_other() -> None:
    # No answer depends on another's, so the questions after it in its own
    # incident are answered meanwhile.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        waiting = _a_message_at(some_incident, "1.000100", minutes=1)
        the_next = _a_message_at(some_incident, "2.000200", minutes=2)

        Scenario() \
            .given(
                calling(lambda: _written(conn, waiting, the_next)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, waiting, the_next)),
                calling(lambda: _not_answered_yet(conn, waiting, retry_at=SOME_NOW + SOME_WHILE))
            ) \
            .when(lambda: conversation.get_awaiting_an_answer(conn, SOME_NOW, 10)) \
            .then(_the_messages_found_are([
                the_next.model_copy(update={"meaning": Meaning.QUESTION})
            ]))


@pytest.mark.integration
def test_a_question_whose_time_to_be_answered_again_has_come_is_found() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(lambda: _not_answered_yet(conn, written, retry_at=SOME_NOW))
            ) \
            .when(lambda: conversation.get_awaiting_an_answer(conn, SOME_NOW, 10)) \
            .then(_the_messages_found_are([
                written.model_copy(update={"meaning": Meaning.QUESTION})
            ]))


@pytest.mark.integration
@pytest.mark.parametrize(("counted", "so_far"), [(True, 1), (False, 0)],
                         ids=["counted", "the-models"])
def test_a_first_failure_to_answer_says_it_is_the_first_and_when_it_was(
        *, counted: bool, so_far: int) -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written))
            ) \
            .when(lambda: conversation.not_answered_yet(conn, SOME_MESSAGE, counted=counted,
                                                        now=SOME_NOW,
                                                        retry_at=SOME_NOW + SOME_WHILE)) \
            .then(_it_failed_so_far(FailedSoFar(counted=so_far, since=SOME_NOW)))


@pytest.mark.integration
def test_a_later_failure_to_answer_adds_to_the_count_and_keeps_when_the_first_was() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)
        the_next_failure = SOME_NOW + SOME_WHILE

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(lambda: _not_answered_yet(conn, written, retry_at=the_next_failure))
            ) \
            .when(lambda: conversation.not_answered_yet(conn, SOME_MESSAGE, counted=True,
                                                        now=the_next_failure,
                                                        retry_at=the_next_failure + SOME_WHILE)) \
            .then(_it_failed_so_far(FailedSoFar(counted=2, since=SOME_NOW)))


@pytest.mark.integration
def test_a_failure_to_answer_a_question_answered_meanwhile_keeps_nothing() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(lambda: conversation.answered(conn, SOME_MESSAGE))
            ) \
            .when(lambda: conversation.not_answered_yet(conn, SOME_MESSAGE, counted=True,
                                                        now=SOME_NOW,
                                                        retry_at=SOME_NOW + SOME_WHILE)) \
            .then(_it_failed_so_far(None))


@pytest.mark.integration
def test_the_first_write_answering_a_question_says_it_answered_and_it_awaits_no_more() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written))
            ) \
            .when(lambda: conversation.answered(conn, SOME_MESSAGE)) \
            .then(all_of(
                _it_wrote(expected=True),
                _nothing_awaits_an_answer(conn)
            ))


@pytest.mark.integration
def test_a_question_answered_again_says_it_answered_nothing() -> None:
    # Only the first write may publish the answer, or the person is told it
    # twice - so the second has to know it is the second.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(lambda: conversation.answered(conn, SOME_MESSAGE))
            ) \
            .when(lambda: conversation.answered(conn, SOME_MESSAGE)) \
            .then(_it_wrote(expected=False))


@pytest.mark.integration
def test_a_message_that_is_no_question_answered_says_it_answered_nothing() -> None:
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.INFORMATION, written))
            ) \
            .when(lambda: conversation.answered(conn, SOME_MESSAGE)) \
            .then(_it_wrote(expected=False))


@pytest.mark.integration
def test_a_meaning_rolled_back_by_its_caller_leaves_the_message_as_it_was() -> None:
    # Committing is the caller's. A meaning that committed on its own would
    # stand after its caller rolled back, and a message that has a meaning is
    # one the intent reader never reads again.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(written_and_rolled_back(
                    conn, lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.INFORMATION)
                ))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written))


@pytest.mark.integration
def test_an_answer_rolled_back_by_its_caller_leaves_the_question_awaiting_it() -> None:
    # Committing is the caller's, which publishes the answer on the same
    # connection. An answer kept on its own would stand after the publishing
    # rolled back, and the person would never be told it.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: _understood_as(conn, Meaning.QUESTION, written)),
                calling(written_and_rolled_back(
                    conn, lambda: conversation.answered(conn, SOME_MESSAGE)
                ))
            ) \
            .when(lambda: conversation.get_awaiting_an_answer(conn, SOME_NOW, 10)) \
            .then(_the_messages_found_are([
                written.model_copy(update={"meaning": Meaning.QUESTION})
            ]))


@pytest.mark.integration
def test_a_failure_rolled_back_by_its_caller_leaves_the_message_due() -> None:
    # Committing is the caller's. A failure that committed on its own would
    # stand after its caller rolled back, and hold the message back for nothing.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(written_and_rolled_back(
                    conn, lambda: _not_understood_yet(conn, written,
                                                      retry_at=SOME_NOW + SOME_WHILE)
                ))
            ) \
            .when(lambda: conversation.get_not_understood(conn, SOME_NOW, 10)) \
            .then(_the_messages_found_are([written]))


@pytest.mark.integration
def test_a_name_rolled_back_by_its_caller_leaves_the_message_as_it_was() -> None:
    # Committing is the caller's. A name that committed on its own would stand
    # after its caller rolled back, and an ending could be credited under it.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(written_and_rolled_back(
                    conn, lambda: conversation.named(conn, SOME_MESSAGE, SOME_NAME)
                ))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written))


@pytest.mark.integration
def test_an_offer_rolled_back_by_its_caller_leaves_the_message_as_it_was() -> None:
    # Committing is the caller's. An offer that committed on its own would
    # stand after its caller rolled back, and a press could confirm an ending
    # the caller rolled back.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.RESOLVE)),
                calling(written_and_rolled_back(
                    conn, lambda: conversation.offered(conn, SOME_MESSAGE, IncidentStatus.RESOLVED)
                ))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written.model_copy(update={
                "meaning": Meaning.RESOLVE
            })))


@pytest.mark.integration
def test_an_expiry_rolled_back_by_its_caller_leaves_the_message_as_it_was() -> None:
    # Committing is the caller's. An expiry that committed on its own would
    # stand after its caller rolled back, and refuse a press on an offer the
    # caller left open.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.RESOLVE)),
                calling(lambda: conversation.offered(conn, SOME_MESSAGE, IncidentStatus.RESOLVED)),
                calling(written_and_rolled_back(
                    conn, lambda: conversation.expired(conn, SOME_MESSAGE)
                ))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written.model_copy(update={
                "meaning": Meaning.RESOLVE,
                "offer": Offer(ending=IncidentStatus.RESOLVED)
            })))


@pytest.mark.integration
def test_a_weighing_rolled_back_by_its_caller_leaves_the_message_as_it_was() -> None:
    # Committing is the caller's. A weighing that committed on its own would
    # stand after its caller rolled back, and Code-Fix and the postmortem would
    # be handed a standing the walk rolled back.
    with connect_from_env() as conn:
        some_incident = an_incident_created_for(conn, _an_alert())
        written = _a_message_in(some_incident, SOME_WORDS)
        dont_care_weighing = Weighing(standing=Standing.SUPPORTED, reason="dont care")

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conversation.understood(conn, SOME_MESSAGE, Meaning.INFORMATION)),
                calling(written_and_rolled_back(
                    conn, lambda: conversation.weighed(conn, SOME_MESSAGE, dont_care_weighing)
                ))
            ) \
            .when(lambda: conversation.get(conn, SOME_MESSAGE)) \
            .then(_the_message_found_is(written.model_copy(update={
                "meaning": Meaning.INFORMATION
            })))


@pytest.mark.integration
@pytest.mark.parametrize("in_a_newer_word", [
    "meaning = 'a-word-yet-to-come'",
    "offered_ending = 'a-word-yet-to-come'",
    "standing = 'a-word-yet-to-come', standing_reason = 'some reason'"
], ids=["its-meaning", "the-ending-it-was-offered", "where-it-stands"])
def test_a_message_kept_in_a_word_only_a_newer_argus_knows_is_said_to_be_newer(
        in_a_newer_word: str) -> None:
    # The walk reads what people wrote while it waits on them, and a run that
    # met a message nobody can read would fail for good.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, some_alert)
        written = ThreadMessage(incident_id=incident_id,
                                message=a_chat_message("Slack", "C-some-channel", "some-message"),
                                person_id="U-some-person", text="it is the deploy",
                                written_at=datetime(2026, 10, 11, 1, 0, tzinfo=UTC))

        Scenario() \
            .given(
                calling(lambda: conversation.write(conn, written)),
                calling(lambda: conn.execute(
                    f"UPDATE thread_message SET {in_a_newer_word} WHERE incident_id = %s",
                    (incident_id,)
                ))
            ) \
            .when(attempting(
                lambda: conversation.get_all_by_incident(conn, incident_id)
            )) \
            .then(
                an_error_was_raised(NewerShape)
            )


def _an_alert() -> Alert:
    return Alert(service="kuki-service", alert_name="HighErrorRate")


def _a_message_in(incident_id: str, text: str) -> ThreadMessage:
    return ThreadMessage(incident_id=incident_id,
                         message=SOME_MESSAGE,
                         person_id=SOME_PERSON,
                         text=text,
                         written_at=SOME_TIME)


def _a_message_at(incident_id: str, ts: str, *, minutes: int) -> ThreadMessage:
    return ThreadMessage(incident_id=incident_id,
                         message=a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", ts),
                         person_id=SOME_PERSON,
                         text=SOME_WORDS,
                         written_at=SOME_TIME + timedelta(minutes=minutes))


def _written(conn: psycopg.Connection, *written: ThreadMessage) -> None:
    for each in written:
        conversation.write(conn, each)


def _not_understood_yet(conn: psycopg.Connection,
                        written: ThreadMessage,
                        *,
                        retry_at: datetime) -> None:
    """A counted failure to understand `written`, at SOME_NOW."""
    conversation.not_understood_yet(conn, written.message, counted=True, now=SOME_NOW,
                                    retry_at=retry_at)


def _not_answered_yet(conn: psycopg.Connection,
                      written: ThreadMessage,
                      *,
                      retry_at: datetime) -> None:
    """A counted failure to answer `written`, at SOME_NOW."""
    conversation.not_answered_yet(conn, written.message, counted=True, now=SOME_NOW,
                                  retry_at=retry_at)


def _failed_to_understand(conn: psycopg.Connection,
                          written: ThreadMessage,
                          *,
                          times: int) -> None:
    for _ in range(times):
        _not_understood_yet(conn, written, retry_at=SOME_NOW)


def _failed_to_answer(conn: psycopg.Connection, written: ThreadMessage, *, times: int) -> None:
    for _ in range(times):
        _not_answered_yet(conn, written, retry_at=SOME_NOW)


def _understood_as_information(conn: psycopg.Connection, written: ThreadMessage) -> None:
    conversation.understood(conn, written.message, Meaning.INFORMATION)


def _understood_as(conn: psycopg.Connection, meaning: Meaning, *written: ThreadMessage) -> None:
    for each in written:
        conversation.understood(conn, each.message, meaning)


def _nothing_awaits_an_answer(conn: psycopg.Connection) -> Assertion[object]:
    def assertion(_: object) -> bool:
        awaiting = conversation.get_awaiting_an_answer(conn, SOME_NOW, 10)

        if awaiting:
            raise AssertionError(
                f"Expected no question to await its answer, and {awaiting} did."
            )

        return True

    return assertion


def _an_ending_stored_by_hand(conn: psycopg.Connection, ending: IncidentStatus) -> None:
    """An offer of `ending` on SOME_MESSAGE, written past the repository - the
    only way a row can come to hold an ending no offer is ever made of."""
    conn.execute(
        "UPDATE thread_message SET offered_ending = %s "
        " WHERE source = %s AND kind = %s AND value = %s",
        (ending, SOME_MESSAGE.source, SOME_MESSAGE.kind, SOME_MESSAGE.value)
    )
    conn.commit()


def _it_wrote(*, expected: bool) -> Assertion[bool]:
    def assertion(wrote: object) -> bool:
        if wrote != expected:
            raise AssertionError(
                f"Expected the write to report that it {'wrote' if expected else 'wrote nothing'}, "
                f"got {wrote}."
            )

        return True

    return assertion


def _the_record_holds(conn: psycopg.Connection, expected: ThreadMessage) -> Assertion[bool]:
    def assertion(_wrote: object) -> bool:
        return _the_message_found_is(expected)(conversation.get(conn, expected.message))

    return assertion


def _the_message_found_is(expected: ThreadMessage | None) -> Assertion[ThreadMessage | None]:
    def assertion(found: ThreadMessage | None) -> bool:
        if found != expected:
            raise AssertionError(f"Expected the message found to be {expected}, got {found}.")

        return True

    return assertion


def _found_before_and_at_its_time(
        before: list[ThreadMessage],
        at: list[ThreadMessage]) -> Assertion[tuple[list[ThreadMessage], list[ThreadMessage]]]:
    def assertion(found: tuple[list[ThreadMessage], list[ThreadMessage]]) -> bool:
        if found != (before, at):
            raise AssertionError(
                f"Expected {before} found before its time and {at} at it, got {found}."
            )

        return True

    return assertion


def _it_failed_so_far(expected: FailedSoFar | None) -> Assertion[FailedSoFar | None]:
    def assertion(so_far: FailedSoFar | None) -> bool:
        if so_far != expected:
            raise AssertionError(f"Expected the write to read back {expected}, got {so_far}.")

        return True

    return assertion


def _the_weighing_is(expected: Weighing) -> Assertion[ThreadMessage | None]:
    def assertion(found: ThreadMessage | None) -> bool:
        weighing = found.weighing if found is not None else None

        if weighing != expected:
            raise AssertionError(f"Expected the lead weighed as {expected}, got {weighing}.")

        return True

    return assertion


def _the_messages_found_are(expected: list[ThreadMessage]) -> Assertion[list[ThreadMessage]]:
    def assertion(found: list[ThreadMessage]) -> bool:
        if found != expected:
            raise AssertionError(f"Expected the messages found to be {expected}, got {found}.")

        return True

    return assertion
