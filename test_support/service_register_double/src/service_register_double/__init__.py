"""The service register, held in memory: a double of the port, for suites.

A second adapter of `service_register.ServiceRegister`, and never one a process
runs: a dependency read from memory would have Argus weigh a mitigation against
an estate nobody registered, so it lives where nothing that ships can install
it. It is held to the port by the port's own suite, which runs it beside the
Target Service's adapter over one seed and asks both the same questions.

`RegisterState` is the seed - each service the register holds, as a
`HeldService` with what it depends on in the register's order - and
`InMemoryRegister` answers the port from it.
"""

from __future__ import annotations

from service_register_double.in_memory import InMemoryRegister
from service_register_double.state import HeldService, RegisterState

__all__ = [
    "HeldService",
    "InMemoryRegister",
    "RegisterState"
]
