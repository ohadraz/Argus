"""A postmortem written through the client production builds, given an answer that
is not of the shape its tool asks for.

Joined because neither half says it alone: the client's suite knows no document,
and the write-up's hands it turns nothing checked. What is pinned is that a causal
chain wrapped in a text reaches the page, and that an answer short of a field goes
back to the model saying which one that was.
"""

from __future__ import annotations

import json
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
from argus_testkit import Assertion, Scenario, all_of
from postmortem_contract import PostmortemDocument
from postmortem_writing import postmortem_policy
from postmortem_writing.answer import (
    CAUSAL_CHAIN_FIELD,
    CITES_FIELD,
    ROOT_CAUSE_FIELD,
    RULED_OUT_FIELD,
    STEP_FIELD,
    SUBMIT_TOOL_NAME,
)

from postmortem_writing_test.framework.assertions import reports_root_cause
from postmortem_writing_test.framework.builders import (
    a_postmortem_written_with,
    an_answer,
    an_evidence_bundle,
)

SOME_STEP = "the checkout fallback was turned off by a flag"
SOME_CHAIN = [{STEP_FIELD: SOME_STEP, CITES_FIELD: ["T1"], RULED_OUT_FIELD: []}]
SOME_ROOT_CAUSE = "the checkout fallback was turned off by a flag nobody watched"
DONT_CARE_POLICY = postmortem_policy("dont-care-model", Reasoning.MEDIUM)
NO_RECEIPTS = None
DONT_CARE_TOKENS = 1


@pytest.mark.component
def test_a_causal_chain_sent_as_text_is_the_one_the_page_reports() -> None:
    a_provider = _AProvider(an_answer() | {CAUSAL_CHAIN_FIELD: json.dumps(SOME_CHAIN)})

    Scenario() \
        .when(
            lambda: a_postmortem_written_with(
                an_evidence_bundle(),
                llm=build_llm_client(a_provider, NO_RECEIPTS, DONT_CARE_POLICY))
        ) \
        .then(all_of(
            _reports_the_steps(SOME_STEP),
            _it_was_asked(a_provider, times=1)
        ))


@pytest.mark.component
def test_an_answer_short_of_its_root_cause_is_asked_for_again_saying_so() -> None:
    # Told what was missing, with its whole answer beside it, and not only asked
    # the question over.
    a_whole_answer = an_answer(root_cause=SOME_ROOT_CAUSE, causal_chain=SOME_CHAIN)
    an_answer_short_of_its_root_cause = {field: given for field, given in a_whole_answer.items()
                                         if field != ROOT_CAUSE_FIELD}
    a_provider = _AProvider(an_answer_short_of_its_root_cause, a_whole_answer)

    Scenario() \
        .when(
            lambda: a_postmortem_written_with(
                an_evidence_bundle(),
                llm=build_llm_client(a_provider, NO_RECEIPTS, DONT_CARE_POLICY))
        ) \
        .then(all_of(
            reports_root_cause(SOME_ROOT_CAUSE),
            _it_was_asked(a_provider, times=2),
            _the_last_request_ended_by_saying(
                a_provider, f"{SUBMIT_TOOL_NAME}: {ROOT_CAUSE_FIELD} is missing")
        ))


class _AProvider:
    """A `ModelProvider` whose model submits these answers in order, and keeps what
    it was asked."""

    def __init__(self, *answers: dict[str, Any]) -> None:
        self._answers = list(answers)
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

        return Turn(text="", input_tokens=DONT_CARE_TOKENS, output_tokens=DONT_CARE_TOKENS,
                    tool_calls=[ToolCall(id=f"call-{len(self.asked)}", name=SUBMIT_TOOL_NAME,
                                         arguments=self._answers.pop(0))])


def _reports_the_steps(*expected: str) -> Assertion[PostmortemDocument]:
    def assertion(document: PostmortemDocument) -> bool:
        reported = [step.text for step in document.causal_chain or []]
        if reported != list(expected):
            raise AssertionError(
                f"Expected the page to report the steps {list(expected)}, got {reported}.")

        return True

    return assertion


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
