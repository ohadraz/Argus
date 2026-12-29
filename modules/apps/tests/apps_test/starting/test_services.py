"""Several services that a source reads as one refuse a process its start, whichever
process holds the source - and so does one that a source was never told of.

What each source says of itself is its own settings' to answer, and tested there; which
sources a process asks is its root's.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from apps.starting.services import WhyNot, each_service_read_alone, no_service_left_out
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)

from apps_test.framework.repositories import SOME_OTHER_SERVICE, SOME_SERVICE, declaring

SOME_REASON = "the kuki log is one service's"
SOME_OTHER_REASON = "the buki metrics carry no name"


def _for(reason: str | None) -> WhyNot:
    """A source that says `reason` of any services, or nothing against them - here
    rather than among the helpers below, since the cases' parameters are built from it."""
    return lambda services: reason


A_SOURCE_THAT_TELLS_THEM_APART = _for(None)


@pytest.mark.unit
def test_several_services_read_as_one_refuse_the_start_saying_every_reason() -> None:
    # Started, an incident on one would be investigated on both, and nothing it
    # published would say so. Every reason at once, since a deployment told of one
    # and then of the next corrects its environment twice.
    where_the_services_are_declared = "TARGET_REPOSITORIES"

    Scenario() \
        .given(settings := declaring(SOME_SERVICE, SOME_OTHER_SERVICE)) \
        .when(attempting(lambda: each_service_read_alone(
            settings, _for(SOME_REASON), A_SOURCE_THAT_TELLS_THEM_APART, _for(SOME_OTHER_REASON)
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(where_the_services_are_declared),
            the_error_mentioned(f"[{SOME_SERVICE}], [{SOME_OTHER_SERVICE}]"),
            the_error_mentioned(SOME_REASON),
            the_error_mentioned(SOME_OTHER_REASON)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("services", "sources"), [
    pytest.param((), (_for(SOME_REASON),), id="no-service"),
    pytest.param((SOME_SERVICE,), (_for(SOME_REASON), _for(SOME_OTHER_REASON)),
                 id="one-service"),
    pytest.param((SOME_SERVICE, SOME_OTHER_SERVICE),
                 (A_SOURCE_THAT_TELLS_THEM_APART, A_SOURCE_THAT_TELLS_THEM_APART),
                 id="several-told-apart")
])
def test_a_deployment_that_mixes_no_services_starts(
    services: tuple[str, ...], sources: tuple[WhyNot, ...]
) -> None:
    Scenario() \
        .given(settings := declaring(*services)) \
        .when(attempting(lambda: each_service_read_alone(settings, *sources))) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize("services", [
    pytest.param((SOME_SERVICE,), id="the-only-service"),
    pytest.param((SOME_SERVICE, SOME_OTHER_SERVICE), id="one-of-several")
])
def test_a_service_a_source_was_not_told_of_refuses_the_start_however_many_there_are(
    services: tuple[str, ...]
) -> None:
    # One alone is mixed with nothing, and is refused all the same: every question about
    # it would be, by a source whose list names other services.
    Scenario() \
        .given(settings := declaring(*services)) \
        .when(attempting(lambda: no_service_left_out(
            settings, _leaving_out(SOME_SERVICE), _for(None), _leaving_out(SOME_SERVICE)
        ))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("TARGET_REPOSITORIES"),
            the_error_mentioned(f"nothing for [{SOME_SERVICE}]; nothing for [{SOME_SERVICE}]")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("services", [
    pytest.param((), id="no-service"),
    pytest.param((SOME_OTHER_SERVICE,), id="one-it-was-told-of")
])
def test_a_deployment_whose_every_service_its_sources_were_told_of_starts(
    services: tuple[str, ...]
) -> None:
    Scenario() \
        .given(settings := declaring(*services)) \
        .when(attempting(lambda: no_service_left_out(settings, _leaving_out(SOME_SERVICE)))) \
        .then(the_answer_was(None))


def _leaving_out(service: str) -> WhyNot:
    """A source told of every service but `service`."""
    def why(services: Sequence[str]) -> str | None:
        return f"nothing for [{service}]" if service in services else None

    return why
