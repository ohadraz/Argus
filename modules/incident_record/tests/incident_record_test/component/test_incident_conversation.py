"""What people wrote in an incident's thread, and what Argus made of it, kept
through the conversation's role.

A message nobody has understood is found by the reader of people's messages;
once understood, it is not found again. What it was understood to mean, what
its writer is called and the ending they were offered are kept in one write with
the lines telling them: an offer that could not be told leaves the message not
understood, while a missing line saying it was understood costs that line. A
question understood awaits its answer until the answer is given, and the answer
is told in the write that says so - once, however often it is given, and not at
all where that write fails. A message or a question the reader failed at
is not found again until it is due, and the role says how it has failed so far.
The message a press answers is found by its own name. Built over connections,
the role opens nothing until asked, and keeps what it writes once it has
answered.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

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
from core import new_id
from core.events import (
    MessageUnderstood,
    Offered,
    QuestionAnswered,
    ResolutionOffered,
    WithdrawalOffered,
)
from core.models import (
    Alert,
    FailedSoFar,
    IncidentStatus,
    Meaning,
    OfferedEnding,
    ThreadMessage,
    a_chat_message,
)
from incident_record import (
    incident_conversation_on,
    incident_conversation_over,
    incident_reads_over,
    ingest_a_message,
)
from postgres import connect_from_env
from psycopg.errors import ForeignKeyViolation

from incident_record_test.framework.builders import an_incident_created_for
from incident_record_test.framework.opening import connections_never_opened, it_was_built

DONT_CARE_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")
THE_CHAT_PLATFORM = "Slack"
SOME_MESSAGE = a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", "1760000100.000200")
SOME_PERSON = "U-some-person"
SOME_NAME = "Some Person"
SOME_WORDS = "rolled the flag back by hand, we're fine"
SOME_MEANING = Meaning.INFORMATION
SOME_ANSWER = "The checkout flag was reverted at 12:05, and errors fell after it."
# More than any case here has written.
EVERY_MESSAGE = 10
# A moment the reader looks at. Whether a message is due depends on when it is
# to be tried again, not on when it was written.
SOME_NOW = datetime(2026, 10, 11, 2, 0, tzinfo=UTC)
SOME_WHILE = timedelta(seconds=30)


@pytest.mark.component
def test_a_message_nobody_understood_is_one_to_understand() -> None:
    incident_id = _an_incident_with_a_message()

    with connect_from_env() as conn:
        Scenario() \
            .when(lambda: incident_conversation_on(conn).not_understood(SOME_NOW,
                                                                        EVERY_MESSAGE)) \
            .then(_the_messages_are([(incident_id, SOME_MESSAGE.value)]))


@pytest.mark.component
def test_a_message_understood_is_not_one_to_understand_again() -> None:
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(_understood_in(incident_id)))) \
        .when(lambda: conversation.not_understood(SOME_NOW, EVERY_MESSAGE)) \
        .then(the_answer_was([]))


@pytest.mark.component
def test_a_message_understood_is_kept_with_what_its_writer_is_called() -> None:
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .when(lambda: conversation.understood(_understood_in(incident_id),
                                              person_name=SOME_NAME)) \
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
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)
    an_understanding = _understood_in(incident_id, meaning)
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
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)
    an_offer_the_account_refuses = _an_offer_in(new_id(), ResolutionOffered)

    Scenario() \
        .when(attempting(lambda: conversation.understood(
            _understood_in(incident_id, Meaning.RESOLVE), person_name=SOME_NAME,
            offer=an_offer_the_account_refuses))) \
        .then(all_of(
            an_error_was_raised(ForeignKeyViolation),
            _these_are_to_be_understood([(incident_id, SOME_MESSAGE.value)]),
            _the_message_is_kept_as(None, None, None),
            _what_was_made_of_it_is_told_as(incident_id, [])
        ))


@pytest.mark.component
def test_a_message_understood_that_could_not_be_told_keeps_its_meaning_and_its_offer() -> None:
    # The record is the work and that line the account of it, so the line may
    # go missing alone: neither the walk waiting on the message nor the person
    # owed the offer waits on it.
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)
    an_understanding_the_account_refuses = _understood_in(new_id(), Meaning.RESOLVE)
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
def test_a_message_that_could_not_be_understood_says_so_and_is_not_one_to_understand_yet() -> None:
    _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .when(lambda: conversation.not_understood_yet(SOME_MESSAGE, counted=True, now=SOME_NOW,
                                                      retry_at=SOME_NOW + SOME_WHILE)) \
        .then(all_of(
            the_answer_was(FailedSoFar(counted=1, since=SOME_NOW)),
            _none_to_understand_at(SOME_NOW)
        ))


@pytest.mark.component
def test_a_question_understood_awaits_its_answer() -> None:
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(
            _understood_in(incident_id, Meaning.QUESTION)))) \
        .when(lambda: conversation.awaiting_an_answer(SOME_NOW, EVERY_MESSAGE)) \
        .then(_the_messages_are([(incident_id, SOME_MESSAGE.value)]))


@pytest.mark.component
def test_a_message_understood_as_anything_but_a_question_awaits_no_answer() -> None:
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(_understood_in(incident_id)))) \
        .when(lambda: conversation.awaiting_an_answer(SOME_NOW, EVERY_MESSAGE)) \
        .then(the_answer_was([]))


@pytest.mark.component
def test_a_question_that_could_not_be_answered_says_so_and_is_not_one_to_answer_yet() -> None:
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(
            _understood_in(incident_id, Meaning.QUESTION)))) \
        .when(lambda: conversation.not_answered_yet(SOME_MESSAGE, counted=True, now=SOME_NOW,
                                                    retry_at=SOME_NOW + SOME_WHILE)) \
        .then(all_of(
            the_answer_was(FailedSoFar(counted=1, since=SOME_NOW)),
            _nothing_awaits_an_answer()
        ))


@pytest.mark.component
def test_a_question_answered_twice_is_told_its_answer_once_and_awaits_no_more() -> None:
    # Two looks can answer one question - a process restarted mid-answer, or two
    # running at once - each with an answer of its own. Only the write that
    # found it still awaiting tells it.
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(
            calling(lambda: conversation.understood(
            _understood_in(incident_id, Meaning.QUESTION))),
            calling(lambda: conversation.answered(SOME_MESSAGE, _the_answer_in(incident_id)))
        ) \
        .when(lambda: conversation.answered(SOME_MESSAGE, _the_answer_in(incident_id))) \
        .then(all_of(
            _the_answers_told_are(incident_id, [SOME_ANSWER]),
            _nothing_awaits_an_answer()
        ))


@pytest.mark.component
def test_a_question_answered_with_nothing_is_told_nothing_and_awaits_no_more() -> None:
    # A question about an incident with no record to answer from: there is
    # nothing to say, and it is not to be asked again on every look.
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)

    Scenario() \
        .given(calling(lambda: conversation.understood(
            _understood_in(incident_id, Meaning.QUESTION)))) \
        .when(lambda: conversation.answered(SOME_MESSAGE, None)) \
        .then(all_of(
            _the_answers_told_are(incident_id, []),
            _nothing_awaits_an_answer()
        ))


@pytest.mark.component
def test_an_answer_that_could_not_be_told_leaves_the_question_awaiting_it() -> None:
    # The answer is the whole of what the write is for, so one that cannot be
    # recorded takes the write with it, and the next look answers again. An
    # answer to an incident nobody opened is one the account refuses.
    incident_id = _an_incident_with_a_message()
    conversation = incident_conversation_over(connect_from_env)
    an_answer_the_account_refuses = _the_answer_in(new_id())

    Scenario() \
        .given(calling(lambda: conversation.understood(
            _understood_in(incident_id, Meaning.QUESTION)))) \
        .when(attempting(lambda: conversation.answered(SOME_MESSAGE,
                                                       an_answer_the_account_refuses))) \
        .then(_these_await_an_answer([(incident_id, SOME_MESSAGE.value)]))


@pytest.mark.component
def test_a_message_is_found_by_its_own_name() -> None:
    incident_id = _an_incident_with_a_message()

    Scenario() \
        .when(lambda: incident_conversation_over(connect_from_env).message(SOME_MESSAGE)) \
        .then(_the_message_found_is(incident_id, SOME_WORDS))


@pytest.mark.component
def test_the_conversation_over_connections_opens_nothing_when_built() -> None:
    Scenario() \
        .when(lambda: incident_conversation_over(connections_never_opened())) \
        .then(it_was_built())


def _an_incident_with_a_message() -> str:
    """An incident, and one message a person wrote in its thread, committed."""
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)

    ingest_a_message(incident_id, SOME_MESSAGE, SOME_PERSON, SOME_WORDS, connect_from_env)

    return incident_id


def _understood_in(incident_id: str, meaning: Meaning = SOME_MEANING) -> MessageUnderstood:
    """SOME_MESSAGE understood to mean `meaning`, told of in this incident."""
    return MessageUnderstood(incident_id=incident_id, message=SOME_MESSAGE, meaning=meaning)


def _an_offer_in(incident_id: str,
                 kind: type[ResolutionOffered] | type[WithdrawalOffered]) -> Offered:
    """An offer of this kind to whoever wrote SOME_MESSAGE, told of in this
    incident."""
    return kind(incident_id=incident_id, message=SOME_MESSAGE, person_id=SOME_PERSON,
                person_name=SOME_NAME, said=SOME_WORDS)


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
        return _the_messages_are(expected)(
            incident_conversation_over(connect_from_env).not_understood(SOME_NOW, EVERY_MESSAGE)
        )

    return assertion


def _nothing_awaits_an_answer() -> Assertion[object]:
    return _these_await_an_answer([])


def _these_await_an_answer(expected: list[tuple[str, str]]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        awaiting = [(written.incident_id, written.message.value) for written
                    in incident_conversation_over(connect_from_env).awaiting_an_answer(
                        SOME_NOW, EVERY_MESSAGE)]

        if awaiting != expected:
            raise AssertionError(
                f"Expected {expected} to await an answer, and {awaiting} did."
            )

        return True

    return assertion


def _none_to_understand_at(now: datetime) -> Assertion[object]:
    def assertion(_: object) -> bool:
        found = incident_conversation_over(connect_from_env).not_understood(now, EVERY_MESSAGE)

        if found:
            raise AssertionError(f"Expected no message to understand at {now}, and {found} were.")

        return True

    return assertion


def _the_messages_are(expected: list[tuple[str, str]]) -> Assertion[list[ThreadMessage]]:
    def assertion(messages: list[ThreadMessage]) -> bool:
        found = [(written.incident_id, written.message.value) for written in messages]

        if found != expected:
            raise AssertionError(
                f"Expected the messages nobody understood to be {expected}, and they "
                f"were {found}."
            )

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
