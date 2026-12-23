"""That what the budget charged and what the incident is shown to have spent
are the same number.

Two paths compute it and no compiler connects them: `Budget.record` sums a
turn's input and output in Python between turns, and `get_tokens_spent` sums
the same two in SQL over the replay log afterwards - the cache counts in
neither, being parts of the input. Each says in its docstring that it agrees
with the other, which is exactly the kind of agreement that holds until one
side is edited by somebody who never read the other - and the disagreement it
would leave is the defect this arithmetic was changed to remove, returned by a
different door.

So this runs a real investigation and compares the two figures over the same
run. Only two things are stood in for, and neither is on the path under test:
the model answers from a committed recording and retrieval answers from
memory, because what is being checked is the arithmetic either side of the run
rather than what the model made of it.
"""

from __future__ import annotations

from collections.abc import Iterator

import httpx2
import psycopg
import pytest
from agent_runtime import Budget, conversations_through
from anthropic_double.server import DEFAULT_BASE_URL
from argus_testkit import Assertion, Scenario, all_of, calling
from core import utc_now
from core.models import Alert
from evidence_contract import EvidenceWindows
from incident_record.publishing import calls_into
from incident_record.repository import incidents, replay
from investigation_agent import investigate
from investigation_agent.budget import InvestigationSettings, a_budget_for
from llm_anthropic import AnthropicSettings
from postgres import DatabaseSettings, connect_from_env

from tests.framework.investigating import (
    logs_that_say_little,
    metrics_that_show_an_onset,
    no_changes,
    no_dependencies,
    no_deployment_was_read,
    no_rollout_was_read,
    pods_that_never_moved,
    the_configured_thresholds,
    what_the_read_tier_offers_the_investigator,
)
from tests.framework.models import the_configured_models
from tests.framework.recordings import RECORDED_TOOL_USE_TURN, the_double_is_answering

DATABASE_URL = DatabaseSettings().database_url


@pytest.fixture
def double() -> Iterator[httpx2.Client]:
    with httpx2.Client(base_url=DEFAULT_BASE_URL, timeout=30.0) as control:
        control.post("/double-control/reset").raise_for_status()
        control.post(
            "/double-control/seed",
            json={"recording": RECORDED_TOOL_USE_TURN, "repeat": None}
        ).raise_for_status()
        yield control
        control.post("/double-control/reset").raise_for_status()


@pytest.mark.integration
def test_the_budget_charged_what_the_incident_is_shown_to_have_spent(
    double: httpx2.Client
) -> None:
    # The same run, counted twice, by two modules that share no code. Asserted
    # as equality rather than as a ratio: a bound that stopped an
    # investigation at one figure while a human was shown another would be two
    # answers to what the incident cost, and either could be the wrong one.
    with psycopg.connect(DATABASE_URL) as conn:
        incident_id = incidents.create(conn, _an_alert(), at=utc_now())
        conn.commit()  # the recorder writes on a connection of its own
        the_budget = a_budget_for(InvestigationSettings())

        Scenario() \
            .given(
                calling(lambda: the_double_is_answering(double))
            ) \
            .when(
                lambda: investigate(
                    alert=_an_alert(),
                    incident_id=incident_id,
                    fetch_metrics=metrics_that_show_an_onset,
                    fetch_logs=logs_that_say_little,
                    fetch_change_events=no_changes,
                    fetch_dependencies=no_dependencies,
                    fetch_what_a_deployment_changed=no_deployment_was_read,
                    fetch_rollout=no_rollout_was_read,
                    fetch_placements=pods_that_never_moved,
                    settings=InvestigationSettings(),
                    windows=EvidenceWindows(),
                    model=AnthropicSettings().investigation_model,
                    thresholds=the_configured_thresholds(),
                    read_tier_tools=what_the_read_tier_offers_the_investigator,
                    conversations=conversations_through(the_configured_models()),
                    budget=the_budget,
                    recorder=calls_into(connect_from_env)
                )
            ) \
            .then(
                all_of(
                    _something_was_actually_spent(the_budget),
                    _the_two_totals_agree(conn, incident_id, the_budget)
                )
            )


def _an_alert() -> Alert:
    return Alert(service="io-shop", alert_name="HighErrorRate")


def _something_was_actually_spent(budget: Budget) -> Assertion[object]:
    """That there is a number to agree about.

    Without this the test passes on a run that never reached a model - two
    zeroes are equal, and an investigation that escalated at retrieval would
    report perfect agreement between two paths neither of which ran.
    """
    def assertion(_result: object) -> bool:
        if budget.tokens_spent() <= 0:
            raise AssertionError(
                "Expected the investigation to have spent tokens, and it spent none - "
                "so the two totals agree about nothing."
            )

        return True

    return assertion


def _the_two_totals_agree(conn: psycopg.Connection,
                          incident_id: str,
                          budget: Budget) -> Assertion[object]:
    """The figure the loop enforced against the figure a human is shown.

    Both are named in the failure, because which of them is wrong is the whole
    question: a message saying only that they differ leaves the next reader to
    run the investigation again to find out in which direction.
    """
    def assertion(_result: object) -> bool:
        charged = budget.tokens_spent()
        reported = replay.get_tokens_spent(conn, incident_id)

        if charged != reported:
            raise AssertionError(
                f"Expected the budget's total and the replay log's to agree, but the "
                f"budget charged [{charged}] and the log reports [{reported}]."
            )

        return True

    return assertion
