"""The thread's reader, whole: `IntentReader` as its process holds it, over a
real record.

Each part has a suite of its own, where the record is stood in for. These are
about the parts joined: what each look says it did, over what the record really
holds. The process rests between looks on that word alone, so a look that says
it did something when it did nothing never lets it rest.
The model is stood in for: what a message means is its business, and that it was
asked is all these need.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Final
from unittest.mock import Mock, create_autospec

import pytest
from agent_runtime import LLMClient, ToolCall, Turn
from argus_testkit import Scenario, calling, the_answer_was
from conversation_contract import Meaning
from core.models import Alert, a_chat_message
from incident_record import incident_conversation_over, ingest_a_message
from incident_record.repository import incidents
from message_intent import SUBMIT_ANSWER, IntentReader
from message_intent.answering import ANSWER_FIELD, RESTS_ON_FIELD, SILENT_FIELD
from message_intent.prompting import MEANING_FIELD, SUBMIT_TOOL_NAME
from postgres import connect_from_env

from message_intent_test.framework.builders import a_model_never_asked

DONT_CARE_ALERT: Final = Alert(service="dont-care-service", alert_name="DontCareAlert")
DONT_CARE_MESSAGE: Final = a_chat_message("Slack", "C-dont-care", "1760000100.000200")
DONT_CARE_PERSON: Final = "U-dont-care"
DONT_CARE_WORDS: Final = "dont care"
DONT_CARE_TIME: Final = datetime(2026, 10, 11, 14, 11, tzinfo=UTC)
DONT_CARE_CALL_ID: Final = "dont-care"
DONT_CARE_TOKENS: Final = 0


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


def _an_incident_with_a_message() -> None:
    """An incident, and one message a person wrote in its thread, committed."""
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=DONT_CARE_TIME)

    ingest_a_message(incident_id, DONT_CARE_MESSAGE, DONT_CARE_PERSON, DONT_CARE_WORDS,
                     connect_from_env)


def _the_failures_counted() -> int | None:
    """How many failures to understand the message are counted against it."""
    return incident_conversation_over(connect_from_env).understanding_put_off(
        DONT_CARE_MESSAGE, DONT_CARE_TIME
    )


def _a_model_failing_with(failure: Exception) -> Mock:
    model: Mock = create_autospec(LLMClient, instance=True)
    model.converse.side_effect = failure

    return model


def _a_model_reading_it_as(meaning: Meaning) -> Mock:
    """A model that says whatever it is shown meant `meaning`."""
    return _a_model_submitting(SUBMIT_TOOL_NAME, {MEANING_FIELD: str(meaning)})


def _a_model_finding_the_record_silent() -> Mock:
    """A model that answers whatever it is asked with that the record is silent."""
    return _a_model_submitting(SUBMIT_ANSWER.name, {ANSWER_FIELD: "", RESTS_ON_FIELD: [],
                                                    SILENT_FIELD: True})


def _a_model_submitting(tool: str, arguments: dict[str, Any]) -> Mock:
    """A model that answers whatever it is asked by calling `tool`."""
    model: Mock = create_autospec(LLMClient, instance=True)
    model.converse.return_value = Turn(
        text="",
        tool_calls=[ToolCall(id=DONT_CARE_CALL_ID, name=tool, arguments=arguments)],
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    )

    return model


def _a_reader(*, classifying: LLMClient, answering: LLMClient) -> IntentReader:
    """The reader over the suite's database, asking `classifying` what a message
    meant and `answering` what a question's answer is."""
    return IntentReader(connections=connect_from_env,
                        classifying_for=lambda _: classifying,
                        answering_for=lambda _: answering,
                        person_named=lambda _: None)
