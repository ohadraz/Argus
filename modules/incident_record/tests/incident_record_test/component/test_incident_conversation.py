"""What Argus made of a message, kept through the conversation's role in one write
with the lines telling it.

What a message was understood to mean, what its writer is called and the ending
they were offered are kept together: an offer that could not be told leaves the
message not understood, while a missing line saying it was understood costs
that line. One understood twice is told once. A question's answer is told in
the write that says so - once, however often it is given, and not at all where
that write fails. Built over connections, the role opens nothing until asked;
built on one, it leaves the commit to whoever holds it.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of, attempting, calling
from conversation_contract import Meaning, OfferedEnding
from core import new_id
from core.models import IncidentStatus
from incident_events import (
    MessageUnderstood,
    Offered,
    QuestionAnswered,
    ResolutionOffered,
    WithdrawalOffered,
)
from incident_record import (
    incident_conversation_on,
    incident_conversation_over,
    incident_reads_over,
)
from postgres import StoreError, UnitOfWork, connect_from_env
from psycopg.errors import ForeignKeyViolation

from incident_record_test.framework.assertions import (
    nothing_awaits_an_answer,
    the_messages_are,
    these_await_an_answer,
)
from incident_record_test.framework.builders import (
    EVERY_MESSAGE,
    SOME_MEANING,
    SOME_MESSAGE,
    SOME_NOW,
    SOME_PERSON,
    SOME_WORDS,
    an_incident_with_a_message,
    an_understanding_in,
)
from incident_record_test.framework.opening import connections_never_opened, it_was_built

SOME_NAME = "Some Person"
SOME_ANSWER = "The checkout flag was reverted at 12:05, and errors fell after it."


@pytest.mark.component
def test_a_message_understood_is_kept_with_what_its_writer_is_called() -> None:
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .when(lambda: conversation.understood(an_understanding_in(incident_id),
                                              person_name=SOME_NAME, offer=None)) \
        .then(_the_message_is_kept_as(SOME_MEANING, SOME_NAME, None))


@pytest.mark.component
@pytest.mark.parametrize(("meaning", "kind", "ending"), [
    (Meaning.RESOLVE, ResolutionOffered, IncidentStatus.RESOLVED),
    (Meaning.WITHDRAW, WithdrawalOffered, IncidentStatus.WITHDRAWN)
], ids=["resolution", "withdrawal"])
def test_an_offer_is_kept_and_told_after_the_message_it_answers(
        meaning: Meaning,
        kind: type[ResolutionOffered] | type[WithdrawalOffered],
        ending: OfferedEnding) -> None:
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)
    an_understanding = an_understanding_in(incident_id, meaning)
    an_offer = _an_offer_in(incident_id, kind)

    Scenario() \
        .when(lambda: conversation.understood(an_understanding, person_name=SOME_NAME,
                                              offer=an_offer)) \
        .then(all_of(
            _the_message_is_kept_as(meaning, SOME_NAME, ending),
            _what_was_made_of_it_is_told_as(incident_id, [an_understanding, an_offer])
        ))


@pytest.mark.component
def test_an_offer_that_could_not_be_told_leaves_the_message_to_be_understood_again() -> None:
    # The button is posted from the offer's line alone, and a message kept as
    # understood is never looked at again: its writer would never be offered
    # the ending they asked for. An offer in an incident nobody opened is one
    # the account refuses.
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)
    an_offer_the_account_refuses = _an_offer_in(new_id(), ResolutionOffered)

    Scenario() \
        .when(attempting(lambda: conversation.understood(
            an_understanding_in(incident_id, Meaning.RESOLVE), person_name=SOME_NAME,
            offer=an_offer_the_account_refuses))) \
        .then(all_of(
            _refused_by_the_database_as(ForeignKeyViolation.sqlstate),
            _these_are_to_be_understood([(incident_id, SOME_MESSAGE.value)]),
            _the_message_is_kept_as(None, None, None),
            _what_was_made_of_it_is_told_as(incident_id, [])
        ))


@pytest.mark.component
def test_a_message_understood_that_could_not_be_told_keeps_its_meaning_and_its_offer() -> None:
    # The record is the work and that line the account of it, so the line may
    # go missing alone: neither the walk waiting on the message nor the person
    # owed the offer waits on it.
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)
    an_understanding_the_account_refuses = an_understanding_in(new_id(), Meaning.RESOLVE)
    an_offer = _an_offer_in(incident_id, ResolutionOffered)

    Scenario() \
        .when(lambda: conversation.understood(an_understanding_the_account_refuses,
                                              person_name=SOME_NAME, offer=an_offer)) \
        .then(all_of(
            _these_are_to_be_understood([]),
            _the_message_is_kept_as(Meaning.RESOLVE, SOME_NAME, IncidentStatus.RESOLVED),
            _what_was_made_of_it_is_told_as(incident_id, [an_offer])
        ))


@pytest.mark.component
def test_a_message_understood_twice_is_told_once_and_offered_one_ending() -> None:
    # Two readers can understand one message, each with a meaning of its own. Only the
    # write that found it still waiting tells it: its writer would otherwise be shown two
    # buttons for one thing they said.
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)
    an_understanding = an_understanding_in(incident_id, Meaning.RESOLVE)
    an_offer = _an_offer_in(incident_id, ResolutionOffered)
    another_name = "Another Person"

    Scenario() \
        .given(calling(lambda: conversation.understood(an_understanding, person_name=SOME_NAME,
                                                       offer=an_offer))) \
        .when(lambda: conversation.understood(
            an_understanding_in(incident_id, Meaning.WITHDRAW), person_name=another_name,
            offer=_an_offer_in(incident_id, WithdrawalOffered))) \
        .then(all_of(
            _the_message_is_kept_as(Meaning.RESOLVE, SOME_NAME, IncidentStatus.RESOLVED),
            _what_was_made_of_it_is_told_as(incident_id, [an_understanding, an_offer])
        ))


@pytest.mark.component
def test_a_question_answered_twice_is_told_its_answer_once_and_awaits_no_more() -> None:
    # Two looks can answer one question - a process restarted mid-answer, or two
    # running at once - each with an answer of its own. Only the write that
    # found it still awaiting tells it.
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(
            calling(lambda: conversation.understood(
                an_understanding_in(incident_id, Meaning.QUESTION),
                person_name=None, offer=None)),
            calling(lambda: conversation.answered(SOME_MESSAGE, _the_answer_in(incident_id)))
        ) \
        .when(lambda: conversation.answered(SOME_MESSAGE, _the_answer_in(incident_id))) \
        .then(all_of(
            _the_answers_told_are(incident_id, [SOME_ANSWER]),
            nothing_awaits_an_answer()
        ))


@pytest.mark.component
def test_a_question_answered_with_nothing_is_told_nothing_and_awaits_no_more() -> None:
    # A question about an incident with no record to answer from: there is
    # nothing to say, and it is not to be asked again on every look.
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(
            an_understanding_in(incident_id, Meaning.QUESTION),
            person_name=None, offer=None))) \
        .when(lambda: conversation.answered(SOME_MESSAGE, None)) \
        .then(all_of(
            _the_answers_told_are(incident_id, []),
            nothing_awaits_an_answer()
        ))


@pytest.mark.component
def test_an_answer_that_could_not_be_told_leaves_the_question_awaiting_it() -> None:
    # The answer is the whole of what the write is for, so one that cannot be
    # recorded takes the write with it, and the next look answers again. An
    # answer to an incident nobody opened is one the account refuses.
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)
    an_answer_the_account_refuses = _the_answer_in(new_id())

    Scenario() \
        .given(calling(lambda: conversation.understood(
            an_understanding_in(incident_id, Meaning.QUESTION),
            person_name=None, offer=None))) \
        .when(attempting(lambda: conversation.answered(SOME_MESSAGE,
                                                       an_answer_the_account_refuses))) \
        .then(these_await_an_answer([(incident_id, SOME_MESSAGE.value)]))


@pytest.mark.component
def test_the_conversation_over_connections_opens_nothing_when_built() -> None:
    Scenario() \
        .when(lambda: incident_conversation_over(connections_never_opened())) \
        .then(it_was_built())


@pytest.mark.component
def test_a_message_understood_on_a_held_connection_is_its_holder_s_to_commit() -> None:
    # Read on another connection while the first is still held: what the role
    # wrote is not there yet, so it committed nothing its caller had not.
    incident_id = an_incident_with_a_message()

    with connect_from_env() as held:
        Scenario() \
            .when(lambda: incident_conversation_on(held).understood(
                an_understanding_in(incident_id), person_name=SOME_NAME, offer=None)) \
            .then(all_of(
                _the_message_is_kept_as(None, None, None),
                _what_was_made_of_it_is_told_as(incident_id, []),
                _the_message_reads_on(held, SOME_MEANING)
            ))


def _the_message_reads_on(held: UnitOfWork, meaning: Meaning) -> Assertion[object]:
    """That the connection is still open to its holder, and shows the write."""
    def assertion(_: object) -> bool:
        kept = incident_conversation_on(held).message(SOME_MESSAGE)
        found = kept.meaning if kept is not None else None

        if found is not meaning:
            raise AssertionError(
                f"Expected the held connection to read the message as [{meaning}], got [{found}]."
            )

        return True

    return assertion


def _an_offer_in(incident_id: str,
                 kind: type[ResolutionOffered] | type[WithdrawalOffered]) -> Offered:
    """An offer of this kind to whoever wrote SOME_MESSAGE, told of in this
    incident."""
    return kind(incident_id=incident_id, message=SOME_MESSAGE, person_id=SOME_PERSON,
                person_name=SOME_NAME, said=SOME_WORDS)


def _refused_by_the_database_as(sqlstate: str | None) -> Assertion[object]:
    """That the role raised the store's error, carrying the database's own word
    for the refusal - which is what a caller outside the record holds."""
    def assertion(raised: object) -> bool:
        found = raised.sqlstate if isinstance(raised, StoreError) else None

        if not isinstance(raised, StoreError) or found != sqlstate:
            raise AssertionError(
                f"Expected the store's error refused as [{sqlstate}], got "
                f"[{type(raised).__name__}] as [{found}]: [{raised}]."
            )

        return True

    return assertion


def _the_answer_in(incident_id: str) -> QuestionAnswered:
    """An answer to SOME_MESSAGE - a new one each time, as each look that
    answers builds its own."""
    return QuestionAnswered(incident_id=incident_id, message=SOME_MESSAGE, answer=SOME_ANSWER)


def _the_answers_told_are(incident_id: str, expected: list[str]) -> Assertion[object]:
    """The answers the incident's account tells, in order."""
    def assertion(_: object) -> bool:
        told = [event.answer for event in incident_reads_over(connect_from_env).account(incident_id)
                if isinstance(event, QuestionAnswered)]

        if told != expected:
            raise AssertionError(
                f"Expected the account to tell the answers {expected}, and it tells {told}."
            )

        return True

    return assertion


def _what_was_made_of_it_is_told_as(incident_id: str,
                                    expected: list[MessageUnderstood | Offered]
                                    ) -> Assertion[object]:
    """The lines the account tells of a message understood or an ending
    offered, whole and in order."""
    def assertion(_: object) -> bool:
        told = [event for event in incident_reads_over(connect_from_env).account(incident_id)
                if isinstance(event, MessageUnderstood | ResolutionOffered | WithdrawalOffered)]

        if told != expected:
            raise AssertionError(f"Expected the account to tell {expected}, and it tells {told}.")

        return True

    return assertion


def _the_message_is_kept_as(meaning: Meaning | None,
                            person_name: str | None,
                            offered: OfferedEnding | None) -> Assertion[object]:
    """What the record holds of SOME_MESSAGE, read back by its own name."""
    def assertion(_: object) -> bool:
        kept = incident_conversation_over(connect_from_env).message(SOME_MESSAGE)

        if kept is None:
            raise AssertionError(f"Expected [{SOME_MESSAGE.value}] on the record, got none.")

        found = (kept.meaning, kept.person_name,
                 kept.offer.ending if kept.offer is not None else None)

        if found != (meaning, person_name, offered):
            raise AssertionError(
                f"Expected the message kept with the meaning, name and offer "
                f"{(meaning, person_name, offered)}, got {found}."
            )

        return True

    return assertion


def _these_are_to_be_understood(expected: list[tuple[str, str]]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        return the_messages_are(expected)(
            incident_conversation_over(connect_from_env).not_understood(SOME_NOW, EVERY_MESSAGE)
        )

    return assertion
