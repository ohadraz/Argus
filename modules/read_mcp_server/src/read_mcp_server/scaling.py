"""What scales a service: the count it asks for, and the most its autoscaler may.

Read for a caller about to ask for more of it. An autoscaler at its ceiling writes its own
count over any larger one, so a scale-out there is taken back before it helps.

Nothing here judges: whether a service at its ceiling is scaled out is the caller's to
decide.
"""

from __future__ import annotations

from deployment_platform import DeploymentPlatformError, DeploymentPlatformReads
from evidence_contract import ServiceScaling


class ScalingUnreadable(Exception):
    """The platform would not say what scales the service.

    Raised rather than answered as no autoscaler: that says a service may be made larger
    and will stay so.
    """


def what_scales_the_service(service: str, *, platform: DeploymentPlatformReads
                            ) -> ServiceScaling:
    """How many replicas `service` asks for and its autoscaler's ceiling, or a refusal
    whichever way the platform failed."""
    try:
        return platform.scaling_of(service)
    except DeploymentPlatformError as error:
        raise ScalingUnreadable(
            f"could not read what scales [{service}]: {error}"
        ) from error
