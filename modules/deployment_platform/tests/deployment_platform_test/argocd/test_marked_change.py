"""One change to an object that carries Argus's mark, whatever kind of change it is.

What the kind here reads and writes and what it decides are doubles, so what is pinned
is what holds for every kind: what is asked of the platform and of the kind, and what
is decided from the answers. Which asks a scale-out, a raised floor or a pin to a card
takes, and what each says, is its own suite's.

Each case is about a place no one kind shows alone. An object that is gone reads as
nothing, and nothing is also what pods held to no card read as. A value something
else moves says nothing of whose the change is. And a plan is held to its rule only
once the platform has said what of this claim's is out there.
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, attempting
from deployment_platform import DeploymentPlatformUnavailable
from deployment_platform.argocd.marked_change import (
    MarkedChange,
    MarkedKind,
    Place,
    Reading,
    WhatIsDecided,
    WhereItIsKept,
    Words,
)
from deployment_platform.argocd.server import ArgoCdServer, MarkedObject
from mitigation_contract import (
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    ChangeRefused,
    Made,
    NotMade,
    Planned,
)

from deployment_platform_test.framework.marks import (
    THE_MOMENT_A_MARK_SAYS,
    THIS_CLAIM,
    a_mark,
    a_mark_found,
)
from deployment_platform_test.framework.refusals import (
    it_is_refused_as_unreachable,
    it_left_behind,
    it_was_refused_as,
    it_was_refused_as_changed_since,
)
from deployment_platform_test.framework.resuming import it_was_made

SOME_SERVICE = "io-shop"
SOME_CARD = "Tesla-T4"
SOME_OTHER_CARD = "Tesla-V100-SXM2-16GB"
SOME_MARK = a_mark()
WHAT_TOOK_IT_AWAY = "the object is gone"
WHY_THE_RULE_GIVES_NO_SUCH_PLAN = "the rule gives no such plan"
DONT_CARE_SINCE = THE_MOMENT_A_MARK_SAYS
DONT_CARE_PLATFORM_WORDS = "connection refused"

THERE = Place()
GONE = Place(taken_away=WHAT_TOOK_IT_AWAY)
MOVED_BY_SOMETHING_ELSE = Place(says_nothing=True)

# From no card at all: a value that is really there, and really nothing.
A_CHANGE_FROM_NOTHING = AcceleratorPinUndo(service=SOME_SERVICE, was_pinned_to=None,
                                           pinned_to=SOME_CARD, was_reconciling_itself=True,
                                           deployed_as=None)
A_PLAN_FROM_NOTHING = Planned(descriptor=A_CHANGE_FROM_NOTHING, since=DONT_CARE_SINCE)

SOME_WORDS: Words[AcceleratorPinUndo, str | None] = Words(
    noun="card",
    half="pin",
    whose_sync="",
    put_back_of="pin",
    already_made="already made",
    refused="refused",
    made="made",
    from_field=None,
    to_field="to",
    the_change=lambda record: f"the pin to {record.pinned_to}",
    named=lambda application: f"the pin of {application}",
    as_it_reads=lambda application, reading: f"{application} is held to {reading.value}",
    neither=lambda record: f"neither {record.was_pinned_to} nor {record.pinned_to}",
    could_not_read=lambda application: f"could not read {application}",
    could_not_write=lambda record: f"could not pin {record.service}"
)

type _AChange = MarkedChange[AcceleratorPinUndo, AcceleratorPinRestored, str | None]


@pytest.mark.unit
def test_a_value_that_is_really_nothing_is_where_the_plan_found_it_and_is_written() -> None:
    kind = _a_kind(at=THERE, reading=None)

    Scenario() \
        .given(a_change := _a_change(kind, _a_platform())) \
        .when(lambda: a_change.make(A_PLAN_FROM_NOTHING, SOME_MARK)) \
        .then(_the_value_was_written(kind, SOME_CARD))


@pytest.mark.unit
def test_an_object_gone_is_not_where_the_plan_found_nothing() -> None:
    # It reads as nothing, which is the value the plan found - and a change made to
    # it would have nowhere to go.
    kind = _a_kind(at=GONE, reading=None)

    Scenario() \
        .given(a_change := _a_change(kind, _a_platform())) \
        .when(attempting(lambda: a_change.make(A_PLAN_FROM_NOTHING, SOME_MARK))) \
        .then(all_of(it_was_refused_as_changed_since(), _no_value_was_written(kind)))


@pytest.mark.unit
def test_an_object_gone_is_left_and_said_gone_by_a_put_back() -> None:
    kind = _a_kind(at=GONE, reading=None)
    platform = _a_platform(reconciling_itself=False, switch_marked=True, marked=True)

    Scenario() \
        .given(a_change := _a_change(kind, platform)) \
        .when(lambda: a_change.put_back(A_CHANGE_FROM_NOTHING, SOME_MARK)) \
        .then(all_of(
            _it_answered(kind, half=False, sync=False, left_because=WHAT_TOOK_IT_AWAY,
                         sync_still_suspended=True, left_to_what_moves_it=False),
            _no_value_was_written(kind),
            _the_sync_was_left_suspended(platform)
        ))


@pytest.mark.unit
def test_a_change_to_a_value_that_says_nothing_is_made_by_its_mark_alone() -> None:
    kind = _a_kind(at=MOVED_BY_SOMETHING_ELSE, reading=SOME_OTHER_CARD)
    platform = _a_platform(reconciling_itself=False, switch_marked=True, marked=True)

    Scenario() \
        .given(a_change := _a_change(kind, platform)) \
        .when(lambda: a_change.was_made(A_PLAN_FROM_NOTHING, THIS_CLAIM)) \
        .then(it_was_made(A_CHANGE_FROM_NOTHING, THE_MOMENT_A_MARK_SAYS))


@pytest.mark.unit
def test_a_value_that_says_nothing_moved_since_the_plan_is_still_to_be_written() -> None:
    # Moved to a third value, under no mark of this claim's: a routine move, and not
    # somebody's change since.
    kind = _a_kind(at=MOVED_BY_SOMETHING_ELSE, reading=SOME_OTHER_CARD)

    Scenario() \
        .given(a_change := _a_change(kind, _a_platform())) \
        .when(lambda: a_change.make(A_PLAN_FROM_NOTHING, SOME_MARK)) \
        .then(_the_value_was_written(kind, SOME_CARD))


@pytest.mark.unit
def test_a_value_that_says_nothing_is_left_to_what_moves_it_and_the_sync_resumed() -> None:
    # Neither its mark nor what it reads is asked for: whatever they said, no value
    # would be written.
    kind = _a_kind(at=MOVED_BY_SOMETHING_ELSE, reading=SOME_CARD)
    platform = _a_platform(reconciling_itself=False, switch_marked=True, marked=True)

    Scenario() \
        .given(a_change := _a_change(kind, platform)) \
        .when(lambda: a_change.put_back(A_CHANGE_FROM_NOTHING, SOME_MARK)) \
        .then(all_of(
            _it_answered(kind, half=True, sync=True, left_because=None,
                         sync_still_suspended=False, left_to_what_moves_it=True),
            _no_value_was_written(kind),
            _the_sync_was_resumed(platform),
            _no_mark_was_read(platform)
        ))


@pytest.mark.unit
def test_a_plan_the_rule_does_not_give_is_refused_saying_what_this_claim_left() -> None:
    kind = _a_kind(at=THERE, reading=None, refusing_the_plan=True)
    platform = _a_platform(reconciling_itself=False, switch_marked=True)

    Scenario() \
        .given(a_change := _a_change(kind, platform)) \
        .when(attempting(lambda: a_change.make(A_PLAN_FROM_NOTHING, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ChangeRefused),
            it_left_behind(A_CHANGE_FROM_NOTHING),
            _no_value_was_written(kind)
        ))


@pytest.mark.unit
def test_a_plan_is_not_held_to_the_rule_where_the_platform_cannot_be_read() -> None:
    kind = _a_kind(at=THERE, reading=None, refusing_the_plan=True)
    platform = _a_platform()
    platform.is_syncing_itself.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS
    )

    Scenario() \
        .given(a_change := _a_change(kind, platform)) \
        .when(attempting(lambda: a_change.make(A_PLAN_FROM_NOTHING, SOME_MARK))) \
        .then(all_of(it_is_refused_as_unreachable(expected=True), _no_value_was_written(kind)))


@pytest.mark.unit
def test_a_record_that_does_not_say_what_was_asked_for_puts_nothing_back() -> None:
    kind = _a_kind(at=THERE, reading=SOME_CARD)
    kind.decides.asked_for.side_effect = None
    kind.decides.asked_for.return_value = None
    platform = _a_platform(reconciling_itself=False, switch_marked=True, marked=True)

    Scenario() \
        .given(a_change := _a_change(kind, platform)) \
        .when(lambda: a_change.put_back(A_CHANGE_FROM_NOTHING, SOME_MARK)) \
        .then(all_of(
            _it_answered(kind, half=False, sync=False, left_because=None,
                         sync_still_suspended=False, left_to_what_moves_it=False),
            _no_value_was_written(kind),
            _the_sync_was_left_suspended(platform)
        ))


@pytest.mark.unit
def test_a_value_back_where_it_was_found_counts_as_put_back_under_argus_s_own_mark() -> None:
    kind = _a_kind(at=THERE, reading=None)
    platform = _a_platform(reconciling_itself=False, switch_marked=True, marked=True)

    Scenario() \
        .given(a_change := _a_change(kind, platform)) \
        .when(lambda: a_change.put_back(A_CHANGE_FROM_NOTHING, SOME_MARK)) \
        .then(all_of(
            _it_answered(kind, half=True, sync=True, left_because=None,
                         sync_still_suspended=False, left_to_what_moves_it=False),
            _no_value_was_written(kind),
            _the_sync_was_resumed(platform)
        ))


def _a_kind(*, at: Place, reading: str | None, refusing_the_plan: bool = False) -> Any:
    """A kind of change whose value is `at` a place and reads `reading` there, and
    whose rule gives the plan it is asked about unless `refusing_the_plan`."""
    kept = create_autospec(WhereItIsKept, instance=True)
    kept.the_place.return_value = at
    kept.the_value_at.return_value = Reading(place=at, value=reading)
    kept.write.return_value = None

    decides = create_autospec(WhatIsDecided, instance=True)
    decides.asked_for.side_effect = lambda record: record.pinned_to
    decides.found_at.side_effect = lambda record: record.was_pinned_to
    decides.why_the_rule_gives_no_such_plan.return_value = (
        WHY_THE_RULE_GIVES_NO_SUCH_PLAN if refusing_the_plan else None
    )
    decides.what_to_write.side_effect = (
        lambda record, dont_care_reading, dont_care_left: (record, record.pinned_to)
    )
    decides.answered.side_effect = _answered

    return MarkedKind(
        marked=MarkedObject.DEPLOYMENT,
        logger=logging.getLogger(__name__),
        refusal=ChangeRefused,
        found_made=Made[AcceleratorPinUndo],
        found_not_made=NotMade[AcceleratorPinUndo],
        words=SOME_WORDS,
        kept=kept,
        decides=decides
    )


def _answered(*, half: bool, sync: bool, left_because: str | None,
              sync_still_suspended: bool,
              left_to_what_moves_it: bool) -> AcceleratorPinRestored:
    return AcceleratorPinRestored(pin_put_back=half, reconciliation_put_back=sync,
                                  left_because=left_because,
                                  reconciliation_still_suspended=sync_still_suspended)


def _a_platform(*, reconciling_itself: bool = True,
                switch_marked: bool = False,
                marked: bool = False) -> Any:
    """A platform whose switch and object each carry this claim's mark where a case
    says so, and none otherwise."""
    marks = {MarkedObject.APPLICATION: switch_marked, MarkedObject.DEPLOYMENT: marked}
    platform = create_autospec(ArgoCdServer, instance=True)
    platform.is_syncing_itself.return_value = reconciling_itself
    platform.mark_on.side_effect = (
        lambda dont_care_application, kind: a_mark_found(THIS_CLAIM) if marks[kind] else None
    )

    return platform


def _a_change(kind: Any, platform: Any) -> _AChange:
    return MarkedChange(kind, platform)


def _it_answered(kind: Any, **expected: object) -> Assertion[object]:
    """What the kind was asked to answer with, the one time it was."""
    def assertion(dont_care_answer: object) -> bool:
        asked = [call.kwargs for call in kind.decides.answered.call_args_list]

        if asked != [expected]:
            raise AssertionError(
                f"Expected the put-back to be answered once with [{expected}], got {asked}."
            )

        return True

    return assertion


def _the_value_was_written(kind: Any, value: str) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        written = [call.args[2] for call in kind.kept.write.call_args_list]

        if written != [value]:
            raise AssertionError(f"Expected [{value}] to be written once, got {written}.")

        return True

    return assertion


def _no_value_was_written(kind: Any) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if kind.kept.write.called:
            raise AssertionError(
                f"Expected no value to be written, got {kind.kept.write.call_args_list}."
            )

        return True

    return assertion


def _the_sync_was_resumed(platform: Any) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if not platform.resume_sync.called:
            raise AssertionError(
                f"Expected the sync to be resumed, and the platform was asked only "
                f"{platform.method_calls}."
            )

        return True

    return assertion


def _the_sync_was_left_suspended(platform: Any) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if platform.resume_sync.called:
            raise AssertionError(
                f"Expected the sync to be left as it was, got "
                f"{platform.resume_sync.call_args_list}."
            )

        return True

    return assertion


def _no_mark_was_read(platform: Any) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if platform.mark_on.called:
            raise AssertionError(
                f"Expected no mark to be read, got {platform.mark_on.call_args_list}."
            )

        return True

    return assertion
