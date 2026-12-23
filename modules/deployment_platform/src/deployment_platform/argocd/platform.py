"""The deployment platform's write port, answered by an Argo CD server.

Each intent the port asks for is the choreography in the module named for it -
`rolling_back`, `scaling`, `pinning` and `accelerators` - run against
`ArgoCdClient`, the one server this adapter writes through. Nothing here decides
anything: which asks an intent takes, and in what order, is its module's, and how
each ask is put on the wire is the client's.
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
    ChangeFound,
    DeploymentRestored,
    DeploymentRollbackUndo,
    Made,
    NotMade,
    Planned,
    ReplicaUndo,
)

from deployment_platform.argocd import accelerators, pinning, rolling_back, scaling
from deployment_platform.argocd.client import ArgoCdClient, ArgoCdSettings
from deployment_platform.port import DeploymentRecord, Mark


class ArgoCd:
    """Both deployment-platform ports, answered by one Argo CD server under the
    write tier's credential - its reads included, made while it writes.

    Built by the write tier's root alone; the read tier's is `ArgoCdReads`. It
    holds the account the server records Argus's own changes under
    (`argocd_actor`), since whose a rollback is the server says by who made each
    history entry, and nothing in a call names it. `transport` is where a test
    puts the server; left out, requests go over the network.
    """

    def __init__(self,
                 settings: ArgoCdSettings,
                 transport: httpx2.BaseTransport | None = None) -> None:
        self._server = ArgoCdClient(settings, transport)
        self._argus_account = settings.argocd_actor

    def deployments_of(self, application: str, /) -> list[DeploymentRecord]:
        return self._server.deployments_of(application)

    def rollout_of(self, application: str, /) -> RolloutProgress:
        return self._server.rollout_of(application)

    def placements_of(self, application: str, /) -> list[PodPlacement]:
        return self._server.placements_of(application)

    def restart(self, service: str, /) -> None:
        self._server.restart(service)

    def newest_pod_started_at(self, service: str, /) -> float | None:
        return self._server.newest_pod_started_at(service)

    def plan_rollback(self, application: str, /) -> Planned[DeploymentRollbackUndo]:
        return rolling_back.plan_rollback(application, self._server)

    def roll_back_deployment(self,
                             planned: Planned[DeploymentRollbackUndo],
                             mark: Mark,
                             /) -> DeploymentRollbackUndo:
        return rolling_back.roll_back_deployment(planned, self._server, mark,
                                                 self._argus_account)

    def restore_deployment(self,
                           descriptor: DeploymentRollbackUndo,
                           mark: Mark,
                           /) -> DeploymentRestored:
        return rolling_back.restore_deployment(descriptor, self._server, mark,
                                               self._argus_account)

    def whether_rollback_was_made(self,
                                  planned: Planned[DeploymentRollbackUndo],
                                  action_id: str,
                                  /) -> (Made[DeploymentRollbackUndo]
                                         | NotMade[DeploymentRollbackUndo]):
        return rolling_back.whether_it_was_made(planned, self._server, action_id,
                                                self._argus_account)

    def rollback_still_argus_s(self, descriptor: DeploymentRollbackUndo, /) -> ChangeFound:
        return rolling_back.still_argus_s(descriptor, self._server, self._argus_account)

    def plan_scale_out(self, application: str, /) -> Planned[ReplicaUndo]:
        return scaling.plan_scale_out(application, self._server)

    def scale_out(self, planned: Planned[ReplicaUndo], mark: Mark, /) -> ReplicaUndo:
        return scaling.scale_out(planned, self._server, mark)

    def restore_replica_count(self, descriptor: ReplicaUndo, mark: Mark, /) -> CapacityRestored:
        return scaling.restore_replica_count(descriptor, self._server, mark)

    def whether_scale_out_was_made(self,
                                   planned: Planned[ReplicaUndo],
                                   action_id: str,
                                   /) -> Made[ReplicaUndo] | NotMade[ReplicaUndo]:
        return scaling.whether_it_was_made(planned, self._server, action_id)

    def scale_out_still_argus_s(self, descriptor: ReplicaUndo, action_id: str, /) -> ChangeFound:
        return scaling.still_argus_s(descriptor, self._server, action_id)

    def plan_autoscaler_pin(self, application: str, /) -> Planned[AutoscalerUndo]:
        return pinning.plan_autoscaler_pin(application, self._server)

    def pin_autoscaler(self, planned: Planned[AutoscalerUndo], mark: Mark, /) -> AutoscalerUndo:
        return pinning.pin_autoscaler(planned, self._server, mark)

    def restore_autoscaler_floor(self,
                                 descriptor: AutoscalerUndo,
                                 mark: Mark,
                                 /) -> AutoscalingRestored:
        return pinning.restore_autoscaler_floor(descriptor, self._server, mark)

    def whether_autoscaler_pin_was_made(self,
                                        planned: Planned[AutoscalerUndo],
                                        action_id: str,
                                        /) -> Made[AutoscalerUndo] | NotMade[AutoscalerUndo]:
        return pinning.whether_it_was_made(planned, self._server, action_id)

    def autoscaler_pin_still_argus_s(self,
                                     descriptor: AutoscalerUndo,
                                     action_id: str,
                                     /) -> ChangeFound:
        return pinning.still_argus_s(descriptor, self._server, action_id)

    def plan_accelerator_pin(self,
                             application: str,
                             accelerator: str,
                             /) -> Planned[AcceleratorPinUndo]:
        return accelerators.plan_accelerator_pin(application, accelerator, self._server)

    def pin_to_accelerator(self,
                           planned: Planned[AcceleratorPinUndo],
                           mark: Mark,
                           /) -> AcceleratorPinUndo:
        return accelerators.pin_to_accelerator(planned, self._server, mark)

    def restore_accelerator_pin(self,
                                descriptor: AcceleratorPinUndo,
                                mark: Mark,
                                /) -> AcceleratorPinRestored:
        return accelerators.restore_accelerator_pin(descriptor, self._server, mark)

    def whether_accelerator_pin_was_made(self,
                                         planned: Planned[AcceleratorPinUndo],
                                         action_id: str,
                                         /) -> (Made[AcceleratorPinUndo]
                                                | NotMade[AcceleratorPinUndo]):
        return accelerators.whether_it_was_made(planned, self._server, action_id)

    def accelerator_pin_still_argus_s(self,
                                      descriptor: AcceleratorPinUndo,
                                      action_id: str,
                                      /) -> ChangeFound:
        return accelerators.still_argus_s(descriptor, self._server, action_id)
