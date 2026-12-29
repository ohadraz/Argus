"""How each service is deployed, looked at beside the repositories declared, where a
process starts."""

from __future__ import annotations

import logging

from deployment_platform import DeployedServiceSettings
from target_repository import DECLARED_IN, RepositorySettings

logger = logging.getLogger(__name__)


def the_undeclared_named(deployed: DeployedServiceSettings,
                         *,
                         beside: RepositorySettings) -> DeployedServiceSettings:
    """`deployed` as it was handed over, once one warning has named every service in it
    that `beside` declares no repository for. Nothing is logged where there is none.

    Never refused. A dependency that Argus only restarts has a deployment and no
    repository, and is written down rightly. So is a misspelled name, as far as either
    setting can tell, and what was declared for that service holds for none: whoever
    reads the warning is the one who can say which it is.

    Handed back, so that a root has these settings from here and none leaves this out.
    """
    declared = {entry.service for entry in beside.target_repositories}
    undeclared = [entry.service for entry in deployed.deployed_services
                  if entry.service not in declared]

    if undeclared:
        logger.warning("services deployed with no repository declared",
                       extra={"services": undeclared, "not_in": DECLARED_IN})

    return deployed
