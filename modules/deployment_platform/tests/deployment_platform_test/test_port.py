"""The deployment platform's ports, as the Argo CD adapter answers them.

What the ports promise, asked of `ArgoCd` against `argocd_double` served
in-process (`framework.argocd_in_process`) - and what the read tier asks, of
the read tier's `ArgoCdReads` too, over the same seed.

The promises and nothing beyond them: the reads, a restart and the newest
start, and each intent whole - planned, made, found made and still Argus's, and
put back. Which asks an intent takes is its choreography's, pinned in
`argocd/`; how each ask travels is `argocd/test_client.py`'s. What lands later
than the answer - a rollback's history entry, a restart's new processes - is
read only once the server has been told to finish what it was asked, so "at
once" is never part of the port. Where a round trip says what the server now
holds that no port read can say - an autoscaler's floor, the card pods are held
to, whether it syncs itself - it asks the server through the client.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from deployment_platform import (
    THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR,
    DeploymentPlatformError,
    DeploymentPlatformReads,
    DeploymentPlatformRefused,
    DeploymentPlatformUnavailable,
    DeploymentPlatformWrites,
    DeploymentRecord,
    Mark,
)
from deployment_platform.argocd import ArgoCd, ArgoCdReads
from deployment_platform.argocd.client import ArgoCdClient
from deployment_platform.argocd.server import (
    Autoscaler,
    AutoscalerBounds,
    MarkedObject,
    SyncOperations,
)
from evidence_contract import PodPlacement, RolloutProgress
from mitigation_contract import (
    THE_CHANGE_KINDS,
    AcceleratorPinRestored,
    ActionKind,
    AutoscalingRestored,
    CapacityRestored,
    ChangeFound,
    DeploymentRestored,
    Made,
    NotMade,
    OnAnApplication,
    OnAnApplicationsCard,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    PlatformChangeKind,
    RollBackDeployment,
    ScaleOut,
    UndoDescriptor,
)

from deployment_platform_test.framework import (
    ApplicationState,
    AutoscalerState,
    Container,
    HistoryEntry,
    Node,
    PlatformState,
    Pod,
    Rendering,
    argo_cd_holding,
    argo_cd_read_settings,
    argo_cd_settings,
)

SOME_APPLICATION = "io-shop"
NO_SUCH_APPLICATION = "kuki-shop"

# The account Argus is configured to recognise as its own, and the one the
# platform records Argus's syncs under - the same account, spelled in another
# case, which is the drift telling them apart exists to survive.
THE_ACCOUNT_ARGUS_SIGNS_IN_AS = "Argus"
AS_THE_PLATFORM_RECORDS_IT = "argus"
SOMEBODY_ELSE = "buki"

# The platform's clock, read to the millisecond so that a moment said to the
# second is seen to be cut there - and that moment, cut.
SOME_MOMENT = datetime(2026, 11, 25, 9, 30, 15, 417000, tzinfo=UTC)
THE_MOMENT_TO_THE_SECOND = SOME_MOMENT.replace(microsecond=0)

# Two revisions, the earlier one deployed first, and what each renders.
SOME_EARLIER_REVISION = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
SOME_REVISION = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
SOME_REPOSITORY = "https://github.com/ohadraz/io-shop"
SOME_PATH = "deploy/io-shop"
THE_EARLIER_ENTRY = HistoryEntry(history_id=8, revision=SOME_EARLIER_REVISION,
                                 deployed_at="2026-11-25T08:05:00Z",
                                 repo_url=SOME_REPOSITORY, path=SOME_PATH,
                                 initiated_by=SOMEBODY_ELSE)
THE_ENTRY_RUNNING = HistoryEntry(history_id=9, revision=SOME_REVISION,
                                 deployed_at="2026-11-25T09:05:00Z",
                                 repo_url=SOME_REPOSITORY, path=SOME_PATH,
                                 initiated_by=SOMEBODY_ELSE)
SOME_RENDERINGS = (
    Rendering(revision=SOME_EARLIER_REVISION, containers=(
        Container(name=SOME_APPLICATION, image="io-shop:544cef3"),
        Container(name="migrate", image="io-shop-migrations:544cef3", init=True)
    )),
    Rendering(revision=SOME_REVISION, containers=(
        Container(name=SOME_APPLICATION, image="io-shop:0d8e826"),
        Container(name="migrate", image="io-shop-migrations:0d8e826", init=True)
    ))
)

# Nodes, one carrying a card and one carrying none, and pods on them.
SOME_NODE = "gpu-node-1"
SOME_OTHER_NODE = "cpu-node-1"
SOME_CARD = "Tesla-V100-SXM2-16GB"
SOME_NODES = (Node(name=SOME_NODE, card=SOME_CARD), Node(name=SOME_OTHER_NODE))
AN_EARLIER_START = datetime(2026, 11, 25, 9, 6, 2, tzinfo=UTC)
A_LATER_START = datetime(2026, 11, 25, 9, 7, 41, tzinfo=UTC)
# Each start between two seconds, which the platform says as the second it
# began in.
AN_EARLIER_START_MID_SECOND = AN_EARLIER_START.replace(microsecond=652000)
A_LATER_START_MID_SECOND = A_LATER_START.replace(microsecond=208000)

# The count the application runs, a quarter of the most replicas Argus may ask
# for - so a scale-out doubles it, short of the cap, rather than stopping there or
# being refused as exhausted.
THE_COUNT_RUNNING = THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR // 4
SOME_OTHER_COUNT = 2 * THE_COUNT_RUNNING

# An autoscaler with room between its floor and its ceiling for a pin, and a
# ceiling under the most replicas Argus may ask for - so a pin raises the floor
# to the ceiling itself, rather than stopping at the cap.
SOME_AUTOSCALER = Autoscaler(name="io-shop-hpa", namespace="production")
BOUNDS_WITH_ROOM_UNDER_THE_CAP = AutoscalerBounds(
    floor=THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR // 6,
    ceiling=THE_MOST_REPLICAS_ARGUS_MAY_ASK_FOR * 2 // 3
)

# The mark an intent's change is made under, and the moment it says it was
# written once it is read back off the object it marks: cut to the second.
SOME_MARK = Mark(action_id="6f1c1d2e-0000-4000-8000-0000000000a1",
                 written_at=datetime(2026, 11, 25, 9, 30, 1, 417000, tzinfo=UTC))
THE_MOMENT_THE_MARK_SAYS = SOME_MARK.written_at.replace(microsecond=0)

# What an intent is asked for with: the application alone, or with the card its
# pods are to be held to.
FOR_THE_APPLICATION = OnAnApplication(application=SOME_APPLICATION)
FOR_THE_APPLICATION_S_CARD = OnAnApplicationsCard(application=SOME_APPLICATION,
                                                  accelerator=SOME_CARD)


@dataclass(frozen=True)
class _Reading:
    """A platform an adapter answers the read tier's questions for."""

    platform: DeploymentPlatformReads


@dataclass(frozen=True)
class _Standing(_Reading):
    """The write adapter on a server of its own, the write tier's client on the
    same server - to read what the server holds that the port does not say -
    and how to tell the server to finish what it was asked."""

    platform: DeploymentPlatformWrites
    server: ArgoCdClient
    finished: Callable[[], None]


class _StandsUpToRead(Protocol):
    def __call__(self,
                 state: PlatformState,
                 *,
                 argus_account: str | None = ...,
                 unreachable: bool = ...) -> _Reading:
        ...


def _argo_cd(state: PlatformState,
             *,
             argus_account: str | None = THE_ACCOUNT_ARGUS_SIGNS_IN_AS,
             unreachable: bool = False) -> _Standing:
    argo_cd = argo_cd_holding(state, clock=lambda: SOME_MOMENT, unreachable=unreachable)
    settings = argo_cd_settings(argus_account)

    return _Standing(platform=ArgoCd(settings, transport=argo_cd.transport),
                     server=ArgoCdClient(settings, transport=argo_cd.transport),
                     finished=argo_cd.finished)


def _argo_cd_reads(state: PlatformState,
                   *,
                   argus_account: str | None = THE_ACCOUNT_ARGUS_SIGNS_IN_AS,
                   unreachable: bool = False) -> _Reading:
    argo_cd = argo_cd_holding(state, clock=lambda: SOME_MOMENT, unreachable=unreachable)
    platform = ArgoCdReads(argo_cd_read_settings(argus_account),
                           transport=argo_cd.transport)

    return _Reading(platform=platform)


# Both adapters that answer what the read tier asks.
EVERY_READER = pytest.mark.parametrize("stand_up", [
    pytest.param(_argo_cd, id="argo-cd"),
    pytest.param(_argo_cd_reads, id="argo-cd-reads")
])

# Every way whose a deployment is gets told: the account configured as Argus's,
# the one the platform recorded, and what is said of it.
EVERY_WAY_WHOSE_A_CHANGE_IS_TOLD = [
    pytest.param(THE_ACCOUNT_ARGUS_SIGNS_IN_AS, THE_ACCOUNT_ARGUS_SIGNS_IN_AS, True,
                 id="argus-s-own"),
    pytest.param(THE_ACCOUNT_ARGUS_SIGNS_IN_AS, AS_THE_PLATFORM_RECORDS_IT, True,
                 id="in-another-case"),
    pytest.param(THE_ACCOUNT_ARGUS_SIGNS_IN_AS, SOMEBODY_ELSE, False, id="somebody-else-s"),
    pytest.param(THE_ACCOUNT_ARGUS_SIGNS_IN_AS, None, None, id="nobody-named"),
    pytest.param(None, THE_ACCOUNT_ARGUS_SIGNS_IN_AS, None, id="no-account-configured")
]

# Every intent's plan, of an application each can be planned for.
EVERY_PLAN = [
    pytest.param(lambda platform: platform.rollbacks.plan(FOR_THE_APPLICATION), id="rollback"),
    pytest.param(lambda platform: platform.scale_outs.plan(FOR_THE_APPLICATION), id="scale-out"),
    pytest.param(lambda platform: platform.autoscaler_pins.plan(FOR_THE_APPLICATION),
                 id="autoscaler-pin"),
    pytest.param(lambda platform: platform.accelerator_pins.plan(FOR_THE_APPLICATION_S_CARD),
                 id="accelerator-pin")
]


@dataclass(frozen=True)
class _Made:
    """An intent's change made from its plan, and what the port then says of it:
    what the write answered, whether the claim's change was made, whether it
    still stands as Argus left it, and what the server holds of it."""

    answered: UndoDescriptor
    found: Made[Any] | NotMade[Any]
    still: ChangeFound
    holds: object


@dataclass(frozen=True)
class _PutBack:
    """An intent's change made and put back: what the put-back answered, what
    the server then holds of it, and whether it syncs the application itself."""

    answered: object
    holds: object
    syncing_itself: bool


@pytest.mark.integration
@EVERY_READER
def test_the_history_is_every_deployment_in_the_order_the_platform_serves_it(
    stand_up: _StandsUpToRead
) -> None:
    # Ids out of order: the order is the platform's, never the ids'. The last
    # entry names no source and nobody who started it.
    some_lower_id = THE_EARLIER_ENTRY.history_id - 4
    some_later_deployment = "2026-11-25T09:15:00Z"
    later_but_numbered_lower = HistoryEntry(history_id=some_lower_id, revision=SOME_REVISION,
                                            deployed_at=some_later_deployment)

    Scenario() \
        .given(a_standing := stand_up(_a_platform_holding(_an_application(
            history=(THE_EARLIER_ENTRY, THE_ENTRY_RUNNING, later_but_numbered_lower)
        )))) \
        .when(lambda: a_standing.platform.deployments_of(SOME_APPLICATION)) \
        .then(the_answer_was([
            _as_recorded(THE_EARLIER_ENTRY, made_by_argus=False),
            _as_recorded(THE_ENTRY_RUNNING, made_by_argus=False),
            _as_recorded(later_but_numbered_lower, made_by_argus=None)
        ]))


@pytest.mark.integration
@EVERY_READER
@pytest.mark.parametrize(("configured", "recorded", "made_by_argus"),
                         EVERY_WAY_WHOSE_A_CHANGE_IS_TOLD)
def test_whose_a_deployment_is_is_told_by_the_account_that_started_it(
    stand_up: _StandsUpToRead, configured: str | None, recorded: str | None,
    *, made_by_argus: bool | None
) -> None:
    started = HistoryEntry(history_id=THE_ENTRY_RUNNING.history_id, revision=SOME_REVISION,
                           deployed_at=THE_ENTRY_RUNNING.deployed_at, initiated_by=recorded)

    Scenario() \
        .given(a_standing := stand_up(_a_platform_holding(_an_application(history=(started,))),
                                    argus_account=configured)) \
        .when(lambda: a_standing.platform.deployments_of(SOME_APPLICATION)[0].made_by_argus) \
        .then(the_answer_was(made_by_argus))


@pytest.mark.integration
@EVERY_READER
def test_a_rollout_is_read_as_far_as_the_platform_says_it_has_got(
    stand_up: _StandsUpToRead
) -> None:
    # Three counts apart, so no one is read as another.
    some_updated_count = THE_COUNT_RUNNING - 2

    Scenario() \
        .given(a_standing := stand_up(_a_platform_holding(_an_application(
            replicas=SOME_OTHER_COUNT, serving=THE_COUNT_RUNNING, updated=some_updated_count,
            paused=True, has_failed=True
        )))) \
        .when(lambda: a_standing.platform.rollout_of(SOME_APPLICATION)) \
        .then(the_answer_was(RolloutProgress(replicas_wanted=SOME_OTHER_COUNT,
                                             replicas_serving=THE_COUNT_RUNNING,
                                             replicas_updated=some_updated_count,
                                             is_paused=True,
                                             has_failed=True)))


@pytest.mark.integration
@EVERY_READER
def test_each_placed_pod_runs_on_its_node_with_its_node_s_card(
    stand_up: _StandsUpToRead
) -> None:
    # A pod waiting for a node is placed nowhere, and left out rather than
    # guessed at; a node carrying no card says none; a start between two
    # seconds is said as the second it began in.
    Scenario() \
        .given(a_standing := stand_up(_a_platform_holding(_an_application(pods=(
            Pod(name="io-shop-1", node=SOME_NODE, started_at=AN_EARLIER_START_MID_SECOND),
            Pod(name="io-shop-2", node=SOME_OTHER_NODE, started_at=AN_EARLIER_START),
            Pod(name="io-shop-3", node=None, started_at=A_LATER_START)
        ))))) \
        .when(lambda: a_standing.platform.placements_of(SOME_APPLICATION)) \
        .then(the_answer_was([
            PodPlacement(pod="io-shop-1", node=SOME_NODE, accelerator=SOME_CARD,
                         started_at=AN_EARLIER_START),
            PodPlacement(pod="io-shop-2", node=SOME_OTHER_NODE, accelerator=None,
                         started_at=AN_EARLIER_START)
        ]))


@pytest.mark.integration
@EVERY_READER
def test_an_application_never_deployed_has_nothing_placed(stand_up: _StandsUpToRead) -> None:
    # No Deployment, no autoscaler and no pod: a tree with nothing in it at all.
    Scenario() \
        .given(a_reading := stand_up(_a_platform_holding(_an_application(history=(), pods=())))) \
        .when(lambda: a_reading.platform.placements_of(SOME_APPLICATION)) \
        .then(the_answer_was([]))


@pytest.mark.integration
@EVERY_READER
def test_an_application_the_platform_does_not_hold_is_refused_as_never_applied(
    stand_up: _StandsUpToRead
) -> None:
    Scenario() \
        .given(a_reading := stand_up(_a_platform_holding(_an_application()))) \
        .when(attempting(lambda: a_reading.platform.deployments_of(NO_SUCH_APPLICATION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformRefused),
            _known_not_applied()
        ))


@pytest.mark.integration
@EVERY_READER
def test_a_platform_nothing_reaches_is_unreachable_and_applied_nothing(
    stand_up: _StandsUpToRead
) -> None:
    Scenario() \
        .given(a_reading := stand_up(_a_platform_holding(_an_application()), unreachable=True)) \
        .when(attempting(lambda: a_reading.platform.deployments_of(SOME_APPLICATION))) \
        .then(all_of(
            an_error_was_raised(DeploymentPlatformUnavailable),
            _known_not_applied()
        ))


@pytest.mark.integration
def test_the_newest_start_counts_a_process_still_waiting_for_a_node() -> None:
    # The state right after a restart: the new process is the newest, and is
    # not placed yet. A start between two seconds, said as the second it began
    # in.
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(pods=(
            Pod(name="io-shop-1", node=SOME_NODE, started_at=AN_EARLIER_START),
            Pod(name="io-shop-2", node=None, started_at=A_LATER_START_MID_SECOND)
        ))))) \
        .when(lambda: a_standing.platform.newest_pod_started_at(SOME_APPLICATION)) \
        .then(the_answer_was(A_LATER_START.timestamp()))


@pytest.mark.integration
def test_an_application_never_deployed_has_no_newest_start() -> None:
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(history=(),
                                                                        pods=())))) \
        .when(lambda: a_standing.platform.newest_pod_started_at(SOME_APPLICATION)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_an_application_running_nothing_has_no_newest_start() -> None:
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(pods=())))) \
        .when(lambda: a_standing.platform.newest_pod_started_at(SOME_APPLICATION)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_a_finished_restart_leaves_no_process_from_before_it() -> None:
    def restarted() -> tuple[float | None, list[datetime]]:
        a_standing.platform.restart(SOME_APPLICATION)
        a_standing.finished()

        return (a_standing.platform.newest_pod_started_at(SOME_APPLICATION),
                [placed.started_at
                 for placed in a_standing.platform.placements_of(SOME_APPLICATION)])

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(pods=(
            Pod(name="io-shop-1", node=SOME_NODE, started_at=AN_EARLIER_START),
            Pod(name="io-shop-2", node=SOME_OTHER_NODE, started_at=A_LATER_START)
        ))))) \
        .when(restarted) \
        .then(_every_process_started_at_or_after(THE_MOMENT_TO_THE_SECOND,
                                                 newer_than=A_LATER_START))


@pytest.mark.integration
@pytest.mark.parametrize("plan", EVERY_PLAN)
def test_a_plan_is_dated_by_the_platform_s_clock_to_the_second(
    plan: Callable[[DeploymentPlatformWrites], Planned[Any]]
) -> None:
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            autoscaler=AutoscalerState(autoscaler=SOME_AUTOSCALER,
                                       bounds=BOUNDS_WITH_ROOM_UNDER_THE_CAP)
        )))) \
        .when(lambda: plan(a_standing.platform).since) \
        .then(the_answer_was(THE_MOMENT_TO_THE_SECOND))


@pytest.mark.integration
@pytest.mark.parametrize("plan", EVERY_PLAN)
def test_a_plan_changes_nothing_on_the_platform(
    plan: Callable[[DeploymentPlatformWrites], Planned[Any]]
) -> None:
    # Every intent's change is marked wherever it lands and a rollback is a
    # sync asked for, so an estate still syncing itself, with no mark on any
    # object and no sync asked or run, is one the plan wrote nothing to.
    def planned() -> tuple[bool, list[object], SyncOperations]:
        plan(a_standing.platform)

        return (a_standing.server.is_syncing_itself(SOME_APPLICATION),
                [a_standing.server.mark_on(SOME_APPLICATION, kind) for kind in MarkedObject],
                a_standing.server.sync_operations_of(SOME_APPLICATION))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            autoscaler=AutoscalerState(autoscaler=SOME_AUTOSCALER,
                                       bounds=BOUNDS_WITH_ROOM_UNDER_THE_CAP)
        )))) \
        .when(planned) \
        .then(the_answer_was((True, [None for _ in MarkedObject],
                              SyncOperations(requested=None, last_run=None))))


@pytest.mark.integration
def test_a_rollback_made_from_its_plan_is_found_made_and_still_argus_s() -> None:
    # The revision returned to is the one the platform then runs, recorded as
    # Argus's - and a walk resumed after its worker died finds what the write
    # answered, dated by the entry the platform recorded.
    def rolled_back() -> _Made:
        planned = a_standing.platform.rollbacks.plan(FOR_THE_APPLICATION)
        answered = a_standing.platform.rollbacks.make(planned, SOME_MARK)
        a_standing.finished()
        newest = a_standing.platform.deployments_of(SOME_APPLICATION)[-1]

        return _Made(answered=answered,
                     found=a_standing.platform.rollbacks.was_made(planned, SOME_MARK.action_id),
                     still=a_standing.platform.rollbacks.still_argus_s(answered),
                     holds=(newest.revision, newest.made_by_argus))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application()))) \
        .when(rolled_back) \
        .then(all_of(
            _found_made(made_at=THE_MOMENT_TO_THE_SECOND, dated_as_written=True),
            _still_argus_s(),
            _the_platform_holds((SOME_EARLIER_REVISION, True))
        ))


@pytest.mark.integration
def test_a_rollback_put_back_runs_what_it_left_and_syncs_itself_again() -> None:
    def rolled_back_and_put_back() -> _PutBack:
        answered = a_standing.platform.rollbacks.make(
            a_standing.platform.rollbacks.plan(FOR_THE_APPLICATION), SOME_MARK
        )
        a_standing.finished()
        restored = a_standing.platform.rollbacks.put_back(answered, SOME_MARK)
        a_standing.finished()

        return _PutBack(answered=restored,
                        holds=a_standing.platform.deployments_of(SOME_APPLICATION)[-1].revision,
                        syncing_itself=a_standing.server.is_syncing_itself(SOME_APPLICATION))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application()))) \
        .when(rolled_back_and_put_back) \
        .then(the_answer_was(_PutBack(
            answered=DeploymentRestored(revision_put_back=True, reconciliation_put_back=True),
            holds=SOME_REVISION,
            syncing_itself=True
        )))


@pytest.mark.integration
def test_a_scale_out_made_from_its_plan_is_found_made_and_still_argus_s() -> None:
    # Twice the count running, which is under the most Argus may ask for.
    def scaled_out() -> _Made:
        planned = a_standing.platform.scale_outs.plan(FOR_THE_APPLICATION)
        answered = a_standing.platform.scale_outs.make(planned, SOME_MARK)

        return _Made(answered=answered,
                     found=a_standing.platform.scale_outs.was_made(planned, SOME_MARK.action_id),
                     still=a_standing.platform.scale_outs.still_argus_s(answered,
                                                                      SOME_MARK.action_id),
                     holds=a_standing.platform.rollout_of(SOME_APPLICATION).replicas_wanted)

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            replicas=THE_COUNT_RUNNING
        )))) \
        .when(scaled_out) \
        .then(all_of(
            _found_made(made_at=THE_MOMENT_THE_MARK_SAYS, dated_as_written=False),
            _still_argus_s(),
            _the_platform_holds(2 * THE_COUNT_RUNNING)
        ))


@pytest.mark.integration
def test_a_scale_out_put_back_asks_for_the_count_it_found_and_syncs_itself_again() -> None:
    def scaled_out_and_put_back() -> _PutBack:
        answered = a_standing.platform.scale_outs.make(
            a_standing.platform.scale_outs.plan(FOR_THE_APPLICATION), SOME_MARK
        )
        restored = a_standing.platform.scale_outs.put_back(answered, SOME_MARK)

        return _PutBack(answered=restored,
                        holds=a_standing.platform.rollout_of(SOME_APPLICATION).replicas_wanted,
                        syncing_itself=a_standing.server.is_syncing_itself(SOME_APPLICATION))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            replicas=THE_COUNT_RUNNING
        )))) \
        .when(scaled_out_and_put_back) \
        .then(the_answer_was(_PutBack(
            answered=CapacityRestored(count_put_back=True, reconciliation_put_back=True),
            holds=THE_COUNT_RUNNING,
            syncing_itself=True
        )))


@pytest.mark.integration
def test_an_autoscaler_pin_made_from_its_plan_is_found_made_and_still_argus_s() -> None:
    # The floor raised to the ceiling, which is under the most Argus may ask
    # for, and the ceiling left where a person declared it.
    def pinned() -> _Made:
        planned = a_standing.platform.autoscaler_pins.plan(FOR_THE_APPLICATION)
        answered = a_standing.platform.autoscaler_pins.make(planned, SOME_MARK)

        return _Made(answered=answered,
                     found=a_standing.platform.autoscaler_pins.was_made(planned,
                                                                      SOME_MARK.action_id),
                     still=a_standing.platform.autoscaler_pins.still_argus_s(answered,
                                                                           SOME_MARK.action_id),
                     holds=a_standing.server.autoscaler_bounds(SOME_APPLICATION, SOME_AUTOSCALER))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            autoscaler=AutoscalerState(autoscaler=SOME_AUTOSCALER,
                                       bounds=BOUNDS_WITH_ROOM_UNDER_THE_CAP)
        )))) \
        .when(pinned) \
        .then(all_of(
            _found_made(made_at=THE_MOMENT_THE_MARK_SAYS, dated_as_written=False),
            _still_argus_s(),
            _the_platform_holds(AutoscalerBounds(floor=BOUNDS_WITH_ROOM_UNDER_THE_CAP.ceiling,
                                                 ceiling=BOUNDS_WITH_ROOM_UNDER_THE_CAP.ceiling))
        ))


@pytest.mark.integration
def test_an_autoscaler_pin_put_back_lowers_the_floor_it_found_and_syncs_itself_again() -> None:
    def pinned_and_put_back() -> _PutBack:
        answered = a_standing.platform.autoscaler_pins.make(
            a_standing.platform.autoscaler_pins.plan(FOR_THE_APPLICATION), SOME_MARK
        )
        restored = a_standing.platform.autoscaler_pins.put_back(answered, SOME_MARK)

        return _PutBack(answered=restored,
                        holds=a_standing.server.autoscaler_bounds(SOME_APPLICATION,
                                                                SOME_AUTOSCALER),
                        syncing_itself=a_standing.server.is_syncing_itself(SOME_APPLICATION))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            autoscaler=AutoscalerState(autoscaler=SOME_AUTOSCALER,
                                       bounds=BOUNDS_WITH_ROOM_UNDER_THE_CAP)
        )))) \
        .when(pinned_and_put_back) \
        .then(the_answer_was(_PutBack(
            answered=AutoscalingRestored(floor_put_back=True, reconciliation_put_back=True),
            holds=BOUNDS_WITH_ROOM_UNDER_THE_CAP,
            syncing_itself=True
        )))


@pytest.mark.integration
def test_a_pin_to_a_card_made_from_its_plan_is_found_made_and_still_argus_s() -> None:
    def pinned() -> _Made:
        planned = a_standing.platform.accelerator_pins.plan(FOR_THE_APPLICATION_S_CARD)
        answered = a_standing.platform.accelerator_pins.make(planned, SOME_MARK)

        return _Made(answered=answered,
                     found=a_standing.platform.accelerator_pins.was_made(planned,
                                                                       SOME_MARK.action_id),
                     still=a_standing.platform.accelerator_pins.still_argus_s(answered,
                                                                            SOME_MARK.action_id),
                     holds=a_standing.server.accelerator_pin_of(SOME_APPLICATION))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application()))) \
        .when(pinned) \
        .then(all_of(
            _found_made(made_at=THE_MOMENT_THE_MARK_SAYS, dated_as_written=False),
            _still_argus_s(),
            _the_platform_holds(SOME_CARD)
        ))


@pytest.mark.integration
def test_a_pin_to_a_card_put_back_holds_the_pods_to_none_and_syncs_itself_again() -> None:
    # Held to no card before it: "there was none" is what is put back, and a
    # put-back that read it as "nothing recorded" would leave the pin on.
    def pinned_and_put_back() -> _PutBack:
        answered = a_standing.platform.accelerator_pins.make(
            a_standing.platform.accelerator_pins.plan(FOR_THE_APPLICATION_S_CARD), SOME_MARK
        )
        restored = a_standing.platform.accelerator_pins.put_back(answered, SOME_MARK)

        return _PutBack(answered=restored,
                        holds=a_standing.server.accelerator_pin_of(SOME_APPLICATION),
                        syncing_itself=a_standing.server.is_syncing_itself(SOME_APPLICATION))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(accelerator_pin=None)))) \
        .when(pinned_and_put_back) \
        .then(the_answer_was(_PutBack(
            answered=AcceleratorPinRestored(pin_put_back=True, reconciliation_put_back=True),
            holds=None,
            syncing_itself=True
        )))


# The two cases above that each kind of change to the platform is held to, by the
# action that makes it: one that makes it, and one that puts it back. Written out,
# so that a kind the table gains is missing here until it has cases of its own.
THE_CASES_OF_EACH_KIND: dict[type[ActionKind], tuple[Callable[[], None], Callable[[], None]]] = {
    RollBackDeployment: (
        test_a_rollback_made_from_its_plan_is_found_made_and_still_argus_s,
        test_a_rollback_put_back_runs_what_it_left_and_syncs_itself_again
    ),
    ScaleOut: (
        test_a_scale_out_made_from_its_plan_is_found_made_and_still_argus_s,
        test_a_scale_out_put_back_asks_for_the_count_it_found_and_syncs_itself_again
    ),
    PinAutoscaler: (
        test_an_autoscaler_pin_made_from_its_plan_is_found_made_and_still_argus_s,
        test_an_autoscaler_pin_put_back_lowers_the_floor_it_found_and_syncs_itself_again
    ),
    PinToAccelerator: (
        test_a_pin_to_a_card_made_from_its_plan_is_found_made_and_still_argus_s,
        test_a_pin_to_a_card_put_back_holds_the_pods_to_none_and_syncs_itself_again
    )
}


@pytest.mark.unit
def test_every_kind_of_change_to_the_platform_is_made_and_put_back_here() -> None:
    Scenario() \
        .given(the_kinds := [kind.action for kind in THE_CHANGE_KINDS
                             if isinstance(kind, PlatformChangeKind)]) \
        .when(lambda: {kind for kind in the_kinds if kind not in THE_CASES_OF_EACH_KIND}) \
        .then(the_answer_was(set()))


def _an_application(**changed: Any) -> ApplicationState:
    """`SOME_APPLICATION` as the platform holds it, running `SOME_REVISION` and
    syncing itself - with whatever a case says differently."""
    return ApplicationState(**{
        "name": SOME_APPLICATION,
        "history": (THE_EARLIER_ENTRY, THE_ENTRY_RUNNING),
        "renderings": SOME_RENDERINGS,
        "replicas": THE_COUNT_RUNNING,
        "pods": (Pod(name="io-shop-1", node=SOME_NODE, started_at=AN_EARLIER_START),),
        **changed
    })


def _as_recorded(entry: HistoryEntry, *, made_by_argus: bool | None) -> DeploymentRecord:
    """`entry` as the port says a deployment, told as `made_by_argus` says."""
    return DeploymentRecord(revision=entry.revision,
                            deployed_at=entry.deployed_at,
                            repo_url=entry.repo_url,
                            path=entry.path,
                            initiated_by=entry.initiated_by,
                            made_by_argus=made_by_argus)


def _a_platform_holding(*applications: ApplicationState,
                        signed_in_as: str | None = THE_ACCOUNT_ARGUS_SIGNS_IN_AS
                       ) -> PlatformState:
    return PlatformState(applications=applications, nodes=SOME_NODES,
                         signed_in_as=signed_in_as)


def _known_not_applied() -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if not isinstance(error, DeploymentPlatformError) or not error.known_not_applied:
            raise AssertionError(
                f"Expected a failure known not to have applied anything, got "
                f"[{type(error).__name__}: {error}]."
            )

        return True

    return assertion


def _every_process_started_at_or_after(moment: datetime, *, newer_than: datetime
                                       ) -> Assertion[tuple[float | None, list[datetime]]]:
    def assertion(restarted: tuple[float | None, list[datetime]]) -> bool:
        newest, placed = restarted
        from_before = [started for started in placed if started < moment]

        if newest is None or newest <= newer_than.timestamp() or not placed or from_before:
            raise AssertionError(
                f"Expected every process started at or after [{moment}] and the newest later "
                f"than [{newer_than}], got the newest at [{newest}] and the processes "
                f"started at [{placed}]."
            )

        return True

    return assertion


def _found_made(*, made_at: datetime, dated_as_written: bool) -> Assertion[_Made]:
    """The claim's change was found made at `made_at`, as the write answered it.

    `dated_as_written` is whether what is found carries the moment the write
    dated its answer by - a rollback's, which the platform's history dates - or
    none, as a change whose only record of when is its mark answers.
    """
    def assertion(made: _Made) -> bool:
        descriptor = (made.answered if dated_as_written
                      else made.answered.model_copy(update={"written_at": None}))
        found = ((made.found.descriptor, made.found.made_at) if isinstance(made.found, Made)
                 else made.found)

        if found != (descriptor, made_at):
            raise AssertionError(
                f"Expected the change found made at [{made_at}] as [{descriptor!r}], got "
                f"[{made.found!r}]."
            )

        return True

    return assertion


def _still_argus_s() -> Assertion[_Made]:
    """The change still stands as Argus left it, with nothing else found."""
    def assertion(made: _Made) -> bool:
        if made.still.still_argus_s is not True or made.still.found is not None:
            raise AssertionError(
                f"Expected the change found still Argus's with nothing else found, got "
                f"[{made.still.still_argus_s}] finding [{made.still.found}]."
            )

        return True

    return assertion


def _the_platform_holds(expected: object) -> Assertion[_Made]:
    """What the platform holds of the change once it is made."""
    def assertion(made: _Made) -> bool:
        if made.holds != expected:
            raise AssertionError(
                f"Expected the platform to hold [{expected!r}] once the change was made, "
                f"got [{made.holds!r}]."
            )

        return True

    return assertion
