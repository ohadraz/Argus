"""An action said as every place showing it says it: what was done, what was not,
what is left for a person to do, what was tried, which candidate it was for, and
whether it left something to put back."""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from mitigation_contract import (
    DISCARD_CACHE_ENTRIES,
    PIN_AUTOSCALER,
    PIN_TO_ACCELERATOR,
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    SCALE_OUT,
    ActionType,
    for_the_candidate,
    what_is_recommended,
    what_is_recommended_doing,
    what_the_action_does,
    what_to_do,
    what_was_done,
    what_was_not_done,
    what_was_tried,
    whether_it_can_be_put_back,
)

SOME_LABEL = "C3"

# Taken from the demo app (Argus-Demo-Target-App): its service and the card its
# replicas run on. They must not change unless the demo app does.
SOME_SERVICE = "io-shop"
SOME_CARD = "Tesla-V100-SXM2-16GB"

SOME_FLAG = "some-ramped-flag"
SOME_SUBJECT = "some-subject"


@pytest.mark.unit
def test_which_candidate_an_action_was_for_is_said_by_its_label() -> None:
    # The page's resolution and the brief the model writes from both say it,
    # and two spellings of one fact read as two facts.
    Scenario() \
        .when(
            lambda: for_the_candidate(SOME_LABEL)
        ) \
        .then(
            the_answer_was(f"for {SOME_LABEL}")
        )


@pytest.mark.parametrize(("has_a_way_back", "said"), [(True, "can be put back"),
                                                      (False, "nothing to put back")])
@pytest.mark.unit
def test_whether_an_action_can_be_put_back_is_said_without_the_tier_s_words(
        *, has_a_way_back: bool, said: str) -> None:
    # Not "reversible" and "irreversible": those two name the autonomy tier, and
    # a restart - pre-authorised, taken unasked - shown as irreversible read as
    # Argus having broken its own rule. What the record holds is whether there is
    # anything to put back, and the page and the brief both say it.
    Scenario() \
        .when(
            lambda: whether_it_can_be_put_back(has_a_way_back=has_a_way_back,
                                               left_behind_known=True)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.parametrize(("has_a_way_back", "said"), [
    (True, "can be put back"),
    (False, "not known whether anything is left to put back")
])
@pytest.mark.unit
def test_an_action_nobody_can_account_for_is_not_said_to_leave_nothing_to_put_back(
        *, has_a_way_back: bool, said: str) -> None:
    # A refusal whose change request's answer was lost may have changed
    # something nobody recorded, and "nothing to put back" beside "not known
    # whether anything was changed" contradicts itself. What it does carry can
    # still be put back.
    Scenario() \
        .when(
            lambda: whether_it_can_be_put_back(has_a_way_back=has_a_way_back,
                                               left_behind_known=False)
        ) \
        .then(
            the_answer_was(said)
        )


@pytest.mark.unit
def test_an_action_done_is_said_in_words_rather_than_by_its_tag() -> None:
    # A document lists what was done long after anybody reads the action's
    # tag, so it says it the way the account's own line does.
    Scenario() \
        .given(
            SOME_FLAG
        ) \
        .when(
            lambda: what_was_done(REVERT_FEATURE_FLAG, SOME_FLAG)
        ) \
        .then(
            _it_ended(f"Reverted the feature flag {SOME_FLAG}")
        )


@pytest.mark.unit
def test_a_pin_done_is_said_with_the_card_it_held_the_pods_to() -> None:
    # Said without it, an overview that also spoke of purchases held for
    # review read "held the pods" as a pause: the card is what they were held
    # to, as the account's own line says.
    some_application = SOME_SERVICE
    some_card = SOME_CARD

    Scenario() \
        .when(
            lambda: what_was_done(PIN_TO_ACCELERATOR, some_application, some_card)
        ) \
        .then(
            _it_ended(f"Held the pods of {some_application} to {some_card}")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("action_type", "said"), [
    (REVERT_FEATURE_FLAG, f"Revert {SOME_SUBJECT}"),
    (RESTART_SERVICE, f"Restart {SOME_SUBJECT}"),
    (ROLL_BACK_DEPLOYMENT, f"Roll {SOME_SUBJECT} back"),
    (SCALE_OUT, f"Scale {SOME_SUBJECT} out"),
    (PIN_AUTOSCALER, f"Hold {SOME_SUBJECT}'s autoscaler still"),
    (DISCARD_CACHE_ENTRIES, f"Discard {SOME_SUBJECT}'s stale cached figures"),
    (PIN_TO_ACCELERATOR, f"Hold {SOME_SUBJECT}'s pods to one accelerator card")
])
def test_an_action_left_to_do_is_said_as_an_instruction(action_type: ActionType,
                                                        said: str) -> None:
    # An action item is something a person does, and the list it sits in says
    # the rest as instructions - "Review and merge the proposed fix". The
    # gerund the account's own line uses, "rolling io-shop back", reads there
    # as a phrase left unfinished. The same verb, so the item and the line
    # read as one action.
    Scenario() \
        .given(SOME_SUBJECT) \
        .when(lambda: what_to_do(action_type, SOME_SUBJECT)) \
        .then(the_answer_was(said))


@pytest.mark.unit
def test_a_scale_out_at_a_ceiling_is_recommended_as_raising_that_ceiling() -> None:
    # The scale-out itself is what the autoscaler would take back, so a person told to do
    # that would do it for nothing.
    some_ceiling = 5

    Scenario() \
        .given(some_ceiling) \
        .when(lambda: (
            what_is_recommended(SCALE_OUT, SOME_SERVICE, some_ceiling),
            what_is_recommended_doing(SCALE_OUT, SOME_SERVICE, some_ceiling)
        )) \
        .then(the_answer_was((f"Raise {SOME_SERVICE}'s autoscaler ceiling of 5",
                              f"raising {SOME_SERVICE}'s autoscaler ceiling of [5]")))


@pytest.mark.unit
@pytest.mark.parametrize("action_type", [SCALE_OUT, ROLL_BACK_DEPLOYMENT])
def test_an_action_no_ceiling_held_back_is_recommended_as_the_action(
        action_type: ActionType) -> None:
    Scenario() \
        .given(action_type) \
        .when(lambda: (
            what_is_recommended(action_type, SOME_SERVICE, None),
            what_is_recommended_doing(action_type, SOME_SERVICE, None)
        )) \
        .then(the_answer_was((what_to_do(action_type, SOME_SERVICE),
                              what_the_action_does(action_type, SOME_SERVICE))))


@pytest.mark.unit
@pytest.mark.parametrize(("action_type", "said"), [
    (REVERT_FEATURE_FLAG, f"Did not revert the feature flag {SOME_SUBJECT}"),
    (RESTART_SERVICE, f"Did not restart {SOME_SUBJECT}"),
    (ROLL_BACK_DEPLOYMENT, f"Did not roll back the deployment of {SOME_SUBJECT}"),
    (SCALE_OUT, f"Did not scale out the deployment of {SOME_SUBJECT}"),
    (PIN_AUTOSCALER, f"Did not raise the autoscaler floor of {SOME_SUBJECT}"),
    (DISCARD_CACHE_ENTRIES, f"Did not discard the stale cached figures of {SOME_SUBJECT}"),
    (PIN_TO_ACCELERATOR, f"Did not hold the pods of {SOME_SUBJECT}")
])
def test_an_action_never_performed_is_said_as_not_done(action_type: ActionType,
                                                       said: str) -> None:
    # An attempt that ended before its write - a platform that did not answer,
    # an action with nowhere left to go. Said in the past tense, it tells a
    # reader the service was changed when nothing was.
    Scenario() \
        .given(SOME_SUBJECT) \
        .when(lambda: what_was_not_done(action_type, SOME_SUBJECT)) \
        .then(the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("action_type", "said"), [
    (REVERT_FEATURE_FLAG, f"tried reverting {SOME_SUBJECT}"),
    (RESTART_SERVICE, f"tried restarting {SOME_SUBJECT}"),
    (ROLL_BACK_DEPLOYMENT, f"tried rolling {SOME_SUBJECT} back"),
    (SCALE_OUT, f"tried scaling {SOME_SUBJECT} out"),
    (PIN_AUTOSCALER, f"tried holding {SOME_SUBJECT}'s autoscaler still"),
    (DISCARD_CACHE_ENTRIES, f"tried discarding {SOME_SUBJECT}'s stale cached figures"),
    (PIN_TO_ACCELERATOR, f"tried holding {SOME_SUBJECT}'s pods to one accelerator card")
])
def test_an_action_already_tried_is_said_as_the_action_it_was(action_type: ActionType,
                                                              said: str) -> None:
    # For a later round of the investigation, which reasons about the action it
    # is told about. Every attempt was once said as "set <subject> off", and a
    # model told a heap had been set off went looking for a toggle nobody ever
    # flipped. The words the lines filing and recalling an attempt use, so the
    # model and the record read one action.
    Scenario() \
        .given(SOME_SUBJECT) \
        .when(lambda: what_was_tried(action_type, SOME_SUBJECT, enabled=None)) \
        .then(the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("enabled", "said"), [
    (False, f"tried reverting {SOME_FLAG}, leaving it OFF"),
    (True, f"tried reverting {SOME_FLAG}, leaving it ON")
])
def test_a_flag_already_tried_is_said_with_the_state_it_was_left_in(*, enabled: bool,
                                                                    said: str) -> None:
    # A flag is reverted by switching it off and a withdrawn fallback by
    # switching it on, and a model told only that one was reverted cannot say
    # which state is now in effect.
    Scenario() \
        .given(SOME_FLAG) \
        .when(lambda: what_was_tried(REVERT_FEATURE_FLAG, SOME_FLAG, enabled=enabled)) \
        .then(the_answer_was(said))


def _it_ended(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if not said.endswith(expected):
            raise AssertionError(f"Expected a sentence ending [{expected}], got [{said}].")

        return True

    return assertion
