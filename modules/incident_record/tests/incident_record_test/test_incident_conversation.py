"""What people wrote in an incident's thread, found through the conversation's
role.

A message nobody has understood is found by the reader of people's messages;
once understood, it is not found again. A question understood awaits its
answer, and a message understood as anything else awaits none. A message or a
question the reader failed at, or put off as it began, is not found again until
it is due, and the role says how it has failed so far. The message a press
answers is found by its own name.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, the_answer_was
from conversation_contract import FailedSoFar, Meaning, ThreadMessage
from incident_record import incident_conversation_on, incident_conversation_over
from postgres import connect_from_env

from incident_record_test.framework.assertions import nothing_awaits_an_answer, the_messages_are
from incident_record_test.framework.builders import (
    EVERY_MESSAGE,
    SOME_MESSAGE,
    SOME_NOW,
    SOME_WORDS,
    an_incident_with_a_message,
    an_understanding_in,
)

SOME_WHILE = timedelta(seconds=30)


@pytest.mark.integration
def test_a_message_nobody_understood_is_one_to_understand() -> None:
    incident_id = an_incident_with_a_message()

    with connect_from_env() as conn:
        Scenario() \
            .when(lambda: incident_conversation_on(conn).not_understood(SOME_NOW,
                                                                        EVERY_MESSAGE)) \
            .then(the_messages_are([(incident_id, SOME_MESSAGE.value)]))


@pytest.mark.integration
def test_a_message_understood_is_not_one_to_understand_again() -> None:
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(an_understanding_in(incident_id),
                                                        person_name=None, offer=None))) \
        .when(lambda: conversation.not_understood(SOME_NOW, EVERY_MESSAGE)) \
        .then(the_answer_was([]))


@pytest.mark.integration
def test_a_message_that_could_not_be_understood_says_so_and_is_not_one_to_understand_yet() -> None:
    an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .when(lambda: conversation.not_understood_yet(SOME_MESSAGE, counted=True, now=SOME_NOW,
                                                      retry_at=SOME_NOW + SOME_WHILE)) \
        .then(all_of(
            the_answer_was(FailedSoFar(counted=1, since=SOME_NOW)),
            _none_to_understand_at(SOME_NOW)
        ))


@pytest.mark.integration
def test_a_message_put_off_is_not_one_to_understand_yet() -> None:
    an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .when(lambda: conversation.understanding_put_off(SOME_MESSAGE, now=SOME_NOW,
                                                         until=SOME_NOW + SOME_WHILE)) \
        .then(all_of(
            the_answer_was(0),
            _none_to_understand_at(SOME_NOW)
        ))


@pytest.mark.integration
def test_a_question_understood_awaits_its_answer() -> None:
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(
            an_understanding_in(incident_id, Meaning.QUESTION),
            person_name=None, offer=None))) \
        .when(lambda: conversation.awaiting_an_answer(SOME_NOW, EVERY_MESSAGE)) \
        .then(the_messages_are([(incident_id, SOME_MESSAGE.value)]))


@pytest.mark.integration
def test_a_message_understood_as_anything_but_a_question_awaits_no_answer() -> None:
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(an_understanding_in(incident_id),
                                                        person_name=None, offer=None))) \
        .when(lambda: conversation.awaiting_an_answer(SOME_NOW, EVERY_MESSAGE)) \
        .then(the_answer_was([]))


@pytest.mark.integration
def test_a_question_that_could_not_be_answered_says_so_and_is_not_one_to_answer_yet() -> None:
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(
            an_understanding_in(incident_id, Meaning.QUESTION),
            person_name=None, offer=None))) \
        .when(lambda: conversation.not_answered_yet(SOME_MESSAGE, counted=True, now=SOME_NOW,
                                                    retry_at=SOME_NOW + SOME_WHILE)) \
        .then(all_of(
            the_answer_was(FailedSoFar(counted=1, since=SOME_NOW)),
            nothing_awaits_an_answer()
        ))


@pytest.mark.integration
def test_a_question_put_off_is_not_one_to_answer_yet() -> None:
    incident_id = an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(
            an_understanding_in(incident_id, Meaning.QUESTION),
            person_name=None, offer=None))) \
        .when(lambda: conversation.answer_put_off(SOME_MESSAGE, now=SOME_NOW,
                                                  until=SOME_NOW + SOME_WHILE)) \
        .then(all_of(
            the_answer_was(0),
            nothing_awaits_an_answer()
        ))


@pytest.mark.integration
def test_a_message_is_found_by_its_own_name() -> None:
    incident_id = an_incident_with_a_message()

    Scenario() \
        .when(lambda: incident_conversation_over(connect_from_env).message(SOME_MESSAGE)) \
        .then(_the_message_found_is(incident_id, SOME_WORDS))


def _none_to_understand_at(now: datetime) -> Assertion[object]:
    def assertion(_: object) -> bool:
        found = incident_conversation_over(connect_from_env).not_understood(now, EVERY_MESSAGE)

        if found:
            raise AssertionError(f"Expected no message to understand at {now}, and {found} were.")

        return True

    return assertion


def _the_message_found_is(incident_id: str, text: str) -> Assertion[ThreadMessage | None]:
    def assertion(written: ThreadMessage | None) -> bool:
        found = (written.incident_id, written.text) if written is not None else None

        if found != (incident_id, text):
            raise AssertionError(
                f"Expected the message found to be {(incident_id, text)}, and it was {found}."
            )

        return True

    return assertion
