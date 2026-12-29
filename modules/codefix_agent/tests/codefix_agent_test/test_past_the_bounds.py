"""The calls a fix is given past its budget's bounds.

A patch sent on the last call the budget allows is already written, so sending
it back or asking it its question is given a call of its own. What is held here
is how many: one for each reason, none twice, and none after the question's - a
rewrite made then nobody would be left to ask about.
"""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from agent_runtime import Budget
from argus_testkit import Assertion, Scenario, all_of, calling, the_answer_was
from codefix_agent.past_the_bounds import CallsPastTheBounds, GivenFor

# The bound these cases run out of, by the budget's own clock. The other two are
# never near.
SOME_SECONDS = 60.0
A_BOUND_NEVER_NEAR = 1_000_000

SOME_REASON = GivenFor.CODE_LEFT_OUT
SOME_OTHER_REASON = GivenFor.JUDGED_WRONG


@pytest.mark.unit
def test_no_call_is_given_while_the_budget_has_room() -> None:
    # The call after it is the budget's own. Kept for later, it would be one
    # more than the reason was worth, on a turn that sent nothing back.
    a_clock = _a_clock()
    calls = _the_calls_on(a_clock)

    Scenario() \
        .given(calling(lambda: calls.give(SOME_REASON)),
               calling(lambda: _the_time_runs_out(a_clock))) \
        .when(calls.goes_on) \
        .then(all_of(the_answer_was(expected=False),
                     _it_is_on_one_past_the_bounds(calls, on=False)))


@pytest.mark.unit
def test_a_reason_is_given_one_call_and_no_second() -> None:
    calls = _the_calls_past_the_bounds()

    Scenario() \
        .when(lambda: [_given_and_made(calls, SOME_REASON), _given_and_made(calls, SOME_REASON)]) \
        .then(the_answer_was([True, False]))


@pytest.mark.unit
def test_two_reasons_are_each_given_one() -> None:
    calls = _the_calls_past_the_bounds()

    Scenario() \
        .when(lambda: [_given_and_made(calls, SOME_REASON),
                       _given_and_made(calls, SOME_OTHER_REASON)]) \
        .then(the_answer_was([True, True]))


@pytest.mark.unit
@pytest.mark.parametrize("reason", list(GivenFor))
def test_nothing_is_given_once_the_question_had_its_own(reason: GivenFor) -> None:
    calls = _the_calls_past_the_bounds()

    Scenario() \
        .when(lambda: [_given_and_made(calls, GivenFor.ITS_QUESTION),
                       _given_and_made(calls, reason)]) \
        .then(the_answer_was([True, False]))


@pytest.mark.unit
def test_a_reason_refused_for_room_left_may_be_given_one_later() -> None:
    # Sent back early for the same mistake, it was on the budget's own calls,
    # and none past the bounds has been spent on it.
    a_clock = _a_clock()
    calls = _the_calls_on(a_clock)

    Scenario() \
        .given(calling(lambda: calls.give(SOME_REASON)),
               calling(lambda: _the_time_runs_out(a_clock)),
               calling(lambda: calls.give(SOME_REASON))) \
        .when(calls.goes_on) \
        .then(all_of(the_answer_was(expected=True),
                     _it_is_on_one_past_the_bounds(calls, on=True)))


@pytest.mark.unit
def test_a_call_given_is_the_next_one_alone() -> None:
    calls = _the_calls_past_the_bounds()

    Scenario() \
        .given(calling(lambda: calls.give(SOME_REASON))) \
        .when(lambda: [calls.goes_on(), calls.goes_on()]) \
        .then(all_of(the_answer_was([True, False]), _it_is_on_one_past_the_bounds(calls, on=False)))


@pytest.mark.unit
def test_a_call_past_the_bounds_has_no_time_limit() -> None:
    # What is left of the budget is nothing or less, and a call given that long
    # ends before it answers.
    calls = _the_calls_past_the_bounds()

    Scenario() \
        .given(calling(lambda: calls.give(SOME_REASON)), calling(calls.goes_on)) \
        .when(calls.time_left) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_call_inside_the_bounds_may_take_what_is_left_of_the_budget() -> None:
    calls = _the_calls_on(_a_clock())

    Scenario() \
        .given(calling(calls.goes_on)) \
        .when(calls.time_left) \
        .then(all_of(the_answer_was(SOME_SECONDS), _it_is_on_one_past_the_bounds(calls, on=False)))


def _a_clock() -> Mock:
    """The budget's clock, standing at its start."""
    return Mock(spec=lambda: 0.0, return_value=0.0)


def _the_time_runs_out(clock: Mock) -> None:
    clock.return_value = SOME_SECONDS


def _the_calls_on(clock: Mock) -> CallsPastTheBounds:
    """The calls of a fix whose budget is timed by `clock`, with nothing spent."""
    return CallsPastTheBounds(Budget(max_tool_calls=A_BOUND_NEVER_NEAR,
                                     max_tokens=A_BOUND_NEVER_NEAR,
                                     max_seconds=SOME_SECONDS,
                                     now=clock))


def _the_calls_past_the_bounds() -> CallsPastTheBounds:
    """The calls of a fix whose budget has just run out."""
    a_clock = _a_clock()
    calls = _the_calls_on(a_clock)
    _the_time_runs_out(a_clock)

    return calls


def _given_and_made(calls: CallsPastTheBounds, reason: GivenFor) -> bool:
    """Whether there was another call, one having been asked for `reason`."""
    calls.give(reason)

    return calls.goes_on()


def _it_is_on_one_past_the_bounds(calls: CallsPastTheBounds, *, on: bool) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if calls.on_one_now is not on:
            raise AssertionError(f"Expected the call under way to be one past the bounds: "
                                 f"[{on}], got [{calls.on_one_now}].")

        return True

    return assertion
