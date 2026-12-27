"""What the read tier's root decides that nothing below it can: whose log it is that
one address serves, and whether several services can be told apart at all.

What the tools answer is `read_mcp_server`'s and each source's is its own. Which
services there are is the deployment's declaration, read where the process starts.
"""

from __future__ import annotations

import pytest
from apps.read_mcp import each_service_read_alone, the_one_service_declared
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from target_repository import DeclaredRepository, RepositorySettings

SOME_SERVICE = "kukibuki-service"
SOME_OTHER_SERVICE = "shuki-service"

SOME_REASON = "the kuki log is one service's"
SOME_OTHER_REASON = "the buki metrics carry no name"
A_SOURCE_THAT_TELLS_THEM_APART = None


@pytest.mark.unit
def test_the_one_service_declared_is_whose_a_source_serving_one_must_be() -> None:
    Scenario() \
        .given(settings := _declaring(SOME_SERVICE)) \
        .when(lambda: the_one_service_declared(settings)) \
        .then(the_answer_was(SOME_SERVICE))


@pytest.mark.unit
@pytest.mark.parametrize("services", [
    pytest.param((), id="none"),
    pytest.param((SOME_SERVICE, SOME_OTHER_SERVICE), id="several")
])
def test_a_declaration_of_none_or_of_several_names_no_one_service(
    services: tuple[str, ...]
) -> None:
    # With none, nobody has said whose the log is; with several, nothing says
    # which of them. Either way a name handed on would be a guess.
    Scenario() \
        .given(settings := _declaring(*services)) \
        .when(lambda: the_one_service_declared(settings)) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_several_services_read_as_one_refuse_the_start_saying_every_reason() -> None:
    # Started, an incident on one would be investigated on both, and nothing it
    # published would say so. Every reason at once, since a deployment told of one
    # and then of the next corrects its environment twice.
    where_the_services_are_declared = "TARGET_REPOSITORIES"

    Scenario() \
        .given(settings := _declaring(SOME_SERVICE, SOME_OTHER_SERVICE)) \
        .when(attempting(lambda: each_service_read_alone(
            settings, SOME_REASON, A_SOURCE_THAT_TELLS_THEM_APART, SOME_OTHER_REASON
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(where_the_services_are_declared),
            the_error_mentioned(f"[{SOME_SERVICE}], [{SOME_OTHER_SERVICE}]"),
            the_error_mentioned(SOME_REASON),
            the_error_mentioned(SOME_OTHER_REASON)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("services", "reasons"), [
    pytest.param((), (SOME_REASON,), id="no-service"),
    pytest.param((SOME_SERVICE,), (SOME_REASON, SOME_OTHER_REASON), id="one-service"),
    pytest.param((SOME_SERVICE, SOME_OTHER_SERVICE),
                 (A_SOURCE_THAT_TELLS_THEM_APART, A_SOURCE_THAT_TELLS_THEM_APART),
                 id="several-told-apart")
])
def test_a_deployment_that_mixes_no_services_starts(
    services: tuple[str, ...], reasons: tuple[str | None, ...]
) -> None:
    Scenario() \
        .given(settings := _declaring(*services)) \
        .when(attempting(lambda: each_service_read_alone(settings, *reasons))) \
        .then(the_answer_was(None))


def _declaring(*services: str) -> RepositorySettings:
    """A deployment that declares these services, each in a repository of its own."""
    return as_handed(RepositorySettings)(target_repositories=tuple(
        DeclaredRepository(service=service, repository=f"some-owner/{service}",
                           deployed_branch="main", source_paths=(),
                           test_files=("test_*.py",))
        for service in services
    ))
