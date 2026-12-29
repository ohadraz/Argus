"""The deployment platform's write port, answered by an Argo CD server.

Each intent the port asks for is a member, and each member is the choreography in
the module named for it - `rolling_back`, `scaling`, `pinning` and `accelerators` -
run against `ArgoCdClient`, the one server this adapter writes through. Nothing
here decides anything: which asks an intent takes, and in what order, is its
module's, and how each ask is put on the wire is the client's.
"""

from __future__ import annotations

import httpx2
from evidence_contract import PodPlacement, RolloutProgress
from mitigation_contract import (
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    AutoscalerUndo,
    AutoscalingRestored,
    CapacityRestored,
    DeploymentRestored,
    DeploymentRollbackUndo,
    OnAnApplication,
    OnAnApplicationsCard,
    ReplicaUndo,
)

from deployment_platform.argocd.accelerators import AcceleratorPinsOnArgoCd
from deployment_platform.argocd.client import ArgoCdClient, ArgoCdSettings
from deployment_platform.argocd.pinning import AutoscalerPinsOnArgoCd
from deployment_platform.argocd.rolling_back import RollbacksOnArgoCd
from deployment_platform.argocd.scaling import ScaleOutsOnArgoCd
from deployment_platform.deployed import DeployedAsOf
from deployment_platform.port import (
    ComparedRollout,
    DeploymentRecord,
    ToldByItsMark,
    ToldByTheAccount,
)


class ArgoCd:
    """Both deployment-platform ports, answered by one Argo CD server under the
    write tier's credential - its reads included, made while it writes.

    Built by the write tier's root alone; the read tier's is `ArgoCdReads`. It
    holds the account the server records Argus's own changes under
    (`argocd_actor`), since whose a rollback is the server says by who made each
    history entry, and nothing in a call names it. `deployed_as` says how each
    service is deployed: what the server calls it, and how much Argus may ask for
    of it. `transport` is where a test puts the server; left out, requests go over
    the network.

    Its four intents are annotated with the port's own types: left to be
    inferred, each would be the adapter's class, which a type checker refuses
    where the port is asked for.
    """

    rollbacks: ToldByTheAccount[OnAnApplication, DeploymentRollbackUndo, DeploymentRestored]
    scale_outs: ToldByItsMark[OnAnApplication, ReplicaUndo, CapacityRestored]
    autoscaler_pins: ToldByItsMark[OnAnApplication, AutoscalerUndo, AutoscalingRestored]
    accelerator_pins: ToldByItsMark[OnAnApplicationsCard, AcceleratorPinUndo,
                                    AcceleratorPinRestored]

    def __init__(self,
                 settings: ArgoCdSettings,
                 deployed_as: DeployedAsOf,
                 transport: httpx2.BaseTransport | None = None) -> None:
        self._server = ArgoCdClient(settings, deployed_as, transport)
        self.rollbacks = RollbacksOnArgoCd(self._server, settings.argocd_actor)
        self.scale_outs = ScaleOutsOnArgoCd(self._server, deployed_as)
        self.autoscaler_pins = AutoscalerPinsOnArgoCd(self._server, deployed_as)
        self.accelerator_pins = AcceleratorPinsOnArgoCd(self._server)

    def deployments_of(self, application: str, /) -> list[DeploymentRecord]:
        return self._server.deployments_of(application)

    def rollout_of(self, application: str, /) -> RolloutProgress:
        return self._server.rollout_of(application)

    def compared_rollout_of(self, application: str, /) -> ComparedRollout:
        return self._server.compared_rollout_of(application)

    def placements_of(self, application: str, /) -> list[PodPlacement]:
        return self._server.placements_of(application)

    def restart(self, service: str, /) -> None:
        self._server.restart(service)

    def newest_pod_started_at(self, service: str, /) -> float | None:
        return self._server.newest_pod_started_at(service)
