"""The one reading a walk gives its explanations, and what it leaves to say of a fix.

What the judge finds costs a model's answer and, where it flags something, a rewrite nobody
reads again. So what is held here is that it is asked once and when it is not asked at all,
and that the pull request can say of the fix opened why nobody checked it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import Mock, call

import pytest
from agent_runtime import Budget, FlaggedClaim
from argus_testkit import Assertion, Scenario, all_of, calling, the_answer_was
from codefix_agent.past_the_bounds import CallsPastTheBounds, GivenFor
from codefix_agent.prompting import ProposedFile, SubmittedFix
from codefix_agent.proposing.judged_once import JudgedOnce, Unread

from codefix_agent_test.framework.proposing import (
    SOME_FLAGGED_CLAIM,
    a_judge_finding,
    a_judge_out_of_time,
    judged_only,
)

# The bound these cases run out of, by the budget's own clock, and how much of it is gone
# where a case is asked what is left. The other two are never near.
SOME_SECONDS = 60.0
SOME_SECONDS_GONE = 20.0
A_BOUND_NEVER_NEAR = 1_000_000

SOME_EXPLANATION = "The lookup reads the row once for each order."
SOME_OTHER_EXPLANATION = "The lookup now reads every row at once."
SOME_RECORD = "what Code-Fix was handed and read"
DONT_CARE_RECORD = "whatever it was handed"

# Nothing is left of either once a quote is matched in it.
EXPLANATIONS_WITH_NO_WORDS = [
    pytest.param(None, id="none given"),
    pytest.param("", id="an empty one"),
    pytest.param("\"' - '\"", id="quote marks and a dash")
]


def a_fix(explanation: str | None = SOME_EXPLANATION, *, content: str = "x = 1\n") -> SubmittedFix:
    return SubmittedFix(summary="dont-care-summary", explanation=explanation,
                        files=[ProposedFile(path="some/module.py", content=content)])


@pytest.mark.unit
def test_the_judge_reads_the_explanation_against_the_record_in_the_time_left() -> None:
    a_clock = _a_clock()
    judge = a_judge_finding([SOME_FLAGGED_CLAIM])
    judged = _judged_by(judge, spend=_a_budget_on(a_clock))

    Scenario() \
        .given(calling(lambda: _so_many_seconds_pass(a_clock, SOME_SECONDS_GONE))) \
        .when(lambda: judged.claims_flagged(a_fix(), SOME_RECORD)) \
        .then(all_of(
            the_answer_was([SOME_FLAGGED_CLAIM]),
            _the_judge_was_asked(judge, [
                call(SOME_EXPLANATION, record=SOME_RECORD, within=SOME_SECONDS - SOME_SECONDS_GONE)
            ])
        ))


@pytest.mark.unit
@pytest.mark.parametrize("came_to", [
    pytest.param(lambda: a_judge_finding([]), id="found sound"),
    pytest.param(lambda: a_judge_finding([SOME_FLAGGED_CLAIM]), id="flagged"),
    pytest.param(lambda: a_judge_finding(None), id="not answered"),
    pytest.param(lambda: a_judge_out_of_time(), id="out of time")
])
def test_the_judge_is_asked_once_whatever_it_came_to(came_to: Callable[[], Any]) -> None:
    judge = came_to()
    judged = _judged_by(judge)

    Scenario() \
        .given(calling(lambda: judged.claims_flagged(a_fix(), DONT_CARE_RECORD))) \
        .when(lambda: judged.claims_flagged(a_fix(SOME_OTHER_EXPLANATION), DONT_CARE_RECORD)) \
        .then(all_of(
            the_answer_was([]),
            judged_only(judge, [SOME_EXPLANATION])
        ))


@pytest.mark.unit
def test_a_fix_submitted_past_the_bounds_is_not_judged() -> None:
    # A claim flagged there would have no call left to be answered in.
    a_clock = _a_clock()
    spend = _a_budget_on(a_clock)
    calls = CallsPastTheBounds(spend)
    judge = a_judge_finding()
    judged = _judged_by(judge, spend=spend, calls=calls)

    Scenario() \
        .given(calling(lambda: _so_many_seconds_pass(a_clock, SOME_SECONDS)),
               calling(lambda: calls.give(GivenFor.CODE_LEFT_OUT)),
               calling(calls.goes_on)) \
        .when(lambda: judged.claims_flagged(a_fix(), DONT_CARE_RECORD)) \
        .then(all_of(
            the_answer_was([]),
            judged_only(judge, []),
            _it_is_unread(judged, a_fix(), Unread.PAST_THE_BUDGET)
        ))


@pytest.mark.unit
def test_a_fix_nobody_wants_any_more_is_not_judged() -> None:
    judge = a_judge_finding()
    judged = _judged_by(judge, wanted=False)

    Scenario() \
        .when(lambda: judged.claims_flagged(a_fix(), DONT_CARE_RECORD)) \
        .then(all_of(
            the_answer_was([]),
            judged_only(judge, [])
        ))


@pytest.mark.unit
@pytest.mark.parametrize("no_words", EXPLANATIONS_WITH_NO_WORDS)
def test_an_explanation_with_no_words_does_not_spend_the_one_reading(no_words: str | None) -> None:
    judge = a_judge_finding([])
    judged = _judged_by(judge)

    Scenario() \
        .given(calling(lambda: judged.claims_flagged(a_fix(no_words), DONT_CARE_RECORD))) \
        .when(lambda: judged.claims_flagged(a_fix(), DONT_CARE_RECORD)) \
        .then(judged_only(judge, [SOME_EXPLANATION]))


@pytest.mark.unit
@pytest.mark.parametrize("no_words", EXPLANATIONS_WITH_NO_WORDS)
def test_an_explanation_with_no_words_leaves_nothing_unread(no_words: str | None) -> None:
    judged = _judged_by(a_judge_finding())

    Scenario() \
        .when(lambda: judged.why_unread(a_fix(no_words))) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize(("came_to", "why"), [
    pytest.param(lambda: a_judge_finding(None), Unread.DID_NOT_ANSWER, id="not answered"),
    pytest.param(lambda: a_judge_out_of_time(), Unread.OUT_OF_TIME, id="out of time")
])
@pytest.mark.parametrize("submitted", [
    pytest.param(a_fix(), id="the fix it was asked of"),
    pytest.param(a_fix(SOME_OTHER_EXPLANATION), id="one submitted after it")
])
def test_why_a_judge_read_nothing_is_said_of_every_fix_after_it(
    came_to: Callable[[], Any], why: Unread, submitted: SubmittedFix
) -> None:
    # Two reasons and not one: a model that is down and a walk that ran long are put right
    # by different people.
    judged = _judged_by(came_to())

    Scenario() \
        .given(calling(lambda: judged.claims_flagged(a_fix(), DONT_CARE_RECORD))) \
        .when(lambda: judged.why_unread(submitted)) \
        .then(the_answer_was(why))


@pytest.mark.unit
@pytest.mark.parametrize(("found", "submitted_again", "why"), [
    pytest.param([], a_fix(), None, id="found sound and sent as it was"),
    pytest.param([], a_fix(SOME_OTHER_EXPLANATION), Unread.SUBMITTED_AGAIN,
                 id="found sound and explained otherwise"),
    pytest.param([], a_fix(content="x = 2\n"), Unread.SUBMITTED_AGAIN,
                 id="found sound and patched otherwise"),
    # Nobody reads what comes back from a flag, so what it says now was never found sound.
    pytest.param([SOME_FLAGGED_CLAIM], a_fix(), Unread.SUBMITTED_AGAIN,
                 id="flagged and sent as it was"),
    pytest.param([SOME_FLAGGED_CLAIM], a_fix(SOME_OTHER_EXPLANATION), Unread.SUBMITTED_AGAIN,
                 id="flagged and explained otherwise")
])
def test_a_fix_is_read_only_where_it_is_the_one_found_sound(
    found: list[FlaggedClaim], submitted_again: SubmittedFix, why: Unread | None
) -> None:
    judged = _judged_by(a_judge_finding(found))

    Scenario() \
        .given(calling(lambda: judged.claims_flagged(a_fix(), DONT_CARE_RECORD))) \
        .when(lambda: judged.why_unread(submitted_again)) \
        .then(the_answer_was(why))


def _judged_by(judge: Any,
               *,
               spend: Budget | None = None,
               calls: CallsPastTheBounds | None = None,
               wanted: bool = True) -> JudgedOnce:
    """The one reading of a walk whose budget has room, unless a case says otherwise."""
    spend = spend or _a_budget_on(_a_clock())

    return JudgedOnce(judge, still_wanted=lambda: wanted, spend=spend,
                      calls=calls or CallsPastTheBounds(spend))


def _a_clock() -> Mock:
    return Mock(return_value=0.0)


def _so_many_seconds_pass(a_clock: Mock, seconds: float) -> None:
    a_clock.return_value += seconds


def _a_budget_on(a_clock: Mock) -> Budget:
    return Budget(max_tool_calls=A_BOUND_NEVER_NEAR, max_tokens=A_BOUND_NEVER_NEAR,
                  max_seconds=SOME_SECONDS, now=a_clock)


def _the_judge_was_asked(judge: Any, expected: list[Any]) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        if judge.call_args_list != expected:
            raise AssertionError(
                f"Expected the judge to be asked {expected}, got {judge.call_args_list}."
            )

        return True

    return assertion


def _it_is_unread(judged: JudgedOnce, submitted: SubmittedFix, expected: Unread
                  ) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        why = judged.why_unread(submitted)

        if why is not expected:
            raise AssertionError(f"Expected the fix to be unread for [{expected}], got [{why}].")

        return True

    return assertion
