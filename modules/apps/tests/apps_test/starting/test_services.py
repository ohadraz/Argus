"""Several services that a source reads as one refuse a process its start, whichever
process holds the source.

What each source says of itself is its own settings' to answer, and tested there; which
sources a process asks is its root's.
"""

from __future__ import annotations

import pytest
from apps.starting.services import each_service_read_alone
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
A_SOURCE_THAT_TELLS_THEM_APART = None


@pytest.mark.unit
def test_several_services_read_as_one_refuse_the_start_saying_every_reason() -> None:
    # Started, an incident on one would be investigated on both, and nothing it
    # published would say so. Every reason at once, since a deployment told of one
    # and then of the next corrects its environment twice.
    where_the_services_are_declared = "TARGET_REPOSITORIES"

    Scenario() \
        .given(settings := declaring(SOME_SERVICE, SOME_OTHER_SERVICE)) \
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
        .given(settings := declaring(*services)) \
        .when(attempting(lambda: each_service_read_alone(settings, *reasons))) \
        .then(the_answer_was(None))
