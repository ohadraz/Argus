"""The deployment platform's ports, as the Argo CD adapter answers them.

What the ports promise, asked of `ArgoCd` against `argocd_double` served
in-process (`framework.argocd_in_process`) - and what the read tier asks, of
the read tier's `ArgoCdReads` too, over the same seed.

The promises and nothing beyond them: the reads, a restart and the newest start,
and each intent whole - planned, made, found made and still Argus's, and put
back - and Argus's own rules for each: how much it may ask for, what it never
returns to, and what of somebody else's it leaves alone. Which asks an intent
takes is its choreography's, pinned in `argocd/`; how each ask travels is
`argocd/test_client.py`'s. What lands later than the answer - a rollback's
history entry, a restart's new processes - is read only once the server has been
told to finish what it was asked, so "at once" is never part of the port. Where
a round trip says what the server now holds that no port read can say - an
autoscaler's floor, the card pods are held to, whether it syncs itself - it asks
the server through the client.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
)
from core import parse_iso
from core.stored import NotRecorded
from deployment_platform import (
    Applied,
    ComparedRollout,
    DeployedAsOf,
    DeployedService,
    DeployedServiceSettings,
    DeploymentPlatformError,
    DeploymentPlatformReads,
    DeploymentPlatformRefused,
    DeploymentPlatformUnavailable,
    DeploymentPlatformWrites,
    DeploymentRecord,
    Mark,
    ToldByItsMark,
)
from deployment_platform.argocd import ArgoCd, ArgoCdReads
from deployment_platform.argocd.client import ArgoCdClient
from deployment_platform.argocd.server import (
    Autoscaler,
    AutoscalerBounds,
    MarkedObject,
    SyncOperations,
)
from evidence_contract import PodPlacement, RolloutProgress, ServiceScaling
from mitigation_contract import (
    THE_CHANGE_KINDS,
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    ActionKind,
    AutoscalerUndo,
    AutoscalingRestored,
    CapacityRestored,
    ChangeFound,
    ChangeRefusalKind,
    ChangeRefused,
    DeploymentRef,
    DeploymentRestored,
    DeploymentRollbackUndo,
    Made,
    NotMade,
    OnAService,
    OnAServicesCard,
    PinAutoscaler,
    PinToAccelerator,
    Planned,
    PlatformChangeKind,
    PlatformUndo,
    PutBack,
    ReplicaUndo,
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
    PodGeneration,
    Rendering,
    argo_cd_holding,
    argo_cd_read_settings,
    argo_cd_settings,
)

# The service the cases ask for, and what the platform calls it: one name, as of every
# service nobody declares under another.
SOME_SERVICE = "io-shop"
SOME_APPLICATION = SOME_SERVICE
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

# Three revisions, the earliest deployed first, and what each renders.
SOME_EARLIEST_REVISION = "2b7c1f09d3e84a56c0de9b1187f4a3e25c6d9081"
SOME_EARLIER_REVISION = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
SOME_REVISION = "0d8e826225f0de73958a8a8dd3d867b2ae249e72"
SOME_REPOSITORY = "https://github.com/ohadraz/io-shop"
SOME_PATH = "deploy/io-shop"
SOME_OTHER_PATH = "deploy/io-shop-canary"
THE_EARLIER_ENTRY = HistoryEntry(history_id=8, revision=SOME_EARLIER_REVISION,
                                 deployed_at="2026-11-25T08:05:00Z",
                                 repo_url=SOME_REPOSITORY, path=SOME_PATH,
                                 initiated_by=SOMEBODY_ELSE)
THE_ENTRY_RUNNING = HistoryEntry(history_id=9, revision=SOME_REVISION,
                                 deployed_at="2026-11-25T09:05:00Z",
                                 repo_url=SOME_REPOSITORY, path=SOME_PATH,
                                 initiated_by=SOMEBODY_ELSE)
AN_ENTRY_BEFORE_BOTH = HistoryEntry(history_id=7, revision=SOME_EARLIEST_REVISION,
                                    deployed_at="2026-11-25T07:05:00Z",
                                    repo_url=SOME_REPOSITORY, path=SOME_PATH,
                                    initiated_by=SOMEBODY_ELSE)
# The earlier entry synced a second time with nothing changed, and the running one
# recorded after it.
THE_EARLIER_ENTRY_SYNCED_AGAIN = replace(THE_EARLIER_ENTRY,
                                         history_id=THE_EARLIER_ENTRY.history_id + 1,
                                         deployed_at="2026-11-25T08:35:00Z")
THE_ENTRY_RUNNING_AFTER_THAT = replace(
    THE_ENTRY_RUNNING, history_id=THE_EARLIER_ENTRY_SYNCED_AGAIN.history_id + 1
)
# The running revision, as it was applied before its source was edited.
THE_RUNNING_REVISION_FROM_ANOTHER_SOURCE = replace(THE_ENTRY_RUNNING,
                                                   history_id=THE_EARLIER_ENTRY.history_id,
                                                   deployed_at=THE_EARLIER_ENTRY.deployed_at,
                                                   path=SOME_OTHER_PATH)
SOME_RENDERINGS = (
    Rendering(revision=SOME_EARLIEST_REVISION, containers=(
        Container(name=SOME_APPLICATION, image="io-shop:2b7c1f0"),
        Container(name="migrate", image="io-shop-migrations:2b7c1f0", init=True)
    )),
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
SOME_OTHER_CARD = "Tesla-T4"
SOME_NODES = (Node(name=SOME_NODE, card=SOME_CARD), Node(name=SOME_OTHER_NODE))
AN_EARLIER_START = datetime(2026, 11, 25, 9, 6, 2, tzinfo=UTC)
A_LATER_START = datetime(2026, 11, 25, 9, 7, 41, tzinfo=UTC)
# Each start between two seconds, which the platform says as the second it
# began in.
AN_EARLIER_START_MID_SECOND = AN_EARLIER_START.replace(microsecond=652000)
A_LATER_START_MID_SECOND = A_LATER_START.replace(microsecond=208000)

# The most replicas Argus may ask for of a service nobody declared.
THE_MOST = 12

# The count the application runs, a quarter of the most replicas Argus may ask
# for - so a scale-out doubles it, short of the cap, rather than stopping there or
# being refused as exhausted.
THE_COUNT_RUNNING = THE_MOST // 4
SOME_OTHER_COUNT = 2 * THE_COUNT_RUNNING
# How many of them a rollout part way through has yet to replace.
SOME_COUNT_BEHIND = 2

# An autoscaler with room between its floor and its ceiling for a pin, and a
# ceiling under the most replicas Argus may ask for - so a pin raises the floor
# to the ceiling itself, rather than stopping at the cap.
SOME_AUTOSCALER = Autoscaler(name="io-shop-hpa", namespace="production")
BOUNDS_WITH_ROOM_UNDER_THE_CAP = AutoscalerBounds(
    floor=THE_MOST // 6,
    ceiling=THE_MOST * 2 // 3
)

# The mark an intent's change is made under, and the moment it says it was
# written once it is read back off the object it marks: cut to the second.
SOME_MARK = Mark(action_id="6f1c1d2e-0000-4000-8000-0000000000a1",
                 written_at=datetime(2026, 11, 25, 9, 30, 1, 417000, tzinfo=UTC))
THE_MOMENT_THE_MARK_SAYS = SOME_MARK.written_at.replace(microsecond=0)

# What an intent is asked for with: the service alone, or with the card its
# pods are to be held to.
FOR_THE_SERVICE = OnAService(service=SOME_SERVICE)
FOR_THE_SERVICE_S_CARD = OnAServicesCard(service=SOME_SERVICE,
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
             declaring: tuple[DeployedService, ...] = (),
             argus_account: str | None = THE_ACCOUNT_ARGUS_SIGNS_IN_AS,
             unreachable: bool = False) -> _Standing:
    argo_cd = argo_cd_holding(state, clock=lambda: SOME_MOMENT, unreachable=unreachable)
    settings = argo_cd_settings(argus_account)

    return _Standing(platform=ArgoCd(settings, _deployed_as(declaring),
                                     transport=argo_cd.transport),
                     # Asked by the platform's own names, whatever the case declares.
                     server=ArgoCdClient(settings, _deployed_as(()),
                                         transport=argo_cd.transport),
                     finished=argo_cd.finished)


def _argo_cd_reads(state: PlatformState,
                   *,
                   argus_account: str | None = THE_ACCOUNT_ARGUS_SIGNS_IN_AS,
                   unreachable: bool = False) -> _Reading:
    argo_cd = argo_cd_holding(state, clock=lambda: SOME_MOMENT, unreachable=unreachable)
    platform = ArgoCdReads(argo_cd_read_settings(argus_account), _deployed_as(()),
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

# Every intent's plan, of a service each can be planned for.
EVERY_PLAN = [
    pytest.param(lambda platform: platform.rollbacks.plan(FOR_THE_SERVICE), id="rollback"),
    pytest.param(lambda platform: platform.scale_outs.plan(FOR_THE_SERVICE), id="scale-out"),
    pytest.param(lambda platform: platform.autoscaler_pins.plan(FOR_THE_SERVICE),
                 id="autoscaler-pin"),
    pytest.param(lambda platform: platform.accelerator_pins.plan(FOR_THE_SERVICE_S_CARD),
                 id="accelerator-pin")
]

# A service the platform calls `SOME_APPLICATION` - its Deployment too, which the server
# names as its application - beside an application that has the service's own name.
A_SERVICE_CALLED_SOMETHING_ELSE = "checkout"
CALLED_SOMETHING_ELSE = DeployedService(service=A_SERVICE_CALLED_SOMETHING_ELSE,
                                        application=SOME_APPLICATION,
                                        deployment=SOME_APPLICATION)
# Each kind's change of it: which of the platform's intents, and what it is asked with.
EVERY_CHANGE_OF_THAT_SERVICE = [
    pytest.param(lambda platform: platform.scale_outs,
                 OnAService(service=A_SERVICE_CALLED_SOMETHING_ELSE), id="scale-out"),
    pytest.param(lambda platform: platform.autoscaler_pins,
                 OnAService(service=A_SERVICE_CALLED_SOMETHING_ELSE),
                 id="autoscaler-pin"),
    pytest.param(lambda platform: platform.accelerator_pins,
                 OnAServicesCard(service=A_SERVICE_CALLED_SOMETHING_ELSE,
                                 accelerator=SOME_CARD), id="accelerator-pin"),
    pytest.param(lambda platform: platform.rollbacks,
                 OnAService(service=A_SERVICE_CALLED_SOMETHING_ELSE), id="rollback")
]

# What Argus recorded of a change of each kind that it made, and the entry the
# platform recorded its rollback as.
A_SCALE_OUT_MADE = ReplicaUndo(service=SOME_SERVICE, was_replicas=THE_COUNT_RUNNING,
                               replicas_asked_for=2 * THE_COUNT_RUNNING,
                               was_reconciling_itself=True,
                               deployed_as=None)
A_PIN_MADE = AutoscalerUndo(service=SOME_SERVICE,
                            was_min_replicas=BOUNDS_WITH_ROOM_UNDER_THE_CAP.floor,
                            min_replicas_asked_for=BOUNDS_WITH_ROOM_UNDER_THE_CAP.ceiling,
                            was_reconciling_itself=True,
                            deployed_as=None)
A_PIN_TO_A_CARD_MADE = AcceleratorPinUndo(service=SOME_SERVICE, was_pinned_to=None,
                                          pinned_to=SOME_CARD, was_reconciling_itself=True,
                                          deployed_as=None)
A_ROLLBACK_MADE = DeploymentRollbackUndo(
    service=SOME_SERVICE,
    was_on=DeploymentRef(id=str(THE_ENTRY_RUNNING.history_id), revision=SOME_REVISION),
    rolled_back_to=DeploymentRef(id=str(THE_EARLIER_ENTRY.history_id),
                                 revision=SOME_EARLIER_REVISION),
    was_reconciling_itself=True,
    deployed_as=None
)
ARGUS_S_ROLLBACK = replace(THE_EARLIER_ENTRY, history_id=THE_ENTRY_RUNNING.history_id + 1,
                           initiated_by=THE_ACCOUNT_ARGUS_SIGNS_IN_AS)

# For each kind, a plan its own rule would not give: more than twice the count, a
# floor past the ceiling, the card the pods are held to already, and a return
# past the deployment before the one running.
EVERY_PLAN_THE_RULE_WOULD_NOT_GIVE = [
    pytest.param(
        lambda platform, since: platform.scale_outs.make(
            Planned(since=since, descriptor=ReplicaUndo(
                service=SOME_SERVICE, was_replicas=THE_COUNT_RUNNING,
                replicas_asked_for=2 * THE_COUNT_RUNNING + 1, was_reconciling_itself=True,
                deployed_as=None
            )), SOME_MARK
        ),
        id="scale-out"
    ),
    pytest.param(
        lambda platform, since: platform.autoscaler_pins.make(
            Planned(since=since, descriptor=AutoscalerUndo(
                service=SOME_SERVICE,
                was_min_replicas=BOUNDS_WITH_ROOM_UNDER_THE_CAP.floor,
                min_replicas_asked_for=BOUNDS_WITH_ROOM_UNDER_THE_CAP.ceiling + 1,
                was_reconciling_itself=True,
                deployed_as=None
            )), SOME_MARK
        ),
        id="autoscaler-pin"
    ),
    pytest.param(
        lambda platform, since: platform.accelerator_pins.make(
            Planned(since=since, descriptor=AcceleratorPinUndo(
                service=SOME_SERVICE, was_pinned_to=SOME_CARD, pinned_to=SOME_CARD,
                was_reconciling_itself=True,
                deployed_as=None
            )), SOME_MARK
        ),
        id="accelerator-pin"
    ),
    pytest.param(
        lambda platform, since: platform.rollbacks.make(
            Planned(since=since, descriptor=A_ROLLBACK_MADE.model_copy(update={
                "rolled_back_to": DeploymentRef(id=str(AN_ENTRY_BEFORE_BOTH.history_id),
                                                revision=AN_ENTRY_BEFORE_BOTH.revision)
            })), SOME_MARK
        ),
        id="rollback"
    )
]

# Each kind's change asked after and put back, and what the platform holds once
# somebody has acted on the same thing since: another value, or the very one Argus
# asked for - which carries no mark of Argus's action, and says by itself nothing
# of whose it is.
EVERY_CHANGE_SOMEBODY_MADE_SINCE = [
    pytest.param(lambda platform: _by_its_mark(platform.scale_outs, A_SCALE_OUT_MADE),
                 {"replicas": 2 * THE_COUNT_RUNNING + 1}, id="another count"),
    pytest.param(lambda platform: _by_its_mark(platform.scale_outs, A_SCALE_OUT_MADE),
                 {"replicas": 2 * THE_COUNT_RUNNING}, id="the count argus asked for"),
    pytest.param(lambda platform: _by_its_mark(platform.autoscaler_pins, A_PIN_MADE),
                 {"autoscaler": AutoscalerState(
                     autoscaler=SOME_AUTOSCALER,
                     bounds=replace(BOUNDS_WITH_ROOM_UNDER_THE_CAP,
                                    floor=BOUNDS_WITH_ROOM_UNDER_THE_CAP.floor + 1)
                 )}, id="another floor"),
    pytest.param(lambda platform: _by_its_mark(platform.autoscaler_pins, A_PIN_MADE),
                 {"autoscaler": AutoscalerState(
                     autoscaler=SOME_AUTOSCALER,
                     bounds=replace(BOUNDS_WITH_ROOM_UNDER_THE_CAP,
                                    floor=BOUNDS_WITH_ROOM_UNDER_THE_CAP.ceiling)
                 )}, id="the floor argus asked for"),
    pytest.param(lambda platform: _by_its_mark(platform.autoscaler_pins, A_PIN_MADE),
                 {"autoscaler": None}, id="the autoscaler taken away"),
    pytest.param(lambda platform: _by_its_mark(platform.accelerator_pins, A_PIN_TO_A_CARD_MADE),
                 {"accelerator_pin": SOME_OTHER_CARD}, id="another card"),
    pytest.param(lambda platform: _by_its_mark(platform.accelerator_pins, A_PIN_TO_A_CARD_MADE),
                 {"accelerator_pin": SOME_CARD}, id="the card argus asked for"),
    pytest.param(lambda platform: (platform.rollbacks.still_argus_s(A_ROLLBACK_MADE),
                                   platform.rollbacks.put_back(A_ROLLBACK_MADE, SOME_MARK)),
                 {"history": (THE_EARLIER_ENTRY, THE_ENTRY_RUNNING, ARGUS_S_ROLLBACK,
                              replace(AN_ENTRY_BEFORE_BOTH,
                                      history_id=ARGUS_S_ROLLBACK.history_id + 1))},
                 id="another revision"),
    pytest.param(lambda platform: (platform.rollbacks.still_argus_s(A_ROLLBACK_MADE),
                                   platform.rollbacks.put_back(A_ROLLBACK_MADE, SOME_MARK)),
                 {"history": (THE_EARLIER_ENTRY, THE_ENTRY_RUNNING,
                              replace(ARGUS_S_ROLLBACK, initiated_by=SOMEBODY_ELSE))},
                 id="the revision argus returned to")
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


@dataclass(frozen=True)
class _Refused:
    """An intent's change asked for and refused: what was raised, and what the
    server held before it was asked for and holds after."""

    refusal: Exception | None
    before: dict[str, object]
    after: dict[str, object]


@dataclass(frozen=True)
class _Left:
    """An intent's change asked after and put back once somebody had acted on it:
    whether it was said still Argus's, what the put-back answered, and what the
    server held before and holds after."""

    still: ChangeFound
    answered: PutBack
    before: dict[str, object]
    after: dict[str, object]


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
        .when(lambda: a_standing.platform.deployments_of(SOME_SERVICE)) \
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
        .when(lambda: a_standing.platform.deployments_of(SOME_SERVICE)[0].made_by_argus) \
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
        .when(lambda: a_standing.platform.rollout_of(SOME_SERVICE)) \
        .then(the_answer_was(RolloutProgress(replicas_wanted=SOME_OTHER_COUNT,
                                             replicas_serving=THE_COUNT_RUNNING,
                                             replicas_updated=some_updated_count,
                                             is_paused=True,
                                             has_failed=True)))


@pytest.mark.integration
@EVERY_READER
@pytest.mark.parametrize(("replaced", "replaced_alike"), [
    pytest.param(SOME_REVISION, SOME_COUNT_BEHIND, id="a-restart"),
    pytest.param(SOME_EARLIER_REVISION, 0, id="a-new-revision")
])
def test_a_rollout_says_how_many_replicas_are_replaced_by_ones_alike(
    stand_up: _StandsUpToRead, replaced: str, replaced_alike: int
) -> None:
    # The platform's count of the replicas updated is the same for both. What tells
    # a restart from a new revision is what the replicas it replaces were made to run.
    some_updated_count = THE_COUNT_RUNNING - SOME_COUNT_BEHIND
    rendered = {rendering.revision: rendering.containers for rendering in SOME_RENDERINGS}

    Scenario() \
        .given(a_reading := stand_up(_a_platform_holding(_an_application(
            restarted_at=SOME_MOMENT, serving=THE_COUNT_RUNNING, updated=some_updated_count,
            generations=(
                PodGeneration(name="io-shop-6f7c9d8b5", containers=rendered[replaced],
                              replicas=SOME_COUNT_BEHIND),
                PodGeneration(name="io-shop-7b9d4c6f8", containers=rendered[SOME_REVISION],
                              replicas=some_updated_count, restarted_at=SOME_MOMENT)
            )
        )))) \
        .when(lambda: a_reading.platform.compared_rollout_of(SOME_SERVICE)) \
        .then(the_answer_was(ComparedRollout(
            progress=RolloutProgress(replicas_wanted=THE_COUNT_RUNNING,
                                     replicas_serving=THE_COUNT_RUNNING,
                                     replicas_updated=some_updated_count),
            replicas_replaced_alike=replaced_alike
        )))


@pytest.mark.integration
@EVERY_READER
@pytest.mark.parametrize(("autoscaler", "ceiling"), [
    pytest.param(AutoscalerState(autoscaler=SOME_AUTOSCALER,
                                 bounds=BOUNDS_WITH_ROOM_UNDER_THE_CAP),
                 BOUNDS_WITH_ROOM_UNDER_THE_CAP.ceiling, id="an-autoscaler"),
    pytest.param(None, None, id="none")
])
def test_what_scales_a_service_is_the_count_it_asks_for_and_its_autoscaler_s_ceiling(
    stand_up: _StandsUpToRead, autoscaler: AutoscalerState | None, ceiling: int | None
) -> None:
    # The count asked for and not the one serving: a scale-out is measured against what
    # the platform is asked to run.
    Scenario() \
        .given(a_reading := stand_up(_a_platform_holding(_an_application(
            replicas=THE_COUNT_RUNNING, serving=THE_COUNT_RUNNING - 1, autoscaler=autoscaler
        )))) \
        .when(lambda: a_reading.platform.scaling_of(SOME_SERVICE)) \
        .then(the_answer_was(ServiceScaling(replicas_wanted=THE_COUNT_RUNNING,
                                            ceiling=ceiling)))


@pytest.mark.integration
@EVERY_READER
def test_what_scales_a_service_on_a_platform_nothing_reaches_is_not_said_to_be_nothing(
    stand_up: _StandsUpToRead
) -> None:
    # Answered as a service no autoscaler sizes, a scale-out would be taken as though
    # nothing could take it back.
    Scenario() \
        .given(a_reading := stand_up(_a_platform_holding(_an_application()), unreachable=True)) \
        .when(attempting(lambda: a_reading.platform.scaling_of(SOME_SERVICE))) \
        .then(an_error_was_raised(DeploymentPlatformUnavailable))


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
        .when(lambda: a_standing.platform.placements_of(SOME_SERVICE)) \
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
        .when(lambda: a_reading.platform.placements_of(SOME_SERVICE)) \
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
        .when(attempting(lambda: a_reading.platform.deployments_of(SOME_SERVICE))) \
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
        .when(lambda: a_standing.platform.newest_pod_started_at(SOME_SERVICE)) \
        .then(the_answer_was(A_LATER_START.timestamp()))


@pytest.mark.integration
def test_an_application_never_deployed_has_no_newest_start() -> None:
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(history=(),
                                                                        pods=())))) \
        .when(lambda: a_standing.platform.newest_pod_started_at(SOME_SERVICE)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_an_application_running_nothing_has_no_newest_start() -> None:
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(pods=())))) \
        .when(lambda: a_standing.platform.newest_pod_started_at(SOME_SERVICE)) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_a_finished_restart_leaves_no_process_from_before_it() -> None:
    def restarted() -> tuple[float | None, list[datetime]]:
        a_standing.platform.restart(SOME_SERVICE)
        a_standing.finished()

        return (a_standing.platform.newest_pod_started_at(SOME_SERVICE),
                [placed.started_at
                 for placed in a_standing.platform.placements_of(SOME_SERVICE)])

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

        return (a_standing.server.is_syncing_itself(SOME_SERVICE),
                [a_standing.server.mark_on(SOME_SERVICE, kind) for kind in MarkedObject],
                a_standing.server.sync_operations_of(SOME_SERVICE))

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
        planned = a_standing.platform.rollbacks.plan(FOR_THE_SERVICE)
        answered = a_standing.platform.rollbacks.make(planned, SOME_MARK)
        a_standing.finished()
        newest = a_standing.platform.deployments_of(SOME_SERVICE)[-1]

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
            a_standing.platform.rollbacks.plan(FOR_THE_SERVICE), SOME_MARK
        )
        a_standing.finished()
        restored = a_standing.platform.rollbacks.put_back(answered, SOME_MARK)
        a_standing.finished()

        return _PutBack(answered=restored,
                        holds=a_standing.platform.deployments_of(SOME_SERVICE)[-1].revision,
                        syncing_itself=a_standing.server.is_syncing_itself(SOME_SERVICE))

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
        planned = a_standing.platform.scale_outs.plan(FOR_THE_SERVICE)
        answered = a_standing.platform.scale_outs.make(planned, SOME_MARK)

        return _Made(answered=answered,
                     found=a_standing.platform.scale_outs.was_made(planned, SOME_MARK.action_id),
                     still=a_standing.platform.scale_outs.still_argus_s(answered,
                                                                      SOME_MARK.action_id),
                     holds=a_standing.platform.rollout_of(SOME_SERVICE).replicas_wanted)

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
            a_standing.platform.scale_outs.plan(FOR_THE_SERVICE), SOME_MARK
        )
        restored = a_standing.platform.scale_outs.put_back(answered, SOME_MARK)

        return _PutBack(answered=restored,
                        holds=a_standing.platform.rollout_of(SOME_SERVICE).replicas_wanted,
                        syncing_itself=a_standing.server.is_syncing_itself(SOME_SERVICE))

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
        planned = a_standing.platform.autoscaler_pins.plan(FOR_THE_SERVICE)
        answered = a_standing.platform.autoscaler_pins.make(planned, SOME_MARK)

        return _Made(answered=answered,
                     found=a_standing.platform.autoscaler_pins.was_made(planned,
                                                                      SOME_MARK.action_id),
                     still=a_standing.platform.autoscaler_pins.still_argus_s(answered,
                                                                           SOME_MARK.action_id),
                     holds=a_standing.server.autoscaler_bounds(SOME_SERVICE, SOME_AUTOSCALER))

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
            a_standing.platform.autoscaler_pins.plan(FOR_THE_SERVICE), SOME_MARK
        )
        restored = a_standing.platform.autoscaler_pins.put_back(answered, SOME_MARK)

        return _PutBack(answered=restored,
                        holds=a_standing.server.autoscaler_bounds(SOME_SERVICE,
                                                                SOME_AUTOSCALER),
                        syncing_itself=a_standing.server.is_syncing_itself(SOME_SERVICE))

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
        planned = a_standing.platform.accelerator_pins.plan(FOR_THE_SERVICE_S_CARD)
        answered = a_standing.platform.accelerator_pins.make(planned, SOME_MARK)

        return _Made(answered=answered,
                     found=a_standing.platform.accelerator_pins.was_made(planned,
                                                                       SOME_MARK.action_id),
                     still=a_standing.platform.accelerator_pins.still_argus_s(answered,
                                                                            SOME_MARK.action_id),
                     holds=a_standing.server.accelerator_pin_of(SOME_SERVICE))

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
            a_standing.platform.accelerator_pins.plan(FOR_THE_SERVICE_S_CARD), SOME_MARK
        )
        restored = a_standing.platform.accelerator_pins.put_back(answered, SOME_MARK)

        return _PutBack(answered=restored,
                        holds=a_standing.server.accelerator_pin_of(SOME_SERVICE),
                        syncing_itself=a_standing.server.is_syncing_itself(SOME_SERVICE))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(accelerator_pin=None)))) \
        .when(pinned_and_put_back) \
        .then(the_answer_was(_PutBack(
            answered=AcceleratorPinRestored(pin_put_back=True, reconciliation_put_back=True),
            holds=None,
            syncing_itself=True
        )))


@pytest.mark.integration
def test_a_scale_out_asks_for_no_more_than_the_most_argus_may_ask_for() -> None:
    # Twice this count is past the most, so the most is what is asked for.
    a_count_twice_which_is_too_many = THE_MOST * 2 // 3

    def scaled_out() -> int:
        a_standing.platform.scale_outs.make(
            a_standing.platform.scale_outs.plan(FOR_THE_SERVICE), SOME_MARK
        )

        return a_standing.platform.rollout_of(SOME_SERVICE).replicas_wanted

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            replicas=a_count_twice_which_is_too_many
        )))) \
        .when(scaled_out) \
        .then(the_answer_was(THE_MOST))


@pytest.mark.integration
def test_a_scale_out_asks_for_no_more_than_its_autoscaler_may() -> None:
    # Every replica over the ceiling is taken back, so the ceiling is what is asked for.
    a_ceiling_under_twice_the_count = THE_COUNT_RUNNING + 1

    def scaled_out() -> int:
        a_standing.platform.scale_outs.make(
            a_standing.platform.scale_outs.plan(FOR_THE_SERVICE), SOME_MARK
        )

        return a_standing.platform.rollout_of(SOME_SERVICE).replicas_wanted

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            replicas=THE_COUNT_RUNNING,
            autoscaler=_an_autoscaler_between(1, a_ceiling_under_twice_the_count)
        )))) \
        .when(scaled_out) \
        .then(the_answer_was(a_ceiling_under_twice_the_count))


@pytest.mark.integration
def test_a_deployment_at_its_autoscaler_s_ceiling_is_not_scaled_out() -> None:
    # Not as exhausted: raising the ceiling is what answers it, and a person's to do.
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            replicas=THE_COUNT_RUNNING,
            autoscaler=_an_autoscaler_between(1, THE_COUNT_RUNNING)
        )))) \
        .when(attempting(lambda: a_standing.platform.scale_outs.plan(FOR_THE_SERVICE))) \
        .then(_refused_as(ChangeRefusalKind.LEFT_BEHIND_KNOWN))


@pytest.mark.integration
@pytest.mark.parametrize("running", [
    pytest.param(THE_MOST, id="at the most"),
    pytest.param(THE_MOST + 1, id="past the most")
])
def test_a_deployment_as_large_as_argus_may_make_it_is_not_scaled_out(running: int) -> None:
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(replicas=running)))) \
        .when(attempting(lambda: a_standing.platform.scale_outs.plan(FOR_THE_SERVICE))) \
        .then(_refused_as(ChangeRefusalKind.EXHAUSTED))


@pytest.mark.integration
def test_an_autoscaler_pin_raises_the_floor_no_higher_than_the_most_argus_may_ask_for() -> None:
    # The ceiling is past the most, so the most is where the floor stops - and
    # the ceiling, which a person declared, is left where it is.
    a_ceiling_past_the_most = THE_MOST * 2

    def pinned() -> AutoscalerBounds:
        a_standing.platform.autoscaler_pins.make(
            a_standing.platform.autoscaler_pins.plan(FOR_THE_SERVICE), SOME_MARK
        )

        return a_standing.server.autoscaler_bounds(SOME_SERVICE, SOME_AUTOSCALER)

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            autoscaler=_an_autoscaler_between(THE_COUNT_RUNNING, a_ceiling_past_the_most)
        )))) \
        .when(pinned) \
        .then(the_answer_was(AutoscalerBounds(floor=THE_MOST,
                                              ceiling=a_ceiling_past_the_most)))


@pytest.mark.integration
@pytest.mark.parametrize(("floor", "ceiling"), [
    pytest.param(THE_COUNT_RUNNING, THE_COUNT_RUNNING, id="a floor at its ceiling"),
    pytest.param(THE_MOST, THE_MOST * 2,
                 id="a floor at the most argus may ask for")
])
def test_an_autoscaler_with_no_room_for_a_pin_is_not_pinned(floor: int, ceiling: int) -> None:
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            autoscaler=_an_autoscaler_between(floor, ceiling)
        )))) \
        .when(attempting(lambda: a_standing.platform.autoscaler_pins.plan(FOR_THE_SERVICE))) \
        .then(_refused_as(ChangeRefusalKind.EXHAUSTED))


@pytest.mark.integration
def test_each_service_is_scaled_out_as_far_as_it_is_declared_it_may_be() -> None:
    # One declared to take fewer than its double and one declared to take more than a
    # service nobody declared: either held to the other's limit asks for another count.
    a_small_service, a_large_service = "checkout", "catalogue"
    a_low_limit, a_high_limit = THE_COUNT_RUNNING + 1, THE_MOST * 2

    def scaled_out() -> dict[str, int | NotRecorded]:
        return {service: a_standing.platform.scale_outs.plan(
                    OnAService(service=service)).descriptor.replicas_asked_for
                for service in (a_small_service, a_large_service)}

    Scenario() \
        .given(a_standing := _argo_cd(
            _a_platform_holding(_an_application(name=a_small_service, replicas=THE_COUNT_RUNNING),
                                _an_application(name=a_large_service, replicas=THE_MOST)),
            declaring=(DeployedService(service=a_small_service, most_replicas=a_low_limit),
                       DeployedService(service=a_large_service, most_replicas=a_high_limit))
        )) \
        .when(scaled_out) \
        .then(the_answer_was({a_small_service: a_low_limit, a_large_service: a_high_limit}))


@pytest.mark.integration
def test_each_service_s_floor_is_raised_as_far_as_it_is_declared_it_may_be() -> None:
    a_small_service, a_large_service = "checkout", "catalogue"
    a_low_limit, a_high_limit = THE_COUNT_RUNNING + 1, THE_MOST * 2
    an_autoscaler = _an_autoscaler_between(THE_COUNT_RUNNING, a_high_limit + 1)

    def raised() -> dict[str, int]:
        return {service: a_standing.platform.autoscaler_pins.plan(
                    OnAService(service=service)).descriptor.min_replicas_asked_for
                for service in (a_small_service, a_large_service)}

    Scenario() \
        .given(a_standing := _argo_cd(
            _a_platform_holding(_an_application(name=a_small_service, autoscaler=an_autoscaler),
                                _an_application(name=a_large_service, autoscaler=an_autoscaler)),
            declaring=(DeployedService(service=a_small_service, most_replicas=a_low_limit),
                       DeployedService(service=a_large_service, most_replicas=a_high_limit))
        )) \
        .when(raised) \
        .then(the_answer_was({a_small_service: a_low_limit, a_large_service: a_high_limit}))


@pytest.mark.integration
@pytest.mark.parametrize(("intent", "asked"), EVERY_CHANGE_OF_THAT_SERVICE)
def test_a_change_of_a_service_is_made_and_put_back_where_the_platform_has_it(
    intent: Callable[[DeploymentPlatformWrites], Any], asked: OnAService
) -> None:
    # Every change switches the platform's own sync off while it stands, so which of the
    # two applications still syncs itself says which was changed. And the record names the
    # service, because it is by the service that a put-back asks, with the platform's name
    # beside it for whoever looks the change up there.
    def made_and_put_back() -> dict[str, object]:
        change = intent(a_standing.platform)
        answered = change.make(change.plan(asked), SOME_MARK)
        a_standing.finished()
        while_it_stands = _which_sync_themselves(a_standing)
        change.put_back(answered, SOME_MARK)
        a_standing.finished()

        return {"recorded of": answered.service, "called there": answered.deployed_as,
                "while it stands": while_it_stands,
                "once put back": _which_sync_themselves(a_standing)}

    an_application_with_room = {"autoscaler": AutoscalerState(
        autoscaler=SOME_AUTOSCALER, bounds=BOUNDS_WITH_ROOM_UNDER_THE_CAP
    )}

    Scenario() \
        .given(a_standing := _argo_cd(
            _a_platform_holding(
                _an_application(**an_application_with_room),
                _an_application(name=A_SERVICE_CALLED_SOMETHING_ELSE, **an_application_with_room)
            ),
            declaring=(CALLED_SOMETHING_ELSE,)
        )) \
        .when(made_and_put_back) \
        .then(the_answer_was({
            "recorded of": A_SERVICE_CALLED_SOMETHING_ELSE,
            "called there": SOME_APPLICATION,
            "while it stands": {SOME_APPLICATION: False, A_SERVICE_CALLED_SOMETHING_ELSE: True},
            "once put back": {SOME_APPLICATION: True, A_SERVICE_CALLED_SOMETHING_ELSE: True}
        }))


@pytest.mark.integration
@pytest.mark.parametrize("plan", EVERY_PLAN)
def test_a_plan_says_nothing_of_the_platform_s_name_where_it_is_the_service_s_own(
    plan: Callable[[DeploymentPlatformWrites], Planned[PlatformUndo]]
) -> None:
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            autoscaler=AutoscalerState(autoscaler=SOME_AUTOSCALER,
                                       bounds=BOUNDS_WITH_ROOM_UNDER_THE_CAP)
        )))) \
        .when(lambda: plan(a_standing.platform).descriptor.deployed_as) \
        .then(the_answer_was(None))


@pytest.mark.integration
def test_a_restart_of_a_service_restarts_what_the_platform_has_it_as() -> None:
    def restarted() -> dict[str, float | None]:
        a_standing.platform.restart(A_SERVICE_CALLED_SOMETHING_ELSE)
        a_standing.finished()

        return {"the service": a_standing.platform.newest_pod_started_at(
                    A_SERVICE_CALLED_SOMETHING_ELSE),
                **{name: a_standing.server.newest_pod_started_at(name)
                   for name in (SOME_APPLICATION, A_SERVICE_CALLED_SOMETHING_ELSE)}}

    Scenario() \
        .given(a_standing := _argo_cd(
            _a_platform_holding(_an_application(),
                                _an_application(name=A_SERVICE_CALLED_SOMETHING_ELSE)),
            declaring=(CALLED_SOMETHING_ELSE,)
        )) \
        .when(restarted) \
        .then(the_answer_was({
            "the service": THE_MOMENT_TO_THE_SECOND.timestamp(),
            SOME_APPLICATION: THE_MOMENT_TO_THE_SECOND.timestamp(),
            A_SERVICE_CALLED_SOMETHING_ELSE: AN_EARLIER_START.timestamp()
        }))


@pytest.mark.integration
def test_pods_already_held_to_the_card_asked_for_are_not_pinned() -> None:
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            accelerator_pin=SOME_CARD
        )))) \
        .when(attempting(lambda: a_standing.platform.accelerator_pins.plan(
            FOR_THE_SERVICE_S_CARD
        ))) \
        .then(_refused_as(ChangeRefusalKind.EXHAUSTED))


@pytest.mark.integration
@pytest.mark.parametrize("history", [
    pytest.param((THE_ENTRY_RUNNING,), id="nothing earlier"),
    pytest.param((THE_EARLIER_ENTRY,
                  THE_ENTRY_RUNNING,
                  replace(ARGUS_S_ROLLBACK, initiated_by=SOMEBODY_ELSE)),
                 id="a person's return"),
    pytest.param((THE_EARLIER_ENTRY,
                  THE_ENTRY_RUNNING,
                  ARGUS_S_ROLLBACK),
                 id="argus's own return"),
    pytest.param((THE_EARLIER_ENTRY,
                  replace(THE_ENTRY_RUNNING, path=SOME_OTHER_PATH),
                  replace(THE_ENTRY_RUNNING, history_id=THE_ENTRY_RUNNING.history_id + 1)),
                 id="a return of the source alone")
])
def test_a_deployment_with_nothing_to_return_to_is_not_rolled_back(
    history: tuple[HistoryEntry, ...]
) -> None:
    # After a good revision, a bad one and the good one again, what ran before is
    # the bad one, and bringing it back would undo whoever took it away.
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(history=history)))) \
        .when(attempting(lambda: a_standing.platform.rollbacks.plan(FOR_THE_SERVICE))) \
        .then(_refused_as(ChangeRefusalKind.EXHAUSTED))


@pytest.mark.integration
@pytest.mark.parametrize(("history", "returned_to"), [
    pytest.param((AN_ENTRY_BEFORE_BOTH, THE_EARLIER_ENTRY, THE_EARLIER_ENTRY_SYNCED_AGAIN,
                  THE_ENTRY_RUNNING_AFTER_THAT),
                 THE_EARLIER_ENTRY_SYNCED_AGAIN, id="the one before synced more than once"),
    pytest.param((replace(AN_ENTRY_BEFORE_BOTH, path=SOME_OTHER_PATH),
                  THE_RUNNING_REVISION_FROM_ANOTHER_SOURCE,
                  THE_ENTRY_RUNNING),
                 THE_RUNNING_REVISION_FROM_ANOTHER_SOURCE,
                 id="the source edited at an unchanged revision")
])
def test_a_rollback_returns_to_what_ran_until_the_deployment_running(
    history: tuple[HistoryEntry, ...], returned_to: HistoryEntry
) -> None:
    # Syncs applying the same source at one revision are one deployment, and its
    # last is what ran until the next. A source edited is a deployment of its own,
    # though its revision never moved.
    def rolled_back() -> tuple[DeploymentRef, str, str | None]:
        planned = a_standing.platform.rollbacks.plan(FOR_THE_SERVICE)
        a_standing.platform.rollbacks.make(planned, SOME_MARK)
        a_standing.finished()
        newest = a_standing.platform.deployments_of(SOME_SERVICE)[-1]

        return planned.descriptor.rolled_back_to, newest.revision, newest.path

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(history=history)))) \
        .when(rolled_back) \
        .then(the_answer_was((
            DeploymentRef(id=str(returned_to.history_id), revision=returned_to.revision),
            returned_to.revision,
            returned_to.path
        )))


@pytest.mark.integration
@pytest.mark.parametrize("make", EVERY_PLAN_THE_RULE_WOULD_NOT_GIVE)
def test_a_plan_the_rule_would_not_give_is_refused_and_writes_nothing(
    make: Callable[[DeploymentPlatformWrites, datetime], UndoDescriptor]
) -> None:
    def refused() -> _Refused:
        before = _what_it_holds(a_standing)
        refusal = attempting(lambda: make(a_standing.platform, SOME_MOMENT))()
        a_standing.finished()

        return _Refused(refusal=refusal, before=before, after=_what_it_holds(a_standing))

    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(_an_application(
            history=(AN_ENTRY_BEFORE_BOTH, THE_EARLIER_ENTRY, THE_ENTRY_RUNNING),
            autoscaler=AutoscalerState(autoscaler=SOME_AUTOSCALER,
                                       bounds=BOUNDS_WITH_ROOM_UNDER_THE_CAP),
            accelerator_pin=SOME_CARD
        )))) \
        .when(refused) \
        .then(all_of(_it_was_refused_plainly(), _nothing_was_written()))


@pytest.mark.integration
@pytest.mark.parametrize(("put_back", "held"), EVERY_CHANGE_SOMEBODY_MADE_SINCE)
def test_what_somebody_set_since_is_left_as_they_set_it(
    put_back: Callable[[DeploymentPlatformWrites], tuple[ChangeFound, PutBack]],
    held: dict[str, Any]
) -> None:
    def left() -> _Left:
        before = _what_it_holds(a_standing)
        still, answered = put_back(a_standing.platform)
        a_standing.finished()

        return _Left(still=still, answered=answered, before=before,
                     after=_what_it_holds(a_standing))

    # Argus's suspension of the sync stands, as a change of Argus's leaves it.
    Scenario() \
        .given(a_standing := _argo_cd(_a_platform_holding(
            _an_application(syncs_itself=False, **held)
        ))) \
        .when(left) \
        .then(all_of(_it_is_somebody_s_since(), _nothing_was_written()))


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


def _deployed_as(declared: tuple[DeployedService, ...]) -> DeployedAsOf:
    """How each service is deployed, as a deployment that declares `declared` says."""
    return as_handed(DeployedServiceSettings)(deployed_services=declared).of


def _an_autoscaler_between(floor: int, ceiling: int) -> AutoscalerState:
    return AutoscalerState(autoscaler=SOME_AUTOSCALER,
                           bounds=AutoscalerBounds(floor=floor, ceiling=ceiling))


def _by_its_mark[Record: PlatformUndo](
    change: ToldByItsMark[Any, Record, Any], record: Record
) -> tuple[ChangeFound, PutBack]:
    """Whether `record`'s change is said still Argus's, and what putting it back
    answered - both under the claim it was made for."""
    return change.still_argus_s(record, SOME_MARK.action_id), change.put_back(record, SOME_MARK)


def _which_sync_themselves(standing: _Standing) -> dict[str, bool]:
    """Of the two applications, by the platform's own names, which it syncs itself."""
    return {name: standing.server.is_syncing_itself(name)
            for name in (SOME_APPLICATION, A_SERVICE_CALLED_SOMETHING_ELSE)}


def _what_it_holds(standing: _Standing) -> dict[str, object]:
    """Everything of `SOME_SERVICE` that a change of Argus's could write, as
    the server holds it now."""
    server = standing.server

    return {
        "count": server.rollout_of(SOME_SERVICE).replicas_wanted,
        "bounds": (None if server.autoscaler_of(SOME_SERVICE) is None
                   else server.autoscaler_bounds(SOME_SERVICE, SOME_AUTOSCALER)),
        "card": server.accelerator_pin_of(SOME_SERVICE),
        "deployments": standing.platform.deployments_of(SOME_SERVICE),
        "syncing itself": server.is_syncing_itself(SOME_SERVICE),
        "syncs asked for": server.sync_operations_of(SOME_SERVICE),
        "marks": [server.mark_on(SOME_SERVICE, kind) for kind in MarkedObject]
    }


def _as_recorded(entry: HistoryEntry, *, made_by_argus: bool | None) -> DeploymentRecord:
    """`entry` as the port says a deployment, told as `made_by_argus` says."""
    # A source it does not know is an empty address on Argo CD's wire, never absent.
    source = ({"repoURL": ""} if entry.repo_url is None
              else {"repoURL": entry.repo_url, "path": entry.path})

    return DeploymentRecord(revision=entry.revision,
                            deployed_at=parse_iso(entry.deployed_at),
                            applied=Applied(revision=entry.revision,
                                            source=json.dumps(source, sort_keys=True)),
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


def _refused_as(kind: ChangeRefusalKind) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ChangeRefused) or raised.kind is not kind:
            raise AssertionError(
                f"Expected the change refused as [{kind}], got "
                f"[{raised.kind if isinstance(raised, ChangeRefused) else raised!r}]."
            )

        return True

    return assertion


def _it_was_refused_plainly() -> Assertion[_Refused]:
    """Refused as a plan nobody may ask for: neither spent nor somebody's change
    since, and leaving nothing behind."""
    def assertion(refused: _Refused) -> bool:
        _refused_as(ChangeRefusalKind.LEFT_BEHIND_KNOWN)(refused.refusal)
        left_behind = (refused.refusal.undo_descriptor
                       if isinstance(refused.refusal, ChangeRefused) else None)

        if left_behind is not None:
            raise AssertionError(
                f"Expected the refusal to say it left nothing behind, got [{left_behind!r}]."
            )

        return True

    return assertion


def _it_is_somebody_s_since() -> Assertion[_Left]:
    """Said to be Argus's no longer, and put back in neither half, with what was
    found said and Argus's suspension said to stand."""
    def assertion(left: _Left) -> bool:
        answered = left.answered
        said = {
            "still Argus's": left.still.still_argus_s,
            "its own half put back": answered.its_own_half_put_back,
            "the sync put back": answered.reconciliation_put_back,
            "the reason said": answered.left_because is not None,
            "the sync still suspended": answered.reconciliation_still_suspended
        }
        expected = {
            "still Argus's": False,
            "its own half put back": False,
            "the sync put back": False,
            "the reason said": True,
            "the sync still suspended": True
        }

        if said != expected:
            raise AssertionError(
                f"Expected a change somebody made since to be left, as {expected}, got {said}"
            )

        return True

    return assertion


def _nothing_was_written() -> Assertion[_Refused | _Left]:
    """The server holds what it held before the change was asked for."""
    def assertion(asked: _Refused | _Left) -> bool:
        written = {name: (held, asked.after[name]) for name, held in asked.before.items()
                   if asked.after[name] != held}

        if written:
            raise AssertionError(
                f"Expected nothing written to the platform, and it changed (before, after): "
                f"{written}"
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
