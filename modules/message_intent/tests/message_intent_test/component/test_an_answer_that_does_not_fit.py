"""A person's question answered through the client production builds, given an
answer that is not of the shape its tool asks for.

Joined because neither half says it alone: the client's suite knows no question,
and `answering`'s hands its reader turns nothing checked. What is pinned is that
the labels an answer rests on are read out of a text that holds them, and that an
answer short of them goes back to the model saying so.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from agent_runtime import (
    LLMClient,
    ModelPolicy,
    Reasoning,
    ToolCall,
    ToolDefinition,
    ToolResults,
    Transcript,
    Turn,
    build_llm_client,
)
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from message_intent.answering import (
    ANSWER_FIELD,
    ANSWER_TOOL_NAME,
    LINE_LABEL_PREFIX,
    RESTS_ON_FIELD,
    SILENT_FIELD,
    answer,
    answering_policy,
)
from narration import NarrationLine

SOME_ANSWER = "The checkout flag was switched on at 12:01, a minute before errors rose."
SOME_MOMENT = datetime(2026, 10, 11, 12, 2, tzinfo=UTC)
THE_ANSWER_POSTED = f"{SOME_ANSWER} (From the record at 12:02 UTC.)"
# The one line of `_a_timeline`, by its label.
THE_LABEL = f"{LINE_LABEL_PREFIX}1"
DONT_CARE_QUESTION = "why did you revert the checkout flag?"
DONT_CARE_PLATFORM = "Kukichat"
DONT_CARE_POLICY = answering_policy("dont-care-model", Reasoning.MEDIUM)
NO_RECEIPTS = None
DONT_CARE_TOKENS = 1


@pytest.mark.component
def test_labels_sent_as_text_are_the_lines_the_answer_rests_on() -> None:
    a_provider = _AProvider(_an_answer(**{RESTS_ON_FIELD: json.dumps([THE_LABEL])}))

    Scenario() \
        .when(
            lambda: answer(DONT_CARE_QUESTION, _a_timeline(),
                           build_llm_client(a_provider, NO_RECEIPTS, DONT_CARE_POLICY),
                           platform=DONT_CARE_PLATFORM)
        ) \
        .then(all_of(
            the_answer_was(THE_ANSWER_POSTED),
            _it_was_asked(a_provider, times=1)
        ))


@pytest.mark.component
def test_an_answer_short_of_its_labels_is_asked_for_again_saying_so() -> None:
    # Told what was missing, and not only asked the question over.
    an_answer_short_of_its_labels = _a_call_with({ANSWER_FIELD: SOME_ANSWER, SILENT_FIELD: False})
    a_provider = _AProvider(an_answer_short_of_its_labels,
                            _an_answer(**{RESTS_ON_FIELD: [THE_LABEL]}))

    Scenario() \
        .when(
            lambda: answer(DONT_CARE_QUESTION, _a_timeline(),
                           build_llm_client(a_provider, NO_RECEIPTS, DONT_CARE_POLICY),
                           platform=DONT_CARE_PLATFORM)
        ) \
        .then(all_of(
            the_answer_was(THE_ANSWER_POSTED),
            _it_was_asked(a_provider, times=2),
            _the_last_request_ended_by_saying(
                a_provider, f"{ANSWER_TOOL_NAME}: {RESTS_ON_FIELD} is missing")
        ))


class _AProvider:
    """A `ModelProvider` whose model gives these turns in order, and keeps what it
    was asked."""

    def __init__(self, *turns: Turn) -> None:
        self._turns = list(turns)
        self.asked: list[Transcript] = []

    @property
    def name(self) -> str:
        return "some-provider"

    def client(self, policy: ModelPolicy, /) -> LLMClient:
        return self

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 *,
                 within: float | None = None) -> Turn:
        self.asked.append(list(transcript))

        return self._turns.pop(0)


def _a_timeline() -> list[NarrationLine]:
    """One line of an incident, as narration says it."""
    return [NarrationLine(at=SOME_MOMENT, kind="action-taken", who="Mitigator",
                          text="Reverted the checkout flag", outside_the_walk=False,
                          may_rule_out=True, tells=["dont-care-event"])]


def _an_answer(**given: object) -> Turn:
    """An answer giving every field its tool requires, `given` among them."""
    return _a_call_with({ANSWER_FIELD: SOME_ANSWER, SILENT_FIELD: False, **given})


def _a_call_with(arguments: dict[str, Any]) -> Turn:
    return Turn(text="", input_tokens=DONT_CARE_TOKENS, output_tokens=DONT_CARE_TOKENS,
                tool_calls=[ToolCall(id="dont-care-call-id", name=ANSWER_TOOL_NAME,
                                     arguments=arguments)])


def _it_was_asked(provider: _AProvider, *, times: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if len(provider.asked) != times:
            raise AssertionError(
                f"Expected the model to be asked [{times}] times, got [{len(provider.asked)}].")

        return True

    return assertion


def _the_last_request_ended_by_saying(provider: _AProvider, place: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        last = provider.asked[-1][-1]
        if not isinstance(last, ToolResults) or place not in last.results[0].content:
            raise AssertionError(
                f"Expected the last request to end by saying [{place}], got {last}")

        return True

    return assertion
