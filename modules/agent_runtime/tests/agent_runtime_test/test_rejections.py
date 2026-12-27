"""How often an answer is refused, as the counter a chart is drawn from.

The names are asserted as they are spelled rather than through the constants that
hold them: a dashboard's query names them too, and a renamed series is one that
stops without saying so.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from agent_runtime import count_rejections
from argus_testkit import Assertion, Scenario
from core.telemetry import ARGUS_AGENT
from opentelemetry import baggage, context

from agent_runtime_test.framework.observing import Observed, attributes_of, observing

THE_COUNTER = "argus.answer.rejections"
SOME_AGENT = "kuki-writer"
SOME_ANSWER = "kuki-overview"
SOME_CHECK = "kuki_words"
ANOTHER_CHECK = "kuki_figures"


@pytest.mark.unit
def test_an_answer_refused_is_a_point_for_each_check_that_refused_it() -> None:
    observed = observing()

    Scenario() \
        .when(
            lambda: _inside_the_agent(SOME_AGENT, lambda: count_rejections(
                SOME_ANSWER, [SOME_CHECK, ANOTHER_CHECK], meter=observed.meter))
        ) \
        .then(
            _the_points_were(observed, [
                ({"argus.agent": SOME_AGENT, "argus.answer": SOME_ANSWER,
                  "argus.check": SOME_CHECK}, 1),
                ({"argus.agent": SOME_AGENT, "argus.answer": SOME_ANSWER,
                  "argus.check": ANOTHER_CHECK}, 1)
            ])
        )


@pytest.mark.unit
def test_a_check_that_refuses_again_adds_to_its_own_count() -> None:
    # What tells one that refuses too often from one doing its work is the sum
    # over many incidents, never the one.
    observed = observing()
    twice = 2

    def refused_twice() -> None:
        for _ in range(twice):
            count_rejections(SOME_ANSWER, [SOME_CHECK], meter=observed.meter)

    Scenario() \
        .when(lambda: _inside_the_agent(SOME_AGENT, refused_twice)) \
        .then(
            _the_points_were(observed, [
                ({"argus.agent": SOME_AGENT, "argus.answer": SOME_ANSWER,
                  "argus.check": SOME_CHECK}, twice)
            ])
        )


@pytest.mark.unit
def test_an_answer_refused_outside_any_agent_is_counted_under_none() -> None:
    # Counted all the same, and never under a name made up for it.
    observed = observing()

    Scenario() \
        .when(
            lambda: count_rejections(SOME_ANSWER, [SOME_CHECK], meter=observed.meter)
        ) \
        .then(
            _the_points_were(observed, [
                ({"argus.answer": SOME_ANSWER, "argus.check": SOME_CHECK}, 1)
            ])
        )


def _inside_the_agent(agent: str, call: Callable[[], Any]) -> Any:
    """Runs `call` with the agent named in the baggage, as an agent's span leaves it."""
    token = context.attach(baggage.set_baggage(ARGUS_AGENT, agent))

    try:
        return call()
    finally:
        context.detach(token)


def _the_points_were(observed: Observed,
                     expected: list[tuple[dict[str, str], int]]) -> Assertion[Any]:
    """Every point on the counter, in whatever order: what it is told apart by, and
    how many it adds up to."""
    def assertion(_: Any) -> bool:
        counted = [(attributes_of(point), point.value)
                   for point in observed.counter_points_of(THE_COUNTER)]

        if (len(counted) != len(expected)
                or any(point not in counted for point in expected)):
            raise AssertionError(
                f"Expected the points of [{THE_COUNTER}] to be {expected}, got {counted}.")

        return True

    return assertion
