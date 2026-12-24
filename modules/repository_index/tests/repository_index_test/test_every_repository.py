"""What a pass over every declared repository does with those that failed.

One that cannot be caught up does not stop the others, so a pass may meet several
failures. It raises them together, since what they do to the pass is for whoever asked
for it to say, and names the repository of each as it happens.

What a pass leaves behind for each repository is `component/`'s, against a real
store and a real database. Here every pass fails at the first thing it asks for, its
connection, which is where a case can say how.
"""

from __future__ import annotations

import logging
from unittest.mock import Mock, create_autospec

import pytest
from argus_testkit import Scenario, attempting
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


AN_OUTAGE = AnOutage()
A_REFUSAL = ARefusal()


@pytest.mark.unit
@pytest.mark.parametrize("failures", [
    pytest.param([AN_OUTAGE, A_REFUSAL], id="an-outage-then-a-refusal"),
    pytest.param([A_REFUSAL, AN_OUTAGE], id="a-refusal-then-an-outage")
])
def test_every_repository_is_tried_and_every_failure_is_raised_together(
    failures: list[Exception]
) -> None:
    # Each repository's pass fails with one of them, so all of them raised is every
    # repository tried.
    connections = _connections_failing_with(failures)

    Scenario() \
        .when(
            attempting(
                lambda: _a_pass_over((SOME_REPOSITORY, ANOTHER_REPOSITORY), connections)
            )
        ) \
        .then(_these_were_raised_together(failures))


@pytest.mark.unit
@pytest.mark.parametrize(("failure", "level"), [
    pytest.param(AN_OUTAGE, logging.WARNING, id="an-outage-is-a-warning"),
    pytest.param(A_REFUSAL, logging.ERROR, id="a-refusal-is-an-error")
])
def test_a_repository_that_was_not_caught_up_is_named_where_it_failed(
    failure: Exception, level: int, caplog: pytest.LogCaptureFixture
) -> None:
    # What is raised does not say whose it is.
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


def _these_were_raised_together(failures: list[Exception]) -> Assertion[BaseException | None]:
    """The very failures, in the order their repositories were declared."""
    def assertion(raised: BaseException | None) -> bool:
        if not isinstance(raised, ExceptionGroup):
            raise AssertionError(f"Expected {failures} raised together, got [{raised!r}].")

        together = list(raised.exceptions)

        if together != failures:
            raise AssertionError(
                f"Expected {failures} raised together, in that order, got {together}"
            )

        return True

    return assertion
