"""One change of every kind that leaves something to put back, and the moment each
is planned at.

Shared by the two suites that ask for them: the client's own, over a session standing
in for the tier, and the one that asks the real tier.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Final

from mitigation_contract import (
    AcceleratorPinUndo,
    AutoscalerUndo,
    DeploymentRef,
    DeploymentRollbackUndo,
    FlagUndo,
    OnAFlag,
    OnAService,
    OnAServicesCard,
    ReplicaUndo,
)

SOME_SERVICE: Final = "io-shop"
SOME_CARD: Final = "Tesla-V100-SXM2-16GB"
SOME_FLAG: Final = "monthly-spend-feature"
WHOSE_FLAG_IT_IS: Final = "monthly-spend"

# When the deployment platform and the flag provider say each was read, for a plan.
THE_PLATFORM_S_TIME: Final = datetime(2026, 8, 20, 12, 5, tzinfo=UTC)
THE_PROVIDER_S_TIME: Final = datetime(2026, 8, 20, 11, 30, tzinfo=UTC)

# What a change to the platform is asked for with: the service, and for a
# pin to a card the card beside it.
THE_SERVICE: Final = OnAService(service=SOME_SERVICE)
THE_SERVICE_ON_SOME_CARD: Final = OnAServicesCard(service=SOME_SERVICE, accelerator=SOME_CARD)
# What a flag is planned off with, and the change that leaves behind.
THE_FLAG_OFF: Final = OnAFlag(flag=SOME_FLAG, service=WHOSE_FLAG_IT_IS, enabled=False)
THE_FLAG_CHANGE_PLANNED: Final = FlagUndo(flag=SOME_FLAG, service=WHOSE_FLAG_IT_IS,
                                          was_enabled=True)

# No two figures alike, so one read as another shows.
THE_COUNT_RUNNING: Final = 3
THE_AUTOSCALER_FLOOR: Final = 2
THE_AUTOSCALER_CEILING: Final = 8

THE_ROLLBACK_PLANNED: Final = DeploymentRollbackUndo(
    service=SOME_SERVICE,
    was_on=DeploymentRef(id="2", revision="0d8e826225f0de73958a8a8dd3d867b2ae249e72"),
    rolled_back_to=DeploymentRef(id="1", revision="544cef36a8eaf45c5b030c3d5c21473d8176cef3"),
    was_reconciling_itself=True,
    deployed_as=None
)
THE_SCALE_OUT_PLANNED: Final = ReplicaUndo(
    service=SOME_SERVICE,
    was_replicas=THE_COUNT_RUNNING,
    replicas_asked_for=2 * THE_COUNT_RUNNING,
    was_reconciling_itself=True,
    deployed_as=None
)
THE_AUTOSCALER_PIN_PLANNED: Final = AutoscalerUndo(
    service=SOME_SERVICE,
    was_min_replicas=THE_AUTOSCALER_FLOOR,
    min_replicas_asked_for=THE_AUTOSCALER_CEILING,
    was_reconciling_itself=True,
    deployed_as=None
)
# From a Deployment held to no card, which crosses the wire as a null.
THE_ACCELERATOR_PIN_PLANNED: Final = AcceleratorPinUndo(
    service=SOME_SERVICE,
    was_pinned_to=None,
    pinned_to=SOME_CARD,
    was_reconciling_itself=True,
    deployed_as=None
)
