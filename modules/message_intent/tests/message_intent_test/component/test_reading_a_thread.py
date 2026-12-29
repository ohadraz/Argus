"""The thread's reader, whole: `IntentReader` as its process holds it, over a
real record.

Each part has a suite of its own, where the record is stood in for. These are
about the parts joined: what each look says it did, over what the record really
holds. The process rests between looks on that word alone, so a look that says
it did something when it did nothing never lets it rest. And that two readers over
one record, as while a new copy replaces the old one, share the work.
The model is stood in for: what a message means is its business, and that it was
asked is all these need.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from unittest.mock import Mock, create_autospec

import pytest
from agent_runtime import LLMClient, OutOfTime, ToolCall, Turn
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    calling,
    the_answer_was,
    these_were_collected,
)
from conversation_contract import Meaning, ThreadMessage
from core import utc_now
from core.models import Alert, Reference, a_chat_message
from incident_record import (
    calls_into,
    incident_conversation_over,
    incident_reads_over,
    ingest_a_message,
)
from incident_record.repository import incidents
from message_intent import SUBMIT_ANSWER, IntentReader
from message_intent.answering import ANSWER_FIELD, RESTS_ON_FIELD, SILENT_FIELD
from message_intent.prompting import MEANING_FIELD, SUBMIT_TOOL_NAME
from message_intent.retrying import LONGEST_ASKED
from postgres import connect_from_env

from message_intent_test.framework.builders import a_model_never_asked

DONT_CARE_ALERT: Final = Alert(service="dont-care-service", alert_name="DontCareAlert")
DONT_CARE_MESSAGE: Final = a_chat_message("Slack", "C-dont-care", "1760000100.000200")
ANOTHER_MESSAGE: Final = a_chat_message("Slack", "C-dont-care", "1760000200.000200")
DONT_CARE_PERSON: Final = "U-dont-care"
DONT_CARE_WORDS: Final = "dont care"
DONT_CARE_TIME: Final = datetime(2026, 10, 11, 14, 11, tzinfo=UTC)
DONT_CARE_CALL_ID: Final = "dont-care"
DONT_CARE_TOKENS: Final = 0
# More messages than any case here has.
A_FEW: Final = 10


@pytest.mark.component
def test_a_look_with_nothing_to_read_says_it_was_done_with_nothing(
    a_clean_database: None
) -> None:
    # Said to have done something, it is looked at again at once: the process
    # never rests, and asks the database the same question for ever.
    Scenario() \
        .given(a_reader := _a_reader(classifying=a_model_never_asked(),
                                     answering=a_model_never_asked())) \
        .when(lambda: (a_reader.understand(), a_reader.answer())) \
        .then(the_answer_was((False, False)))


@pytest.mark.component
def test_a_message_is_understood_once(a_clean_database: None) -> None:
    dont_care_meaning = Meaning.OTHER

    Scenario() \
        .given(calling(_an_incident_with_a_message),
               a_reader := _a_reader(classifying=_a_model_reading_it_as(dont_care_meaning),
                                     answering=a_model_never_asked())) \
        .when(lambda: (a_reader.understand(), a_reader.understand())) \
        .then(the_answer_was((True, False)))


@pytest.mark.component
def test_a_question_is_answered_once_and_only_after_it_is_understood(
    a_clean_database: None
) -> None:
    Scenario() \
        .given(calling(_an_incident_with_a_message),
               a_reader := _a_reader(classifying=_a_model_reading_it_as(Meaning.QUESTION),
                                     answering=_a_model_finding_the_record_silent())) \
        .when(lambda: (a_reader.answer(), a_reader.understand(),
                       a_reader.answer(), a_reader.answer())) \
        .then(the_answer_was((False, True, True, False)))


@pytest.mark.component
def test_a_message_that_could_not_be_understood_has_the_failure_counted_against_it(
    a_clean_database: None
) -> None:
    # Counted against anything else, it is never given up: the model is asked again
    # for ever, and what was written after it in its thread waits behind it.
    some_failure = RuntimeError("the model did not answer")

    Scenario() \
        .given(calling(_an_incident_with_a_message),
               a_reader := _a_reader(classifying=_a_model_failing_with(some_failure),
                                     answering=a_model_never_asked())) \
        .when(lambda: (a_reader.understand(), _the_failures_counted())) \
        .then(the_answer_was((False, 1)))


@pytest.mark.component
def test_a_model_too_slow_to_answer_is_not_counted_against_the_message(
    a_clean_database: None
) -> None:
    # A slow hour at the provider is met by every message alike. Counted, it takes five
    # slow answers to give up on what a person wrote.
    Scenario() \
        .given(calling(_an_incident_with_a_message),
               a_reader := _a_reader(
                   classifying=_a_model_failing_with(OutOfTime("no answer in time")),
                   answering=a_model_never_asked()
               )) \
        .when(lambda: (a_reader.understand(), _the_failures_counted())) \
        .then(the_answer_was((False, 0)))


@pytest.mark.component
def test_a_message_is_no_other_readers_for_as_long_as_the_model_may_take(
    a_clean_database: None
) -> None:
    # Its claim run out while the model is still asked, a second reader finds it and asks
    # as well: both are paid for.
    found_by_another = Kept[list[ThreadMessage]]()
    a_model = _a_model_reading_it_as(
        Meaning.OTHER,
        meanwhile=lambda: found_by_another.take(
            incident_conversation_over(connect_from_env).not_understood(
                utc_now() + LONGEST_ASKED, A_FEW)
        )
    )

    Scenario() \
        .given(calling(_an_incident_with_a_message),
               a_reader := _a_reader(classifying=a_model, answering=a_model_never_asked())) \
        .when(a_reader.understand) \
        .then(all_of(the_answer_was(expected=True),
                     these_were_collected(found_by_another, [[]])))


@pytest.mark.component
def test_a_message_another_reader_failed_at_meanwhile_is_not_asked_about_again(
    a_clean_database: None
) -> None:
    # Both found it, and it is no more due once one has tried it. Tried again at once, the
    # model is paid for twice, and one message uses up its tries twice as fast.
    another_model = _a_model_failing_with(RuntimeError("the model did not answer"))
    another_reader = _a_reader(classifying=another_model, answering=a_model_never_asked())
    a_model = _a_model_reading_it_as(Meaning.OTHER, meanwhile=another_reader.understand)

    Scenario() \
        .given(calling(_an_incident_with_a_message),
               calling(lambda: _an_incident_with_a_message(ANOTHER_MESSAGE)),
               a_reader := _a_reader(classifying=a_model, answering=a_model_never_asked())) \
        .when(a_reader.understand) \
        .then(_the_models_were_each_asked_once(a_model, another_model))


@pytest.mark.component
def test_a_question_another_reader_failed_at_meanwhile_is_not_asked_about_again(
    a_clean_database: None
) -> None:
    another_model = _a_model_failing_with(RuntimeError("the model did not answer"))
    another_reader = _a_reader(classifying=a_model_never_asked(), answering=another_model)
    a_model = _a_model_finding_the_record_silent(meanwhile=another_reader.answer)

    Scenario() \
        .given(calling(_an_incident_with_a_message),
               calling(lambda: _an_incident_with_a_message(ANOTHER_MESSAGE)),
               a_reader := _a_reader(classifying=_a_model_reading_it_as(Meaning.QUESTION),
                                     answering=a_model),
               calling(a_reader.understand)) \
        .when(a_reader.answer) \
        .then(_the_models_were_each_asked_once(a_model, another_model))


def _an_incident_with_a_message(message: Reference = DONT_CARE_MESSAGE) -> None:
    """An incident, and `message`, which a person wrote in its thread, committed."""
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=DONT_CARE_TIME)

    ingest_a_message(incident_id, message, DONT_CARE_PERSON, DONT_CARE_WORDS,
                     connect_from_env)


def _the_failures_counted() -> int | None:
    """How many failures to understand the message are counted against it, as whoever
    tries it next is told - which is once it is due again."""
    once_due = utc_now() + timedelta(hours=1)

    return incident_conversation_over(connect_from_env).understanding_put_off(
        DONT_CARE_MESSAGE, now=once_due, until=once_due
    )


def _the_models_were_each_asked_once(*models: Mock) -> Assertion[object]:
    def assertion(_: object) -> bool:
        asked = [model.converse.call_count for model in models]

        if asked != [1] * len(models):
            raise AssertionError(
                f"Expected each reader's model asked once, one message each, and they were "
                f"asked {asked} times."
            )

        return True

    return assertion


def _a_model_failing_with(failure: Exception) -> Mock:
    model: Mock = create_autospec(LLMClient, instance=True)
    model.converse.side_effect = failure

    return model


def _nothing_else() -> bool:
    """What happens while a model is asked, where the case is not about that."""
    return False


def _a_model_reading_it_as(meaning: Meaning,
                           meanwhile: Callable[[], object] = _nothing_else) -> Mock:
    """A model that says whatever it is shown meant `meaning`."""
    return _a_model_submitting(SUBMIT_TOOL_NAME, {MEANING_FIELD: str(meaning)}, meanwhile)


def _a_model_finding_the_record_silent(
    meanwhile: Callable[[], object] = _nothing_else
) -> Mock:
    """A model that answers whatever it is asked with that the record is silent."""
    return _a_model_submitting(SUBMIT_ANSWER.name, {ANSWER_FIELD: "", RESTS_ON_FIELD: [],
                                                    SILENT_FIELD: True}, meanwhile)


def _a_model_submitting(tool: str,
                        arguments: dict[str, Any],
                        meanwhile: Callable[[], object]) -> Mock:
    """A model that answers whatever it is asked by calling `tool`, `meanwhile`
    happening before it does."""
    answer = Turn(
        text="",
        tool_calls=[ToolCall(id=DONT_CARE_CALL_ID, name=tool, arguments=arguments)],
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    )

    def answered(*_: object, **__: object) -> Turn:
        meanwhile()

        return answer

    model: Mock = create_autospec(LLMClient, instance=True)
    model.converse.side_effect = answered

    return model


def _a_reader(*, classifying: LLMClient, answering: LLMClient) -> IntentReader:
    """The reader over the suite's database, asking `classifying` what a message
    meant and `answering` what a question's answer is."""
    return IntentReader(conversation=incident_conversation_over(connect_from_env),
                        reads=incident_reads_over(connect_from_env),
                        recorder=calls_into(connect_from_env),
                        classifying_for=lambda _: classifying,
                        answering_for=lambda _: answering,
                        person_named=lambda _: None)
