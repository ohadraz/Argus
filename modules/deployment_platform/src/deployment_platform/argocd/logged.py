"""What a log line of this adapter's names a change's service by."""

from __future__ import annotations

from mitigation_contract import PlatformUndo


def whose_it_is(record: PlatformUndo) -> dict[str, str]:
    """The fields a line about `record` names its service by: `service`, and beside it
    `application`, what Argo CD calls it, where that is another name."""
    if record.deployed_as is None:
        return {"service": record.service}

    return {"service": record.service, "application": record.deployed_as}
