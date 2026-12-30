"""The claims a worker makes, until its process is told to stop.

Two threads share them: the one that takes runs, and the one that hears the signal.
What giving a run back does to the queue is `component/test_giving_back.py`'s, over a
real one.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Final

import pytest
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    eventually,
    nothing_was_collected,
    the_answer_was,
    these_were_collected,
)
from incident_record import Run
from orchestrator.giving_back import Claims
from postgres import RunState

A_RUN: Final = Run(
    id="6b0a5f3e-6d0a-4f0e-9a51-0d6f3b6f4a11",
    incident_id="0d0bfb6c-5d2c-4b5c-8c0f-3f2e6f1f7a12",
    state=RunState.RUNNING,
    claimed_by="a-worker",
    leased_until=datetime(2026, 1, 1, tzinfo=UTC),
    epoch=1,
    failure_reason=None,
    created_at=datetime(2026, 1, 1, tzinfo=UTC),
    retries=0,
    not_before=None,
    handed_back=0
)

# How long, in seconds, the thread told to stop is given to have asked while a claim
# is being made. Were it not made to wait, it would have its answer well within it.
LONG_ENOUGH_TO_HAVE_ASKED: Final = 0.05

# How long, in seconds, it is given to end once the claim is made. Only there so that
# one never let go fails its case, not the suite.
LONG_ENOUGH_TO_END: Final = 5.0
OFTEN_ENOUGH_TO_SEE_IT_END: Final = 0.01


@pytest.mark.unit
def test_no_claim_is_made_once_no_more_may_be() -> None:
    # A run claimed after the last one was asked for would be given back by nobody.
    asked = Kept[str]()

    def claim() -> Run | None:
        asked.take("asked")

        return A_RUN

    claims = Claims()

    Scenario() \
        .given(claims.make_no_more()) \
        .when(lambda: claims.make(claim)) \
        .then(all_of(
            the_answer_was(None),
            nothing_was_collected(asked)
        ))


@pytest.mark.unit
def test_the_last_run_claimed_is_the_one_answered_though_later_claims_found_none() -> None:
    claims = Claims()

    Scenario() \
        .given(
            claims.make(lambda: A_RUN),
            claims.make(lambda: None)
        ) \
        .when(claims.make_no_more) \
        .then(the_answer_was(A_RUN))


@pytest.mark.unit
def test_a_worker_that_never_claimed_a_run_has_none_to_answer() -> None:
    Scenario() \
        .given(claims := Claims()) \
        .when(claims.make_no_more) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_claim_being_made_is_waited_for_and_its_run_answered() -> None:
    # The process is told to stop between the claim's statement and its commit. Not
    # waited for, the run is left to its lease with nobody to walk it.
    claims = Claims()
    answered = Kept[Run | None]()
    told_to_stop = threading.Thread(target=lambda: answered.take(claims.make_no_more()),
                                    daemon=True)

    def claim_told_to_stop_in_the_middle() -> Run | None:
        told_to_stop.start()
        told_to_stop.join(LONG_ENOUGH_TO_HAVE_ASKED)

        return A_RUN

    Scenario() \
        .given(claims) \
        .when(lambda: claims.make(claim_told_to_stop_in_the_middle)) \
        .then(eventually(these_were_collected(answered, [A_RUN]),
                         timeout=LONG_ENOUGH_TO_END, interval=OFTEN_ENOUGH_TO_SEE_IT_END))
