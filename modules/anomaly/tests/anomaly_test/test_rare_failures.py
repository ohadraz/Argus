from __future__ import annotations

import pytest
from anomaly.rare_failures import how_high_chance_takes, the_highest_the_rule_let_pass
from argus_testkit import Assertion, Scenario, the_answer_was
from evidence_contract import RuleLine

# How many departed minutes running make an incident, and so how many minutes of
# failures chance has to put side by side to be taken for one.
SOME_PERSISTENCE_MINUTES = 2

# A service quiet enough that one failed request is a tenth of a minute, and one
# busy enough that it is nothing much.
A_FEW_REQUESTS = 10
MANY_REQUESTS = 100

# The bar the rule's own series is judged by before anything it let pass is read,
# and the line the rule pages at.
SOME_BAR = 0.01
SOME_LINE = 0.05


@pytest.mark.unit
def test_a_series_that_never_failed_is_taken_nowhere_by_chance() -> None:
    a_series_of_noughts = [0.0] * 60

    Scenario() \
        .given(a_series_of_noughts) \
        .when(lambda: how_high_chance_takes(
            a_series_of_noughts, [A_FEW_REQUESTS] * len(a_series_of_noughts),
            persistence_minutes=SOME_PERSISTENCE_MINUTES
        )) \
        .then(the_answer_was(expected=0.0))


@pytest.mark.unit
def test_failures_that_come_one_at_a_time_are_taken_for_chance() -> None:
    # A failure every ten minutes: often enough that two will fall side by side
    # somewhere in the window, so one failed request in a minute is no incident.
    one_failure = 1 / A_FEW_REQUESTS
    failing_now_and_then = ([0.0] * 9 + [one_failure]) * 6

    Scenario() \
        .given(failing_now_and_then) \
        .when(lambda: how_high_chance_takes(
            failing_now_and_then, [A_FEW_REQUESTS] * len(failing_now_and_then),
            persistence_minutes=SOME_PERSISTENCE_MINUTES
        )) \
        .then(_it_is_above(one_failure))


@pytest.mark.unit
def test_an_incidents_own_minutes_are_not_read_as_how_often_the_service_fails() -> None:
    # An incident's minutes come together. Counted, they would raise the bar over
    # the incident they are.
    a_calm_with_no_failure = [0.0] * 60
    an_incident = [0.3] * 10
    a_series = a_calm_with_no_failure + an_incident

    Scenario() \
        .given(a_series) \
        .when(lambda: how_high_chance_takes(
            a_series, [A_FEW_REQUESTS] * len(a_series),
            persistence_minutes=SOME_PERSISTENCE_MINUTES
        )) \
        .then(the_answer_was(expected=0.0))


@pytest.mark.unit
def test_a_minute_that_failed_badly_on_its_own_is_taken_for_no_more_than_a_few_requests(
) -> None:
    # A blip of a minute fails alone as a stray request does. Taken for one
    # failure, its size is an incident's, and the bar then stands over the next
    # incident of that size.
    a_blip = 0.3
    a_series_with_blips = ([0.0] * 9 + [a_blip]) * 6

    Scenario() \
        .given(a_series_with_blips) \
        .when(lambda: how_high_chance_takes(
            a_series_with_blips, [MANY_REQUESTS] * len(a_series_with_blips),
            persistence_minutes=SOME_PERSISTENCE_MINUTES
        )) \
        .then(_it_is_between(0.0, a_blip))


@pytest.mark.unit
def test_a_failure_that_comes_with_its_retries_is_still_one_failure() -> None:
    # Four requests failing together, one user's and the three that tried again.
    a_failure_and_its_retries = 4 / MANY_REQUESTS
    failing_now_and_then = ([0.0] * 9 + [a_failure_and_its_retries]) * 6

    Scenario() \
        .given(failing_now_and_then) \
        .when(lambda: how_high_chance_takes(
            failing_now_and_then, [MANY_REQUESTS] * len(failing_now_and_then),
            persistence_minutes=SOME_PERSISTENCE_MINUTES
        )) \
        .then(_it_is_above(a_failure_and_its_retries))


@pytest.mark.unit
def test_what_the_rule_let_pass_is_ordinary_for_its_series() -> None:
    what_it_let_pass = 0.03
    a_series = [0.0] * 5 + [0.02, what_it_let_pass, 0.02] + [0.0] * 5

    Scenario() \
        .given(a_series) \
        .when(lambda: the_highest_the_rule_let_pass(
            a_series, RuleLine(at=SOME_LINE, fires_on_it=False), SOME_BAR
        )) \
        .then(the_answer_was(expected=what_it_let_pass))


@pytest.mark.unit
@pytest.mark.parametrize("a_series", [
    pytest.param([0.0] * 5 + [0.03, SOME_LINE + 0.01, 0.03] + [0.0] * 5,
                 id="a run that passed the line"),
    pytest.param([0.0] * 5 + [0.02, 0.03], id="a run still up as the window ends"),
    pytest.param([-0.01] + [0.0] * 5 + [0.03] + [0.0] * 5, id="a series that goes below nought"),
    pytest.param([0.0] * 10, id="a series that never rose")
])
def test_the_bar_stays_where_the_rule_let_nothing_pass(a_series: list[float]) -> None:
    Scenario() \
        .given(a_series) \
        .when(lambda: the_highest_the_rule_let_pass(
            a_series, RuleLine(at=SOME_LINE, fires_on_it=False), SOME_BAR
        )) \
        .then(the_answer_was(expected=SOME_BAR))


@pytest.mark.unit
def test_a_line_at_nought_says_nothing_of_how_far_up_is_ordinary() -> None:
    a_series = [0.0] * 5 + [0.03] + [0.0] * 5
    a_line_at_nought = RuleLine(at=0.0, fires_on_it=False)

    Scenario() \
        .given(a_series) \
        .when(lambda: the_highest_the_rule_let_pass(a_series, a_line_at_nought, SOME_BAR)) \
        .then(the_answer_was(expected=SOME_BAR))


@pytest.mark.unit
@pytest.mark.parametrize(("fires_on_it", "expected"), [
    pytest.param(True, SOME_BAR, id="a rule that fires on its line"),
    pytest.param(False, SOME_LINE, id="a rule that fires past it")
])
def test_a_run_that_only_touched_the_line_passed_it_where_the_rule_fires_there(
    expected: float, *, fires_on_it: bool
) -> None:
    a_series = [0.0] * 5 + [SOME_LINE] + [0.0] * 5

    Scenario() \
        .given(a_series) \
        .when(lambda: the_highest_the_rule_let_pass(
            a_series, RuleLine(at=SOME_LINE, fires_on_it=fires_on_it), SOME_BAR
        )) \
        .then(the_answer_was(expected=expected))


def _it_is_above(floor: float) -> Assertion[float]:
    def it_is_above(reached: float) -> bool:
        if reached <= floor:
            raise AssertionError(
                f"Expected chance to take the series above [{floor}], and it was said "
                f"to take it to [{reached}]."
            )

        return True

    return it_is_above


def _it_is_between(floor: float, ceiling: float) -> Assertion[float]:
    def it_is_between(reached: float) -> bool:
        if not floor < reached < ceiling:
            raise AssertionError(
                f"Expected chance to take the series above [{floor}] and not as far as "
                f"[{ceiling}], and it was said to take it to [{reached}]."
            )

        return True

    return it_is_between
