"""A change asked for by a claim that holds its run no longer, refused as deployed.

A worker paused past its lease wakes holding a claim the run has moved past, and
its next change to the world would be a second walk acting on an incident
somebody else is walking. So would the next change of a walk whose worker gave its
run back, told to stop. The write tier refuses both - the server as `main`
starts it, asking the run's own row in a real database - and the walk is told so
in the one way it stops on.

Every part of that is pinned somewhere smaller: the hold against a real row in
the runs repository's suite, the refusal over a stand-in hold in the server's,
the fence crossing the wire in the transport's. What only this case can say is
that they are wired together: that the server actually started reads the run.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from unittest.mock import create_autospec

import httpx2
import pytest
from argus_testkit import Assertion, Scenario, all_of, an_error_was_raised, attempting
from core import Fence, Holding, RunLost, utc_now
from core.models import Alert
from core.replay import Receipts
from incident_record.repository import incidents, runs
from mcp_transport import WriteMcpEndpoint
from mitigation_contract import FLAG_CHANGES, FlagUndo, Planned
from postgres import connect_from_env
from write_mcp_client import WriteMcpWait, WriteTier, write_mcp

# The first claim's lease is over before it begins, which is what lets the
# second claim take the run back; the second's outlasts the test.
A_LEASE_ALREADY_OVER: Final = timedelta(seconds=-1)
A_GENEROUS_LEASE: Final = timedelta(minutes=5)

SOME_SERVICE: Final = "io-shop"
# What the call would be logged under, had it been answered.
DONT_CARE_INCIDENT_ID: Final = "3cd00c42-6c21-4209-9d22-8f2f89455386"
SOME_BRANCH: Final = "argus/fix-for-a-lost-run"
# The commit the branch would be cut from. Never read: the change is refused
# before anything reaches the code host.
DONT_CARE_BASE_COMMIT: Final = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
# A flag's change, never compared with anything for the same reason.
DONT_CARE_FLAG_CHANGE: Final = Planned(
    descriptor=FlagUndo(flag="dont-care-flag", was_enabled=True),
    since=datetime(2026, 1, 1, tzinfo=UTC)
)


@pytest.mark.component
def test_a_change_for_a_claim_the_run_moved_past_is_refused_as_a_lost_run(
    github_double: httpx2.Client
) -> None:
    holding = Holding()

    with write_mcp(WriteMcpEndpoint(),
                   answered_within=WriteMcpWait().write_mcp_answered_within_seconds,
                   holding=holding,
                   receipts=create_autospec(Receipts, instance=True)) as write:
        Scenario() \
            .given(
                stale := _a_claim_the_run_was_taken_back_from()
            ) \
            .when(attempting(
                lambda: _changing_the_world_holding(holding, stale, _a_branch_written, write),
                even=RunLost
            )) \
            .then(all_of(
                an_error_was_raised(RunLost),
                _no_branch_was_written(github_double, SOME_BRANCH)
            ))


@pytest.mark.component
@pytest.mark.parametrize("change", [
    pytest.param(lambda write: write.make(FLAG_CHANGES, DONT_CARE_FLAG_CHANGE),
                 id="set_feature_flag"),
    pytest.param(lambda write: write.restart_service(SOME_SERVICE), id="restart_service"),
    pytest.param(lambda write: write.discard_cache_entries(SOME_SERVICE, ["dont-care"]),
                 id="discard_cache_entries"),
    pytest.param(lambda write: _a_branch_written(write), id="commit_to_new_branch"),
    pytest.param(lambda write: write.open_pull_request(
        SOME_BRANCH, "main", "dont care", "dont care", service=SOME_SERVICE
    ), id="open_pull_request")
])
def test_a_change_asked_for_once_its_run_was_given_back_is_refused_as_a_lost_run(
    change: Callable[[WriteTier], object], github_double: httpx2.Client
) -> None:
    # A worker told to stop gives its run back while its walk still goes on, for the
    # moment the process takes to end. The next worker resumes the step that walk is
    # in, so a change it asked for now would be made twice. No later claim is there to
    # tell the run by: it is refused for being walked by nobody.
    holding = Holding()

    with write_mcp(WriteMcpEndpoint(),
                   answered_within=WriteMcpWait().write_mcp_answered_within_seconds,
                   holding=holding,
                   receipts=create_autospec(Receipts, instance=True)) as write:
        Scenario() \
            .given(
                given_back := _a_claim_whose_run_was_given_back()
            ) \
            .when(attempting(
                lambda: _changing_the_world_holding(holding, given_back, change, write),
                even=RunLost
            )) \
            .then(all_of(
                an_error_was_raised(RunLost),
                _no_branch_was_written(github_double, SOME_BRANCH)
            ))


def _a_claim_the_run_was_taken_back_from() -> Fence:
    """The claim a paused worker still holds, after the run was claimed again."""
    with connect_from_env() as conn:
        incident_id = incidents.create(
            conn, Alert(service=SOME_SERVICE, alert_name="HighErrorRate"), at=utc_now()
        )
        runs.enqueue(conn, incident_id)
        paused = runs.claim(conn, "worker-that-was-paused", A_LEASE_ALREADY_OVER)
        came_after = runs.claim(conn, "worker-that-came-after", A_GENEROUS_LEASE)
        assert paused is not None and came_after is not None

    return Fence(run_id=paused.id, epoch=paused.epoch)


def _a_claim_whose_run_was_given_back() -> Fence:
    """The claim a worker told to stop held, its run back in line and claimed by nobody
    since."""
    with connect_from_env() as conn:
        incident_id = incidents.create(
            conn, Alert(service=SOME_SERVICE, alert_name="HighErrorRate"), at=utc_now()
        )
        runs.enqueue(conn, incident_id)
        told_to_stop = runs.claim(conn, "worker-told-to-stop", A_GENEROUS_LEASE)
        assert told_to_stop is not None
        given_back = runs.hand_back(conn, told_to_stop)
        assert given_back

    return Fence(run_id=told_to_stop.id, epoch=told_to_stop.epoch)


def _changing_the_world_holding(holding: Holding,
                                held: Fence,
                                change: Callable[[WriteTier], object],
                                write: WriteTier) -> object:
    with holding.of(held, incident_id=DONT_CARE_INCIDENT_ID):
        return change(write)


def _a_branch_written(write: WriteTier) -> str:
    return write.commit_to_new_branch(
        branch=SOME_BRANCH,
        base_commit=DONT_CARE_BASE_COMMIT,
        files={"io_shop/dont_care.py": "dont care\n"},
        message="dont care",
        service=SOME_SERVICE
    )


def _no_branch_was_written(github_double: httpx2.Client, branch: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        written = github_double.get("/double-control/branches").json()["branches"]

        if branch in written:
            raise AssertionError(
                f"Expected nothing written for a claim the run had moved past, and "
                f"branch [{branch}] reached the repository: {written}."
            )

        return True

    return assertion
