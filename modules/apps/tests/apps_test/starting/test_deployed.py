"""The services a deployment says how it deploys and declares no repository for are
named once as a process starts, and never refused.
"""

from __future__ import annotations

import logging

import pytest
from apps.starting.deployed import the_undeclared_named
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    as_handed,
    one_record_was_logged,
    the_answer_was,
)
from deployment_platform import DeployedService, DeployedServiceSettings
from target_repository import DeclaredRepository, RepositorySettings


@pytest.mark.unit
def test_every_service_deployed_with_no_repository_is_named_in_one_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Handed on all the same: a dependency Argus only restarts has no repository, and
    # a process that refused to start on one could restart nothing.
    a_service, a_dependency, a_misspelled_one = "kuki-service", "shuki-cache", "kuki-servise"

    Scenario() \
        .given(
            deployed := _deploying(a_dependency, a_service, a_misspelled_one),
            beside := _declaring(a_service)
        ) \
        .when(lambda: the_undeclared_named(deployed, beside=beside)) \
        .then(all_of(
            the_answer_was(deployed),
            one_record_was_logged(caplog, "apps.starting.deployed", logging.WARNING,
                                  "services deployed with no repository declared",
                                  values={"services": [a_dependency, a_misspelled_one],
                                          "not_in": "TARGET_REPOSITORIES"})
        ))


@pytest.mark.unit
@pytest.mark.parametrize("deployed", [
    pytest.param(("kuki-service",), id="each-declared"),
    pytest.param((), id="none-deployed-another-way")
])
def test_nothing_is_said_where_every_service_deployed_has_a_repository(
    deployed: tuple[str, ...], caplog: pytest.LogCaptureFixture
) -> None:
    # A service declared and not deployed another way is the usual case, and is no
    # mistake.
    Scenario() \
        .given(
            settings := _deploying(*deployed),
            beside := _declaring("kuki-service", "buki-service")
        ) \
        .when(lambda: the_undeclared_named(settings, beside=beside)) \
        .then(all_of(
            the_answer_was(settings),
            _nothing_was_logged(caplog)
        ))


def _deploying(*services: str) -> DeployedServiceSettings:
    """A deployment that says how it deploys each of these."""
    return as_handed(DeployedServiceSettings)(deployed_services=tuple(
        DeployedService(service=service) for service in services
    ))


def _declaring(*services: str) -> RepositorySettings:
    """A deployment that declares a repository for each of these."""
    return as_handed(RepositorySettings)(target_repositories=tuple(
        DeclaredRepository(service=service, repository=f"some-owner/{service}",
                           deployed_branch="main", source_paths=(),
                           test_files=("test_*.py",))
        for service in services
    ))


def _nothing_was_logged(caplog: pytest.LogCaptureFixture) -> Assertion[DeployedServiceSettings]:
    def assertion(dont_care_answer: DeployedServiceSettings) -> bool:
        said = [record.getMessage() for record in caplog.records]

        if said:
            raise AssertionError(f"Expected nothing to be logged, and {said} was.")

        return True

    return assertion
