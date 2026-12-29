"""The Investigator over the client production builds for it, given an answer
that is not of the shape its tool asks for.

Joined because neither half says it alone: the client's suite knows no agent,
and the loop's hands it turns nothing checked. What is pinned is that the loop
may read the keys its tool requires, whoever the provider is and whether or not
it holds the model to a schema itself.
"""

from __future__ import annotations

from typing import Any

import pytest
from agent_runtime import (
    LLMClient,
    ModelPolicy,
    ToolDefinition,
    Transcript,
    Turn,
    conversations_through,
)
from argus_testkit import Assertion, Scenario, all_of, calling
from investigation_agent import Findings

from investigation_agent_test.framework.builders.incident import a_window_that_starts_calm
from investigation_agent_test.framework.builders.investigation import an_investigation
from investigation_agent_test.framework.builders.model import (
    a_model_that_says,
    a_turn_answering,
    an_explanation,
)

SUMMARY_KEY = "summary"


@pytest.mark.component
@pytest.mark.parametrize("unreadable", [
    {key: value for key, value in an_explanation().items() if key != SUMMARY_KEY},
    {**an_explanation(), SUMMARY_KEY: None}
], ids=["no-summary", "a-null-summary"])
def test_an_explanation_of_the_wrong_shape_twice_names_no_cause(
        unreadable: dict[str, Any]) -> None:
    # Asked for once more, since the same request can be answered, and then an
    # investigation that found nothing: what it read is kept, and the incident
    # goes on. Read as it came, it ended the walk with an error in the loop.
    a_provider = _AProvider(a_turn_answering(unreadable))
    investigation = an_investigation(a_model_that_says())

    Scenario() \
        .given(calling(investigation.metrics_showed(a_window_that_starts_calm()))) \
        .when(
            lambda: investigation.investigate(conversations=conversations_through(a_provider))
        ) \
        .then(all_of(
            _no_cause_was_named(),
            _it_was_asked(a_provider, times=2)
        ))


class _AProvider:
    """A `ModelProvider` whose model gives the same turn however often it is
    asked, and counts how often that was."""

    def __init__(self, turn: Turn) -> None:
        self._turn = turn
        self.asked = 0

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
        self.asked += 1

        return self._turn


def _no_cause_was_named() -> Assertion[Findings]:
    def assertion(findings: Findings) -> bool:
        named = [candidate.failure_mode for candidate in findings.candidates]
        if named != [None]:
            raise AssertionError(
                f"Expected one explanation naming no cause, got the causes {named}.")

        return True

    return assertion


def _it_was_asked(provider: _AProvider, *, times: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if provider.asked != times:
            raise AssertionError(
                f"Expected the model to be asked [{times}] times, got [{provider.asked}].")

        return True

    return assertion
