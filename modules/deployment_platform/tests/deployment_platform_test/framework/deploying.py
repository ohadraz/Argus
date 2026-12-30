"""How the services of a case are deployed, as an adapter is told it."""

from __future__ import annotations

from typing import Any, Final

import pytest
from argus_testkit import Assertion
from deployment_platform import DeployedAs, DeployedAsOf
from mitigation_contract import Planned, PlatformUndo

# What the platform calls a service whose own name it does not use.
SOME_NAME_OF_THE_PLATFORM_S: Final = "prod-some-application"

# Both ways the platform may call a service: by another name, or by its own.
EVERY_NAME_IT_MAY_HAVE_THERE: Final = [
    pytest.param(SOME_NAME_OF_THE_PLATFORM_S, id="another-name"),
    pytest.param(None, id="its-own-name")
]

# Enough for any case that is not about how many replicas Argus may ask for.
DONT_CARE_MOST: Final = 10


def every_service_deployed(*, most_replicas: int = DONT_CARE_MOST,
                           called: str | None = None) -> DeployedAsOf:
    """Every service deployed under its own name, unless a case says the platform has it
    `called` something else, and Argus asking for no more than `most_replicas` of it."""
    return lambda service: DeployedAs(application=called or service, deployment=service,
                                      namespace=None, most_replicas=most_replicas)


def called_something_else(plan: Planned[Any]) -> Planned[Any]:
    """`plan`, of a service the platform calls `SOME_NAME_OF_THE_PLATFORM_S`."""
    return plan.model_copy(update={"descriptor": plan.descriptor.model_copy(
        update={"deployed_as": SOME_NAME_OF_THE_PLATFORM_S}
    )})


def its_record_says_it_is_called(name: str | None) -> Assertion[Planned[Any]]:
    """That the plan's record says the platform calls the service `name` - `None` where it
    is to say nothing of it."""
    def assertion(plan: Planned[PlatformUndo]) -> bool:
        if plan.descriptor.deployed_as != name:
            raise AssertionError(
                f"Expected the plan to record the service as called [{name}] on the "
                f"platform, and it records [{plan.descriptor.deployed_as}]."
            )

        return True

    return assertion
