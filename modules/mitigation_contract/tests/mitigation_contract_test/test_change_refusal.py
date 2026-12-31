"""Why the write tier did not make a change, as a value and as what is raised:
what each kind may say, how it is read, what the raised refusal tells its
catcher, and the function a tool builds each kind with.

The kind decides what a caller does next, so a refusal that said what its kind
cannot - a platform on a refusal that is not about one, a change performed on
one nobody overtook, something left behind by one raised before anything was
touched - is refused where it is built rather than acted on wrongly far away.
"""

from __future__ import annotations

import pytest
from argus_testkit.assertions import Assertion, all_of, an_error_was_raised, the_answer_was
from argus_testkit.scenario import Scenario, attempting
from mitigation_contract import (
    AcceleratorPinUndo,
    ChangeRefusal,
    ChangeRefusalKind,
    ChangeRefused,
    DeploymentRef,
    DeploymentRollbackUndo,
    a_change_made_since,
    a_lost_run,
    a_refusal_saying_what_it_left,
    an_exhausted_action,
    an_unreachable_platform,
    with_what_it_left,
)
from pydantic import ValidationError

SOME_WORDS = "the platform said no"
SOME_PLATFORM = "some-deployment-platform"
SOME_SUSPENSION = DeploymentRollbackUndo(
    service="some-application",
    was_on=DeploymentRef(id="41", revision="0f1e2d3"),
    rolled_back_to=DeploymentRef(id="40", revision="9e8d7c6"),
    was_reconciling_itself=True,
    deployed_as=None
)
# Every kind but the one a platform is named on, the one a change is performed
# on, and the two raised before anything was touched.
NOT_ABOUT_A_PLATFORM = [kind for kind in ChangeRefusalKind
                        if kind is not ChangeRefusalKind.PLATFORM_UNREACHABLE]
NOBODY_OVERTOOK = [kind for kind in ChangeRefusalKind
                   if kind is not ChangeRefusalKind.CHANGED_SINCE]
RAISED_BEFORE_ANYTHING_WAS_TOUCHED = [ChangeRefusalKind.RUN_LOST, ChangeRefusalKind.EXHAUSTED]


@pytest.mark.unit
@pytest.mark.parametrize("kind", NOT_ABOUT_A_PLATFORM)
def test_a_refusal_not_about_a_platform_names_none(kind: ChangeRefusalKind) -> None:
    Scenario() \
        .when(attempting(lambda: ChangeRefusal(kind=kind, said=SOME_WORDS,
                                               platform=SOME_PLATFORM,
                                               left_behind=None, performed=False))) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
def test_a_platform_that_did_not_answer_is_named() -> None:
    Scenario() \
        .when(attempting(lambda: ChangeRefusal(kind=ChangeRefusalKind.PLATFORM_UNREACHABLE,
                                               said=SOME_WORDS, left_behind=None,
                                               performed=False))) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
@pytest.mark.parametrize("kind", NOBODY_OVERTOOK)
def test_only_a_change_somebody_overtook_says_it_was_performed(kind: ChangeRefusalKind) -> None:
    Scenario() \
        .when(attempting(lambda: ChangeRefusal(
            kind=kind, said=SOME_WORDS, left_behind=None, performed=True,
            platform=SOME_PLATFORM if kind is ChangeRefusalKind.PLATFORM_UNREACHABLE else None
        ))) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
@pytest.mark.parametrize("kind", RAISED_BEFORE_ANYTHING_WAS_TOUCHED)
def test_a_refusal_raised_before_anything_was_touched_leaves_nothing_behind(
    kind: ChangeRefusalKind
) -> None:
    Scenario() \
        .when(attempting(lambda: ChangeRefusal(kind=kind, said=SOME_WORDS,
                                               left_behind=SOME_SUSPENSION,
                                               performed=False))) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
@pytest.mark.parametrize("kind", list(ChangeRefusalKind))
def test_only_a_refusal_nobody_accounted_for_does_not_know_what_it_left(
    kind: ChangeRefusalKind
) -> None:
    Scenario() \
        .given(a_refusal := _a_refusal_of(kind)) \
        .when(lambda: a_refusal.left_behind_known) \
        .then(the_answer_was(kind is not ChangeRefusalKind.UNACCOUNTED))


@pytest.mark.unit
def test_a_platform_that_did_not_answer_is_said_before_the_words() -> None:
    # What a person reads names the platform first, as the tier always said it.
    Scenario() \
        .given(refusal := ChangeRefusal(kind=ChangeRefusalKind.PLATFORM_UNREACHABLE,
                                        said=SOME_WORDS, platform=SOME_PLATFORM,
                                        left_behind=None, performed=False)) \
        .when(lambda: refusal.words) \
        .then(the_answer_was(f"{SOME_PLATFORM} {SOME_WORDS}"))


@pytest.mark.unit
def test_the_words_are_said_without_the_space_around_them() -> None:
    Scenario() \
        .given(refusal := ChangeRefusal(kind=ChangeRefusalKind.LEFT_BEHIND_KNOWN,
                                        said=f"  {SOME_WORDS} ", left_behind=None,
                                        performed=False)) \
        .when(lambda: refusal.words) \
        .then(the_answer_was(SOME_WORDS))


@pytest.mark.unit
def test_a_refusal_raised_says_its_words_and_carries_the_refusal_whole() -> None:
    # Its message is what a log line and a span say, and what a person reads.
    Scenario() \
        .given(refusal := ChangeRefusal(kind=ChangeRefusalKind.PLATFORM_UNREACHABLE,
                                        said=SOME_WORDS, platform=SOME_PLATFORM,
                                        left_behind=SOME_SUSPENSION, performed=False)) \
        .when(lambda: ChangeRefused(refusal)) \
        .then(all_of(
            _it_says(f"{SOME_PLATFORM} {SOME_WORDS}"),
            _it_carries(refusal)
        ))


@pytest.mark.unit
def test_a_refusal_raised_tells_its_catcher_what_the_refusal_says() -> None:
    # What a catcher decides on, read off the exception rather than reached
    # through it: which refusal, what it left, whether that is all, and
    # whether the change had landed.
    Scenario() \
        .given(refusal := a_change_made_since(SOME_WORDS, SOME_SUSPENSION, performed=True)) \
        .when(lambda: ChangeRefused(refusal)) \
        .then(_it_tells(kind=ChangeRefusalKind.CHANGED_SINCE, undo_descriptor=SOME_SUSPENSION,
                        left_behind_known=True, performed=True))


@pytest.mark.unit
def test_a_refusal_raised_says_when_it_cannot_vouch_for_what_it_left() -> None:
    Scenario() \
        .given(refusal := with_what_it_left(SOME_WORDS, None)) \
        .when(lambda: ChangeRefused(refusal)) \
        .then(_it_tells(kind=ChangeRefusalKind.UNACCOUNTED, undo_descriptor=None,
                        left_behind_known=False, performed=False))


@pytest.mark.unit
def test_an_exhausted_action_is_refused_as_spent() -> None:
    Scenario() \
        .when(lambda: an_exhausted_action(SOME_WORDS)) \
        .then(the_answer_was(ChangeRefusal(kind=ChangeRefusalKind.EXHAUSTED, said=SOME_WORDS,
                                           left_behind=None, performed=False)))


@pytest.mark.unit
def test_an_unreachable_platform_is_named_with_what_was_left_behind() -> None:
    Scenario() \
        .when(lambda: an_unreachable_platform(SOME_PLATFORM, SOME_WORDS, SOME_SUSPENSION)) \
        .then(the_answer_was(ChangeRefusal(kind=ChangeRefusalKind.PLATFORM_UNREACHABLE,
                                         said=SOME_WORDS, platform=SOME_PLATFORM,
                                         left_behind=SOME_SUSPENSION, performed=False)))


@pytest.mark.unit
def test_a_refusal_saying_what_it_left_is_known_to_say_all_of_it() -> None:
    Scenario() \
        .when(lambda: a_refusal_saying_what_it_left(SOME_WORDS, SOME_SUSPENSION)) \
        .then(the_answer_was(ChangeRefusal(kind=ChangeRefusalKind.LEFT_BEHIND_KNOWN,
                                         said=SOME_WORDS, left_behind=SOME_SUSPENSION,
                                         performed=False)))


@pytest.mark.unit
def test_a_refusal_with_what_it_left_does_not_vouch_for_the_rest() -> None:
    Scenario() \
        .when(lambda: with_what_it_left(SOME_WORDS, SOME_SUSPENSION)) \
        .then(the_answer_was(ChangeRefusal(kind=ChangeRefusalKind.UNACCOUNTED,
                                         said=SOME_WORDS, left_behind=SOME_SUSPENSION,
                                         performed=False)))


@pytest.mark.unit
def test_a_change_made_since_carries_what_it_left_and_whether_it_was_performed() -> None:
    Scenario() \
        .when(lambda: a_change_made_since(SOME_WORDS, SOME_SUSPENSION, performed=True)) \
        .then(the_answer_was(ChangeRefusal(kind=ChangeRefusalKind.CHANGED_SINCE,
                                         said=SOME_WORDS, left_behind=SOME_SUSPENSION,
                                         performed=True)))


@pytest.mark.unit
def test_a_lost_run_is_refused_as_lost() -> None:
    Scenario() \
        .when(lambda: a_lost_run(SOME_WORDS)) \
        .then(the_answer_was(ChangeRefusal(kind=ChangeRefusalKind.RUN_LOST, said=SOME_WORDS,
                                           left_behind=None, performed=False)))


@pytest.mark.unit
def test_a_descriptor_recording_that_there_was_nothing_before_survives_the_crossing(
) -> None:
    # "There was no pin" is a fact a descriptor records, in a field with no
    # default. Encoded as though it were absent, the descriptor stops parsing on
    # the far side, and a suspension it records arrives as nothing left behind -
    # an application sitting un-reconciled that no withdrawal will put back.
    refusal = an_unreachable_platform(SOME_PLATFORM, SOME_WORDS, AcceleratorPinUndo(
        service="some-application",
        was_pinned_to=None,
        pinned_to="some-card",
        was_reconciling_itself=True,
        deployed_as=None
    ))

    Scenario() \
        .given(refusal) \
        .when(lambda: _across_the_wire(refusal)) \
        .then(the_answer_was(refusal))


@pytest.mark.unit
def test_a_refusal_crosses_the_wire_whole() -> None:
    # Read back on the far side as the value it was on this one: its kind, its
    # words and what it left behind - the caller acts on all three.
    refusal = a_refusal_saying_what_it_left(SOME_WORDS, SOME_SUSPENSION)

    Scenario() \
        .given(refusal) \
        .when(lambda: _across_the_wire(refusal)) \
        .then(the_answer_was(refusal))


def _across_the_wire(refusal: ChangeRefusal) -> ChangeRefusal:
    """`refusal` as the far side reads it: written as JSON, as a server answers
    with it, and read back from that."""
    return ChangeRefusal.model_validate_json(refusal.model_dump_json())


def _a_refusal_of(kind: ChangeRefusalKind) -> ChangeRefusal:
    """A refusal of `kind` saying only what every kind may say."""
    return ChangeRefusal(
        kind=kind, said=SOME_WORDS, left_behind=None, performed=False,
        platform=SOME_PLATFORM if kind is ChangeRefusalKind.PLATFORM_UNREACHABLE else None
    )


def _it_says(expected: str) -> Assertion[ChangeRefused]:
    def assertion(raised: ChangeRefused) -> bool:
        if str(raised) != expected:
            raise AssertionError(f"Expected the refusal to say [{expected}], and it said "
                                 f"[{raised}].")

        return True

    return assertion


def _it_tells(*,
              kind: ChangeRefusalKind,
              undo_descriptor: DeploymentRollbackUndo | None,
              left_behind_known: bool,
              performed: bool) -> Assertion[ChangeRefused]:
    def assertion(raised: ChangeRefused) -> bool:
        expected = (kind, undo_descriptor, left_behind_known, performed)
        told = (raised.kind, raised.undo_descriptor, raised.left_behind_known, raised.performed)

        if told != expected:
            raise AssertionError(f"Expected the raised refusal to tell (kind, undo_descriptor, "
                                 f"left_behind_known, performed) as {expected!r}, and it told "
                                 f"{told!r}.")

        return True

    return assertion


def _it_carries(expected: ChangeRefusal) -> Assertion[ChangeRefused]:
    def assertion(raised: ChangeRefused) -> bool:
        if raised.refusal != expected:
            raise AssertionError(f"Expected the refusal to carry {expected!r}, and it carried "
                                 f"{raised.refusal!r}.")

        return True

    return assertion
