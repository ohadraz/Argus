"""A turn whose tool calls do not fit the tools they name, taken as no answer.

What fits is `test_fitting`'s. Here: that a turn that does is handed on as it
came, what is said and billed of one that does not, and that the call itself
goes through unchanged.
"""

from __future__ import annotations

from typing import Any

import pytest
from agent_runtime import AnswerMalformed, Ask, ToolCall, ToolDefinition, Transcript, Turn
from agent_runtime.fitted_client import FittedLLMClient
from argus_testkit import Assertion, Scenario, all_of, attempting, the_answer_was

from agent_runtime_test.framework.llm import AClientThatAnswers, a_client_that_answers

SOME_TRANSCRIPT: Transcript = [Ask(text="some question")]
SOME_TOOL = ToolDefinition(name="submit_answer", description="Takes the answer.",
                           properties={"answer": {"type": "string"}}, required=["answer"])
WHAT_FITS = {"answer": "some answer"}
WHAT_DOES_NOT: dict[str, Any] = {}


@pytest.mark.unit
def test_a_turn_whose_calls_fit_is_handed_on_as_it_came() -> None:
    some_turn = _a_turn(_a_call(SOME_TOOL.name, WHAT_FITS))

    Scenario() \
        .given(
            a_client := a_client_that_answers(some_turn)
        ) \
        .when(
            lambda: FittedLLMClient(a_client).converse(SOME_TRANSCRIPT, [SOME_TOOL])
        ) \
        .then(
            the_answer_was(some_turn))


@pytest.mark.unit
def test_a_turn_with_a_call_that_does_not_fit_is_malformed_and_billed() -> None:
    # One such call is enough: the turn is answered whole or not at all. Billed
    # as it was, and carrying nothing it said, as every other non-answer is.
    some_turn = _a_turn(_a_call(SOME_TOOL.name, WHAT_FITS),
                        _a_call(SOME_TOOL.name, WHAT_DOES_NOT))

    Scenario() \
        .given(
            a_client := a_client_that_answers(some_turn)
        ) \
        .when(
            attempting(lambda: FittedLLMClient(a_client).converse(SOME_TRANSCRIPT, [SOME_TOOL]))
        ) \
        .then(all_of(
            _it_was_malformed("submit_answer: answer is missing"),
            _it_was_billed(Turn(text="", tool_calls=[],
                                input_tokens=some_turn.input_tokens,
                                output_tokens=some_turn.output_tokens,
                                cache_read_tokens=some_turn.cache_read_tokens,
                                cache_write_tokens=some_turn.cache_write_tokens))
        ))


@pytest.mark.unit
def test_a_call_to_a_tool_never_offered_is_handed_on() -> None:
    # There is no schema to hold it to, and each agent answers one in its own
    # words, which tell the model what it was offered.
    some_turn = _a_turn(_a_call("a_tool_nobody_offered", WHAT_DOES_NOT))

    Scenario() \
        .given(
            a_client := a_client_that_answers(some_turn)
        ) \
        .when(
            lambda: FittedLLMClient(a_client).converse(SOME_TRANSCRIPT, [SOME_TOOL])
        ) \
        .then(
            the_answer_was(some_turn))


@pytest.mark.unit
def test_the_client_inside_is_asked_what_was_asked_and_in_the_time_given() -> None:
    some_seconds = 12.5

    Scenario() \
        .given(
            a_client := a_client_that_answers(_a_turn())
        ) \
        .when(
            lambda: FittedLLMClient(a_client).converse(SOME_TRANSCRIPT, [SOME_TOOL],
                                                       within=some_seconds)
        ) \
        .then(
            _it_was_asked(a_client, SOME_TRANSCRIPT, [SOME_TOOL], within=some_seconds))


def _a_call(tool: str, arguments: dict[str, Any]) -> ToolCall:
    return ToolCall(id="dont-care-id", name=tool, arguments=arguments)


def _a_turn(*calls: ToolCall) -> Turn:
    """A turn making these calls, billed in counts that all differ."""
    return Turn(text="some words", reasoning="some reasoning", tool_calls=list(calls),
                input_tokens=3_104, output_tokens=410,
                cache_read_tokens=1_840, cache_write_tokens=640)


def _it_was_malformed(said: str) -> Assertion[object]:
    def assertion(outcome: object) -> bool:
        if not isinstance(outcome, AnswerMalformed) or said not in str(outcome):
            raise AssertionError(
                f"Expected a malformed answer saying [{said}], got {outcome!r}.")

        return True

    return assertion


def _it_was_billed(expected: Turn) -> Assertion[object]:
    def assertion(outcome: object) -> bool:
        billed = getattr(outcome, "billed", None)
        if billed != expected:
            raise AssertionError(f"Expected it to be billed {expected!r}, got {billed!r}.")

        return True

    return assertion


def _it_was_asked(client: AClientThatAnswers, transcript: Transcript,
                  tools: list[ToolDefinition], *, within: float) -> Assertion[object]:
    def assertion(_: object) -> bool:
        asked = (client.asked_about, client.offered, client.given)
        if asked != (transcript, tools, within):
            raise AssertionError(
                f"Expected it to be asked {(transcript, tools, within)}, got {asked}.")

        return True

    return assertion
