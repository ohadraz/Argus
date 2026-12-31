"""Holding a deployment to one card through the platform, and letting it go.

A drain: the pods move off a class of hardware and nothing deployed changes. What
is worth pinning is the order and the record. The order is the platform's rule,
as it is for every action that changes live state under a GitOps controller - a
reconciling application has its declared pod template re-applied at the next
sync, selector included, so reconciliation is suspended first and resumed last.
The record is what the selector was before, including that there was none,
because "there was no pin" and "nobody wrote down what there was" lead an undo
to opposite actions.

Which card to pin to is not decided here. It arrives worked out from a placement
recorded before anything was done; the adapter is told it, as the scale-out is told
nothing and the rollback is told nothing, and does the work.

A pin is planned before it is made, as the adapter's other changes are. The plan
reads which card the pods are held to and whether the platform reconciles the
application, is dated by the platform's own clock, and changes nothing. The write
takes the plan and compares before it writes: the selector and the sync switch
are each written only where they are still what the plan found, taken as made
only where they are what it asked for under this claim's mark, and refused as
changed since otherwise - with nothing written. A refusal says what this claim's
marks show already landed: where its suspension still stands, the plan travels
on the refusal as what it left behind.

And a withdrawal lets go only of what is still Argus's. Pods still held to the card
Argus asked for, under this claim's mark, are let go; pods already back where Argus
found them need no write; any other selector is somebody's since, and is left as
they set it - the very card Argus asked for among them, where the mark is not this
claim's - with the reconciliation Argus suspended left suspended where it still is,
since resuming it would have the platform re-apply git over them.

How Argo CD is asked any of this - the selectors, a merge patch carried as text,
a null that removes a key - is the client's, and pinned in its own suite.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
    the_error_mentioned,
)
from deployment_platform import DeploymentPlatformRefused, DeploymentPlatformUnavailable
from deployment_platform.argocd.accelerators import (
    AcceleratorPinRefused,
    AcceleratorPinsOnArgoCd,
    AlreadyPinned,
    plan_accelerator_pin,
)
from deployment_platform.argocd.server import ArgoCdServer, MarkedObject, MarkFound
from mitigation_contract import (
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    ChangeRefusalKind,
    Planned,
)

from deployment_platform_test.framework.assertions import (
    it_was_asked_in_order,
    the_plan_is_dated,
    the_sync_policy_was_not_touched,
    the_time_was_read_first,
)
from deployment_platform_test.framework.deploying import (
    EVERY_NAME_IT_MAY_HAVE_THERE,
    SOME_NAME_OF_THE_PLATFORM_S,
    called_something_else,
    every_service_deployed,
    its_record_says_it_is_called,
)
from deployment_platform_test.framework.marks import (
    ANOTHER_CLAIM,
    THE_MOMENT_A_MARK_SAYS,
    THIS_CLAIM,
    a_mark,
    a_mark_found,
    every_write_carried,
)
from deployment_platform_test.framework.putting_back import (
    it_was_left_because,
    it_was_not_left_alone,
    the_suspension_is_said_to_stand,
)
from deployment_platform_test.framework.refusals import (
    it_is_refused_as_unreachable,
    it_left_behind,
    it_was_refused_as,
    it_was_refused_as_changed_since,
    its_change_is_said_performed,
    its_kind_is,
    what_it_left_is_known,
)
from deployment_platform_test.framework.resuming import (
    it_is_still_argus_s,
    it_refused_as_the_write_does,
    it_was_changed_since,
    it_was_made,
    nobody_can_say,
    nothing_landed,
)

SOME_SERVICE = "io-shop"
# What every pin and restore here is made under. One for the file: which action
# a write is for is the caller's, and what is asserted is only that the writes
# carry it.
SOME_MARK = a_mark()
# What the platform says when it fails or refuses a call: whatever it says, the
# refusal here is decided by which call failed and how.
DONT_CARE_PLATFORM_WORDS = "the platform did not do it"

# The platform's own clock when a plan reads it.
SOME_TIME_ON_THE_PLATFORM = datetime(2026, 11, 18, 13, 4, 30, tzinfo=UTC)
# When the platform answered the write it was asked for, by its own clock.
THE_MOMENT_THE_PLATFORM_ANSWERED = SOME_TIME_ON_THE_PLATFORM + timedelta(seconds=2)
# When a plan handed to a write was read. The write compares what it finds with
# what the plan says, never with when.
DONT_CARE_SINCE = datetime(2026, 11, 18, 13, 0, tzinfo=UTC)

THE_FLEETS_CARD = "Tesla-V100-SXM2-16GB"
SOME_OTHER_CARD = "NVIDIA-A100-SXM4-40GB"
# A card somebody held the pods to since, which is neither of the two above.
A_CARD_SOMEBODY_CHOSE = "Tesla-T4"

# What a pin onto a deployment held to no card leaves, where it suspended the
# sync and the pods were never moved.
THE_SUSPENSION = AcceleratorPinUndo(
    service=SOME_SERVICE,
    was_pinned_to=None,
    pinned_to=THE_FLEETS_CARD,
    was_reconciling_itself=True,
    deployed_as=None
)

# How every service of these cases is deployed.
DEPLOYED_AS = every_service_deployed()

# Where the change under test logs its records.
ITS_LOGGER = "deployment_platform.argocd.accelerators"


def _pins(platform: ArgoCdServer) -> AcceleratorPinsOnArgoCd:
    return AcceleratorPinsOnArgoCd(platform, DEPLOYED_AS)


def a_platform(pinned_to: str | None = None,
               *, reconciling_itself: bool = True,
               marked: Mapping[MarkedObject, str | MarkFound] | None = None) -> Any:
    """A platform whose pods are held to `pinned_to`, its objects carrying the
    claims `marked` names by object - none, unless a case says so."""
    platform = create_autospec(ArgoCdServer, instance=True)
    platform.accelerator_pin_of.return_value = pinned_to
    platform.is_syncing_itself.return_value = reconciling_itself
    platform.now.return_value = SOME_TIME_ON_THE_PLATFORM
    # A write whose answer said no moment, unless a case gives it one.
    platform.set_accelerator_pin.return_value = None

    marks = marked or {}

    def mark_on(dont_care_application: str, kind: MarkedObject) -> MarkFound | None:
        found = marks.get(kind)

        return a_mark_found(found) if isinstance(found, str) else found

    platform.mark_on.side_effect = mark_on

    return platform


def a_platform_as_the_pin_left_it(pinned_to: str | None = THE_FLEETS_CARD,
                                  *, reconciling_itself: bool = False,
                                  marked_by: str | None = THIS_CLAIM) -> Any:
    """A platform a pin of Argus's has been through: the pods held to the card
    the pin named unless a case names another, and not syncing itself, because
    the pin suspended that, unless a case says somebody turned it back on.

    The Deployment carries this claim's mark, which a person's edit leaves in
    place, unless a case names another in `marked_by` - or none, where the
    suspension landed and the pin never did."""
    pin_marked = {} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by}

    return a_platform(pinned_to=pinned_to, reconciling_itself=reconciling_itself,
                      marked={MarkedObject.APPLICATION: THIS_CLAIM, **pin_marked})


@pytest.mark.unit
@pytest.mark.parametrize("some_name", EVERY_NAME_IT_MAY_HAVE_THERE)
def test_a_plan_records_what_the_platform_calls_the_service_where_that_differs(
    some_name: str | None
) -> None:
    # Whoever turns the sync back on by hand looks for it under the platform's name.
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: plan_accelerator_pin(
            SOME_SERVICE, THE_FLEETS_CARD, platform,
            every_service_deployed(called=some_name)
        )) \
        .then(its_record_says_it_is_called(some_name))


@pytest.mark.unit
def test_a_plan_records_no_pin_where_there_was_none() -> None:
    platform = a_platform(pinned_to=None, reconciling_itself=True)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform,
                                           DEPLOYED_AS)) \
        .then(_the_plan_carries(AcceleratorPinUndo(
            service=SOME_SERVICE,
            was_pinned_to=None,
            pinned_to=THE_FLEETS_CARD,
            was_reconciling_itself=True,
            deployed_as=None
        )))


@pytest.mark.unit
def test_a_plan_records_the_pin_it_replaces_and_sync_as_found_off() -> None:
    platform = a_platform(pinned_to=SOME_OTHER_CARD, reconciling_itself=False)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform,
                                           DEPLOYED_AS)) \
        .then(_the_plan_carries(AcceleratorPinUndo(
            service=SOME_SERVICE,
            was_pinned_to=SOME_OTHER_CARD,
            pinned_to=THE_FLEETS_CARD,
            was_reconciling_itself=False,
            deployed_as=None
        )))


@pytest.mark.unit
def test_a_plan_is_dated_by_the_platforms_own_clock() -> None:
    # What a resumed walk asks "has anybody changed it since?" from.
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform,
                                           DEPLOYED_AS)) \
        .then(the_plan_is_dated(SOME_TIME_ON_THE_PLATFORM))


@pytest.mark.unit
def test_a_plan_reads_the_platforms_clock_before_the_state_it_dates() -> None:
    # A time read after the state could postdate a change the plan never saw,
    # and a later "nothing changed since" would then hide it.
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform,
                                           DEPLOYED_AS)) \
        .then(the_time_was_read_first(platform))


@pytest.mark.unit
def test_a_plan_changes_nothing() -> None:
    # It is read before the claim is written, so anything it wrote would be a
    # change no claim accounts for.
    platform = a_platform(reconciling_itself=True)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform,
                                           DEPLOYED_AS)) \
        .then(_nothing_was_written(platform))


@pytest.mark.unit
def test_a_deployment_already_pinned_to_the_card_is_refused_by_the_plan() -> None:
    # Nothing to move. A caller told "done" would record a mitigation that never
    # happened and judge the service against it, so the action is reported
    # exhausted and the walk moves on.
    platform = a_platform(pinned_to=THE_FLEETS_CARD)

    Scenario() \
        .given(platform) \
        .when(attempting(
            lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform, DEPLOYED_AS)
        )) \
        .then(all_of(
            an_error_was_raised(AlreadyPinned),
            its_kind_is(ChangeRefusalKind.EXHAUSTED),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_platform_that_never_answered_the_read_is_reported_as_unreachable() -> None:
    platform = a_platform()
    platform.accelerator_pin_of.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS
    )

    Scenario() \
        .given(platform) \
        .when(attempting(
            lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform, DEPLOYED_AS)
        )) \
        .then(all_of(
            _it_is_reported_as_an_unreachable_platform(),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_platform_that_refused_the_read_is_not_reported_as_unreachable() -> None:
    # It answered, so every other action through it is still there to try - and
    # nothing was touched, because the read is the first thing a pin asks.
    platform = a_platform()
    platform.accelerator_pin_of.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(platform) \
        .when(attempting(
            lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform, DEPLOYED_AS)
        )) \
        .then(all_of(
            _it_is_not_reported_as_an_unreachable_platform(),
            _it_pinned(platform, [])
        ))


@pytest.mark.unit
def test_a_platform_that_would_not_say_its_time_is_not_planned_on() -> None:
    # A plan with no date is one a resumed walk could not ask "since when?" of.
    platform = a_platform()
    platform.now.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(platform) \
        .when(attempting(
            lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform, DEPLOYED_AS)
        )) \
        .then(all_of(
            _it_is_reported_as_an_unreachable_platform(),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_card_the_platform_would_not_name_is_known_to_have_changed_nothing() -> None:
    # Nothing had been asked to change, so however the read failed, nothing did.
    platform = a_platform()
    platform.accelerator_pin_of.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(platform) \
        .when(attempting(
            lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform, DEPLOYED_AS)
        )) \
        .then(all_of(
            it_was_refused_as(AcceleratorPinRefused),
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=True),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_asking_whether_it_syncs_itself_is_a_read_and_changes_nothing() -> None:
    platform = a_platform()
    platform.is_syncing_itself.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS, known_not_applied=False
    )

    Scenario() \
        .given(platform) \
        .when(attempting(
            lambda: plan_accelerator_pin(SOME_SERVICE, THE_FLEETS_CARD, platform, DEPLOYED_AS)
        )) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=True),
            what_it_left_is_known(expected=True),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_a_pin_holds_the_deployment_to_the_card_its_plan_named() -> None:
    platform = a_platform(pinned_to=None)

    Scenario() \
        .given(a_plan := _a_plan()) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(_it_pinned(platform, [THE_FLEETS_CARD]))


@pytest.mark.unit
def test_a_pin_answers_with_the_descriptor_its_plan_carried() -> None:
    platform = a_platform(pinned_to=None)

    Scenario() \
        .given(a_plan := _a_plan()) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(_it_answered_with(a_plan.descriptor))


@pytest.mark.unit
def test_reconciliation_is_suspended_before_the_pin() -> None:
    # A pin taken under automated sync is a mitigation with a timer on it: the
    # next sync re-applies the declared template and takes the selector off.
    platform = a_platform(reconciling_itself=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(it_was_asked_in_order(platform, "suspend_sync", "set_accelerator_pin"))


@pytest.mark.unit
def test_every_write_a_pin_makes_carries_its_actions_mark() -> None:
    # The suspension and the selector alike: either left on the platform
    # unmarked is a change nobody can tell from a person's.
    platform = a_platform(reconciling_itself=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            every_write_carried(platform, "suspend_sync", SOME_MARK),
            every_write_carried(platform, "set_accelerator_pin", SOME_MARK)
        ))


@pytest.mark.unit
def test_an_application_nobody_was_reconciling_is_left_alone() -> None:
    platform = a_platform(reconciling_itself=False)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(the_sync_policy_was_not_touched(platform))


@pytest.mark.unit
def test_a_pin_replacing_another_card_where_the_plan_found_it_is_written() -> None:
    # Held to the card the plan found, under an earlier claim of Argus's: what
    # the plan planned from, not a change since.
    platform = a_platform(pinned_to=SOME_OTHER_CARD,
                          marked={MarkedObject.DEPLOYMENT: ANOTHER_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=SOME_OTHER_CARD)) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(_it_pinned(platform, [THE_FLEETS_CARD]))


@pytest.mark.unit
@pytest.mark.parametrize("was_reconciling_itself", [True, False],
                         ids=["argus-suspended-the-sync", "the-sync-was-already-off"])
def test_a_pin_this_claim_already_made_is_answered_as_made_and_writes_nothing(
    *, was_reconciling_itself: bool
) -> None:
    # The same write asked again - a reply lost on the way back, a walk resumed
    # after its worker died. The pods are held to the card asked for and the
    # Deployment carries this claim's mark, so the first asking made it:
    # answered as made, not as exhausted, and nothing written twice. The
    # Application carries this claim's mark only where this claim suspended its
    # sync.
    suspended_by_this_claim = ({MarkedObject.APPLICATION: THIS_CLAIM} if was_reconciling_itself
                               else {})
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM, **suspended_by_this_claim})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=was_reconciling_itself)) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            _it_answered_with(a_plan.descriptor)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_pods_on_the_card_the_plan_named_without_this_claims_mark_are_changed_since(
    marked_by: str | None
) -> None:
    # The right card by somebody else's hand. Taking it as made would claim a
    # change Argus did not make, and a withdrawal would then let go of a pin
    # that was never Argus's.
    platform = a_platform(pinned_to=THE_FLEETS_CARD,
                          marked={} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("held_to", [None, A_CARD_SOMEBODY_CHOSE],
                         ids=["back-where-the-plan-found-them", "on-another-card"])
def test_pods_under_this_claims_mark_but_not_on_its_card_are_changed_since(
    held_to: str | None
) -> None:
    # This claim's pin landed - the suspension and the selector, both under its
    # mark - and somebody moved the pods after it, back where they were
    # included. Redoing it would write over them. The suspension still stands,
    # so the refusal carries the plan, which is what a withdrawal puts it back
    # from.
    platform = a_platform(pinned_to=held_to, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM,
                                  MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=None, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=True),
            it_left_behind(a_plan.descriptor),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_pods_moved_where_sync_was_already_off_are_still_this_claims_to_put_back() -> None:
    # The sync was off before the plan, so no suspension of this claim's stands
    # to say the change is its own: the pin's mark alone does, and the refusal
    # carries the plan on the strength of it.
    platform = a_platform(pinned_to=A_CARD_SOMEBODY_CHOSE, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=None, was_reconciling_itself=False)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=True),
            it_left_behind(a_plan.descriptor),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("held_to", [A_CARD_SOMEBODY_CHOSE, None],
                         ids=["held-to-another-card", "let-go-of-every-card"])
def test_a_pin_somebody_changed_since_the_plan_is_refused_before_anything_is_written(
    held_to: str | None
) -> None:
    # Before the sync switch too: a suspension written ahead of a refused pin
    # would be a change the refusal does not account for. A selector somebody
    # took off is a change as much as one somebody moved.
    platform = a_platform(pinned_to=held_to, reconciling_itself=True)

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=SOME_OTHER_CARD)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            it_is_refused_as_unreachable(expected=False),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_pods_somebody_moved_under_this_claims_suspension_leave_the_suspension() -> None:
    # The suspension landed under this claim and the pin did not, and somebody
    # held the pods to a card of their own in between. Nothing is written over
    # them, and the switch this claim turned off is still off - so the refusal
    # carries the plan, which is what puts it back on.
    platform = a_platform(pinned_to=A_CARD_SOMEBODY_CHOSE, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=None, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            it_left_behind(a_plan.descriptor),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_sync_somebody_turned_off_where_a_pin_is_made_is_refused_naming_the_missing_mark(
) -> None:
    # The card is this claim's and so was the suspension, until the Application was
    # re-created without its mark and somebody turned its sync off. All of it stands
    # as the pin leaves it, so the mark the sync has lost is what is said.
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=None, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            the_error_mentioned("without this action's mark on the sync"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_pin_made_and_undone_since_is_refused_saying_so() -> None:
    # The card and the sync are both back where the plan found them, under the
    # marks this claim left on them. "Not where it was found" would be untrue.
    platform = a_platform(pinned_to=None, reconciling_itself=True,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM,
                                  MarkedObject.DEPLOYMENT: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=None, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=True),
            the_error_mentioned("mark the pin from"),
            the_error_mentioned("was made and undone since"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_suspension_alone_made_and_undone_since_is_refused_saying_so() -> None:
    # The card never moved, and the sync is running again under this claim's mark:
    # what was made and undone is the suspension and no more.
    platform = a_platform(pinned_to=None, reconciling_itself=True,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=None, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            the_error_mentioned("mark the suspension for the pin from"),
            the_error_mentioned("was made and undone since"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_card_somebody_sets_while_the_sync_is_read_is_not_written_over() -> None:
    # As the plan found it until the sync is read, which is the last read before the
    # card's own, and somebody's from then on. Read any earlier, the card would still
    # be the plan's and be written.
    platform = _where_somebody_sets_a_card_while_the_sync_is_read(
        a_platform(pinned_to=None, reconciling_itself=True), A_CARD_SOMEBODY_CHOSE
    )

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=None, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            the_error_mentioned(f"[{A_CARD_SOMEBODY_CHOSE}]"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_pods_somebody_held_to_the_card_the_plan_names_are_refused_naming_the_missing_mark(
    marked_by: str | None
) -> None:
    # The suspension landed under this claim and the pin did not, and somebody
    # held the pods to the very card the plan names. That is where the pin would
    # have left them, so what tells the two apart - the mark - is what is said.
    pin_marked = {} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by}
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM, **pin_marked})

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=None, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            it_left_behind(a_plan.descriptor),
            the_error_mentioned("without this action's mark on the card"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_re_ask_naming_where_it_found_the_pods_still_carries_the_suspension() -> None:
    # A plan the rule does not give, whose suspension stands under this claim: the
    # refusal says what this claim left out there, which a withdrawal puts back.
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=THE_FLEETS_CARD, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(AcceleratorPinRefused),
            what_it_left_is_known(expected=True),
            it_left_behind(a_plan.descriptor),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_plan_naming_where_it_found_the_pods_is_not_judged_on_a_platform_unread() -> None:
    # What of this claim's is out there cannot be said, so it is the platform's
    # failure that is refused, and not the plan.
    platform = a_platform(pinned_to=THE_FLEETS_CARD)
    platform.accelerator_pin_of.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS
    )

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=THE_FLEETS_CARD, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(AcceleratorPinRefused),
            it_is_refused_as_unreachable(expected=True),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("found_on", [THE_FLEETS_CARD, SOME_OTHER_CARD],
                         ids=["the-fleet-s-card", "another-card"])
def test_a_plan_pinning_the_pods_where_it_found_them_is_refused_by_the_write(
    found_on: str
) -> None:
    # The write holds the plan to the plan step's own rule from the plan's own
    # "was": a pin moves the pods somewhere they were not held. One naming where
    # it found them moves nothing, and would be judged as though it had. Refused
    # plainly, before the sync switch is touched.
    platform = a_platform(pinned_to=found_on)
    pinning_where_found = Planned[AcceleratorPinUndo](
        descriptor=AcceleratorPinUndo(service=SOME_SERVICE, was_pinned_to=found_on,
                                      pinned_to=found_on, was_reconciling_itself=True,
                                      deployed_as=None),
        since=DONT_CARE_SINCE
    )

    Scenario() \
        .given(pinning_where_found) \
        .when(attempting(lambda: _pins(platform).make(pinning_where_found, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(AcceleratorPinRefused),
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=True),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_sync_this_claim_suspended_is_not_suspended_again() -> None:
    # The suspension landed under this claim and the pin did not: the pin is
    # written, and the switch is left where this claim put it.
    platform = a_platform(pinned_to=None, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            the_sync_policy_was_not_touched(platform),
            _it_pinned(platform, [THE_FLEETS_CARD])
        ))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_a_sync_suspended_since_the_plan_without_this_claims_mark_is_changed_since(
    marked_by: str | None
) -> None:
    # The plan found it reconciling, and somebody else has stopped it since. A
    # descriptor saying Argus suspended it would have a withdrawal resume what
    # they stopped.
    platform = a_platform(reconciling_itself=False,
                          marked={} if marked_by is None else {MarkedObject.APPLICATION: marked_by})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_sync_running_again_under_this_claims_mark_is_changed_since() -> None:
    # Argus suspended it under this claim and it is reconciling again, so
    # somebody turned it back on. Suspending it again would overrule them.
    platform = a_platform(pinned_to=None, reconciling_itself=True,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_sync_turned_on_since_a_plan_that_found_it_off_is_changed_since() -> None:
    # A pin written now would be taken off at the next sync, and the descriptor
    # would say the sync was never Argus's to put back.
    platform = a_platform(pinned_to=None, reconciling_itself=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("read", ["accelerator_pin_of", "is_syncing_itself", "mark_on"])
def test_a_pin_that_could_not_read_what_is_there_now_writes_nothing(read: str) -> None:
    # The compare is what makes the write safe to ask, and a compare against a
    # read that never came back is no compare at all.
    platform = a_platform(pinned_to=None)
    getattr(platform, read).side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(AcceleratorPinRefused),
            what_it_left_is_known(expected=True),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_platform_unavailable_when_sync_is_suspended_is_reported_as_unreachable() -> None:
    # The suspension is the first thing a pin changes, so a platform that said
    # it did not handle it has left the estate as it found it, and the card was
    # never asked for.
    platform = a_platform(reconciling_itself=True)
    platform.suspend_sync.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS,
                                                                      known_not_applied=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            _it_is_reported_as_an_unreachable_platform(),
            _it_pinned(platform, [])
        ))


@pytest.mark.unit
def test_a_pin_that_left_sync_suspended_says_so_and_still_reports_the_platform() -> None:
    # The platform went away between the suspension and the pin, so what is left
    # behind is the suspension alone - and it travels on the failure, so the walk
    # can narrow itself and still know an application is sitting un-reconciled.
    platform = a_platform(pinned_to=None, reconciling_itself=True)
    platform.set_accelerator_pin.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS, known_not_applied=True
    )

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            _it_is_reported_as_an_unreachable_platform(),
            it_left_behind(THE_SUSPENSION)
        ))


@pytest.mark.unit
def test_a_suspension_whose_answer_was_lost_is_not_said_to_have_changed_nothing() -> None:
    platform = a_platform()
    platform.suspend_sync.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS, known_not_applied=False
    )

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(AcceleratorPinRefused),
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=False),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_a_pin_rejected_after_sync_was_suspended_says_the_suspension_is_left() -> None:
    platform = a_platform(pinned_to=None, reconciling_itself=True)
    platform.set_accelerator_pin.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS,
                                                                        known_not_applied=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=True),
            it_left_behind(THE_SUSPENSION)
        ))


@pytest.mark.unit
def test_a_pin_whose_answer_was_lost_carries_the_suspension_and_no_more() -> None:
    # The pods may be moving this second. The suspension is carried, and
    # nothing is said to be all of it.
    platform = a_platform(pinned_to=None, reconciling_itself=True)
    platform.set_accelerator_pin.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS, known_not_applied=False
    )

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=False),
            it_left_behind(THE_SUSPENSION)
        ))


@pytest.mark.unit
def test_a_platform_that_answered_and_refused_is_not_reported_as_unreachable() -> None:
    platform = a_platform(reconciling_itself=False)
    platform.set_accelerator_pin.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(_it_is_not_reported_as_an_unreachable_platform())


@pytest.mark.unit
def test_every_write_a_restore_makes_carries_its_mark() -> None:
    platform = a_platform_as_the_pin_left_it()

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(all_of(
            every_write_carried(platform, "set_accelerator_pin", SOME_MARK),
            every_write_carried(platform, "resume_sync", SOME_MARK)
        ))


@pytest.mark.unit
def test_restoring_takes_the_pin_off_where_there_was_none() -> None:
    platform = a_platform_as_the_pin_left_it()

    Scenario() \
        .given(descriptor := _a_descriptor(was_pinned_to=None)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(all_of(
            _it_pinned(platform, [None]),
            _it_reports_restored(pin=True, automated_sync=True)
        ))


@pytest.mark.unit
def test_restoring_puts_back_the_pin_somebody_else_had_set() -> None:
    platform = a_platform_as_the_pin_left_it()

    Scenario() \
        .given(descriptor := _a_descriptor(was_pinned_to=SOME_OTHER_CARD)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(_it_pinned(platform, [SOME_OTHER_CARD]))


@pytest.mark.unit
def test_the_pin_is_put_back_before_reconciliation_is() -> None:
    # Turning reconciliation on first would have the platform take the selector
    # off on its own - unverifiably, at a moment nothing here chose.
    platform = a_platform_as_the_pin_left_it()

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(it_was_asked_in_order(platform, "set_accelerator_pin", "resume_sync"))


@pytest.mark.unit
def test_restoring_leaves_reconciliation_off_where_argus_found_it_off() -> None:
    platform = a_platform_as_the_pin_left_it()

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=False)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(all_of(
            the_sync_policy_was_not_touched(platform),
            _it_reports_restored(pin=True, automated_sync=True)
        ))


@pytest.mark.unit
def test_a_restore_that_only_managed_the_pin_says_so() -> None:
    platform = a_platform_as_the_pin_left_it()
    platform.resume_sync.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(_it_reports_restored(pin=True, automated_sync=False))


@pytest.mark.unit
def test_a_restore_that_could_not_reach_the_platform_at_all_says_so() -> None:
    platform = a_platform_as_the_pin_left_it()
    platform.set_accelerator_pin.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS
    )
    platform.resume_sync.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(_it_reports_restored(pin=False, automated_sync=False))


@pytest.mark.unit
def test_a_pin_still_argus_s_is_let_go_and_said_to_be_nobody_else_s() -> None:
    # The pods are still held to the card Argus pinned them to, under this
    # claim's mark.
    platform = a_platform_as_the_pin_left_it(pinned_to=THE_FLEETS_CARD)

    Scenario() \
        .given(descriptor := _a_descriptor(was_pinned_to=None)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(all_of(
            _it_pinned(platform, [None]),
            _it_reports_restored(pin=True, automated_sync=True),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_pods_already_back_where_argus_found_them_are_not_written_again() -> None:
    # Somebody - anybody - has already let them go. Nothing is written for the
    # pin, and it counts as put back; the sync Argus suspended is still Argus's
    # to resume.
    platform = a_platform_as_the_pin_left_it(pinned_to=SOME_OTHER_CARD)

    Scenario() \
        .given(descriptor := _a_descriptor(was_pinned_to=SOME_OTHER_CARD)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(all_of(
            _it_pinned(platform, []),
            every_write_carried(platform, "resume_sync", SOME_MARK),
            _it_reports_restored(pin=True, automated_sync=True),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
@pytest.mark.parametrize("somebody_s", [A_CARD_SOMEBODY_CHOSE, None],
                         ids=["held-to-another-card", "let-go-of-every-card"])
def test_a_pin_somebody_changed_since_is_left_as_they_set_it(somebody_s: str | None) -> None:
    # Putting the selector back would replace their decision, and resuming sync
    # would have the platform re-apply git over it - so neither is written. A
    # selector somebody took off is a change as much as one somebody moved.
    platform = a_platform_as_the_pin_left_it(pinned_to=somebody_s)

    Scenario() \
        .given(descriptor := _a_descriptor(was_pinned_to=SOME_OTHER_CARD)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            it_was_left_because(*([] if somebody_s is None else [f"[{somebody_s}]"]))
        ))


@pytest.mark.unit
def test_a_card_somebody_sets_while_the_mark_is_read_is_left_as_they_set_it() -> None:
    # Argus's own until its mark is read, and somebody's from then on - under the
    # same mark, which a person's edit leaves in place. Read before the mark, the
    # card would still be Argus's and be put back over theirs.
    platform = _where_somebody_sets_a_card_while_the_marks_are_read(
        a_platform_as_the_pin_left_it(), A_CARD_SOMEBODY_CHOSE
    )

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            it_was_left_because(f"[{A_CARD_SOMEBODY_CHOSE}]"),
            the_suspension_is_said_to_stand(expected=True)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_the_card_argus_asked_for_chosen_by_somebody_else_is_left_as_they_set_it(
    marked_by: str | None
) -> None:
    # Argus's suspension landed and its pin never did, and somebody held the
    # pods to the very card Argus was about to. The card reads as Argus's own
    # and the mark says it is not: let go, it would undo what they did.
    platform = a_platform_as_the_pin_left_it(pinned_to=THE_FLEETS_CARD, marked_by=marked_by)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            it_was_left_because(f"[{THE_FLEETS_CARD}]", "without this action's mark"),
            the_suspension_is_said_to_stand(expected=True)
        ))


@pytest.mark.unit
def test_pods_argus_never_moved_need_no_mark_for_the_sync_to_be_put_back() -> None:
    # The suspension landed and the pin never did, so nothing marks the
    # Deployment. There is no pin to let go of and so nothing to ask of whose it
    # is, and the sync Argus suspended is still Argus's to resume.
    platform = a_platform_as_the_pin_left_it(pinned_to=SOME_OTHER_CARD, marked_by=None)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_pinned_to=SOME_OTHER_CARD)) \
        .when(lambda: _pins(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _it_pinned(platform, []),
            every_write_carried(platform, "resume_sync", SOME_MARK),
            _it_reports_restored(pin=True, automated_sync=True),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("was_reconciling_itself", "syncing_now", "still_suspended"),
    [
        pytest.param(True, False, True, id="argus-suspended-it-and-it-is-still-off"),
        pytest.param(True, True, False, id="somebody-turned-it-back-on"),
        pytest.param(False, False, False, id="it-was-off-before-argus-came")
    ]
)
def test_a_pin_left_as_somebody_set_it_says_whether_argus_s_suspension_still_stands(
    *, was_reconciling_itself: bool, syncing_now: bool, still_suspended: bool
) -> None:
    # Read from the platform, because only it knows: a person who reverted in
    # git and turned sync back on has ended Argus's suspension themselves, and
    # one sync was off for before Argus came was never suspended by Argus.
    platform = a_platform_as_the_pin_left_it(pinned_to=A_CARD_SOMEBODY_CHOSE,
                                             reconciling_itself=syncing_now)

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=was_reconciling_itself)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            the_suspension_is_said_to_stand(expected=still_suspended)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("read", ["accelerator_pin_of", "mark_on"])
def test_a_restore_that_could_not_read_whose_the_pin_is_writes_nothing(read: str) -> None:
    # Writing on a reading that never came back is the blind put-back the check
    # exists to prevent - so neither half is written, neither is said to be
    # back, and nothing is said to have been found.
    platform = a_platform_as_the_pin_left_it()
    getattr(platform, read).side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            _it_reports_restored(pin=False, automated_sync=False),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_a_restore_that_could_not_read_whether_sync_is_back_on_writes_nothing() -> None:
    # The last read, made only where the pin is somebody's: without it nobody
    # can say whether Argus's suspension still stands, and the answer says
    # nothing it could not establish.
    platform = a_platform_as_the_pin_left_it(pinned_to=A_CARD_SOMEBODY_CHOSE)
    platform.is_syncing_itself.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            _it_reports_restored(pin=False, automated_sync=False),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_a_pin_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # A change to production, and what it changed.
    platform = a_platform()

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            a_plan := _a_plan()
        ) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.INFO,
                                  "deployment pinned to accelerator",
                                  values={"service": SOME_SERVICE,
                                          "accelerator": THE_FLEETS_CARD})
        )


@pytest.mark.unit
def test_a_pin_is_logged_under_both_names_where_the_platform_s_differs(
    caplog: pytest.LogCaptureFixture
) -> None:
    platform = a_platform()

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            a_plan := called_something_else(_a_plan(was_reconciling_itself=True))
        ) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.INFO,
                                  "deployment pinned to accelerator",
                                  values={"service": SOME_SERVICE,
                                          "application": SOME_NAME_OF_THE_PLATFORM_S})
        )


@pytest.mark.unit
def test_a_pin_refused_after_sync_was_suspended_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The refusal leaves reconciliation off on purpose, and the line says so:
    # an application nobody is reconciling looks healthy until the next deploy
    # quietly does not arrive. With the platform's own words, which are what tells
    # a refusal from an answer that never came.
    some_failure = "the platform did not answer in time"
    platform = a_platform(reconciling_itself=True)
    platform.set_accelerator_pin.side_effect = DeploymentPlatformRefused(some_failure)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).make(a_plan, SOME_MARK))) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.WARNING,
                                  "accelerator pin refused",
                                  values={"service": SOME_SERVICE,
                                          "sync_suspended": True,
                                          "failure": some_failure})
        )


@pytest.mark.unit
def test_a_complete_restore_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # A change to production as much as the action was.
    platform = a_platform_as_the_pin_left_it()

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            descriptor := _a_descriptor(was_reconciling_itself=True)
        ) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.INFO,
                                  "change restored",
                                  values={"service": SOME_SERVICE,
                                          "put_back_of": "accelerator pin"})
        )


@pytest.mark.unit
def test_a_restore_that_only_managed_the_pin_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The quiet half. The application looks put back and is receiving nothing
    # anybody ships to it, and no other line would say so.
    platform = a_platform_as_the_pin_left_it()
    platform.resume_sync.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.WARNING,
                                  "change not fully restored",
                                  values={"service": SOME_SERVICE,
                                          "put_back_of": "accelerator pin",
                                          "its_own_half_put_back": True,
                                          "reconciliation_put_back": False})
        )


@pytest.mark.unit
def test_a_restore_step_that_failed_is_logged_as_an_error(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The restore reports which half it lost, never why. The why is here, and
    # it is what a person putting the other half back by hand needs first.
    platform = a_platform_as_the_pin_left_it()
    platform.resume_sync.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).put_back(descriptor, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.ERROR,
                                  "restore step failed",
                                  values={"service": SOME_SERVICE,
                                          "step": "automated sync"},
                                  failure=DeploymentPlatformUnavailable)
        )


def _where_somebody_sets_a_card_while_the_marks_are_read(platform: Any, card: str) -> Any:
    """`platform`, holding what it held until the first mark is read and `card`
    from then on: somebody's change, made between two of a caller's reads."""
    the_marks: Callable[[str, MarkedObject], MarkFound | None] = platform.mark_on.side_effect

    def mark_on(application: str, kind: MarkedObject) -> MarkFound | None:
        platform.accelerator_pin_of.return_value = card

        return the_marks(application, kind)

    platform.mark_on.side_effect = mark_on

    return platform


def _where_somebody_sets_a_card_while_the_sync_is_read(platform: Any, card: str) -> Any:
    """`platform`, holding what it held until its sync is read and `card` from
    then on: somebody's change, made between a caller's last two reads."""
    syncing_itself: bool = platform.is_syncing_itself.return_value

    def is_syncing_itself(application: str) -> bool:
        platform.accelerator_pin_of.return_value = card

        return syncing_itself

    platform.is_syncing_itself.side_effect = is_syncing_itself

    return platform


def _a_descriptor(was_pinned_to: str | None = None,
                  *, was_reconciling_itself: bool = True) -> AcceleratorPinUndo:
    return AcceleratorPinUndo(
        service=SOME_SERVICE,
        was_pinned_to=was_pinned_to,
        pinned_to=THE_FLEETS_CARD,
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def _a_plan(was_pinned_to: str | None = None,
            *, was_reconciling_itself: bool = True) -> Planned[AcceleratorPinUndo]:
    """The plan a pin to the fleet's card makes, from the card it found."""
    return Planned(descriptor=_a_descriptor(was_pinned_to,
                                            was_reconciling_itself=was_reconciling_itself),
                   since=DONT_CARE_SINCE)


def _nothing_was_written(platform: Any) -> Assertion[object]:
    """Neither the selector nor the sync policy - the reads are what an action
    that left the pods alone did ask."""
    def assertion(dont_care_result: object) -> bool:
        written = [name for name, operation in (
            ("the pin", platform.set_accelerator_pin),
            ("the sync policy", platform.resume_sync),
            ("the sync policy", platform.suspend_sync)
        ) if operation.called]

        if written:
            raise AssertionError(
                f"Expected nothing written, and {written} were: "
                f"{platform.method_calls}."
            )

        return True

    return assertion


def _it_pinned(platform: Any, cards: list[str | None]) -> Assertion[object]:
    """The cards pinned to, in turn - the mark each carried is
    `every_write_carried`'s to say."""
    def assertion(dont_care_result: object) -> bool:
        asked = [call.args[:2] for call in platform.set_accelerator_pin.call_args_list]
        expected = [(SOME_SERVICE, card) for card in cards]

        if asked != expected:
            raise AssertionError(
                f"Expected the platform to be asked to pin {expected}, and it was "
                f"asked {asked}."
            )

        return True

    return assertion


def _nothing_was_changed(platform: Any) -> Assertion[Exception | None]:
    def assertion(dont_care_error: Exception | None) -> bool:
        changed = [
            name for name, operation in (
                ("the pin", platform.set_accelerator_pin),
                ("the sync policy", platform.suspend_sync)
            )
            if operation.called
        ]

        if changed:
            raise AssertionError(
                f"Expected a refusal to change nothing, and it wrote "
                f"{sorted(changed)}."
            )

        return True

    return assertion


def _the_plan_carries(expected: AcceleratorPinUndo) -> Assertion[Planned[AcceleratorPinUndo]]:
    def assertion(plan: Planned[AcceleratorPinUndo]) -> bool:
        if plan.descriptor != expected:
            raise AssertionError(
                f"Expected the plan to carry {expected!r}, and it carries "
                f"{plan.descriptor!r}."
            )

        return True

    return assertion


def _it_answered_with(expected: AcceleratorPinUndo) -> Assertion[AcceleratorPinUndo]:
    def assertion(descriptor: AcceleratorPinUndo) -> bool:
        if descriptor != expected:
            raise AssertionError(
                f"Expected the pin to answer with {expected!r}, and it answered "
                f"with {descriptor!r}."
            )

        return True

    return assertion


def _it_is_reported_as_an_unreachable_platform() -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, AcceleratorPinRefused):
            raise AssertionError(
                f"Expected the pin to be refused, and what was raised was "
                f"{raised!r}."
            )

        if raised.refusal.kind is not ChangeRefusalKind.PLATFORM_UNREACHABLE:
            raise AssertionError(
                f"Expected the refusal to report a platform that could not be "
                f"reached, and it was [{raised.refusal.kind}]: [{raised}]."
            )

        return True

    return assertion


def _it_is_not_reported_as_an_unreachable_platform() -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, AcceleratorPinRefused):
            raise AssertionError(
                f"Expected the pin to be refused, and what was raised was "
                f"{raised!r}."
            )

        if raised.refusal.kind is ChangeRefusalKind.PLATFORM_UNREACHABLE:
            raise AssertionError(
                f"Expected the refusal to be reported as this action's own, and "
                f"it reported a platform that could not be reached: [{raised}]."
            )

        return True

    return assertion


def _it_reports_restored(*, pin: bool,
                         automated_sync: bool) -> Assertion[AcceleratorPinRestored]:
    def assertion(restored: AcceleratorPinRestored) -> bool:
        reported = (restored.pin_put_back, restored.reconciliation_put_back)

        if reported != (pin, automated_sync):
            raise AssertionError(
                f"Expected the pin put back to be [{pin}] and automated sync to "
                f"be [{automated_sync}], and it reported {reported}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_pin_made_is_answered_dated_by_the_platform_s_answer_to_it() -> None:
    # What the way back is dated by, on the platform's own clock - never the
    # mark's moment, which is Argus's.
    platform = a_platform(pinned_to=None)
    platform.set_accelerator_pin.return_value = THE_MOMENT_THE_PLATFORM_ANSWERED

    Scenario() \
        .given(a_plan := _a_plan()) \
        .when(lambda: _pins(platform).make(a_plan, SOME_MARK)) \
        .then(_it_answered_with(
            a_plan.descriptor.model_copy(update={"written_at": THE_MOMENT_THE_PLATFORM_ANSWERED})
        ))


# What a pin of Argus's that suspended the sync left marked: the Deployment's
# selector, and the switch.
MARKED_BY_THIS_CLAIM = {MarkedObject.DEPLOYMENT: THIS_CLAIM,
                        MarkedObject.APPLICATION: THIS_CLAIM}


@pytest.mark.unit
@pytest.mark.parametrize(
    ("was_reconciling_itself", "marked"),
    [
        pytest.param(True, MARKED_BY_THIS_CLAIM, id="argus-suspended-the-sync"),
        pytest.param(False, {MarkedObject.DEPLOYMENT: THIS_CLAIM},
                     id="the-sync-was-already-off")
    ]
)
def test_a_pin_to_a_card_as_argus_left_it_is_still_argus_s(
    *, was_reconciling_itself: bool, marked: dict[MarkedObject, str]
) -> None:
    # The pods on the card it named under this claim's mark, and the sync off -
    # under this claim's mark where it suspended it, as it was found where it
    # was already off.
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False, marked=marked)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=was_reconciling_itself)) \
        .when(lambda: _pins(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_is_still_argus_s())


@pytest.mark.unit
@pytest.mark.parametrize(
    ("held_to", "found_naming"),
    [
        pytest.param(None, ["held to no card at all"], id="let-off-every-card"),
        pytest.param(A_CARD_SOMEBODY_CHOSE, [f"[{A_CARD_SOMEBODY_CHOSE}]"],
                     id="held-to-another-card")
    ]
)
def test_pods_moved_since_the_pin_are_a_change_since(held_to: str | None,
                                                     found_naming: list[str]) -> None:
    # This claim's pin landed and somebody moved the pods after - off every
    # card, back where the plan found them, included. What was found says the
    # card they are held to now, or that they are held to none.
    platform = a_platform(pinned_to=held_to, reconciling_itself=False,
                          marked=MARKED_BY_THIS_CLAIM)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_was_changed_since(*found_naming))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_pods_on_the_card_named_without_this_claims_mark_are_a_change_since(
    marked_by: str | None
) -> None:
    # The right card by somebody else's hand - written over Argus's since,
    # whoever wrote it. It is where the pin left it, so the mark is what is said.
    pin_marked = {} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by}
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM, **pin_marked})

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_was_changed_since("without this action's mark"))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("was_reconciling_itself", "marked"),
    [
        pytest.param(True, MARKED_BY_THIS_CLAIM,
                     id="somebody-resumed-what-this-claim-suspended"),
        pytest.param(True, {MarkedObject.DEPLOYMENT: THIS_CLAIM},
                     id="somebody-resumed-it-and-the-mark-is-gone"),
        pytest.param(False, {MarkedObject.DEPLOYMENT: THIS_CLAIM},
                     id="somebody-turned-on-a-sync-found-off")
    ]
)
def test_a_sync_running_again_since_the_pin_to_a_card_is_a_change_since(
    *, was_reconciling_itself: bool, marked: dict[MarkedObject, str]
) -> None:
    # The pods are still on the card, and the platform is reconciling the
    # application again - it re-applies the declared template, selector
    # included, at its next pass.
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=True, marked=marked)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=was_reconciling_itself)) \
        .when(lambda: _pins(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_was_changed_since("is syncing itself", "which is not where"))


@pytest.mark.unit
@pytest.mark.parametrize("read", ["accelerator_pin_of", "is_syncing_itself", "mark_on"])
def test_a_pin_to_a_card_whose_platform_could_not_be_read_is_nobody_s_to_say(
    read: str
) -> None:
    # Not "changed since": a read that never came back found nothing.
    some_words = "connection refused"
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                          marked=MARKED_BY_THIS_CLAIM)
    getattr(platform, read).side_effect = DeploymentPlatformUnavailable(some_words)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(nobody_can_say("could not read", some_words))


@pytest.mark.unit
@pytest.mark.parametrize("held_to", [THE_FLEETS_CARD, A_CARD_SOMEBODY_CHOSE],
                         ids=["still-argus-s", "changed-since"])
def test_asking_whether_a_pin_to_a_card_is_still_argus_s_writes_nothing(held_to: str) -> None:
    # A read, whatever it finds: a walk asking it has decided nothing yet.
    platform = a_platform(pinned_to=held_to, reconciling_itself=False,
                          marked=MARKED_BY_THIS_CLAIM)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(_nothing_was_written(platform))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_pods_back_where_they_were_with_this_claims_mark_gone_are_a_change_since(
    marked_by: str | None
) -> None:
    # Both halves of the pin gone - the pods back on no card, where the plan
    # found them, and this claim's mark off the Deployment: somebody put them
    # back, and there is nothing of Argus's left on them to watch.
    pin_marked = {} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by}
    platform = a_platform(pinned_to=None, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM, **pin_marked})

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_was_changed_since("is not syncing itself", "which is not where"))


# When this claim's mark on the Deployment says the pin was written - a moment
# of its own, apart from the switch's, so a case can tell which one dates it.
THE_MOMENT_THE_PIN_WAS_MARKED = THE_MOMENT_A_MARK_SAYS + timedelta(seconds=1)
# What a Deployment carries where this claim's pin landed and its mark says so.
THE_PIN_S_MARK = a_mark_found(THIS_CLAIM, written_at=THE_MOMENT_THE_PIN_WAS_MARKED)


@pytest.mark.unit
def test_a_pin_to_a_card_this_claim_made_is_found_made_and_dated_by_its_mark() -> None:
    # The Deployment's mark, not the switch's: the pin is the change, and the
    # suspension only what it needed first.
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THE_PIN_S_MARK,
                                  MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(all_of(
            it_was_made(a_plan.descriptor, made_at=THE_MOMENT_THE_PIN_WAS_MARKED),
            _nothing_was_written(platform)
        ))


@pytest.mark.unit
def test_a_pin_to_a_card_made_under_a_mark_saying_no_moment_is_found_made_undated() -> None:
    no_moment = None
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: a_mark_found(THIS_CLAIM, no_moment),
                                  MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(it_was_made(a_plan.descriptor, made_at=no_moment))


@pytest.mark.unit
def test_a_pin_to_a_card_nothing_of_which_landed_has_nothing_landed_and_nothing_left() -> None:
    # Held to no card, as the plan found it, and syncing itself as the plan
    # found it, under no mark of this claim's: the write is still to make, and
    # nothing of this claim's is out there.
    no_suspension = None
    platform = a_platform(pinned_to=None, reconciling_itself=True, marked={})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(all_of(
            nothing_landed(left_behind=no_suspension),
            _nothing_was_written(platform)
        ))


@pytest.mark.unit
def test_a_pin_to_a_card_planned_with_sync_off_nothing_of_which_landed_leaves_nothing() -> None:
    # The plan found the sync off, so the pin suspends nothing: still off and
    # under no mark, there is nothing of this claim's out there to carry.
    no_suspension = None
    platform = a_platform(pinned_to=None, reconciling_itself=False, marked={})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(lambda: _pins(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(all_of(
            nothing_landed(left_behind=no_suspension),
            _nothing_was_written(platform)
        ))


@pytest.mark.unit
def test_a_pin_to_a_card_whose_suspension_alone_landed_has_nothing_landed_carrying_it() -> None:
    # The suspension before the pin landed under this claim's mark, and the pin
    # did not: the write is still to make, and the answer carries the plan, so
    # a walk stopped before it writes still has what puts the suspension back.
    platform = a_platform(pinned_to=None, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _pins(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(all_of(
            nothing_landed(left_behind=a_plan.descriptor),
            _nothing_was_written(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    "a_platform_changed_since",
    [
        pytest.param(lambda: a_platform(pinned_to=A_CARD_SOMEBODY_CHOSE, reconciling_itself=False,
                                        marked=MARKED_BY_THIS_CLAIM),
                     id="this-claim-s-pods-moved-since"),
        pytest.param(lambda: a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                                        marked={MarkedObject.DEPLOYMENT: ANOTHER_CLAIM,
                                                MarkedObject.APPLICATION: THIS_CLAIM}),
                     id="the-card-named-under-another-claim"),
        pytest.param(lambda: a_platform(pinned_to=A_CARD_SOMEBODY_CHOSE),
                     id="a-card-somebody-chose"),
        pytest.param(lambda: a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=True,
                                        marked=MARKED_BY_THIS_CLAIM),
                     id="a-sync-somebody-resumed")
    ]
)
def test_a_pin_to_a_card_changed_since_its_plan_is_refused_as_the_write_refuses_it(
    a_platform_changed_since: Callable[[], Any]
) -> None:
    # The same estate, the same answer: changed since, saying whether this
    # claim's pin landed, and leaving behind what the write would.
    platform = a_platform_changed_since()

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).was_made(a_plan, THIS_CLAIM))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            it_refused_as_the_write_does(lambda: _pins(platform).make(a_plan, SOME_MARK)),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("read", ["accelerator_pin_of", "is_syncing_itself", "mark_on"])
def test_a_pin_to_a_card_whose_platform_could_not_be_read_is_refused_as_the_write_refuses_it(
    read: str
) -> None:
    platform = a_platform(pinned_to=THE_FLEETS_CARD, reconciling_itself=False,
                          marked=MARKED_BY_THIS_CLAIM)
    getattr(platform, read).side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).was_made(a_plan, THIS_CLAIM))) \
        .then(all_of(
            it_was_refused_as(AcceleratorPinRefused),
            it_refused_as_the_write_does(lambda: _pins(platform).make(a_plan, SOME_MARK)),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_pin_plan_naming_where_it_found_the_pods_is_refused_as_the_write_refuses_it() -> None:
    platform = a_platform(pinned_to=THE_FLEETS_CARD)

    Scenario() \
        .given(a_plan := _a_plan(was_pinned_to=THE_FLEETS_CARD, was_reconciling_itself=True)) \
        .when(attempting(lambda: _pins(platform).was_made(a_plan, THIS_CLAIM))) \
        .then(all_of(
            it_was_refused_as(AcceleratorPinRefused),
            it_refused_as_the_write_does(lambda: _pins(platform).make(a_plan, SOME_MARK)),
            _nothing_was_changed(platform)
        ))
