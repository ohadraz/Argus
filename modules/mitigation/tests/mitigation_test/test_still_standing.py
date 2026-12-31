"""Unit tests for mitigation.still_standing: whether a change still stands as Argus
left it, asked and said."""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged
from core import RunLost
from mitigation.ports import StillArgusS
from mitigation.still_standing import whether_it_still_stands, why_it_is_a_person_s
from mitigation_contract import ChangeFound, FlagUndo, Planned, WriteTierUnreachable

SOME_CHANGE = FlagUndo(flag="some-flag", was_enabled=True)
SOME_FINDING = "some-account set it at 14:05"


@pytest.mark.unit
@pytest.mark.parametrize("the_answer", [
    ChangeFound(still_argus_s=True),
    ChangeFound(still_argus_s=False, found=SOME_FINDING),
    ChangeFound(still_argus_s=None, found=SOME_FINDING)
])
def test_what_the_write_tier_answers_is_the_answer(the_answer: ChangeFound) -> None:
    Scenario() \
        .given(
            asking := _a_read_answering(the_answer)
        ) \
        .when(lambda: whether_it_still_stands(asking, None, SOME_CHANGE, logged_with={})) \
        .then(all_of(
            _it_is(the_answer),
            _it_was_asked_of(asking, None, SOME_CHANGE)
        ))


@pytest.mark.unit
def test_a_read_that_failed_is_nobody_can_say_in_its_own_words(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Never that somebody changed it: a question nobody answered is no evidence
    # anybody acted.
    what_the_caller_knows_it_by = {"action_type": "some-action"}

    Scenario() \
        .given(
            asking := _a_read_raising(RuntimeError(SOME_FINDING))
        ) \
        .when(lambda: whether_it_still_stands(asking, None, SOME_CHANGE,
                                              logged_with=what_the_caller_knows_it_by)) \
        .then(all_of(
            _it_is(ChangeFound(still_argus_s=None, found=SOME_FINDING)),
            one_record_was_logged(caplog, "mitigation.still_standing", logging.WARNING,
                                  "whether a change still stands could not be read",
                                  what_the_caller_knows_it_by, RuntimeError)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("stopped_by", [RunLost("a newer claim holds the run"),
                                        WriteTierUnreachable("no session to the write tier")],
                         ids=["a lost run", "a write tier that was not there"])
def test_what_stops_the_walk_or_a_later_try_may_pass_is_not_an_answer(
    stopped_by: BaseException
) -> None:
    with pytest.raises(type(stopped_by)):
        whether_it_still_stands(_a_read_raising(stopped_by), None, SOME_CHANGE, logged_with={})


@pytest.mark.unit
@pytest.mark.parametrize(
    ("found", "said"),
    [
        pytest.param(ChangeFound(still_argus_s=True), None, id="still-argus-s"),
        pytest.param(ChangeFound(still_argus_s=False, found=SOME_FINDING),
                     f"it has been changed since: {SOME_FINDING}", id="changed"),
        pytest.param(ChangeFound(still_argus_s=False),
                     "it has been changed since", id="changed-and-nothing-found"),
        pytest.param(ChangeFound(still_argus_s=None, found=SOME_FINDING),
                     f"nothing can say whether it still stands as it was left: {SOME_FINDING}",
                     id="nobody-can-say")
    ]
)
def test_a_change_not_known_to_stand_is_a_person_s_and_said_why(
    found: ChangeFound,
    said: str | None
) -> None:
    Scenario() \
        .given() \
        .when(lambda: why_it_is_a_person_s(found)) \
        .then(_it_is(said))


def _a_read_answering(found: ChangeFound) -> MagicMock:
    read: MagicMock = create_autospec(StillArgusS, instance=True)
    read.return_value = found

    return read


def _a_read_raising(failure: BaseException) -> MagicMock:
    read: MagicMock = create_autospec(StillArgusS, instance=True)
    read.side_effect = failure

    return read


def _it_is[R](expected: R) -> Assertion[R]:
    def assertion(answer: R) -> bool:
        if answer != expected:
            raise AssertionError(f"Expected [{expected}], got [{answer}].")

        return True

    return assertion


def _it_was_asked_of(asking: MagicMock,
                     plan: Planned[Any] | None,
                     change: FlagUndo) -> Assertion[ChangeFound]:
    def assertion(dont_care_answer: ChangeFound) -> bool:
        asked = [call.args for call in asking.call_args_list]

        if asked != [(plan, change)]:
            raise AssertionError(f"Expected [{change}] asked after once, got {asked}.")

        return True

    return assertion
