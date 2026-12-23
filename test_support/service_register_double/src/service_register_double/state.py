"""What a service register holds before anybody asks it anything.

The seed both adapters in the port's suite are built from: the double answers
from it directly, and the suite has the Target Service's world serve the same
entries. Every value is frozen and every collection a tuple, so a seed is the
same seed however many registers are built from it.
"""

from __future__ import annotations

from dataclasses import dataclass

from evidence_contract import ServiceDependency


@dataclass(frozen=True)
class HeldService:
    """One service the register holds an entry for, and what it depends on, in
    the register's own order."""

    name: str
    dependencies: tuple[ServiceDependency, ...] = ()


@dataclass(frozen=True)
class RegisterState:
    """The services the register holds an entry for. A service missing here is
    one it holds no entry for."""

    services: tuple[HeldService, ...] = ()
