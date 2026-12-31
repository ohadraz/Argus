"""Making a deployment larger through the platform's own scaling action.

What is worth pinning is where the count comes from and what bounds it, because
neither is this module's preference. The count it replaces is live state only the
platform holds - the repository says what it is asked to converge on, which is a
different number the moment anybody scales - so a target derived from anything
else would be derived from a fact nobody here has. And the ceiling is the estate's
rather than the incident's: it bounds how large one attempt may make a deployment,
where the walk bounds how many attempts there are.

A scale-out is planned before it is made. The plan reads the count and whether the
platform reconciles the application, works out the count to ask for, and is dated
by the platform's own clock - and changes nothing, so a claim can be written with
the plan on it before anything in the estate moves. The write then takes the plan
rather than re-deriving it, and compares before it writes: each half (the count,
and the sync switch) is written only where it is still what the plan found, is
taken as already made only where it is what the plan asked for *and* carries this
claim's mark, and anything else is somebody's change since - refused, with nothing
written, the sync switch included. That is what makes a write asked twice safe:
the second finds the first already made, under its own mark, and writes nothing.
A refusal says what this claim's marks show already landed: where its suspension
still stands, the plan travels on the refusal as what it left behind. The write
checks the ceiling again too, since it takes the count rather than working it
out.

Where an autoscaler owns the count, the count is no evidence of anything: the
controller moves it between any two reads. A count that moved since the plan is
doubled from where it is now, and one already at the ceiling there is spent; and
"made" is this claim's mark on the Deployment alone, whatever count it reads. The most
the autoscaler may ask for bounds the count asked for too, in the plan and in the write:
the controller takes back every replica over it.

The order is the platform's rule, as the rollback's is. A platform reconciling the
application itself puts a live replica count straight back at its next sync, so
suspending that is part of scaling rather than a separate concern - and it is the
half a withdrawal has to put back.

The descriptor is the other half. Only this module ever knows what the count was
or whether reconciliation was on, so an undo hours later can put back exactly as
much as this records and no more.

And a withdrawal puts back only what is still Argus's. A count that is still the
one Argus asked for, under this claim's mark, is put back; one already back where
Argus found it needs no write; any other is somebody's since, and is left as they
set it - the very count Argus asked for among them, where the mark is not this
claim's - with the reconciliation Argus suspended left suspended where it still
is, since resuming it would have the platform re-apply git over them. Where an
autoscaler owns the count, the count is the controller's and nobody's to put
back: only the sync is.

How the count is read and written on Argo CD - the manifest, the merge patch the
count and the mark travel in - is the client's, and pinned in its own suite.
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
from core.stored import NOT_RECORDED
from deployment_platform import (
    DeploymentPlatformRefused,
    DeploymentPlatformUnavailable,
)
from deployment_platform.argocd.scaling import (
    AlreadyAtItsLargest,
    ScaleOutsOnArgoCd,
    ScaleRefused,
    plan_scale_out,
)
from deployment_platform.argocd.server import (
    ArgoCdServer,
    Autoscaler,
    AutoscalerBounds,
    MarkedObject,
    MarkFound,
)
from evidence_contract import RolloutProgress, ServiceScaling
from mitigation_contract import (
    CapacityRestored,
    ChangeRefusalKind,
    Planned,
    ReplicaUndo,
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
    what_was_found_does_not_say,
)

SOME_SERVICE = "io-shop"

# The most replicas Argus may ask for of it.
THE_MOST = 12
# What every scale-out and restore here is made under. One for the file: which
# action a write is for is the caller's, and what is asserted is only that the
# writes carry it.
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

# What the deployment is running when anybody looks, and what one doubling of it
# comes to. Three is the size the fixture's own values file asks for.
THE_COUNT_RUNNING = 3
TWICE_THAT = 6
# A count somebody set since, which is neither of the two above.
A_COUNT_SOMEBODY_SET = TWICE_THAT - 1

# An autoscaler the platform names for the application, where one owns the count.
SOME_AUTOSCALER = Autoscaler(name="io-shop-cpu", namespace="shopping")
# What it may ask for, where a case is about nothing it bounds: more than Argus may.
A_CEILING_PAST_THE_MOST = THE_MOST + 1
# The fewest it may fall to, which no scale-out reads.
DONT_CARE_FLOOR = 1
# A count an autoscaler moved the deployment to between a plan and its write -
# none of the three above - and one doubling of it, which is still inside the
# most replicas Argus may ask for.
A_COUNT_THE_AUTOSCALER_SET = 4
TWICE_THE_AUTOSCALER_S_COUNT = 8

# What a scale-out leaves where it suspended the sync and the count never moved.
THE_SUSPENSION = ReplicaUndo(
    service=SOME_SERVICE,
    was_replicas=THE_COUNT_RUNNING,
    replicas_asked_for=TWICE_THAT,
    was_reconciling_itself=True,
    deployed_as=None
)

# How every service of these cases is deployed.
DEPLOYED_AS = every_service_deployed(most_replicas=THE_MOST)

# Where the change under test logs its records.
ITS_LOGGER = "deployment_platform.argocd.scaling"


def _running(replicas: int) -> RolloutProgress:
    """A Deployment asked for `replicas`, with every one of them serving."""
    return RolloutProgress(
        replicas_wanted=replicas,
        replicas_serving=replicas,
        replicas_updated=replicas,
        is_paused=False,
        has_failed=False
    )


def _scale_outs(platform: ArgoCdServer, *, most: int = THE_MOST) -> ScaleOutsOnArgoCd:
    """The scale-outs on `platform`, where Argus may ask for `most` replicas of the service."""
    return ScaleOutsOnArgoCd(platform, every_service_deployed(most_replicas=most))


def a_platform(replicas: int = THE_COUNT_RUNNING,
               *, reconciling_itself: bool = True,
               autoscaler: Autoscaler | None = None,
               ceiling: int = A_CEILING_PAST_THE_MOST,
               marked: Mapping[MarkedObject, str | MarkFound] | None = None) -> Any:
    """A platform running `replicas`, its objects carrying the claims `marked`
    names by object - none, unless a case says so. `ceiling` is the most its
    `autoscaler` may ask for, where it has one."""
    platform = create_autospec(ArgoCdServer, instance=True)
    platform.rollout_of.return_value = _running(replicas)
    platform.is_syncing_itself.return_value = reconciling_itself
    platform.autoscaler_of.return_value = autoscaler
    platform.autoscaler_bounds.return_value = AutoscalerBounds(floor=DONT_CARE_FLOOR,
                                                               ceiling=ceiling)
    platform.scaling_of.return_value = ServiceScaling(
        replicas_wanted=replicas, ceiling=None if autoscaler is None else ceiling
    )
    platform.now.return_value = SOME_TIME_ON_THE_PLATFORM
    # A write whose answer said no moment, unless a case gives it one.
    platform.scale.return_value = None

    marks = marked or {}

    def mark_on(dont_care_application: str, kind: MarkedObject) -> MarkFound | None:
        found = marks.get(kind)

        return a_mark_found(found) if isinstance(found, str) else found

    platform.mark_on.side_effect = mark_on

    return platform


def a_platform_as_the_scale_out_left_it(replicas: int = TWICE_THAT,
                                        *, reconciling_itself: bool = False,
                                        autoscaler: Autoscaler | None = None,
                                        marked_by: str | None = THIS_CLAIM) -> Any:
    """A platform a scale-out of Argus's has been through: running the count it
    asked for unless a case names another, and not syncing itself, because the
    scale-out suspended that, unless a case says somebody turned it back on.

    The Deployment carries this claim's mark, which a person's edit leaves in
    place, unless a case names another in `marked_by` - or none, where the
    suspension landed and the count never did."""
    count_marked = {} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by}

    return a_platform(replicas=replicas, reconciling_itself=reconciling_itself,
                      autoscaler=autoscaler,
                      marked={MarkedObject.APPLICATION: THIS_CLAIM, **count_marked})


@pytest.mark.unit
def test_a_plan_doubles_the_count_that_is_running() -> None:
    # Derived from what the platform says is running, not from what the
    # repository asks for: the two are the same number until somebody scales, and
    # a target derived from the file would undo the previous attempt.
    platform = a_platform(replicas=THE_COUNT_RUNNING)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS)) \
        .then(all_of(
            _the_plan_records_the_count(THE_COUNT_RUNNING),
            _the_plan_records_it_asks_for(TWICE_THAT)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("some_name", EVERY_NAME_IT_MAY_HAVE_THERE)
def test_a_plan_records_what_the_platform_calls_the_service_where_that_differs(
    some_name: str | None
) -> None:
    # Whoever turns the sync back on by hand looks for it under the platform's name.
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(
            SOME_SERVICE, platform, every_service_deployed(called=some_name)
        )) \
        .then(its_record_says_it_is_called(some_name))


@pytest.mark.unit
def test_a_plan_records_the_policy_it_found() -> None:
    platform = a_platform(reconciling_itself=True)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS)) \
        .then(_the_plan_records_sync_was(syncing=True))


@pytest.mark.unit
def test_a_plan_records_sync_as_it_was_found_off() -> None:
    # Never a default. An application somebody had already stopped reconciling
    # must be left stopped, and a descriptor that recorded the usual arrangement
    # would have a withdrawal start something Argus did not stop.
    platform = a_platform(reconciling_itself=False)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS)) \
        .then(_the_plan_records_sync_was(syncing=False))


@pytest.mark.unit
def test_a_plan_that_doubling_would_take_past_the_ceiling_asks_for_the_ceiling() -> None:
    # The bound is the estate's, and it binds the size of one attempt rather than
    # the number of them - which is the walk's to bound. And the count
    # recorded is the one actually asked for, not twice what was running: a
    # withdrawal comparing the live count with the doubling would call Argus's own
    # scale-out somebody else's.
    just_under = THE_MOST - 1
    platform = a_platform(replicas=just_under)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS)) \
        .then(_the_plan_records_it_asks_for(THE_MOST))


@pytest.mark.unit
def test_a_plan_that_doubling_would_take_past_its_autoscaler_s_ceiling_asks_for_the_ceiling(
) -> None:
    # Every replica over it is taken back, and a count taken back is judged by nobody.
    the_ceiling = THE_COUNT_RUNNING + 1
    platform = a_platform(replicas=THE_COUNT_RUNNING, autoscaler=SOME_AUTOSCALER,
                          ceiling=the_ceiling)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS)) \
        .then(all_of(
            _the_plan_records_the_count(THE_COUNT_RUNNING),
            _the_plan_records_it_asks_for(the_ceiling)
        ))


@pytest.mark.unit
def test_a_plan_under_a_ceiling_past_the_most_argus_may_ask_for_asks_for_the_most() -> None:
    platform = a_platform(replicas=THE_MOST - 1, autoscaler=SOME_AUTOSCALER,
                          ceiling=A_CEILING_PAST_THE_MOST)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS)) \
        .then(_the_plan_records_it_asks_for(THE_MOST))


@pytest.mark.unit
@pytest.mark.parametrize("ceiling", [THE_COUNT_RUNNING, THE_COUNT_RUNNING - 1],
                         ids=["at-it", "past-it"])
def test_a_deployment_at_its_autoscaler_s_ceiling_is_refused_by_the_plan_as_a_person_s(
    ceiling: int
) -> None:
    # Met where the gate could not read the ceiling, or the count reached it since. Not
    # as exhausted, which moves a walk on to a less likely explanation: what answers the
    # likeliest is a higher ceiling, and that is a person's.
    platform = a_platform(replicas=THE_COUNT_RUNNING, autoscaler=SOME_AUTOSCALER,
                          ceiling=ceiling)

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            its_kind_is(ChangeRefusalKind.LEFT_BEHIND_KNOWN),
            what_it_left_is_known(expected=True),
            it_left_behind(None),
            the_error_mentioned(f"its autoscaler may ask for [{ceiling}]"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_deployment_at_the_most_and_at_its_autoscaler_s_ceiling_is_a_person_s() -> None:
    # As the gate answers it: the ceiling is asked first, whatever else binds.
    platform = a_platform(replicas=THE_MOST, autoscaler=SOME_AUTOSCALER, ceiling=THE_MOST)

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(its_kind_is(ChangeRefusalKind.LEFT_BEHIND_KNOWN))


@pytest.mark.unit
def test_a_plan_is_dated_by_the_platforms_own_clock() -> None:
    # What a resumed walk asks "has anybody changed it since?" from. The
    # platform's clock rather than the write tier's, because the platform's is the one
    # every change it records is dated by.
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS)) \
        .then(the_plan_is_dated(SOME_TIME_ON_THE_PLATFORM))


@pytest.mark.unit
def test_a_plan_reads_the_platforms_clock_before_the_state_it_dates() -> None:
    # A time read after the state could postdate a change the plan never saw,
    # and a later "nothing changed since" would then hide it. Read first, a
    # change in between is at worst taken for somebody's.
    platform = a_platform()

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS)) \
        .then(the_time_was_read_first(platform))


@pytest.mark.unit
def test_a_plan_changes_nothing() -> None:
    # It is read before the claim is written, so anything it wrote would be a
    # change no claim accounts for.
    platform = a_platform(reconciling_itself=True)

    Scenario() \
        .given(platform) \
        .when(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS)) \
        .then(_nothing_was_written(platform))


@pytest.mark.unit
def test_a_deployment_already_at_the_ceiling_is_refused_by_the_plan() -> None:
    # Refused rather than planned as a no-op, and refused before anything is
    # touched: a caller told "done" would record a mitigation that never
    # happened and then judge the service against it.
    platform = a_platform(replicas=THE_MOST)

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(all_of(
            an_error_was_raised(AlreadyAtItsLargest),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_deployment_at_the_ceiling_refuses_in_a_way_a_caller_can_recognise() -> None:
    # The refusal that is an answer, and the walk acts on the difference: an
    # estate already as large as Argus may make it has not failed, so the next
    # explanation gets tried instead of a human getting woken. A caller that had
    # to read the words of the sentence to tell that would classify it differently
    # the day somebody rephrased it, so the kind crosses the wire.
    platform = a_platform(replicas=THE_MOST)

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(its_kind_is(ChangeRefusalKind.EXHAUSTED))


@pytest.mark.unit
def test_a_platform_that_will_not_answer_is_not_planned_on() -> None:
    platform = a_platform()
    platform.scaling_of.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(all_of(
            an_error_was_raised(ScaleRefused),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_count_the_platform_could_not_say_is_refused() -> None:
    # A Deployment with no count in its manifest is one this cannot double, and a
    # guess of one would halve a shop serving three.
    platform = a_platform()
    platform.scaling_of.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(all_of(
            an_error_was_raised(ScaleRefused),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_platform_that_never_answered_the_read_is_reported_as_unreachable() -> None:
    # Nothing has been touched when this fails. The walk is told four actions
    # are unavailable and told nothing about a state somebody has to put back,
    # which is exactly what is true.
    platform = a_platform()
    platform.scaling_of.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(_it_is_reported_as_an_unreachable_platform())


@pytest.mark.unit
def test_a_platform_that_would_not_say_its_time_is_not_planned_on() -> None:
    # A plan with no date is one a resumed walk could not ask "since when?" of.
    platform = a_platform()
    platform.now.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(all_of(
            _it_is_reported_as_an_unreachable_platform(),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_count_the_platform_would_not_give_is_known_to_have_changed_nothing() -> None:
    # Nothing had been asked to change, so however the read failed, nothing did.
    platform = a_platform()
    platform.scaling_of.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(platform) \
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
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
        .when(attempting(lambda: plan_scale_out(SOME_SERVICE, platform, DEPLOYED_AS))) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=True),
            what_it_left_is_known(expected=True),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_a_scale_out_asks_for_the_count_its_plan_asked_for() -> None:
    # The plan's count, not one worked out again: the claim recorded what was
    # asked for before anything moved, and a write deriving its own would be
    # making a change the claim does not describe.
    platform = a_platform(replicas=THE_COUNT_RUNNING)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(_it_asked_for(platform, replicas=TWICE_THAT))


@pytest.mark.unit
def test_a_scale_out_answers_with_the_descriptor_its_plan_carried() -> None:
    platform = a_platform(replicas=THE_COUNT_RUNNING)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(_it_answered_with(a_plan.descriptor))


@pytest.mark.unit
def test_reconciliation_is_suspended_before_the_count_is_changed() -> None:
    # The platform's rule rather than a preference: a reconciling application has
    # its live replica count set back to whatever the repository holds at the next
    # sync, so a scale-out taken under automated sync is a mitigation with a timer
    # on it.
    platform = a_platform(reconciling_itself=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(it_was_asked_in_order(platform, "suspend_sync", "scale"))


@pytest.mark.unit
def test_every_write_a_scale_out_makes_carries_its_actions_mark() -> None:
    # The suspension and the count alike: either left on the platform unmarked
    # is a change nobody can tell from a person's.
    platform = a_platform(reconciling_itself=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            every_write_carried(platform, "suspend_sync", SOME_MARK),
            every_write_carried(platform, "scale", SOME_MARK)
        ))


@pytest.mark.unit
def test_an_application_nobody_was_reconciling_is_left_alone() -> None:
    platform = a_platform(reconciling_itself=False)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(the_sync_policy_was_not_touched(platform))


@pytest.mark.unit
def test_a_count_where_the_plan_found_it_under_another_claims_mark_is_written() -> None:
    # An earlier change of Argus's, under another claim, is what the plan found
    # and what it planned from - not a change since.
    platform = a_platform(replicas=THE_COUNT_RUNNING,
                          marked={MarkedObject.DEPLOYMENT: ANOTHER_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(_it_asked_for(platform, replicas=TWICE_THAT))


@pytest.mark.unit
@pytest.mark.parametrize("was_reconciling_itself", [True, False],
                         ids=["argus-suspended-the-sync", "the-sync-was-already-off"])
def test_a_scale_out_this_claim_already_made_is_answered_as_made_and_writes_nothing(
    *, was_reconciling_itself: bool
) -> None:
    # The same write asked again - a reply lost on the way back, a walk resumed
    # after its worker died. The count is the one asked for and the Deployment
    # carries this claim's mark, so the first asking made it: answered as made,
    # not as exhausted, and nothing written twice. The Application carries this
    # claim's mark only where this claim suspended its sync.
    suspended_by_this_claim = ({MarkedObject.APPLICATION: THIS_CLAIM} if was_reconciling_itself
                               else {})
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM, **suspended_by_this_claim})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=was_reconciling_itself)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            _it_answered_with(a_plan.descriptor)
        ))


@pytest.mark.unit
def test_a_scale_out_already_made_is_answered_as_made_though_less_may_be_asked_for_since() -> None:
    # The limit is a deployment's to declare, and lowering it unmakes nothing. Held to
    # it again, the claim would be told that nothing of its own is out there, and the
    # replicas it added would be left for nobody to put back.
    a_limit_lowered_since = TWICE_THAT - 1
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM,
                                  MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform, most=a_limit_lowered_since).make(a_plan, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            _it_answered_with(a_plan.descriptor)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_a_count_at_what_the_plan_asked_for_without_this_claims_mark_is_changed_since(
    marked_by: str | None
) -> None:
    # The right number by somebody else's hand. Taking it as made would claim
    # a change Argus did not make, and a withdrawal would then put back a count
    # that was never Argus's.
    platform = a_platform(replicas=TWICE_THAT,
                          marked={} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("replicas", [THE_COUNT_RUNNING, A_COUNT_SOMEBODY_SET],
                         ids=["back-where-the-plan-found-it", "somewhere-else"])
def test_a_count_under_this_claims_mark_but_not_what_it_asked_for_is_changed_since(
    replicas: int
) -> None:
    # This claim's change landed - the suspension and the count, both under its
    # mark - and somebody moved the count after it, back where it was included.
    # Redoing it would write over them. The suspension still stands, so the
    # refusal carries the plan, which is what a withdrawal puts it back from.
    platform = a_platform(replicas=replicas, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM,
                                  MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=True),
            it_left_behind(a_plan.descriptor),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_count_moved_where_sync_was_already_off_is_still_this_claims_to_put_back() -> None:
    # The sync was off before the plan, so no suspension of this claim's stands
    # to say the change is its own: the count's mark alone does, and the refusal
    # carries the plan on the strength of it.
    platform = a_platform(replicas=A_COUNT_SOMEBODY_SET, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=True),
            it_left_behind(a_plan.descriptor),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_count_somebody_set_since_the_plan_is_refused_before_anything_is_written() -> None:
    # Before the sync switch too: a suspension written ahead of a refused count
    # would be a change the refusal does not account for.
    platform = a_platform(replicas=A_COUNT_SOMEBODY_SET, reconciling_itself=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            it_is_refused_as_unreachable(expected=False),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_count_somebody_set_under_this_claims_suspension_leaves_the_suspension() -> None:
    # The suspension landed under this claim and the count did not, and
    # somebody set a count of their own in between. Nothing is written over
    # them, and the switch this claim turned off is still off - so the refusal
    # carries the plan, which is what puts it back on.
    platform = a_platform(replicas=A_COUNT_SOMEBODY_SET, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            it_left_behind(a_plan.descriptor),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_sync_somebody_turned_off_where_a_scale_out_is_made_is_refused_naming_the_missing_mark(
) -> None:
    # The count is this claim's and so was the suspension, until the Application was
    # re-created without its mark and somebody turned its sync off. All of it stands
    # as the scale-out leaves it, so the mark the sync has lost is what is said.
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            the_error_mentioned("without this action's mark on the sync"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_scale_out_made_and_undone_since_is_refused_saying_so() -> None:
    # The count and the sync are both back where the plan found them, under the
    # marks this claim left on them. "Not where it was found" would be untrue.
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=True,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM,
                                  MarkedObject.DEPLOYMENT: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=True),
            the_error_mentioned("mark the scale-out from"),
            the_error_mentioned("was made and undone since"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("replicas", "syncing_now"), [
    pytest.param(THE_COUNT_RUNNING, False, id="the-count-back-and-the-sync-still-off"),
    pytest.param(A_COUNT_SOMEBODY_SET, True, id="the-sync-back-under-a-count-somebody-set")
])
def test_a_scale_out_half_undone_since_is_not_said_to_be_where_it_was_found(
    replicas: int, *, syncing_now: bool
) -> None:
    platform = a_platform(replicas=replicas, reconciling_itself=syncing_now,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM,
                                  MarkedObject.DEPLOYMENT: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            the_error_mentioned("which is not where"),
            the_error_mentioned("found it or would leave it")
        ))


@pytest.mark.unit
def test_a_suspension_alone_made_and_undone_since_is_refused_saying_so() -> None:
    # The count never moved, and the sync is running again under this claim's mark:
    # what was made and undone is the suspension and no more.
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=True,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            the_error_mentioned("mark the suspension for the scale-out from"),
            the_error_mentioned("was made and undone since"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_count_somebody_sets_while_the_sync_is_read_is_not_written_over() -> None:
    # As the plan found it until the sync is read, which is the last read before the
    # count's own, and somebody's from then on. Read any earlier, the count would still
    # be the plan's and be written.
    platform = _where_somebody_sets_a_count_while_the_sync_is_read(
        a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=True), A_COUNT_SOMEBODY_SET
    )

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            the_error_mentioned(f"[{A_COUNT_SOMEBODY_SET}]"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_a_count_somebody_set_to_what_the_plan_asks_for_is_refused_naming_the_missing_mark(
    marked_by: str | None
) -> None:
    # The suspension landed under this claim and the count did not, and somebody
    # set the very count the plan asks for. That is where the scale-out would
    # have left it, so what tells the two apart - the mark - is what is said.
    count_marked = {} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by}
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM, **count_marked})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            it_left_behind(a_plan.descriptor),
            the_error_mentioned("without this action's mark on the count"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_plan_asking_past_the_ceiling_is_refused_by_the_write() -> None:
    # The write takes its count from the plan rather than working it out, so
    # the ceiling is checked again where the count is written: a plan built by
    # anything but the plan step, or recorded before the ceiling was lowered, is
    # not a licence to make one attempt larger than the estate allows.
    past_the_ceiling = THE_MOST + 1
    platform = a_platform(replicas=THE_COUNT_RUNNING)

    Scenario() \
        .given(a_plan := _a_plan_asking_for(past_the_ceiling)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_re_ask_of_a_plan_the_rule_does_not_give_still_carries_the_suspension() -> None:
    # The first asking's suspension landed under this claim and its count did not,
    # and the most Argus may ask for has been lowered under the plan's count since.
    # The count is not written - and the refusal says what this claim left out
    # there, which a withdrawal puts back.
    past_the_doubling = TWICE_THAT + 1
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan_asking_for(past_the_doubling)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            what_it_left_is_known(expected=True),
            it_left_behind(a_plan.descriptor),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_plan_the_rule_does_not_give_is_not_judged_on_a_platform_that_cannot_be_read() -> None:
    # What of this claim's is out there cannot be said, so it is the platform's
    # failure that is refused, and not the plan.
    platform = a_platform(replicas=THE_COUNT_RUNNING)
    platform.rollout_of.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_plan := _a_plan_asking_for(TWICE_THAT + 1)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            it_is_refused_as_unreachable(expected=True),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("replicas", [THE_COUNT_RUNNING - 1, THE_COUNT_RUNNING],
                         ids=["fewer-than-it-found", "what-it-found"])
def test_a_plan_asking_for_no_more_than_it_found_is_refused_by_the_write(
    replicas: int
) -> None:
    # The write takes its count from the plan rather than working it out, so it
    # holds the plan to the plan step's own rule from the plan's own "was": larger,
    # and no larger than twice that and the ceiling allow. A plan asking for less
    # would have a scale-out shrink the deployment, and one asking for what it found
    # would be a change judged as though it had been made. Refused plainly, before
    # the sync switch is touched.
    platform = a_platform(replicas=THE_COUNT_RUNNING)

    Scenario() \
        .given(a_plan := _a_plan_asking_for(replicas)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=True),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_plan_made_while_less_was_allowed_is_written_as_it_asked() -> None:
    # The limit raised since makes a larger count possible and this one no less right.
    # The claim says what was asked for, so that is what is asked for.
    fewer_than_twice = TWICE_THAT - 1
    platform = a_platform(replicas=THE_COUNT_RUNNING)

    Scenario() \
        .given(a_plan := _a_plan_asking_for(fewer_than_twice)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            _it_asked_for(platform, replicas=fewer_than_twice),
            _it_answered_with(a_plan.descriptor)
        ))


@pytest.mark.unit
def test_a_plan_whose_autoscaler_s_ceiling_was_raised_since_is_written_as_it_asked() -> None:
    the_ceiling_then = THE_COUNT_RUNNING + 1
    platform = a_platform(replicas=THE_COUNT_RUNNING, autoscaler=SOME_AUTOSCALER,
                          ceiling=THE_MOST)

    Scenario() \
        .given(a_plan := _a_plan_asking_for(the_ceiling_then)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            _it_asked_for(platform, replicas=the_ceiling_then),
            _it_answered_with(a_plan.descriptor)
        ))


@pytest.mark.unit
def test_a_plan_whose_autoscaler_s_ceiling_was_lowered_under_it_since_is_refused_by_the_write(
) -> None:
    # What it asks for would be taken back. Refused naming both limits, so a person sees
    # which of them to raise.
    the_ceiling_now = TWICE_THAT - 1
    platform = a_platform(replicas=THE_COUNT_RUNNING, autoscaler=SOME_AUTOSCALER,
                          ceiling=the_ceiling_now)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            what_it_left_is_known(expected=True),
            it_left_behind(None),
            the_error_mentioned(f"[{THE_MOST}] Argus may ask for"),
            the_error_mentioned(f"[{the_ceiling_now}] its autoscaler may"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_sync_this_claim_suspended_is_not_suspended_again() -> None:
    # The suspension landed under this claim and the count did not: the count is
    # written, and the switch is left where this claim put it.
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            the_sync_policy_was_not_touched(platform),
            _it_asked_for(platform, replicas=TWICE_THAT)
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
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_sync_running_again_under_this_claims_mark_is_changed_since() -> None:
    # Argus suspended it under this claim and it is reconciling again, so
    # somebody turned it back on. Suspending it again would overrule them.
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=True,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_sync_turned_on_since_a_plan_that_found_it_off_is_changed_since() -> None:
    # A count written now would be set back at the next sync, and the
    # descriptor would say the sync was never Argus's to put back.
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            its_change_is_said_performed(expected=False),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_count_an_autoscaler_moved_since_the_plan_is_scaled_out_from_where_it_is() -> None:
    # The count is the controller's to move, so one that moved between the plan
    # and the write is the autoscaler's doing, not a person's - and the write
    # goes ahead, doubling what is running now rather than what the plan read.
    platform = a_platform(replicas=A_COUNT_THE_AUTOSCALER_SET, autoscaler=SOME_AUTOSCALER)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            _it_asked_for(platform, replicas=TWICE_THE_AUTOSCALER_S_COUNT),
            _it_answered_with(ReplicaUndo(
                service=SOME_SERVICE,
                was_replicas=A_COUNT_THE_AUTOSCALER_SET,
                replicas_asked_for=TWICE_THE_AUTOSCALER_S_COUNT,
                was_reconciling_itself=True,
                deployed_as=None
            ))
        ))


@pytest.mark.unit
def test_a_count_an_autoscaler_moved_since_the_plan_is_scaled_out_to_its_ceiling_and_no_further(
) -> None:
    the_ceiling = A_COUNT_THE_AUTOSCALER_SET + 3
    platform = a_platform(replicas=A_COUNT_THE_AUTOSCALER_SET, autoscaler=SOME_AUTOSCALER,
                          ceiling=the_ceiling)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            _it_asked_for(platform, replicas=the_ceiling),
            _it_answered_with(ReplicaUndo(
                service=SOME_SERVICE,
                was_replicas=A_COUNT_THE_AUTOSCALER_SET,
                replicas_asked_for=the_ceiling,
                was_reconciling_itself=True,
                deployed_as=None
            ))
        ))


@pytest.mark.unit
@pytest.mark.parametrize("suspended_by_this_claim", [False, True],
                         ids=["nothing-landed", "the-suspension-landed"])
def test_a_count_an_autoscaler_moved_to_its_own_ceiling_is_refused_as_a_person_s(
    *, suspended_by_this_claim: bool
) -> None:
    # Not spent: Argus may ask for more, and the autoscaler may not.
    platform = a_platform(
        replicas=TWICE_THAT, autoscaler=SOME_AUTOSCALER, ceiling=TWICE_THAT,
        reconciling_itself=not suspended_by_this_claim,
        marked={MarkedObject.APPLICATION: THIS_CLAIM} if suspended_by_this_claim else {}
    )

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            its_kind_is(ChangeRefusalKind.LEFT_BEHIND_KNOWN),
            it_left_behind(a_plan.descriptor if suspended_by_this_claim else None),
            the_error_mentioned(f"its autoscaler may ask for [{TWICE_THAT}]"),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_an_autoscaler_whose_ceiling_nobody_could_read_has_nothing_written_beside_it() -> None:
    platform = a_platform(replicas=THE_COUNT_RUNNING, autoscaler=SOME_AUTOSCALER)
    platform.autoscaler_bounds.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS
    )

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            it_is_refused_as_unreachable(expected=True),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_service_no_autoscaler_sizes_is_asked_for_no_ceiling() -> None:
    platform = a_platform(replicas=THE_COUNT_RUNNING, autoscaler=None)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            _it_asked_for(platform, replicas=TWICE_THAT),
            _no_ceiling_was_asked_for(platform)
        ))


@pytest.mark.unit
def test_a_count_an_autoscaler_moved_to_the_ceiling_is_refused_as_exhausted() -> None:
    # Where it is now is where the write doubles from, and the autoscaler has
    # taken it as far as Argus may: there is nothing left to add, so the action
    # is spent - refused as the plan refuses a deployment already that large,
    # and refused before anything is written, the suspension included.
    platform = a_platform(replicas=THE_MOST,
                          autoscaler=SOME_AUTOSCALER)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            an_error_was_raised(AlreadyAtItsLargest),
            its_kind_is(ChangeRefusalKind.EXHAUSTED),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_re_ask_whose_autoscaler_reached_the_ceiling_still_carries_the_suspension() -> None:
    # The first asking's suspension landed under this claim and its count did
    # not, and the autoscaler has since taken the count as far as Argus may.
    # Spent - but not untouched, so not refused as an exhausted action, which
    # says it left nothing: refused carrying the plan that puts the sync back.
    platform = a_platform(replicas=THE_MOST, reconciling_itself=False,
                          autoscaler=SOME_AUTOSCALER,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            what_it_left_is_known(expected=True),
            it_left_behind(a_plan.descriptor),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("replicas", [THE_COUNT_RUNNING, A_COUNT_THE_AUTOSCALER_SET],
                         ids=["back-where-the-plan-found-it", "where-the-autoscaler-moved-it"])
def test_a_scale_out_under_an_autoscaler_carrying_this_claims_mark_is_answered_as_made(
    replicas: int
) -> None:
    # Under an autoscaler the count is no evidence either way: the controller
    # moves it within a sync period of any write. This claim's mark on the
    # Deployment is what says the first asking landed, whatever count it reads -
    # where, with no autoscaler, the same mark at another count is somebody's
    # change since. Answered as made, with the plan the claim recorded, and
    # nothing written twice.
    platform = a_platform(replicas=replicas, reconciling_itself=False,
                          autoscaler=SOME_AUTOSCALER,
                          marked={MarkedObject.DEPLOYMENT: THIS_CLAIM,
                                  MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            _it_answered_with(a_plan.descriptor)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("read", ["rollout_of", "is_syncing_itself", "mark_on",
                                  "autoscaler_of"])
def test_a_scale_out_that_could_not_read_what_is_there_now_writes_nothing(read: str) -> None:
    # The compare is what makes the write safe to ask, and a compare against a
    # read that never came back is no compare at all.
    platform = a_platform(replicas=THE_COUNT_RUNNING)
    getattr(platform, read).side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            what_it_left_is_known(expected=True),
            it_left_behind(None),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_every_write_a_restore_makes_carries_its_mark() -> None:
    platform = a_platform_as_the_scale_out_left_it()

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            every_write_carried(platform, "scale", SOME_MARK),
            every_write_carried(platform, "resume_sync", SOME_MARK)
        ))


@pytest.mark.unit
def test_restoring_puts_back_the_count_that_was_running() -> None:
    platform = a_platform_as_the_scale_out_left_it()

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _it_asked_for(platform, replicas=THE_COUNT_RUNNING),
            _it_reports_restored(count=True, automated_sync=True)
        ))


@pytest.mark.unit
def test_restoring_turns_reconciliation_back_on_after_the_count() -> None:
    # Re-enabling sync first would have the platform set the count back on its
    # own - to the same number, and unverifiably, at a moment nothing here chose.
    platform = a_platform_as_the_scale_out_left_it()

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(it_was_asked_in_order(platform, "scale", "resume_sync"))


@pytest.mark.unit
def test_restoring_leaves_reconciliation_off_where_argus_found_it_off() -> None:
    platform = a_platform_as_the_scale_out_left_it()

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=False)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            the_sync_policy_was_not_touched(platform),
            _it_reports_restored(count=True, automated_sync=True)
        ))


@pytest.mark.unit
def test_a_restore_that_only_managed_the_count_says_so() -> None:
    # The half that fails is the quiet one: a deployment back at its declared size
    # looks right from every angle a reader has, while receiving nothing anybody
    # ships to it.
    platform = a_platform_as_the_scale_out_left_it()
    platform.resume_sync.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(_it_reports_restored(count=True, automated_sync=False))


@pytest.mark.unit
def test_a_restore_that_could_not_reach_the_platform_at_all_says_so() -> None:
    platform = a_platform_as_the_scale_out_left_it()
    platform.scale.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)
    platform.resume_sync.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(_it_reports_restored(count=False, automated_sync=False))


@pytest.mark.unit
def test_a_count_still_argus_s_is_put_back_and_said_to_be_nobody_else_s() -> None:
    # The deployment runs the count Argus asked for, so nobody has resized it.
    platform = a_platform_as_the_scale_out_left_it(replicas=TWICE_THAT)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _it_asked_for(platform, replicas=THE_COUNT_RUNNING),
            _it_reports_restored(count=True, automated_sync=True),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_a_count_already_back_where_argus_found_it_is_not_written_again() -> None:
    # Somebody - anybody - has already set it back. Nothing is written for the
    # count, and it counts as put back; the sync Argus suspended is still
    # Argus's to resume.
    platform = a_platform_as_the_scale_out_left_it(replicas=THE_COUNT_RUNNING)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _the_count_was_not_written(platform),
            every_write_carried(platform, "resume_sync", SOME_MARK),
            _it_reports_restored(count=True, automated_sync=True),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_a_count_somebody_set_since_is_left_as_they_set_it() -> None:
    # Setting it back would replace their decision with a number nobody now
    # wants, and resuming sync would have the platform re-apply git over it - so
    # neither is written, and what was found is said.
    platform = a_platform_as_the_scale_out_left_it(replicas=A_COUNT_SOMEBODY_SET)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            it_was_left_because(f"[{A_COUNT_SOMEBODY_SET}]", "neither the")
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
def test_a_count_left_as_somebody_set_it_says_whether_argus_s_suspension_still_stands(
    *, was_reconciling_itself: bool, syncing_now: bool, still_suspended: bool
) -> None:
    # Read from the platform, because only it knows: a person who reverted in
    # git and turned sync back on has ended Argus's suspension themselves, and
    # one sync was off for before Argus came was never suspended by Argus.
    platform = a_platform_as_the_scale_out_left_it(replicas=A_COUNT_SOMEBODY_SET,
                                                   reconciling_itself=syncing_now)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=was_reconciling_itself)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            the_suspension_is_said_to_stand(expected=still_suspended)
        ))


@pytest.mark.unit
def test_a_count_somebody_sets_while_the_mark_is_read_is_left_as_they_set_it() -> None:
    # Argus's own until its mark is read, and somebody's from then on - under the
    # same mark, which a person's edit leaves in place. Read before the mark, the
    # count would still be Argus's and be put back over theirs.
    platform = _where_somebody_sets_a_count_while_the_marks_are_read(
        a_platform_as_the_scale_out_left_it(), A_COUNT_SOMEBODY_SET
    )

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            it_was_left_because(f"[{A_COUNT_SOMEBODY_SET}]"),
            the_suspension_is_said_to_stand(expected=True)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_the_count_argus_asked_for_set_by_somebody_else_is_left_as_they_set_it(
    marked_by: str | None
) -> None:
    # Argus's suspension landed and its count never did, and somebody set the
    # very count Argus was about to. The number reads as Argus's own and the
    # mark says it is not: written back, it would undo what they did.
    platform = a_platform_as_the_scale_out_left_it(replicas=TWICE_THAT, marked_by=marked_by)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            it_was_left_because(f"[{TWICE_THAT}]", "without this action's mark"),
            the_suspension_is_said_to_stand(expected=True)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_the_count_argus_asked_for_set_by_somebody_else_is_said_to_miss_the_mark(
    marked_by: str | None
) -> None:
    # The same count, asked of by a walk resumed after its worker died. It is
    # where the scale-out left it, so what is found amiss is the mark.
    platform = a_platform_as_the_scale_out_left_it(replicas=TWICE_THAT, marked_by=marked_by)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_was_changed_since(f"[{TWICE_THAT}]", "without this action's mark"))


@pytest.mark.unit
@pytest.mark.parametrize("autoscaler", [None, SOME_AUTOSCALER],
                         ids=["back-where-argus-found-it", "owned-by-an-autoscaler"])
def test_a_count_argus_never_moved_needs_no_mark_for_the_sync_to_be_put_back(
    autoscaler: Autoscaler | None
) -> None:
    # The suspension landed and the count never did, so nothing marks the
    # Deployment. There is no count to put back and so nothing to ask of whose
    # it is, and the sync Argus suspended is still Argus's to resume.
    platform = a_platform_as_the_scale_out_left_it(replicas=THE_COUNT_RUNNING,
                                                   autoscaler=autoscaler, marked_by=None)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _the_count_was_not_written(platform),
            every_write_carried(platform, "resume_sync", SOME_MARK),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_a_count_an_autoscaler_owns_is_left_to_it_and_the_sync_is_put_back() -> None:
    # Whatever the count reads, it is the controller's: a figure written here
    # would be re-derived within a sync period, and a count matching neither of
    # Argus's is the autoscaler moving rather than a person deciding. So the
    # count is left to it, and the reconciliation Argus suspended is resumed.
    platform = a_platform_as_the_scale_out_left_it(replicas=A_COUNT_THE_AUTOSCALER_SET,
                                                   autoscaler=SOME_AUTOSCALER)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _the_count_was_not_written(platform),
            every_write_carried(platform, "resume_sync", SOME_MARK),
            _the_count_is_said_left_to_its_autoscaler(),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_a_count_an_autoscaler_owns_leaves_reconciliation_off_where_argus_found_it_off() -> None:
    platform = a_platform_as_the_scale_out_left_it(autoscaler=SOME_AUTOSCALER)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=False)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _the_count_was_not_written(platform),
            the_sync_policy_was_not_touched(platform),
            _the_count_is_said_left_to_its_autoscaler()
        ))


@pytest.mark.unit
@pytest.mark.parametrize("read", ["autoscaler_of", "rollout_of", "mark_on"])
def test_a_restore_that_could_not_read_whose_the_count_is_writes_nothing(read: str) -> None:
    # Writing on a reading that never came back is the blind put-back the check
    # exists to prevent - so neither half is written, neither is said to be
    # back, and nothing is said to have been found.
    platform = a_platform_as_the_scale_out_left_it()
    getattr(platform, read).side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            _it_reports_restored(count=False, automated_sync=False),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_a_restore_that_could_not_read_whether_sync_is_back_on_writes_nothing() -> None:
    # The last read, made only where the count is somebody's: without it nobody
    # can say whether Argus's suspension still stands, and the answer says
    # nothing it could not establish.
    platform = a_platform_as_the_scale_out_left_it(replicas=A_COUNT_SOMEBODY_SET)
    platform.is_syncing_itself.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(a_descriptor, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            _it_reports_restored(count=False, automated_sync=False),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_a_scale_out_recorded_without_the_count_it_asked_for_is_not_written_over() -> None:
    # A row written before the descriptor said what Argus asked for. Whether
    # the live count is still Argus's cannot be asked without it, so the restore
    # answers as a read that never came back does: nothing written, neither
    # half back, nothing found.
    from_before = _a_descriptor(was_reconciling_itself=True).model_copy(
        update={"replicas_asked_for": NOT_RECORDED}
    )
    platform = a_platform_as_the_scale_out_left_it()

    Scenario() \
        .given(from_before) \
        .when(lambda: _scale_outs(platform).put_back(from_before, SOME_MARK)) \
        .then(all_of(
            _nothing_was_written(platform),
            _it_reports_restored(count=False, automated_sync=False),
            it_was_not_left_alone()
        ))


@pytest.mark.unit
def test_a_platform_unavailable_when_sync_is_suspended_is_reported_as_unreachable() -> None:
    # The suspension is the first thing a scale-out changes, so a platform that
    # said it did not handle it has left the estate as it found it.
    platform = a_platform()
    platform.suspend_sync.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS,
                                                                      known_not_applied=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(_it_is_reported_as_an_unreachable_platform())


@pytest.mark.unit
def test_a_platform_that_died_before_a_scale_out_that_changed_nothing_is_unreachable() -> None:
    # A deployment nobody was reconciling needs no suspension, so the action is
    # the first write - and a platform that stopped answering before it took
    # nothing with it.
    platform = a_platform(reconciling_itself=False)
    platform.scale.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS, known_not_applied=True
    )

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(_it_is_reported_as_an_unreachable_platform())


@pytest.mark.unit
def test_a_scale_out_that_left_sync_suspended_says_so_and_still_reports_the_platform() -> None:
    # The rollback's case, for the second of the three actions that suspend
    # reconciliation before they act. The platform is gone and the count never
    # moved, so what is left behind is the suspension alone - and it travels on
    # the failure, so the walk can narrow itself and still know an application is
    # sitting un-reconciled.
    platform = a_platform(reconciling_itself=True)
    platform.scale.side_effect = DeploymentPlatformUnavailable(
        DONT_CARE_PLATFORM_WORDS, known_not_applied=True
    )

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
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
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=False),
            it_left_behind(None)
        ))


@pytest.mark.unit
def test_a_scale_out_rejected_after_sync_was_suspended_says_the_suspension_is_left() -> None:
    # A platform that answered the scale with a no, after the suspension
    # landed: the suspension is the whole of what is left, and it is said.
    platform = a_platform(reconciling_itself=True)
    platform.scale.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS,
                                                           known_not_applied=True)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=True),
            it_left_behind(THE_SUSPENSION)
        ))


@pytest.mark.unit
def test_a_scale_out_whose_answer_was_lost_carries_the_suspension_and_no_more() -> None:
    # The count may be doubling this second. The suspension is carried, and
    # nothing is said to be all of it.
    platform = a_platform(reconciling_itself=True)
    platform.scale.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS,
                                                               known_not_applied=False)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(all_of(
            it_is_refused_as_unreachable(expected=False),
            what_it_left_is_known(expected=False),
            it_left_behind(THE_SUSPENSION)
        ))


@pytest.mark.unit
def test_a_platform_that_answered_and_refused_is_not_reported_as_unreachable() -> None:
    # Reachable, and this action is what it would not do. The pin and the
    # restart are still worth reaching for, and what a person has to look at is
    # the refusal rather than the platform.
    platform = a_platform(reconciling_itself=False)
    platform.scale.side_effect = DeploymentPlatformRefused(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(_it_is_not_reported_as_an_unreachable_platform())


@pytest.mark.unit
def test_a_scale_out_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # A change to production, and what it changed.
    platform = a_platform()

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            a_plan := _a_plan(was_reconciling_itself=True)
        ) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.INFO,
                                  "deployment scaled out",
                                  values={"service": SOME_SERVICE,
                                          "from_replicas": THE_COUNT_RUNNING,
                                          "to_replicas": TWICE_THAT})
        )


@pytest.mark.unit
def test_a_scale_out_is_logged_under_both_names_where_the_platform_s_differs(
    caplog: pytest.LogCaptureFixture
) -> None:
    platform = a_platform()

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            a_plan := called_something_else(_a_plan(was_reconciling_itself=True))
        ) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.INFO,
                                  "deployment scaled out",
                                  values={"service": SOME_SERVICE,
                                          "application": SOME_NAME_OF_THE_PLATFORM_S})
        )


@pytest.mark.unit
def test_a_scale_out_nobody_recorded_the_platform_s_name_of_is_logged_under_the_service_s_alone(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Written before the name was kept: the line says whose it is by the name there is.
    from_before = _a_descriptor(was_reconciling_itself=True).model_copy(
        update={"deployed_as": NOT_RECORDED, "replicas_asked_for": NOT_RECORDED}
    )

    Scenario() \
        .given(from_before) \
        .when(lambda: _scale_outs(a_platform()).put_back(from_before, SOME_MARK)) \
        .then(all_of(
            one_record_was_logged(caplog, ITS_LOGGER, logging.ERROR,
                                  "change not restored: whose it is cannot be told",
                                  values={"service": SOME_SERVICE,
                                          "missing": "replicas_asked_for"}),
            _no_line_names_an_application(caplog)
        ))


@pytest.mark.unit
def test_a_scale_out_refused_after_sync_was_suspended_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The refusal leaves reconciliation off on purpose, and the line says so:
    # an application nobody is reconciling looks healthy until the next deploy
    # quietly does not arrive. With the platform's own words, which are what tells
    # a refusal from an answer that never came.
    some_failure = "the platform did not answer in time"
    platform = a_platform(reconciling_itself=True)
    platform.scale.side_effect = DeploymentPlatformRefused(some_failure)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).make(a_plan, SOME_MARK))) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.WARNING,
                                  "scale-out refused",
                                  values={"service": SOME_SERVICE,
                                          "sync_suspended": True,
                                          "failure": some_failure})
        )


@pytest.mark.unit
def test_a_complete_restore_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    # A change to production as much as the action was.
    platform = a_platform_as_the_scale_out_left_it()

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            descriptor := _a_descriptor(was_reconciling_itself=True)
        ) \
        .when(lambda: _scale_outs(platform).put_back(descriptor, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.INFO,
                                  "change restored",
                                  values={"service": SOME_SERVICE,
                                          "put_back_of": "replica count"})
        )


@pytest.mark.unit
def test_a_restore_that_only_managed_the_count_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The quiet half. The application looks put back and is receiving nothing
    # anybody ships to it, and no other line would say so.
    platform = a_platform_as_the_scale_out_left_it()
    platform.resume_sync.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(descriptor, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.WARNING,
                                  "change not fully restored",
                                  values={"service": SOME_SERVICE,
                                          "put_back_of": "replica count",
                                          "its_own_half_put_back": True,
                                          "reconciliation_put_back": False})
        )


@pytest.mark.unit
def test_a_restore_step_that_failed_is_logged_as_an_error(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The restore reports which half it lost, never why. The why is here, and
    # it is what a person putting the other half back by hand needs first.
    platform = a_platform_as_the_scale_out_left_it()
    platform.resume_sync.side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).put_back(descriptor, SOME_MARK)) \
        .then(
            one_record_was_logged(caplog, ITS_LOGGER, logging.ERROR,
                                  "restore step failed",
                                  values={"service": SOME_SERVICE,
                                          "step": "automated sync"},
                                  failure=DeploymentPlatformUnavailable)
        )


def _it_is_reported_as_an_unreachable_platform() -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ScaleRefused):
            raise AssertionError(
                f"Expected the scale-out to be refused, and what was raised was "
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
        if not isinstance(raised, ScaleRefused):
            raise AssertionError(
                f"Expected the scale-out to be refused, and what was raised was "
                f"{raised!r}."
            )

        if raised.refusal.kind is ChangeRefusalKind.PLATFORM_UNREACHABLE:
            raise AssertionError(
                f"Expected the refusal to be reported as this action's own, and "
                f"it reported a platform that could not be reached: [{raised}]."
            )

        return True

    return assertion


def _no_ceiling_was_asked_for(platform: Any) -> Assertion[object]:
    def assertion(dont_care_answer: object) -> bool:
        if platform.autoscaler_bounds.called:
            raise AssertionError(
                f"Expected no autoscaler's bounds asked for, and the platform was asked "
                f"{platform.autoscaler_bounds.call_args_list}."
            )

        return True

    return assertion


def _where_somebody_sets_a_count_while_the_marks_are_read(platform: Any, replicas: int) -> Any:
    """`platform`, holding what it held until the first mark is read and `replicas`
    from then on: somebody's change, made between two of a caller's reads."""
    the_marks: Callable[[str, MarkedObject], MarkFound | None] = platform.mark_on.side_effect

    def mark_on(application: str, kind: MarkedObject) -> MarkFound | None:
        platform.rollout_of.return_value = _running(replicas)

        return the_marks(application, kind)

    platform.mark_on.side_effect = mark_on

    return platform


def _where_somebody_sets_a_count_while_the_sync_is_read(platform: Any, replicas: int) -> Any:
    """`platform`, holding what it held until its sync is read and `replicas` from
    then on: somebody's change, made between a caller's last two reads."""
    syncing_itself: bool = platform.is_syncing_itself.return_value

    def is_syncing_itself(application: str) -> bool:
        platform.rollout_of.return_value = _running(replicas)

        return syncing_itself

    platform.is_syncing_itself.side_effect = is_syncing_itself

    return platform


def _a_descriptor(*, was_reconciling_itself: bool) -> ReplicaUndo:
    return ReplicaUndo(
        service=SOME_SERVICE,
        was_replicas=THE_COUNT_RUNNING,
        replicas_asked_for=TWICE_THAT,
        was_reconciling_itself=was_reconciling_itself,
        deployed_as=None
    )


def _no_line_names_an_application(caplog: pytest.LogCaptureFixture) -> Assertion[object]:
    def assertion(_: object) -> bool:
        named = [record.getMessage() for record in caplog.records
                 if hasattr(record, "application")]

        if named:
            raise AssertionError(f"Expected no line to name an application, and [{named}] do.")

        return True

    return assertion


def _a_plan(*, was_reconciling_itself: bool) -> Planned[ReplicaUndo]:
    """The plan a scale-out of the running count makes: from three to six."""
    return Planned(descriptor=_a_descriptor(was_reconciling_itself=was_reconciling_itself),
                   since=DONT_CARE_SINCE)


def _a_plan_asking_for(replicas: int) -> Planned[ReplicaUndo]:
    """A plan of the running count, asking for `replicas` rather than the
    doubling - one the plan step would never have made."""
    return Planned(
        descriptor=_a_descriptor(was_reconciling_itself=True).model_copy(
            update={"replicas_asked_for": replicas}
        ),
        since=DONT_CARE_SINCE
    )


def _the_plan_records_it_asks_for(replicas: int) -> Assertion[Planned[ReplicaUndo]]:
    def assertion(plan: Planned[ReplicaUndo]) -> bool:
        if plan.descriptor.replicas_asked_for != replicas:
            raise AssertionError(
                f"Expected the plan to ask for [{replicas}] replicas, and it asks "
                f"for [{plan.descriptor.replicas_asked_for}]."
            )

        return True

    return assertion


def _the_plan_records_the_count(replicas: int) -> Assertion[Planned[ReplicaUndo]]:
    def assertion(plan: Planned[ReplicaUndo]) -> bool:
        if plan.descriptor.was_replicas != replicas:
            raise AssertionError(
                f"Expected the plan to record [{replicas}] replicas as the count "
                f"that was running, and it records [{plan.descriptor.was_replicas}]."
            )

        return True

    return assertion


def _the_plan_records_sync_was(*, syncing: bool) -> Assertion[Planned[ReplicaUndo]]:
    def assertion(plan: Planned[ReplicaUndo]) -> bool:
        if plan.descriptor.was_reconciling_itself != syncing:
            raise AssertionError(
                f"Expected the plan to record automated sync as [{syncing}] when "
                f"Argus found it, and it records [{plan.descriptor.was_reconciling_itself}]."
            )

        return True

    return assertion


def _it_answered_with(expected: ReplicaUndo) -> Assertion[ReplicaUndo]:
    def assertion(descriptor: ReplicaUndo) -> bool:
        if descriptor != expected:
            raise AssertionError(
                f"Expected the scale-out to answer with {expected!r}, and it "
                f"answered with {descriptor!r}."
            )

        return True

    return assertion


def _the_count_was_not_written(platform: Any) -> Assertion[CapacityRestored]:
    def assertion(dont_care_restored: CapacityRestored) -> bool:
        if platform.scale.called:
            raise AssertionError(
                f"Expected no count written, and the platform was asked "
                f"{platform.scale.call_args_list}."
            )

        return True

    return assertion


def _nothing_was_written(platform: Any) -> Assertion[object]:
    """Neither the count nor the sync policy - the reads are what an action
    that left the deployment alone did ask."""
    def assertion(dont_care_result: object) -> bool:
        written = [name for name, operation in (("the count", platform.scale),
                                                ("the sync policy", platform.resume_sync),
                                                ("the sync policy", platform.suspend_sync))
                   if operation.called]

        if written:
            raise AssertionError(
                f"Expected nothing written, and {written} were: "
                f"{platform.method_calls}."
            )

        return True

    return assertion


def _the_count_is_said_left_to_its_autoscaler() -> Assertion[CapacityRestored]:
    def assertion(restored: CapacityRestored) -> bool:
        if not restored.count_left_to_its_autoscaler or not restored.reconciliation_put_back:
            raise AssertionError(
                f"Expected the count left to its autoscaler and the sync put back, "
                f"and the restore reported {restored!r}."
            )

        return True

    return assertion


def _it_asked_for(platform: Any, replicas: int) -> Assertion[object]:
    """One count asked for, of the application - the mark it carried is
    `every_write_carried`'s to say."""
    def assertion(dont_care_result: object) -> bool:
        asked = [call.args[:2] for call in platform.scale.call_args_list]

        if asked != [(SOME_SERVICE, replicas)]:
            raise AssertionError(
                f"Expected the platform to be asked once for [{replicas}] "
                f"replicas of [{SOME_SERVICE}], and it was asked {asked}."
            )

        return True

    return assertion


def _nothing_was_changed(platform: Any) -> Assertion[Exception | None]:
    def assertion(dont_care_error: Exception | None) -> bool:
        changed = [
            name for name, operation in (("the count", platform.scale),
                                         ("the sync policy", platform.suspend_sync))
            if operation.called
        ]

        if changed:
            raise AssertionError(
                f"Expected a refusal to change nothing, and it wrote "
                f"{sorted(changed)}."
            )

        return True

    return assertion


def _it_reports_restored(*, count: bool,
                         automated_sync: bool) -> Assertion[CapacityRestored]:
    def assertion(restored: CapacityRestored) -> bool:
        reported = (restored.count_put_back, restored.reconciliation_put_back)

        if reported != (count, automated_sync):
            raise AssertionError(
                f"Expected the count put back to be [{count}] and automated "
                f"sync to be [{automated_sync}], and it reported {reported}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_scale_out_made_is_answered_dated_by_the_platform_s_answer_to_it() -> None:
    # What the way back is dated by, on the platform's own clock - never the
    # mark's moment, which is Argus's.
    platform = a_platform(replicas=THE_COUNT_RUNNING)
    platform.scale.return_value = THE_MOMENT_THE_PLATFORM_ANSWERED

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)) \
        .then(_it_answered_with(
            a_plan.descriptor.model_copy(update={"written_at": THE_MOMENT_THE_PLATFORM_ANSWERED})
        ))


# What a scale-out of Argus's that suspended the sync left marked: the count,
# and the switch.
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
def test_a_scale_out_as_argus_left_it_is_still_argus_s(
    *, was_reconciling_itself: bool, marked: dict[MarkedObject, str]
) -> None:
    # The count it asked for under this claim's mark, and the sync off - under
    # this claim's mark where it suspended it, as it was found where it was
    # already off.
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False, marked=marked)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=was_reconciling_itself)) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_is_still_argus_s())


@pytest.mark.unit
@pytest.mark.parametrize("replicas", [THE_COUNT_RUNNING, A_COUNT_THE_AUTOSCALER_SET],
                         ids=["back-where-the-plan-found-it", "where-the-autoscaler-moved-it"])
def test_a_scale_out_under_an_autoscaler_is_still_argus_s_by_its_mark_alone(
    replicas: int
) -> None:
    # The controller moves the count within a sync period of any write, so the
    # count is no evidence either way - as the write itself reads it.
    platform = a_platform(replicas=replicas, reconciling_itself=False,
                          autoscaler=SOME_AUTOSCALER, marked=MARKED_BY_THIS_CLAIM)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_is_still_argus_s())


@pytest.mark.unit
@pytest.mark.parametrize("replicas", [THE_COUNT_RUNNING, A_COUNT_SOMEBODY_SET],
                         ids=["back-where-the-plan-found-it", "somewhere-else"])
def test_a_count_moved_since_the_scale_out_is_a_change_since(replicas: int) -> None:
    # This claim's count landed and somebody moved it after - back where it was
    # included. What the service does now is no longer Argus's change to answer
    # for, and what was found says the count it runs.
    platform = a_platform(replicas=replicas, reconciling_itself=False,
                          marked=MARKED_BY_THIS_CLAIM)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_was_changed_since(f"[{replicas}]"))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_the_count_asked_for_without_this_claims_mark_is_a_change_since(
    marked_by: str | None
) -> None:
    # The right number by somebody else's hand - written over Argus's since,
    # whoever wrote it.
    count_marked = {} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by}
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM, **count_marked})

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(all_of(
            it_was_changed_since("without this action's mark on the count"),
            what_was_found_does_not_say("or the sync")
        ))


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
def test_a_sync_running_again_since_the_scale_out_is_a_change_since(
    *, was_reconciling_itself: bool, marked: dict[MarkedObject, str]
) -> None:
    # The count is still the one asked for, and the platform is reconciling the
    # application again - it puts a live count straight back at its next pass,
    # so the change is not Argus's to watch any more.
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=True, marked=marked)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=was_reconciling_itself)) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_was_changed_since("is syncing itself", "which is not where"))


@pytest.mark.unit
@pytest.mark.parametrize("read", ["rollout_of", "is_syncing_itself", "mark_on",
                                  "autoscaler_of"])
def test_a_scale_out_whose_platform_could_not_be_read_is_nobody_s_to_say(read: str) -> None:
    # Not "changed since": a read that never came back found nothing, and a
    # walk told somebody had changed it would hand over a change that may well
    # be Argus's still.
    some_words = "connection refused"
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False,
                          marked=MARKED_BY_THIS_CLAIM)
    getattr(platform, read).side_effect = DeploymentPlatformUnavailable(some_words)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(nobody_can_say("could not read", some_words))


@pytest.mark.unit
def test_a_scale_out_recorded_without_the_count_it_asked_for_is_nobody_s_to_say() -> None:
    # A row recorded before the count was kept: whether the live count is the
    # one Argus asked for cannot be asked without it.
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False,
                          marked=MARKED_BY_THIS_CLAIM)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True).model_copy(
            update={"replicas_asked_for": NOT_RECORDED})) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(nobody_can_say("without the count it asked for"))


@pytest.mark.unit
@pytest.mark.parametrize("replicas", [TWICE_THAT, A_COUNT_SOMEBODY_SET],
                         ids=["still-argus-s", "changed-since"])
def test_asking_whether_a_scale_out_is_still_argus_s_writes_nothing(replicas: int) -> None:
    # A read, whatever it finds: a walk asking it has decided nothing yet.
    platform = a_platform(replicas=replicas, reconciling_itself=False,
                          marked=MARKED_BY_THIS_CLAIM)

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(_nothing_was_written(platform))


@pytest.mark.unit
@pytest.mark.parametrize("marked_by", [None, ANOTHER_CLAIM],
                         ids=["unmarked", "under-another-claim"])
def test_a_count_back_where_it_was_with_this_claims_mark_gone_is_a_change_since(
    marked_by: str | None
) -> None:
    # Both halves of the scale-out gone - the count back where the plan found
    # it, and this claim's mark off the Deployment: somebody put it back, and
    # there is nothing of Argus's left on it to watch.
    count_marked = {} if marked_by is None else {MarkedObject.DEPLOYMENT: marked_by}
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM, **count_marked})

    Scenario() \
        .given(a_descriptor := _a_descriptor(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).still_argus_s(a_descriptor, THIS_CLAIM)) \
        .then(it_was_changed_since("is not syncing itself", "which is not where"))


# When this claim's mark on the count says the count was written - a moment of
# its own, apart from the switch's, so a case can tell which one dates it.
THE_MOMENT_THE_COUNT_WAS_MARKED = THE_MOMENT_A_MARK_SAYS + timedelta(seconds=1)
# What a Deployment carries where this claim's count landed and its mark says so.
THE_COUNT_S_MARK = a_mark_found(THIS_CLAIM, written_at=THE_MOMENT_THE_COUNT_WAS_MARKED)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("replicas", "autoscaler"),
    [
        pytest.param(TWICE_THAT, None, id="at-the-count-asked-for"),
        pytest.param(A_COUNT_THE_AUTOSCALER_SET, SOME_AUTOSCALER,
                     id="under-an-autoscaler-by-its-mark-alone")
    ]
)
def test_a_scale_out_this_claim_made_is_found_made_and_dated_by_its_mark(
    replicas: int, autoscaler: Autoscaler | None
) -> None:
    # The count's mark, not the switch's: the count is the change, and the
    # suspension only what it needed first.
    platform = a_platform(replicas=replicas, reconciling_itself=False, autoscaler=autoscaler,
                          marked={MarkedObject.DEPLOYMENT: THE_COUNT_S_MARK,
                                  MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(all_of(
            it_was_made(a_plan.descriptor, made_at=THE_MOMENT_THE_COUNT_WAS_MARKED),
            _nothing_was_written(platform)
        ))


@pytest.mark.unit
def test_a_scale_out_made_under_a_mark_saying_no_moment_is_found_made_undated() -> None:
    # A mark whose moment is gone, or unreadable: made, and nothing says when -
    # which is not a moment to make up.
    no_moment = None
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False,
                          marked={MarkedObject.DEPLOYMENT: a_mark_found(THIS_CLAIM, no_moment),
                                  MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(it_was_made(a_plan.descriptor, made_at=no_moment))


@pytest.mark.unit
def test_a_scale_out_nothing_of_which_landed_has_nothing_landed_and_nothing_left() -> None:
    # The count where the plan found it, syncing itself as the plan found it,
    # under no mark of this claim's: the write is still to make, and nothing of
    # this claim's is out there.
    no_suspension = None
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=True, marked={})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(all_of(
            nothing_landed(left_behind=no_suspension),
            _nothing_was_written(platform)
        ))


@pytest.mark.unit
def test_a_scale_out_planned_with_sync_off_nothing_of_which_landed_leaves_nothing() -> None:
    # The plan found the sync off, so the scale-out suspends nothing: still off
    # and under no mark, there is nothing of this claim's out there to carry.
    no_suspension = None
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=False, marked={})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=False)) \
        .when(lambda: _scale_outs(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(all_of(
            nothing_landed(left_behind=no_suspension),
            _nothing_was_written(platform)
        ))


@pytest.mark.unit
def test_a_scale_out_whose_suspension_alone_landed_has_nothing_landed_carrying_it() -> None:
    # The suspension before the count landed under this claim's mark, and the
    # count did not: the write is still to make - it does not make the
    # suspension twice - and the answer carries the plan, so a walk stopped
    # before it writes still has what puts the suspension back.
    platform = a_platform(replicas=THE_COUNT_RUNNING, reconciling_itself=False,
                          marked={MarkedObject.APPLICATION: THIS_CLAIM})

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(lambda: _scale_outs(platform).was_made(a_plan, THIS_CLAIM)) \
        .then(all_of(
            nothing_landed(left_behind=a_plan.descriptor),
            _nothing_was_written(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("replicas", "reconciling_itself", "marked"),
    [
        pytest.param(A_COUNT_SOMEBODY_SET, False,
                     {MarkedObject.DEPLOYMENT: THIS_CLAIM, MarkedObject.APPLICATION: THIS_CLAIM},
                     id="this-claim-s-count-moved-since"),
        pytest.param(TWICE_THAT, False,
                     {MarkedObject.DEPLOYMENT: ANOTHER_CLAIM,
                      MarkedObject.APPLICATION: THIS_CLAIM},
                     id="the-count-asked-for-under-another-claim"),
        pytest.param(A_COUNT_SOMEBODY_SET, True, {}, id="a-count-somebody-set"),
        pytest.param(THE_COUNT_RUNNING, False, {}, id="a-sync-somebody-suspended"),
        pytest.param(TWICE_THAT, True,
                     {MarkedObject.DEPLOYMENT: THIS_CLAIM, MarkedObject.APPLICATION: THIS_CLAIM},
                     id="a-sync-somebody-resumed")
    ]
)
def test_a_scale_out_changed_since_its_plan_is_refused_as_the_write_refuses_it(
    replicas: int, *, reconciling_itself: bool, marked: dict[MarkedObject, str]
) -> None:
    # The same estate, the same answer: changed since, saying whether this
    # claim's count landed, and leaving behind what the write would.
    platform = a_platform(replicas=replicas, reconciling_itself=reconciling_itself,
                          marked=marked)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).was_made(a_plan, THIS_CLAIM))) \
        .then(all_of(
            it_was_refused_as_changed_since(),
            it_refused_as_the_write_does(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("read", ["rollout_of", "is_syncing_itself", "mark_on",
                                  "autoscaler_of"])
def test_a_scale_out_whose_platform_could_not_be_read_is_refused_as_the_write_refuses_it(
    read: str
) -> None:
    platform = a_platform(replicas=TWICE_THAT, reconciling_itself=False,
                          marked=MARKED_BY_THIS_CLAIM)
    getattr(platform, read).side_effect = DeploymentPlatformUnavailable(DONT_CARE_PLATFORM_WORDS)

    Scenario() \
        .given(a_plan := _a_plan(was_reconciling_itself=True)) \
        .when(attempting(lambda: _scale_outs(platform).was_made(a_plan, THIS_CLAIM))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            it_refused_as_the_write_does(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)),
            _nothing_was_changed(platform)
        ))


@pytest.mark.unit
def test_a_plan_the_module_s_own_rule_does_not_give_is_refused_as_the_write_refuses_it() -> None:
    # The plan is the caller's data, and the rule the module's, for the read as
    # for the write.
    platform = a_platform(replicas=THE_COUNT_RUNNING)

    Scenario() \
        .given(a_plan := _a_plan_asking_for(TWICE_THAT + 1)) \
        .when(attempting(lambda: _scale_outs(platform).was_made(a_plan, THIS_CLAIM))) \
        .then(all_of(
            it_was_refused_as(ScaleRefused),
            it_refused_as_the_write_does(lambda: _scale_outs(platform).make(a_plan, SOME_MARK)),
            _nothing_was_changed(platform)
        ))
