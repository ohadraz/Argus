"""The service register's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the Target
Service's register, answered by `framework/register_world.py` through its
`transport` seam, and the in-memory double (`service_register_double`). A promise one keeps
and the other does not fails here, so the double cannot drift from the port, and
the port names nothing only the register's wire could answer.

The promises and nothing beyond them. The path and address asked, an error
status, a body that is not a listing and an entry missing a field are the wire
suite's (`test_target_service.py`).
"""

from __future__ import annotations

from typing import Protocol

import httpx2
import pytest
from argus_testkit import (
    Scenario,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    the_answer_was,
)
from evidence_contract import Ownership, ServiceDependency
from service_register import ServiceRegister, ServiceRegisterUnavailable
from service_register.target_service import TargetServiceRegister, TargetServiceRegisterSettings
from service_register_double import HeldService, InMemoryRegister, RegisterState

from service_register_test.framework.register_world import (
    a_register_holding,
    a_register_nothing_reaches,
)

SOME_SERVICE = "io-shop"
SOME_OTHER_SERVICE = "io-billing"
A_SERVICE_NOBODY_REGISTERED = "io-nobody"

AN_OWNERSHIP_NOBODY_KNOWS = "shared-with-a-partner"

NO_NAME = ""
A_NAME_OF_SPACES = "   "


def _a_dependency(name: str, ownership: str = Ownership.INTERNAL) -> ServiceDependency:
    return ServiceDependency(name=name, purpose=f"what {name} is called for",
                             host=f"{name}.example", owner=f"the {name} team",
                             ownership=ownership)


SOME_DEPENDENCY = _a_dependency("io-pricing")
SOME_OTHER_DEPENDENCY = _a_dependency("io-pay", Ownership.THIRD_PARTY)
A_DEPENDENCY_NOBODY_KNOWS_THE_OWNERSHIP_OF = _a_dependency("io-partner",
                                                           AN_OWNERSHIP_NOBODY_KNOWS)

DONT_CARE_SETTINGS = as_handed(TargetServiceRegisterSettings)(
    service_registry_base_url="http://registry.invalid",
    service_registry_service_path="/registry/services/{service}"
)


def _a_register(*services: HeldService) -> RegisterState:
    return RegisterState(services=services)


def _in_memory(state: RegisterState, *, unreachable: bool = False) -> ServiceRegister:
    return InMemoryRegister(state, unreachable=unreachable)


def _target_service(state: RegisterState, *, unreachable: bool = False) -> ServiceRegister:
    return TargetServiceRegister(
        DONT_CARE_SETTINGS,
        transport=httpx2.MockTransport(
            a_register_nothing_reaches() if unreachable
            else a_register_holding(state, DONT_CARE_SETTINGS)
        )
    )


class _StandsUp(Protocol):
    def __call__(self, state: RegisterState, *, unreachable: bool = False) -> ServiceRegister:
        ...


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_target_service, id="target-service")
])


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_services_dependencies_come_back_in_the_registers_order(stand_up: _StandsUp) -> None:
    # Every field as written: what each is for, where it answers, who runs it
    # and whose it is.
    Scenario() \
        .given(some_dependencies := (SOME_OTHER_DEPENDENCY, SOME_DEPENDENCY)) \
        .given(register := stand_up(_a_register(HeldService(name=SOME_SERVICE,
                                                            dependencies=some_dependencies)))) \
        .when(lambda: register.dependencies_of(SOME_SERVICE)) \
        .then(the_answer_was(list(some_dependencies)))


@pytest.mark.unit
@EVERY_ADAPTER
def test_an_ownership_nobody_knows_comes_back_as_written(stand_up: _StandsUp) -> None:
    # Refused, one new word would stop the register being read at all; and the
    # word is what later explains why a service was out of reach. What it is
    # taken to mean is `ServiceDependency`'s own.
    Scenario() \
        .given(register := stand_up(_a_register(HeldService(
            name=SOME_SERVICE, dependencies=(A_DEPENDENCY_NOBODY_KNOWS_THE_OWNERSHIP_OF,)
        )))) \
        .when(lambda: register.dependencies_of(SOME_SERVICE)) \
        .then(the_answer_was([A_DEPENDENCY_NOBODY_KNOWS_THE_OWNERSHIP_OF]))


@pytest.mark.unit
@EVERY_ADAPTER
@pytest.mark.parametrize("another_service", [
    pytest.param(SOME_OTHER_SERVICE, id="another-name"),
    pytest.param(f"{SOME_SERVICE}?{SOME_OTHER_SERVICE}", id="a-name-holding-a-query"),
    pytest.param(f"{SOME_SERVICE}#{SOME_OTHER_SERVICE}", id="a-name-holding-a-fragment")
])
def test_each_service_is_answered_with_its_own_entry(stand_up: _StandsUp,
                                                     another_service: str) -> None:
    # The name is the model's to choose, so one that reads as part of a path is
    # still that service's name - never the service it begins with.
    Scenario() \
        .given(register := stand_up(_a_register(
            HeldService(name=SOME_SERVICE, dependencies=(SOME_DEPENDENCY,)),
            HeldService(name=another_service, dependencies=(SOME_OTHER_DEPENDENCY,))
        ))) \
        .when(lambda: register.dependencies_of(another_service)) \
        .then(the_answer_was([SOME_OTHER_DEPENDENCY]))


@pytest.mark.unit
@EVERY_ADAPTER
@pytest.mark.parametrize("a_service_with_nothing_held", [
    pytest.param(A_SERVICE_NOBODY_REGISTERED, id="no-entry"),
    pytest.param(SOME_OTHER_SERVICE, id="an-entry-listing-nothing")
])
def test_a_service_the_register_holds_no_dependencies_for_depends_on_nothing(
    stand_up: _StandsUp, a_service_with_nothing_held: str
) -> None:
    # A real answer rather than a failure: the register holds nothing, which is
    # a fact about the register - and the only empty answer there is.
    Scenario() \
        .given(register := stand_up(_a_register(
            HeldService(name=SOME_SERVICE, dependencies=(SOME_DEPENDENCY,)),
            HeldService(name=SOME_OTHER_SERVICE)
        ))) \
        .when(lambda: register.dependencies_of(a_service_with_nothing_held)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_register_nothing_reaches_is_unavailable(stand_up: _StandsUp) -> None:
    # Never an empty estate: one with nothing in it is one where every address
    # is out of reach, so an outage would quietly forbid every mitigation.
    Scenario() \
        .given(register := stand_up(_a_register(HeldService(name=SOME_SERVICE,
                                                            dependencies=(SOME_DEPENDENCY,))),
                                    unreachable=True)) \
        .when(attempting(lambda: register.dependencies_of(SOME_SERVICE))) \
        .then(an_error_was_raised(ServiceRegisterUnavailable))


@pytest.mark.unit
@EVERY_ADAPTER
def test_what_a_caller_does_to_an_answer_never_reaches_the_next(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(register := stand_up(_a_register(HeldService(name=SOME_SERVICE,
                                                            dependencies=(SOME_DEPENDENCY,))))) \
        .given(some_answer := register.dependencies_of(SOME_SERVICE)) \
        .given(calling(lambda: some_answer.append(SOME_OTHER_DEPENDENCY))) \
        .when(lambda: register.dependencies_of(SOME_SERVICE)) \
        .then(the_answer_was([SOME_DEPENDENCY]))


@pytest.mark.unit
@pytest.mark.parametrize("seed", [
    pytest.param(_a_register(HeldService(name=SOME_SERVICE), HeldService(name=SOME_SERVICE)),
                 id="a-service-held-twice"),
    pytest.param(_a_register(HeldService(name=SOME_SERVICE,
                                         dependencies=(_a_dependency(NO_NAME),))),
                 id="a-dependency-with-no-name"),
    pytest.param(_a_register(HeldService(name=SOME_SERVICE,
                                         dependencies=(_a_dependency(A_NAME_OF_SPACES),))),
                 id="a-dependency-named-in-spaces")
])
def test_the_double_refuses_a_seed_no_register_could_hold(seed: RegisterState) -> None:
    # A register is keyed by service, and nothing can be addressed to a
    # dependency with no name - the adapter refuses such an entry as no listing.
    Scenario() \
        .when(attempting(lambda: InMemoryRegister(seed))) \
        .then(an_error_was_raised(ValueError))
