"""What the Investigator's events carry, and what they refuse to.

A read is said with what it asked about and what came back, so the page shows
what Argus read rather than what the store happens to hold when somebody opens
it.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of, attempting, the_answer_was
from core import new_id
from evidence_contract import DeploymentComparison
from incident_events import DeploymentChangesRead, LogsRetrieved, RetrievalRequested
from investigation_contract import RetrievalChannel

from incident_events_test.framework.assertions import it_carries, it_was_refused
from incident_events_test.framework.events import SOME_WINDOW_END, SOME_WINDOW_START


@pytest.mark.unit
def test_a_retrieval_names_its_channel_and_both_bounds_of_its_window() -> None:
    # "Argus looked at the logs" is not readable; "Argus looked at the logs
    # between 10:02 and 10:12" is. A window with one bound is a window nobody
    # can check the answer against.
    Scenario() \
        .given(dont_care_incident := new_id()) \
        .when(lambda: RetrievalRequested(
            incident_id=dont_care_incident,
            channel=RetrievalChannel.LOGS,
            window_start=SOME_WINDOW_START,
            window_end=SOME_WINDOW_END
        )) \
        .then(all_of(_it_asked_about(RetrievalChannel.LOGS),
                     _it_asked_between(SOME_WINDOW_START, SOME_WINDOW_END)))


@pytest.mark.unit
def test_a_retrieval_that_returned_carries_what_came_back() -> None:
    # The whole point of storing the payload: the page shows what Argus read,
    # not what the log store happens to hold when somebody opens the page.
    the_lines_it_read = [
        "2026-08-30T10:03:00Z ERROR io-shop: division by zero",
        "2026-08-30T10:03:00Z INFO io-shop: monthly-spend-feature=on"
    ]

    Scenario() \
        .given(the_lines_it_read) \
        .when(lambda: LogsRetrieved(
            incident_id=new_id(),
            window_start=SOME_WINDOW_START,
            window_end=SOME_WINDOW_END,
            lines=the_lines_it_read
        )) \
        .then(it_carries(the_lines_it_read))


@pytest.mark.unit
@pytest.mark.parametrize("comparison", [DeploymentComparison.NOT_DEPLOYED,
                                        DeploymentComparison.NOTHING_BEFORE_IT])
def test_an_answer_with_no_comparison_behind_it_that_names_no_service_is_refused(
        comparison: DeploymentComparison) -> None:
    # Every reader but the model says such an answer in its own words, of the
    # service whose history was read - and one naming none would say it of
    # nothing. Only a comparison may name none, as every event written before
    # the service was carried does.
    Scenario() \
        .given(comparison) \
        .when(attempting(lambda: DeploymentChangesRead.model_validate({
            "incident_id": new_id(),
            "revision": "7c3ca00",
            "said": ["dont care"],
            "comparison": comparison
        }))) \
        .then(it_was_refused())


@pytest.mark.unit
@pytest.mark.parametrize(("channel", "may_rule_out"), [
    (RetrievalChannel.CHANGES, True),
    (RetrievalChannel.LOGS, False),
    (RetrievalChannel.METRICS, False)
], ids=["changes", "logs", "metrics"])
def test_a_request_may_support_a_rule_out_only_where_it_asked_for_changes(
        channel: RetrievalChannel, *, may_rule_out: bool) -> None:
    # A request for changes is half of a read that found none, and is said with
    # it. A request for the logs or the metrics asks after what the service did,
    # which rules nothing out whatever comes back.
    Scenario() \
        .given(dont_care_incident := new_id()) \
        .when(lambda: RetrievalRequested(incident_id=dont_care_incident,
                                         channel=channel).may_rule_out) \
        .then(the_answer_was(may_rule_out))


def _it_asked_about(channel: RetrievalChannel) -> Assertion[RetrievalRequested]:
    def assertion(requested: RetrievalRequested) -> bool:
        if requested.channel is not channel:
            raise AssertionError(
                f"Expected it to ask about [{channel}], it asked about [{requested.channel}]."
            )

        return True

    return assertion


def _it_asked_between(start: str, end: str) -> Assertion[RetrievalRequested]:
    def assertion(requested: RetrievalRequested) -> bool:
        asked = (requested.window_start, requested.window_end)
        if asked != (start, end):
            raise AssertionError(f"Expected the window {(start, end)}, got {asked}.")

        return True

    return assertion
