"""A malformed answer, asked for once more.

What the wrapper adds, and nothing the client inside it does: which failure is
asked about again and which are not, that the second request is the first one with
the answer and what did not fit in it, and that a caller keeping a budget or a
clock is told about both.
"""

from __future__ import annotations

import logging
from unittest.mock import Mock, call, create_autospec

import pytest
from agent_runtime import (
    AnswerMalformed,
    AnswerTruncated,
    Ask,
    EndingUnknown,
    LLMClient,
    Misfit,
    ModelDidNotAnswer,
    ModelRefused,
    ModelUnavailable,
    OutOfTime,
    RetriedLLMClient,
    ToolCall,
    ToolDefinition,
    ToolResult,
    ToolResults,
    Transcript,
    Turn,
    TurnPaused,
)
from argus_testkit import (
    Assertion,
    Scenario,
    a_clock_reading,
    all_of,
    attempting,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from argus_testkit.logs import one_record_was_logged

from agent_runtime_test.framework.llm import a_turn_that_said

SOME_TRANSCRIPT: Transcript = [Ask(text="some question")]
SOME_TOOLS = [ToolDefinition(name="some_tool", description="Does something.",
                             properties={}, required=[])]
DONT_CARE_REASON = "dont care"
NO_BOUND = None


@pytest.mark.unit
def test_an_answer_that_did_not_fit_its_schema_is_asked_for_once_more() -> None:
    # Its provider refused it, so there is no answer to send back and nothing to
    # say of one: the same request over, word for word.
    the_request = call(SOME_TRANSCRIPT, SOME_TOOLS, within=NO_BOUND)

    Scenario() \
        .given(
            a_client := _a_client_answering(_malformed(), _a_turn_costing())
        ) \
        .when(
            lambda: RetriedLLMClient(a_client).converse(SOME_TRANSCRIPT, SOME_TOOLS)
        ) \
        .then(
            _it_was_asked(a_client, the_request, the_request)
        )


@pytest.mark.unit
def test_an_answer_that_did_not_fit_is_sent_back_with_what_did_not() -> None:
    # A model asked the same thing over has only chance to do better by; told
    # which places did not fit, it has those. A result for every call, since a
    # provider goes on with a conversation only once each is answered. The first
    # request is untouched, and so is the caller's own transcript.
    some_call_id, some_other_call_id = "call-1", "call-2"
    some_places = ["submit_fix: files[3].content is missing",
                   "submit_fix: summary is a number, not a string"]
    what_the_model_wrote = _a_turn_calling(some_call_id, some_other_call_id)
    the_correction = ("This answer does not fit the schema of the tool it calls, and nothing in "
                      "it was used:\n"
                      "  - submit_fix: files[3].content is missing\n"
                      "  - submit_fix: summary is a number, not a string\n"
                      "Answer again, whole.")

    Scenario() \
        .given(
            a_client := _a_client_answering(
                _malformed(misfit=Misfit(written=what_the_model_wrote, places=some_places)),
                _a_turn_costing())
        ) \
        .when(
            lambda: RetriedLLMClient(a_client).converse(SOME_TRANSCRIPT, SOME_TOOLS)
        ) \
        .then(
            _it_was_asked(
                a_client,
                call(SOME_TRANSCRIPT, SOME_TOOLS, within=NO_BOUND),
                call([*SOME_TRANSCRIPT, what_the_model_wrote, ToolResults(results=[
                    ToolResult(call_id=some_call_id, content=the_correction, failed=True),
                    ToolResult(call_id=some_other_call_id, content=the_correction, failed=True)
                ])], SOME_TOOLS, within=NO_BOUND)
            )
        )


@pytest.mark.unit
def test_the_answer_says_what_the_attempt_before_it_was_billed() -> None:
    # Beside its own counts, which stay as they came: they say how long the
    # conversation is, and an agent works out from them what its next turn will
    # cost. The cache counts are parts of the input, so they add nothing.
    some_failed_attempt = _a_turn_costing(input_tokens=3_104, output_tokens=900,
                                          cache_read_tokens=1_200, cache_write_tokens=640)
    some_answer = _a_turn_costing(input_tokens=3_104, output_tokens=410,
                                  cache_read_tokens=1_840)
    what_the_failure_cost = some_failed_attempt.input_tokens + some_failed_attempt.output_tokens

    Scenario() \
        .given(
            a_client := _a_client_answering(_malformed(some_failed_attempt), some_answer)
        ) \
        .when(
            lambda: RetriedLLMClient(a_client).converse(SOME_TRANSCRIPT, SOME_TOOLS)
        ) \
        .then(
            the_answer_was(some_answer.model_copy(
                update={"failed_attempt_tokens": what_the_failure_cost}))
        )


@pytest.mark.unit
@pytest.mark.parametrize("failure", [AnswerMalformed, ModelRefused, AnswerTruncated])
def test_a_second_failure_reaches_the_caller_saying_what_the_first_was_billed(
        failure: type[ModelDidNotAnswer]) -> None:
    # Whichever way the second fails, and asked no third time: an answer that
    # failed its schema twice is more likely the schema's fault than chance's.
    some_failed_attempt = _a_turn_costing(input_tokens=3_104, output_tokens=900)
    another_failed_attempt = _a_turn_costing(input_tokens=3_104, output_tokens=410)
    the_second_failure = failure(DONT_CARE_REASON, another_failed_attempt)
    what_the_first_cost = some_failed_attempt.input_tokens + some_failed_attempt.output_tokens

    Scenario() \
        .given(
            a_client := _a_client_answering(_malformed(some_failed_attempt), the_second_failure)
        ) \
        .when(
            attempting(lambda: (RetriedLLMClient(a_client)
                                .converse(SOME_TRANSCRIPT, SOME_TOOLS)))
        ) \
        .then(
            all_of(
                the_same_error_reached_the_caller(the_second_failure),
                _it_was_billed(another_failed_attempt.model_copy(
                    update={"failed_attempt_tokens": what_the_first_cost}))
            )
        )


@pytest.mark.unit
def test_the_second_attempt_is_given_what_the_first_left() -> None:
    # The caller's bound is on its answer, however many calls that takes.
    some_seconds_given = 120.0
    some_seconds_taken = 45.0
    the_seconds_left = some_seconds_given - some_seconds_taken

    Scenario() \
        .given(
            a_client := _a_client_answering(_malformed(), _a_turn_costing())
        ) \
        .when(
            lambda: (RetriedLLMClient(a_client, now=a_clock_reading(0.0, some_seconds_taken))
                     .converse(SOME_TRANSCRIPT, SOME_TOOLS, within=some_seconds_given))
        ) \
        .then(
            _it_was_asked(
                a_client,
                call(SOME_TRANSCRIPT, SOME_TOOLS, within=some_seconds_given),
                call(SOME_TRANSCRIPT, SOME_TOOLS, within=the_seconds_left)
            )
        )


@pytest.mark.unit
def test_an_attempt_that_left_no_time_is_not_followed_by_another() -> None:
    some_seconds_given = 120.0
    the_first_failure = _malformed()

    Scenario() \
        .given(
            a_client := _a_client_answering(the_first_failure)
        ) \
        .when(
            attempting(
                lambda: (RetriedLLMClient(a_client, now=a_clock_reading(0.0, some_seconds_given))
                         .converse(SOME_TRANSCRIPT, SOME_TOOLS, within=some_seconds_given))
            )
        ) \
        .then(
            all_of(
                the_same_error_reached_the_caller(the_first_failure),
                _it_was_asked(a_client, call(SOME_TRANSCRIPT, SOME_TOOLS,
                                             within=some_seconds_given))
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    ModelRefused(DONT_CARE_REASON),
    AnswerTruncated(DONT_CARE_REASON),
    TurnPaused(DONT_CARE_REASON),
    EndingUnknown(DONT_CARE_REASON),
    OutOfTime(DONT_CARE_REASON),
    ModelUnavailable(DONT_CARE_REASON)
], ids=["refused", "truncated", "paused", "unknown", "out-of-time", "unavailable"])
def test_no_other_failure_is_asked_about_again(failure: Exception) -> None:
    # The same request gets the same refusal, and runs out of the same room.
    Scenario() \
        .given(
            a_client := _a_client_answering(failure)
        ) \
        .when(
            attempting(lambda: (RetriedLLMClient(a_client)
                                .converse(SOME_TRANSCRIPT, SOME_TOOLS)))
        ) \
        .then(
            all_of(
                the_same_error_reached_the_caller(failure),
                _it_was_asked(a_client, call(SOME_TRANSCRIPT, SOME_TOOLS, within=NO_BOUND))
            )
        )


@pytest.mark.unit
def test_an_answer_that_came_is_handed_back_as_it_was() -> None:
    some_answer = a_turn_that_said("some answer that fits")

    Scenario() \
        .given(
            a_client := _a_client_answering(some_answer)
        ) \
        .when(
            lambda: RetriedLLMClient(a_client).converse(SOME_TRANSCRIPT, SOME_TOOLS)
        ) \
        .then(
            all_of(
                the_answer_was(some_answer),
                _it_was_asked(a_client, call(SOME_TRANSCRIPT, SOME_TOOLS, within=NO_BOUND))
            )
        )


@pytest.mark.unit
def test_asking_again_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    # A schema the model often cannot fit shows as a cost before it shows as a
    # failure, and this is where.
    Scenario() \
        .given(
            a_client := _a_client_answering(_malformed(), _a_turn_costing())
        ) \
        .when(
            lambda: RetriedLLMClient(a_client).converse(SOME_TRANSCRIPT, SOME_TOOLS)
        ) \
        .then(
            one_record_was_logged(caplog, "agent_runtime.retried_client", logging.WARNING,
                                  "model answer did not fit its schema, asking again")
        )


def _a_client_answering(*answers: Turn | Exception) -> Mock:
    """A client answering each call with the next of these, raising where it is
    an error."""
    client: Mock = create_autospec(LLMClient, instance=True)
    client.converse.side_effect = list(answers)

    return client


def _malformed(billed: Turn | None = None, *, misfit: Misfit | None = None) -> AnswerMalformed:
    """An answer that did not fit: refused by its provider, where no `misfit`
    says what the model wrote."""
    return AnswerMalformed(DONT_CARE_REASON, billed, misfit)


def _a_turn_calling(*call_ids: str) -> Turn:
    """A turn making one call under each of these ids."""
    dont_care_text = "dont care what it said"

    return Turn(text=dont_care_text, input_tokens=1, output_tokens=1,
                tool_calls=[ToolCall(id=one, name="submit_fix", arguments={})
                            for one in call_ids])


def _a_turn_costing(*,
                    input_tokens: int = 1,
                    output_tokens: int = 1,
                    cache_read_tokens: int = 0,
                    cache_write_tokens: int = 0) -> Turn:
    dont_care_text = "dont care what it said"

    return Turn(text=dont_care_text, tool_calls=[],
                input_tokens=input_tokens, output_tokens=output_tokens,
                cache_read_tokens=cache_read_tokens, cache_write_tokens=cache_write_tokens)


def _it_was_asked(client: Mock, *requests: object) -> Assertion[object]:
    """That the client was asked exactly these, in this order."""
    def assertion(_: object) -> bool:
        if client.converse.call_args_list != list(requests):
            raise AssertionError(
                f"Expected the client asked {list(requests)}, and it was asked "
                f"{client.converse.call_args_list}."
            )

        return True

    return assertion


def _it_was_billed(expected: Turn) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ModelDidNotAnswer) or raised.billed != expected:
            raise AssertionError(
                f"Expected a failure billed [{expected}], got [{raised!r}] billed "
                f"[{getattr(raised, 'billed', None)}]."
            )

        return True

    return assertion
