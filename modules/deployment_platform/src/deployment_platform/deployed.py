"""How each service is deployed, as far as this deployment of Argus has to be told.

Declared here and not in an adapter's settings, because how much Argus may ask for is
its own bound, whichever platform is asked, and what a service is called there is asked
of every one. And apart from the repositories
(`target_repository`), because a dependency that is restarted has a deployment and no
repository Argus was given.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Protocol, Self

from core import DeclaredSettings, WrittenStr
from pydantic import BaseModel, ConfigDict, Field, model_validator

# How far one scale-out may take a deployment, and how high a pin may raise an
# autoscaler's floor, where nothing is declared: two doublings past the three replicas
# the demo's one service is deployed with. It bounds the *size* of an attempt where the
# gate's cap bounds the *number* of them, and either alone leaves the other's failure
# available: a cap of two with no ceiling permits an unbounded second attempt, and a
# ceiling with no cap permits attempts without end below it.
_THE_MOST_UNLESS_DECLARED: Final = 12


@dataclass(frozen=True)
class DeployedAs:
    """How one service is deployed."""

    # What the platform calls it, and what the Deployment that runs it is called.
    application: str
    deployment: str
    # Where that Deployment is, or `None` where the adapter's own setting says.
    namespace: str | None
    # The most replicas Argus may ask for of it: past it no scale-out goes, and no
    # floor a pin raises.
    most_replicas: int


class DeployedAsOf(Protocol):
    """How a service is deployed, by the name the service is known by.

    Never `None`: a service nobody declared is deployed as every service was before
    there was a declaration.
    """

    def __call__(self, service: str, /) -> DeployedAs: ...


def called_there(service: str, deployed_as: DeployedAsOf) -> str | None:
    """What the platform calls `service`, where that is not the service's own name - what
    a change's record says beside it - and `None` where the two are one."""
    application = deployed_as(service).application

    return application if application != service else None


class DeployedService(BaseModel):
    """One service, as this deployment of Argus writes it down: only what differs from
    a service nobody declared.

    No other key is accepted. One misspelled would be ignored, and the service taken
    for one deployed as every other is.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # The service, by the name its alerts call it.
    service: WrittenStr
    # What the platform calls it, and what its Deployment is called: the service's own
    # name, each where it is left out.
    application: WrittenStr | None = None
    deployment: WrittenStr | None = None
    # The namespace its Deployment is read, scaled and restarted in. Left out, the
    # adapter's settings say.
    namespace: WrittenStr | None = None
    # The most replicas Argus may ask for of it.
    most_replicas: int = Field(default=_THE_MOST_UNLESS_DECLARED, gt=0)

    def described(self) -> DeployedAs:
        """What this entry declares."""
        return DeployedAs(application=self.application or self.service,
                          deployment=self.deployment or self.service,
                          namespace=self.namespace,
                          most_replicas=self.most_replicas)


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

    @model_validator(mode="after")
    def _each_application_is_one_service_s(self) -> Self:
        """Refuses two services on one application, one that declares none taken at its
        own name: a change is allowed for each service and made to its application, so
        a rollback of one would be a rollback of the other that nobody asked for."""
        whose: dict[str, str] = {}

        for declared in self.deployed_services:
            application = declared.described().application
            other = whose.setdefault(application, declared.service)

            if other != declared.service:
                raise ValueError(f"[{application}] is the application of [{other}] and "
                                 f"[{declared.service}], and a rollback of one would "
                                 f"roll back the other")

        return self

    def of(self, service: str, /) -> DeployedAs:
        """How `service` is deployed - what a reader is handed as its
        `DeployedAsOf`."""
        return next((declared.described() for declared in self.deployed_services
                     if declared.service == service),
                    DeployedAs(application=service, deployment=service, namespace=None,
                               most_replicas=_THE_MOST_UNLESS_DECLARED))
