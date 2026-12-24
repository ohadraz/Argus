"""Which failure a pass over every declared repository ends with.

One that cannot be caught up does not stop the others, so a pass may meet several
failures and can raise only one. Whoever repeats the pass sleeps an outage off for
as long as it lasts, and ends the process over anything else that keeps happening -
so which of them is raised decides whether a failure no wait mends is ever noticed.

What a pass leaves behind for each repository is `component/`'s, against a real
store and a real database. Here every pass fails at the first thing it asks for, its
connection, which is where a case can say how.
"""

from __future__ import annotations

import logging
from unittest.mock import Mock, create_autospec

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
)
from argus_testkit.assertions import Assertion
from argus_testkit.logs import one_record_was_logged
from code_host import CodeHostReads
from core.embedding import Embedder, Fits
from core.vector_store import VectorIndex
from postgres import connect_from_env
from repository_index.every_repository import catch_up_every
from target_repository import TargetRepository

from repository_index_test.framework.builders import a_repository, some_build_settings

SOME_REPOSITORY = a_repository(name="owner/some-service")
ANOTHER_REPOSITORY = a_repository(name="owner/another-service")


class AnOutage(Exception):
    """What a wait mends, as whoever repeats the pass counts it."""


class ARefusal(Exception):
    """What no wait mends."""


SOME_OUTAGE = "the first outage"
ANOTHER_OUTAGE = "the second outage"
SOME_REFUSAL = "the first refusal"
ANOTHER_REFUSAL = "the second refusal"


@pytest.mark.unit
@pytest.mark.parametrize(("failures", "raised", "saying"), [
    # The refusal wins on either side of an outage: an outage raised in its place
    # would be slept off on every pass, and the refusal never counted.
    pytest.param([AnOutage(SOME_OUTAGE), ARefusal(SOME_REFUSAL)], ARefusal, SOME_REFUSAL,
                 id="an-outage-then-a-refusal"),
    pytest.param([ARefusal(SOME_REFUSAL), AnOutage(SOME_OUTAGE)], ARefusal, SOME_REFUSAL,
                 id="a-refusal-then-an-outage"),
    pytest.param([ARefusal(SOME_REFUSAL), ARefusal(ANOTHER_REFUSAL)], ARefusal, SOME_REFUSAL,
                 id="refusals-alone"),
    # Still an outage to whoever repeats the pass, and slept off as one.
    pytest.param([AnOutage(SOME_OUTAGE), AnOutage(ANOTHER_OUTAGE)], AnOutage, SOME_OUTAGE,
                 id="outages-alone")
])
def test_every_repository_is_tried_and_what_no_wait_mends_is_raised_first(
    failures: list[Exception], raised: type[Exception], saying: str
) -> None:
    connections = _connections_failing_with(failures)

    Scenario() \
        .when(
            attempting(
                lambda: _a_pass_over((SOME_REPOSITORY, ANOTHER_REPOSITORY), connections)
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(raised),
                the_error_mentioned(saying),
                _a_connection_was_asked_for(connections, times=len(failures))
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("failure", "level"), [
    pytest.param(AnOutage(SOME_OUTAGE), logging.WARNING, id="an-outage-is-a-warning"),
    # Where two fail for good only the first is raised, so this is the one place the
    # other is ever said to be an error.
    pytest.param(ARefusal(SOME_REFUSAL), logging.ERROR, id="a-refusal-is-an-error")
])
def test_a_repository_that_was_not_caught_up_is_named_where_it_failed(
    failure: Exception, level: int, caplog: pytest.LogCaptureFixture
) -> None:
    # Only one failure can be raised, and it does not say whose it is.
    connections = _connections_failing_with([failure])

    Scenario() \
        .when(
            attempting(lambda: _a_pass_over((SOME_REPOSITORY,), connections))
        ) \
        .then(
            one_record_was_logged(
                caplog, "repository_index.every_repository", level,
                "repository not caught up",
                values={"repository": SOME_REPOSITORY.name,
                        "source_paths": SOME_REPOSITORY.source_paths},
                failure=type(failure)
            )
        )


def _a_pass_over(repositories: tuple[TargetRepository, ...], connections: Mock) -> None:
    catch_up_every(
        repositories,
        settings=some_build_settings(),
        stores={repository: create_autospec(VectorIndex, instance=True)
                for repository in repositories},
        connections=connections,
        code=create_autospec(CodeHostReads, instance=True),
        embed=create_autospec(Embedder, instance=True),
        fits=create_autospec(Fits, instance=True),
        out_of_reach=(AnOutage,)
    )


def _connections_failing_with(failures: list[Exception]) -> Mock:
    """A pool that fails each repository's pass in turn, the first with the first."""
    connections: Mock = create_autospec(connect_from_env, side_effect=failures)

    return connections


def _a_connection_was_asked_for(connections: Mock, times: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if connections.call_count != times:
            raise AssertionError(
                f"Expected every one of [{times}] repositories tried, and "
                f"[{connections.call_count}] were."
            )

        return True

    return assertion
