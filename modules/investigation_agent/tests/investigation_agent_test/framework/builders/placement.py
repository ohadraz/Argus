"""Where the service's replicas run, as the platform reports it.

Two pods either side of an onset, built the same way in the loop's tests and
the opening message's, so that the pod one file marks as placed at the onset is
the pod the other does.
"""

from __future__ import annotations

from datetime import timedelta

from core import parse_iso
from evidence_contract import PodPlacement

# Two pods of one service, one serving since long before the incident and one
# the platform placed thirty seconds before the first minute that departed -
# inside the minute's grace, so it counts as having started at the onset.
A_POD_SERVING_BEFORE = "kuki-5b8c6d-x2kqp"
A_POD_MOVED_AT_THE_ONSET = "kuki-5b8c6d-r7wzt"
A_NODE_OF_THE_FLEETS = "gpu-v100-0"
ANOTHER_NODE = "gpu-a100-0"
THE_FLEETS_CARD = "Tesla-V100-SXM2-16GB"
ANOTHER_CARD = "NVIDIA-A100-SXM4-40GB"


def a_pair_of_pods_either_side_of(onset: str) -> list[PodPlacement]:
    """One pod serving since long before `onset`, and one placed inside its
    minute's grace on another card."""
    began = parse_iso(onset)

    return [
        PodPlacement(
            pod=A_POD_SERVING_BEFORE,
            node=A_NODE_OF_THE_FLEETS,
            accelerator=THE_FLEETS_CARD,
            started_at=began - timedelta(hours=2)
        ),
        PodPlacement(
            pod=A_POD_MOVED_AT_THE_ONSET,
            node=ANOTHER_NODE,
            accelerator=ANOTHER_CARD,
            started_at=began - timedelta(seconds=30)
        )
    ]
