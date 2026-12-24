"""The service register's port, answered from memory.

Built from a `RegisterState`. Everything it says is what the port promises and
the port's suite pins over both adapters: a service's dependencies in the
register's order, every field as written and an ownership nobody knows kept; each
service answered with its own entry; a service it holds no entry for nothing;
each answer a list of its own; and a register nothing reaches
`ServiceRegisterUnavailable`, never an empty estate.
"""

from __future__ import annotations

from evidence_contract import ServiceDependency
from service_register import ServiceRegisterUnavailable

from service_register_double.state import RegisterState


class InMemoryRegister:
    """A service register held in memory: `ServiceRegister`.

    `unreachable` builds a register nothing reaches: every question is
    `ServiceRegisterUnavailable`.

    Refuses, as it is built, a seed no register could hold: one service held
    twice, which a register keyed by service cannot, and a dependency with no
    name or a name of spaces alone, which nothing can be addressed to.
    """

    def __init__(self, state: RegisterState, *, unreachable: bool = False) -> None:
        names = [service.name for service in state.services]

        if len(set(names)) != len(names):
            raise ValueError(f"a service is held twice among {names}")

        for service in state.services:
            for dependency in service.dependencies:
                if not dependency.name.strip():
                    raise ValueError(f"a dependency of [{service.name}] has no name")

        self._held = {service.name: service.dependencies for service in state.services}
        self._unreachable = unreachable

    def dependencies_of(self, service: str, /) -> list[ServiceDependency]:
        """What the register holds for `service`, as a list of its own."""
        if self._unreachable:
            raise ServiceRegisterUnavailable("the service register is not reachable")

        return list(self._held.get(service, ()))
