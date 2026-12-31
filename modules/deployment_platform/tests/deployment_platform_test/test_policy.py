"""Argus's own rules for changing a deployment, whichever platform is asked.

Each is a question over values the platform told and nothing else, so each is asked
here of values alone. That an adapter asks them is `test_port.py`'s.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from argus_testkit import Scenario, the_answer_was
from deployment_platform.policy import (
    ComparedWithItsPlan,
    WhatAPutBackDoes,
    compared_with_its_plan,
    is_as_large_as_it_may_be,
    may_ask_for_the_card,
    may_ask_for_the_count,
    may_ask_for_the_floor,
    the_count_to_ask_for,
    the_deployment_to_return_to,
    the_first_of_each_stretch,
    the_highest_floor_within,
    the_largest_count_within,
    what_a_put_back_does,
)

# The most replicas Argus may ask for of the service.
THE_MOST = 12

SOME_REVISION = "544cef3"
ANOTHER_REVISION = "0d8e826"
A_THIRD_REVISION = "2b7c1f0"
SOME_SOURCE = "deploy/io-shop"
ANOTHER_SOURCE = "deploy/io-shop-canary"
SOME_CARD = "Tesla-V100-SXM2-16GB"
ANOTHER_CARD = "Tesla-T4"


@dataclass(frozen=True)
class _Applied:
    revision: str
    source: str


@dataclass(frozen=True)
class _Deployed:
    """A deployment as a platform's adapter tells the rule of it."""

    number: int
    applied: _Applied


@pytest.mark.unit
@pytest.mark.parametrize(("running", "asked_for"), [
    pytest.param(1, 2, id="twice the count"),
    pytest.param(THE_MOST // 2, THE_MOST, id="twice the count is the most"),
    pytest.param(THE_MOST // 2 + 1, THE_MOST, id="twice the count is past the most")
])
def test_a_scale_out_asks_for_twice_the_count_and_never_past_the_most(running: int,
                                                                      asked_for: int) -> None:
    Scenario() \
        .when(lambda: the_count_to_ask_for(running, most=THE_MOST)) \
        .then(the_answer_was(asked_for))


@pytest.mark.unit
@pytest.mark.parametrize(("ceiling", "largest"), [
    pytest.param(None, THE_MOST, id="no autoscaler"),
    pytest.param(THE_MOST - 1, THE_MOST - 1, id="a ceiling under the most"),
    pytest.param(THE_MOST, THE_MOST, id="a ceiling at the most"),
    pytest.param(THE_MOST + 1, THE_MOST, id="a ceiling over the most")
])
def test_a_deployment_is_made_as_large_as_its_autoscaler_lets_it_be_and_never_past_the_most(
    ceiling: int | None, largest: int
) -> None:
    Scenario() \
        .when(lambda: the_largest_count_within(ceiling, most=THE_MOST)) \
        .then(the_answer_was(largest))


@pytest.mark.unit
@pytest.mark.parametrize(("running", "as_large"), [
    (THE_MOST - 1, False), (THE_MOST, True), (THE_MOST + 1, True)
])
def test_a_deployment_is_as_large_as_it_may_be_from_the_most_up(running: int,
                                                                *,
                                                                as_large: bool) -> None:
    Scenario() \
        .when(lambda: is_as_large_as_it_may_be(running, most=THE_MOST)) \
        .then(the_answer_was(as_large))


@pytest.mark.unit
@pytest.mark.parametrize(("ceiling", "floor"), [
    (THE_MOST - 1, THE_MOST - 1), (THE_MOST, THE_MOST), (THE_MOST + 1, THE_MOST)
])
def test_a_floor_goes_as_high_as_the_ceiling_and_never_past_the_most(ceiling: int,
                                                                     floor: int) -> None:
    Scenario() \
        .when(lambda: the_highest_floor_within(ceiling, most=THE_MOST)) \
        .then(the_answer_was(floor))


@pytest.mark.unit
@pytest.mark.parametrize(("found", "asked_for", "may"), [
    pytest.param(THE_MOST // 4, THE_MOST // 2, True, id="twice the count"),
    pytest.param(THE_MOST - 1, THE_MOST, True, id="the most, short of twice the count"),
    pytest.param(THE_MOST // 4, THE_MOST // 2 + 1, False, id="more than twice the count"),
    pytest.param(THE_MOST // 4, THE_MOST // 2 - 1, True, id="less than twice the count"),
    pytest.param(THE_MOST, THE_MOST, False, id="no more than was found"),
    pytest.param(THE_MOST + 1, THE_MOST, False, id="fewer than was found"),
    pytest.param(THE_MOST // 4, None, False, id="a plan that does not say")
])
def test_a_plan_may_ask_for_more_than_it_found_up_to_the_count_the_rule_gives(
    found: int, asked_for: int | None, *, may: bool
) -> None:
    # Fewer than the rule gives now is a plan made while less was allowed.
    Scenario() \
        .when(lambda: may_ask_for_the_count(asked_for, found=found, most=THE_MOST)) \
        .then(the_answer_was(may))


@pytest.mark.unit
@pytest.mark.parametrize(("found", "asked_for", "ceiling", "may"), [
    pytest.param(1, THE_MOST - 1, THE_MOST - 1, True, id="the ceiling"),
    pytest.param(1, THE_MOST - 2, THE_MOST - 1, True, id="under the ceiling"),
    pytest.param(1, THE_MOST, THE_MOST - 1, False, id="past the ceiling"),
    pytest.param(1, THE_MOST + 1, THE_MOST + 1, False, id="past the most"),
    pytest.param(2, 2, THE_MOST, False, id="the floor found"),
    pytest.param(2, 1, THE_MOST, False, id="under the floor found"),
    pytest.param(1, THE_MOST, None, True, id="higher, with no autoscaler to read"),
    pytest.param(2, 1, None, False, id="lower, with no autoscaler to read")
])
def test_a_plan_may_raise_the_floor_as_high_as_the_rule_allows(found: int,
                                                               asked_for: int,
                                                               ceiling: int | None,
                                                               *,
                                                               may: bool) -> None:
    # A plan made earlier is held to the ceiling read now, which somebody may have
    # lowered since.
    Scenario() \
        .when(lambda: may_ask_for_the_floor(asked_for, found=found, ceiling=ceiling,
                                            most=THE_MOST)) \
        .then(the_answer_was(may))


@pytest.mark.unit
@pytest.mark.parametrize(("found", "may"), [
    pytest.param(None, True, id="held to no card"),
    pytest.param(ANOTHER_CARD, True, id="held to another card"),
    pytest.param(SOME_CARD, False, id="held to that card")
])
def test_a_plan_may_ask_for_a_card_the_pods_were_not_held_to(found: str | None,
                                                             *,
                                                             may: bool) -> None:
    Scenario() \
        .when(lambda: may_ask_for_the_card(SOME_CARD, found=found)) \
        .then(the_answer_was(may))


@pytest.mark.unit
def test_a_rollback_returns_to_the_last_deployment_of_the_stretch_before_the_one_running() -> None:
    # Each revision was synced twice: a stretch applying the same is one
    # deployment, and its last entry is what ran until the next.
    the_last_of_the_stretch_before = _deployed(2, SOME_REVISION)

    Scenario() \
        .given(a_history := [
            _deployed(1, SOME_REVISION),
            the_last_of_the_stretch_before,
            _deployed(3, ANOTHER_REVISION),
            _deployed(4, ANOTHER_REVISION)
        ]) \
        .when(lambda: the_deployment_to_return_to(a_history)) \
        .then(the_answer_was(the_last_of_the_stretch_before))


@pytest.mark.unit
def test_each_deployment_began_with_the_first_entry_applying_what_it_applied() -> None:
    # The stretches a rollback goes back over, asked for by their first entries. An
    # entry applying what the one before it did deploys nothing, and an edited
    # source or another revision each begin a deployment.
    the_first = _deployed(1, SOME_REVISION, SOME_SOURCE)
    the_source_edited = _deployed(3, SOME_REVISION, ANOTHER_SOURCE)
    the_next_revision = _deployed(4, ANOTHER_REVISION, ANOTHER_SOURCE)

    Scenario() \
        .given(a_history := [
            the_first,
            _deployed(2, SOME_REVISION, SOME_SOURCE),
            the_source_edited,
            the_next_revision
        ]) \
        .when(lambda: the_first_of_each_stretch(a_history)) \
        .then(the_answer_was([the_first, the_source_edited, the_next_revision]))


@pytest.mark.unit
def test_a_source_edited_at_one_revision_is_a_deployment_of_its_own() -> None:
    the_source_before = _deployed(1, SOME_REVISION, SOME_SOURCE)

    Scenario() \
        .given(a_history := [the_source_before, _deployed(2, SOME_REVISION, ANOTHER_SOURCE)]) \
        .when(lambda: the_deployment_to_return_to(a_history)) \
        .then(the_answer_was(the_source_before))


@pytest.mark.unit
@pytest.mark.parametrize("history", [
    pytest.param([], id="nothing deployed"),
    pytest.param([(SOME_REVISION, SOME_SOURCE)], id="one deployment"),
    pytest.param([(SOME_REVISION, SOME_SOURCE), (SOME_REVISION, SOME_SOURCE)],
                 id="one deployment synced twice"),
    pytest.param([(SOME_REVISION, SOME_SOURCE), (ANOTHER_REVISION, SOME_SOURCE),
                  (SOME_REVISION, SOME_SOURCE)],
                 id="a return of the revision"),
    pytest.param([(SOME_REVISION, SOME_SOURCE), (SOME_REVISION, ANOTHER_SOURCE),
                  (SOME_REVISION, SOME_SOURCE)],
                 id="a return of the source"),
    pytest.param([(SOME_REVISION, SOME_SOURCE), (ANOTHER_REVISION, SOME_SOURCE),
                  (SOME_REVISION, ANOTHER_SOURCE)],
                 id="a return of the revision while the source moved on"),
    pytest.param([(SOME_REVISION, SOME_SOURCE), (ANOTHER_REVISION, ANOTHER_SOURCE),
                  (A_THIRD_REVISION, SOME_SOURCE)],
                 id="a return of the source while the revision moved on")
])
def test_nothing_is_returned_to_where_nothing_is_earlier_or_the_one_running_is_a_return(
    history: list[tuple[str, str]]
) -> None:
    # After a good revision, a bad one and the good one again, the bad one is what
    # somebody took away, and a rollback would bring it back.
    Scenario() \
        .given(a_history := [_deployed(number, *applied)
                             for number, applied in enumerate(history)]) \
        .when(lambda: the_deployment_to_return_to(a_history)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_part_left_alone_holding_an_earlier_value_is_no_return() -> None:
    # The revision never moved, so holding it is no going back; the source moved to
    # one nothing earlier held, and is a change of its own to roll back.
    the_one_before = _deployed(2, ANOTHER_REVISION, SOME_SOURCE)

    Scenario() \
        .given(a_history := [
            _deployed(1, SOME_REVISION, SOME_SOURCE),
            the_one_before,
            _deployed(3, ANOTHER_REVISION, ANOTHER_SOURCE)
        ]) \
        .when(lambda: the_deployment_to_return_to(a_history)) \
        .then(the_answer_was(the_one_before))


@pytest.mark.unit
@pytest.mark.parametrize(("ours", "as_asked", "as_found", "standing"), [
    pytest.param(True, True, False, ComparedWithItsPlan.MADE,
                 id="the value asked for, under the mark"),
    pytest.param(False, False, True, ComparedWithItsPlan.AS_FOUND,
                 id="the value found, under no mark"),
    pytest.param(False, True, False, ComparedWithItsPlan.CHANGED_SINCE,
                 id="the value asked for, under no mark"),
    pytest.param(True, False, True, ComparedWithItsPlan.CHANGED_SINCE,
                 id="the value found, under the mark"),
    pytest.param(True, False, False, ComparedWithItsPlan.CHANGED_SINCE,
                 id="another value, under the mark"),
    pytest.param(False, False, False, ComparedWithItsPlan.CHANGED_SINCE,
                 id="another value, under no mark"),
    pytest.param(True, True, True, ComparedWithItsPlan.MADE,
                 id="a value that says nothing, under the mark"),
    pytest.param(False, True, True, ComparedWithItsPlan.AS_FOUND,
                 id="a value that says nothing, under no mark")
])
def test_a_change_is_compared_with_its_plan_by_its_value_and_its_mark_together(
    *, ours: bool, as_asked: bool, as_found: bool, standing: ComparedWithItsPlan
) -> None:
    # A value alone never says whose it is: a person can set the very one Argus
    # asked for, and a person's edit leaves Argus's mark where it was.
    Scenario() \
        .when(lambda: compared_with_its_plan(ours=ours, as_asked=as_asked,
                                             as_found=as_found)) \
        .then(the_answer_was(standing))


@pytest.mark.unit
@pytest.mark.parametrize(("ours", "as_asked", "as_found", "does"), [
    pytest.param(True, True, False, WhatAPutBackDoes.WRITES_IT_BACK,
                 id="the value asked for, under the mark"),
    pytest.param(False, True, False, WhatAPutBackDoes.LEAVES_IT,
                 id="the value asked for, under no mark"),
    pytest.param(False, False, True, WhatAPutBackDoes.FINDS_IT_BACK,
                 id="the value found, under no mark"),
    pytest.param(True, False, True, WhatAPutBackDoes.FINDS_IT_BACK,
                 id="the value found, under the mark"),
    pytest.param(True, False, False, WhatAPutBackDoes.LEAVES_IT,
                 id="another value, under the mark"),
    pytest.param(False, False, False, WhatAPutBackDoes.LEAVES_IT,
                 id="another value, under no mark")
])
def test_a_put_back_writes_over_argus_s_own_value_alone(*,
                                                        ours: bool,
                                                        as_asked: bool,
                                                        as_found: bool,
                                                        does: WhatAPutBackDoes) -> None:
    # A value back where Argus found it is back whoever put it there, so a mark
    # left standing over it changes nothing.
    Scenario() \
        .when(lambda: what_a_put_back_does(ours=ours, as_asked=as_asked, as_found=as_found)) \
        .then(the_answer_was(does))


def _deployed(number: int, revision: str, source: str = SOME_SOURCE) -> _Deployed:
    return _Deployed(number=number, applied=_Applied(revision=revision, source=source))
