"""How each service is deployed, as far as this deployment of Argus has to be told.

Declared here and not in an adapter's settings, because how much Argus may ask for is
its own bound, whichever platform is asked. And apart from the repositories
(`target_repository`), because a dependency that is restarted has a deployment and no
repository Argus was given.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Final, Protocol, Self

from core import DeclaredSettings
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

# How far one scale-out may take a deployment, and how high a pin may raise an
# autoscaler's floor, where nothing is declared: two doublings past the three replicas
# the demo's one service is deployed with. It bounds the *size* of an attempt where the
# gate's cap bounds the *number* of them, and either alone leaves the other's failure
# available: a cap of two with no ceiling permits an unbounded second attempt, and a
# ceiling with no cap permits attempts without end below it.
_THE_MOST_UNLESS_DECLARED: Final = 12

# A name somebody has to have written: never blank, and with no space at either
# end, which would make it another name.
_Name = Annotated[str, StringConstraints(min_length=1, pattern=r"^\S(.*\S)?$")]


@dataclass(frozen=True)
class DeployedAs:
    """How one service is deployed."""

    # The most replicas Argus may ask for of it: past it no scale-out goes, and no
    # floor a pin raises.
    most_replicas: int


class DeployedAsOf(Protocol):
    """How a service is deployed, by the name the service is known by.

    Never `None`: a service nobody declared is deployed as every service was before
    there was a declaration.
    """

    def __call__(self, service: str, /) -> DeployedAs: ...


class DeployedService(BaseModel):
    """One service, as this deployment of Argus writes it down: only what differs from
    a service nobody declared.

    No other key is accepted. One misspelled would be ignored, and the service taken
    for one deployed as every other is.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # The service, by the name its alerts call it.
    service: _Name
    # The most replicas Argus may ask for of it.
    most_replicas: int = Field(default=_THE_MOST_UNLESS_DECLARED, gt=0)

    def described(self) -> DeployedAs:
        """What this entry declares."""
        return DeployedAs(most_replicas=self.most_replicas)


class DeployedServiceSettings(DeclaredSettings):
    """How each service is deployed, one entry for each that says anything of it.

    Its reader is handed `of` by its process's root.
    """

    # As a JSON list. Not required, unlike the repositories: a service with no entry is
    # deployed as one with an entry that says nothing.
    deployed_services: tuple[DeployedService, ...] = ()

    @model_validator(mode="after")
    def _each_service_is_declared_once(self) -> Self:
        """Refuses a service declared twice: which of the two holds is nobody's to
        guess."""
        seen: set[str] = set()

        for declared in self.deployed_services:
            if declared.service in seen:
                raise ValueError(f"[{declared.service}] is declared twice, and a service is "
                                 f"deployed as one application")

            seen.add(declared.service)

        return self

    def of(self, service: str, /) -> DeployedAs:
        """How `service` is deployed - what a reader is handed as its
        `DeployedAsOf`."""
        return next((declared.described() for declared in self.deployed_services
                     if declared.service == service),
                    DeployedAs(most_replicas=_THE_MOST_UNLESS_DECLARED))
