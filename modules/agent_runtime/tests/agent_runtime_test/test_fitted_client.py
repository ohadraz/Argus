"""A turn whose tool calls do not fit the tools they name, taken as no answer.

What fits, and what is read as fitting, is `test_fitting`'s. Here: that a turn
that fits is handed on as it came, that one read from text keeps what the model
wrote beside the reading, what is said, carried and billed of one that still
does not fit, and that the call itself goes through unchanged.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest
from agent_runtime import (
    AnswerMalformed,
    Ask,
    Misfit,
    ToolCall,
    ToolDefinition,
    Transcript,
    Turn,
)
from agent_runtime.fitted_client import FittedLLMClient
from argus_testkit import Assertion, Scenario, all_of, attempting, the_answer_was
from argus_testkit.logs import one_record_was_logged

from agent_runtime_test.framework.llm import AClientThatAnswers, a_client_that_answers

SOME_TRANSCRIPT: Transcript = [Ask(text="some question")]
SOME_TOOL = ToolDefinition(name="submit_answer", description="Takes the answer.",
                           properties={"answer": {"type": "string"}}, required=["answer"])
WHAT_FITS = {"answer": "some answer"}
WHAT_DOES_NOT: dict[str, Any] = {}

# A tool asking for a list, and a list for it.
A_TOOL_TAKING_A_LIST = ToolDefinition(
    name="submit_files", description="Takes the files.",
    properties={"why": {"type": "string"},
                "files": {"type": "array", "items": {"type": "string"}}},
    required=["why", "files"])
SOME_REASON = "some reason nobody else gives"
SOME_FILES = ["src/io_shop/pricing.py"]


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
def test_a_text_holding_what_was_asked_for_is_handed_on_read_and_kept_as_written() -> None:
    # The agent reads the list, and the model is sent back what it wrote.
    written = {"why": SOME_REASON, "files": json.dumps(SOME_FILES)}
    some_turn = _a_turn(_a_call(A_TOOL_TAKING_A_LIST.name, written),
                        _a_call(SOME_TOOL.name, WHAT_FITS))

    Scenario() \
        .given(
            a_client := a_client_that_answers(some_turn)
        ) \
        .when(
            lambda: FittedLLMClient(a_client).converse(SOME_TRANSCRIPT,
                                                       [A_TOOL_TAKING_A_LIST, SOME_TOOL])
        ) \
        .then(
            the_answer_was(some_turn.model_copy(update={"tool_calls": [
                _a_call(A_TOOL_TAKING_A_LIST.name, {"why": SOME_REASON, "files": SOME_FILES},
                        as_written=written),
                _a_call(SOME_TOOL.name, WHAT_FITS)
            ]})))


@pytest.mark.unit
def test_an_answer_read_from_text_is_logged_without_what_it_said(
        caplog: pytest.LogCaptureFixture) -> None:
    # A schema a model often answers in text is worth seeing, and which argument
    # it was says so; the value may be anything at all.
    Scenario() \
        .given(
            a_client := a_client_that_answers(_a_turn(
                _a_call(A_TOOL_TAKING_A_LIST.name,
                        {"why": SOME_REASON, "files": json.dumps(SOME_FILES)})))
        ) \
        .when(
            lambda: FittedLLMClient(a_client).converse(SOME_TRANSCRIPT, [A_TOOL_TAKING_A_LIST])
        ) \
        .then(all_of(
            one_record_was_logged(caplog, "agent_runtime.fitted_client", logging.WARNING,
                                  "tool arguments that came as text were read"),
            _the_log_said(caplog, tool=A_TOOL_TAKING_A_LIST.name, arguments=["files"]),
            _the_log_never_said(caplog, SOME_REASON, *SOME_FILES)
        ))


@pytest.mark.unit
def test_a_turn_with_a_call_that_does_not_fit_is_malformed_and_billed() -> None:
    # One such call is enough: the turn is answered whole or not at all. Billed
    # as it was, with nothing it said in what was billed, as every other
    # non-answer is; what it said goes beside, to be sent back with the places
    # that did not fit.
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
                                cache_write_tokens=some_turn.cache_write_tokens)),
            _it_did_not_fit(Misfit(written=some_turn,
                                   places=["submit_answer: answer is missing"]))
        ))


@pytest.mark.unit
def test_a_turn_partly_read_from_text_and_still_unfit_is_carried_as_the_model_wrote_it() -> None:
    # What goes back to a model is its own answer, and not a reading of it.
    some_turn = _a_turn(_a_call(A_TOOL_TAKING_A_LIST.name, {"files": json.dumps(SOME_FILES)}))

    Scenario() \
        .given(
            a_client := a_client_that_answers(some_turn)
        ) \
        .when(
            attempting(lambda: FittedLLMClient(a_client).converse(SOME_TRANSCRIPT,
                                                                  [A_TOOL_TAKING_A_LIST]))
        ) \
        .then(
            _it_did_not_fit(Misfit(written=some_turn, places=["submit_files: why is missing"])))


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


def _a_call(tool: str, arguments: dict[str, Any],
            *, as_written: dict[str, Any] | None = None) -> ToolCall:
    return ToolCall(id="dont-care-id", name=tool, arguments=arguments, as_written=as_written)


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


def _it_did_not_fit(expected: Misfit) -> Assertion[object]:
    def assertion(outcome: object) -> bool:
        misfit = getattr(outcome, "misfit", None)
        if misfit != expected:
            raise AssertionError(f"Expected it to carry {expected!r}, got {misfit!r}")

        return True

    return assertion


def _the_log_said(caplog: pytest.LogCaptureFixture, **expected: object) -> Assertion[object]:
    def assertion(_: object) -> bool:
        said = [{name: getattr(record, name, None) for name in expected}
                for record in caplog.records]
        if said != [expected]:
            raise AssertionError(f"Expected one record saying {expected}, got {said}")

        return True

    return assertion


def _the_log_never_said(caplog: pytest.LogCaptureFixture, *values: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        said = [value for value in values
                for record in caplog.records if value in repr(vars(record))]
        if said:
            raise AssertionError(f"Expected none of what the model wrote logged, got {said}")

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
