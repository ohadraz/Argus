"""What a log line of this adapter's names a change's service by."""

from __future__ import annotations

from core.stored import known
from mitigation_contract import PlatformUndo


def whose_it_is(record: PlatformUndo) -> dict[str, str]:
    """The fields a line about `record` names its service by: `service`, and beside it
    `application`, what Argo CD calls it, where that is recorded as another name."""
    called_there = known(record.deployed_as)

    if called_there is None:
        return {"service": record.service}

    return {"service": record.service, "application": called_there}
