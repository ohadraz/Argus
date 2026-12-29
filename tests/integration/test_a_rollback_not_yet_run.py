"""A rollback Argo CD has accepted and not run is not in force, and one it ran and
failed never will be. Neither says anything of a change written on the Deployment.

Both rollbacks are answered as the route accepts them, and until the sync runs the live
Deployment is the one before it, converged. Asked of the adapters against
`argocd_double` served in-process, and read as Mitigation reads an arrival.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Final
from unittest.mock import create_autospec

import httpx2
import pytest
from argocd_double import (
    APPLICATION,
    MANIFESTS,
    RESOURCE,
    RESOURCE_ACTION,
    RESOURCE_TREE,
    ROLLBACK,
    Application,
    Container,
    Deployed,
    HeldByArgoCd,
    Source,
    serving,
)
from argus_testkit import Scenario, as_handed, calling, the_answer_was
from core.replay import Recorder, Replay
from deployment_platform import DeployedServiceSettings, Mark
from deployment_platform.argocd import ArgoCd, ArgoCdReads, ArgoCdReadSettings, ArgoCdSettings
from fastapi.testclient import TestClient
from mitigation import Action, Arrival, arrival_of
from mitigation_contract import OnAnApplication, RollBackDeployment, ScaleOut

SOME_SERVICE: Final = "kuki-service"
THE_REVISION_BEFORE: Final = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"
THE_REVISION_RUNNING: Final = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
ARGUS: Final = "argus"
NAMESPACE: Final = "production"
NOW: Final = datetime(2026, 11, 25, 11, 45, tzinfo=UTC)
NOWHERE: Final = "http://argocd.invalid"
A_ROLLBACK: Final = RollBackDeployment(application=SOME_SERVICE)


@pytest.mark.integration
def test_a_rollback_accepted_and_not_run_is_still_arriving() -> None:
    # The Deployment is still the one the rollback leaves, with every replica on it: read
    # alone it says the rollback has arrived, and the minutes of the bad revision would be
    # judged as the good one's.
    Scenario() \
        .given(
            platform := _a_platform(),
            calling(lambda: _rolled_back(platform))
        ) \
        .when(lambda: _how_it_is_arriving(platform)) \
        .then(the_answer_was(Arrival.STILL_ARRIVING))


@pytest.mark.integration
def test_a_rollback_the_platform_has_run_has_arrived() -> None:
    Scenario() \
        .given(
            platform := _a_platform(),
            calling(lambda: _rolled_back(platform)),
            calling(platform.finished)
        ) \
        .when(lambda: _how_it_is_arriving(platform)) \
        .then(the_answer_was(Arrival.ARRIVED))


@pytest.mark.integration
def test_a_rollback_that_finishes_between_the_two_reads_is_still_arriving() -> None:
    # Read the other way round, the Deployment would be the one before the rollback and
    # the application would say no sync is under way: arrived, of the wrong revision.
    Scenario() \
        .given(
            platform := _a_platform(),
            calling(lambda: _rolled_back(platform))
        ) \
        .when(lambda: _how_it_is_arriving(platform, after_the_first_read=platform.finished)) \
        .then(the_answer_was(Arrival.STILL_ARRIVING))


@pytest.mark.integration
@pytest.mark.parametrize(("phase", "message"), [
    pytest.param("Failed", "one or more objects failed to apply", id="failed"),
    pytest.param("Error", "failed to generate the manifests", id="errored"),
    pytest.param("Failed", "Operation terminated", id="stopped")
])
def test_a_rollback_whose_sync_did_not_succeed_will_not_arrive(phase: str, message: str) -> None:
    # Every replica is still converged on the revision the rollback was to leave.
    Scenario() \
        .given(
            platform := _a_platform(),
            calling(lambda: _rolled_back(platform)),
            calling(lambda: _its_sync_ended(platform, phase, message))
        ) \
        .when(lambda: _how_it_is_arriving(platform)) \
        .then(the_answer_was(Arrival.WILL_NOT_ARRIVE))


@pytest.mark.integration
@pytest.mark.parametrize(("available", "expected"), [
    pytest.param(1, Arrival.STILL_ARRIVING, id="on-its-way"),
    pytest.param(2, Arrival.ARRIVED, id="there")
])
def test_a_sync_that_failed_before_a_scale_out_does_not_stop_it(
        available: int, expected: Arrival) -> None:
    # The failure is of a sync somebody ran earlier, and says nothing of the replicas
    # asked for since.
    Scenario() \
        .given(
            platform := _a_platform(replicas=2, status={
                "replicas": 2, "updatedReplicas": 2, "unavailableReplicas": 2 - available
            }),
            calling(lambda: _its_sync_ended(platform, "Failed",
                                            "one or more objects failed to apply"))
        ) \
        .when(lambda: _how_it_is_arriving(platform, ScaleOut(application=SOME_SERVICE))) \
        .then(the_answer_was(expected))


@pytest.mark.integration
@pytest.mark.parametrize(("available", "expected"), [
    pytest.param(1, Arrival.STILL_ARRIVING, id="on-its-way"),
    pytest.param(2, Arrival.ARRIVED, id="there")
])
def test_a_sync_under_way_beside_a_scale_out_does_not_hold_it(
        available: int, expected: Arrival) -> None:
    # A deploy whose last hook hangs keeps its sync under way for as long as it hangs,
    # and the replicas asked for since are written on the Deployment and are not its.
    Scenario() \
        .given(
            platform := _a_platform(replicas=2, status={
                "replicas": 2, "updatedReplicas": 2, "unavailableReplicas": 2 - available
            }),
            calling(lambda: _somebody_syncs(platform))
        ) \
        .when(lambda: _how_it_is_arriving(platform, ScaleOut(application=SOME_SERVICE))) \
        .then(the_answer_was(expected))


def _a_platform(*,
                replicas: int = 1,
                status: dict[str, int] | None = None) -> HeldByArgoCd:
    """One application on its second revision, every replica of it converged where
    `status` says nothing else."""
    source = Source(repo_url="https://github.com/some-owner/kuki", path=".")

    return HeldByArgoCd(
        Application(
            SOME_SERVICE,
            namespace=NAMESPACE,
            history=[
                Deployed(id=1, revision=THE_REVISION_BEFORE, source=source,
                         deployed_at=datetime(2026, 11, 25, 10, 5, tzinfo=UTC)),
                Deployed(id=2, revision=THE_REVISION_RUNNING, source=source,
                         deployed_at=datetime(2026, 11, 25, 11, 5, tzinfo=UTC))
            ],
            renderings={revision: [Container(name=SOME_SERVICE, image=f"kuki:{revision[:7]}")]
                        for revision in (THE_REVISION_BEFORE, THE_REVISION_RUNNING)},
            replicas=replicas,
            deployment_status=status
        ),
        signed_in_as=ARGUS,
        now=NOW
    )


def _rolled_back(platform: HeldByArgoCd) -> None:
    """The rollback asked for through the write tier's adapter, and accepted."""
    writes = ArgoCd(
        as_handed(ArgoCdSettings)(
            argocd_base_url=NOWHERE, argocd_actor=ARGUS, argocd_auth_token="",
            argocd_application_path=APPLICATION, argocd_resource_path=RESOURCE,
            argocd_resource_action_path=RESOURCE_ACTION, argocd_rollback_path=ROLLBACK,
            argocd_resource_tree_path=RESOURCE_TREE, argocd_manifests_path=MANIFESTS,
            scale_namespace=NAMESPACE, restart_namespace=NAMESPACE
        ),
        as_handed(DeployedServiceSettings)().of,
        transport=_asked_in_process(platform)
    )
    mark = Mark(action_id="6f1c1d2e-0000-4000-8000-0000000000a1", written_at=NOW)
    asked = OnAnApplication(application=SOME_SERVICE)

    writes.rollbacks.make(writes.rollbacks.plan(asked), mark)


def _somebody_syncs(platform: HeldByArgoCd) -> None:
    """A sync asked for and not ended, of the revision already running."""
    platform.application(SOME_SERVICE).operation = {"sync": {"revision": THE_REVISION_RUNNING}}


def _its_sync_ended(platform: HeldByArgoCd, phase: str, message: str) -> None:
    """The application's last sync run and ended in `phase`, with nothing applied. Set on
    what the platform holds, because `argocd_double` runs every sync to its success."""
    held = platform.application(SOME_SERVICE)
    asked = held.operation or {"sync": {"revision": THE_REVISION_RUNNING}}
    held.operation = None
    held.operation_state = {"operation": asked, "phase": phase, "message": message,
                            "startedAt": "2026-11-25T11:45:00Z"}


def _how_it_is_arriving(platform: HeldByArgoCd,
                        action: Action = A_ROLLBACK,
                        *,
                        after_the_first_read: Callable[[], None] = lambda: None) -> Arrival:
    """What Mitigation's wait is told of `action`, over the read tier's adapter."""
    return arrival_of(
        action,
        rollouts=_reads_of(platform, after_the_first_read=after_the_first_read).rollout_of,
        replay=Replay("some-incident", create_autospec(Recorder, instance=True))
    )()


def _reads_of(platform: HeldByArgoCd,
              *,
              after_the_first_read: Callable[[], None] = lambda: None) -> ArgoCdReads:
    return ArgoCdReads(
        as_handed(ArgoCdReadSettings)(
            argocd_base_url=NOWHERE, argocd_actor=ARGUS, argocd_read_token="",
            argocd_application_path=APPLICATION, argocd_resource_path=RESOURCE,
            argocd_resource_tree_path=RESOURCE_TREE, scale_namespace=NAMESPACE
        ),
        as_handed(DeployedServiceSettings)().of,
        transport=_asked_in_process(platform, after_the_first=after_the_first_read)
    )


def _asked_in_process(platform: HeldByArgoCd,
                      *,
                      after_the_first: Callable[[], None] = lambda: None
                      ) -> httpx2.MockTransport:
    """The double's own routes, with `after_the_first` run once the first is answered."""
    app = TestClient(serving(platform), base_url=NOWHERE)
    still_to_run = [after_the_first]

    def answered(request: httpx2.Request) -> httpx2.Response:
        answer = app.request(request.method, str(request.url), headers=dict(request.headers),
                             content=request.content)

        if still_to_run:
            still_to_run.pop()()

        return httpx2.Response(answer.status_code, content=answer.content,
                               headers=dict(answer.headers), request=request)

    return httpx2.MockTransport(answered)
