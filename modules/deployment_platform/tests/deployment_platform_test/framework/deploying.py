"""How the services of a case are deployed, as an adapter is told it."""

from __future__ import annotations

from deployment_platform import DeployedAs, DeployedAsOf


def every_service_deployed(*, most_replicas: int) -> DeployedAsOf:
    """Every service deployed under its own name, and Argus asking for no more than
    `most_replicas` of it."""
    return lambda service: DeployedAs(application=service, deployment=service, namespace=None,
                                      most_replicas=most_replicas)
