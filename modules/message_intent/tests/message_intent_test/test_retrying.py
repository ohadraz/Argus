"""When the intent reader tries a message again, and when it stops trying.

The model's failures - unreachable, too slow, or refusing the request - are most often
the deployment's, met by every message alike, so none is counted against the
message: it is let go only a day after its first failure, so a fault fixed
within the day loses nothing. A row a newer Argus wrote is not counted against a
question either, since no answer is paid for before it is met. Any other
failure is the message's own, and a few of them are enough. Every failure waits
the same while before the next try. A try's own claim is longer than the model is given,
or a second reader asks it beside the first.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from agent_runtime import ModelUnavailable, OutOfTime, RequestRejected
from argus_testkit import Assertion, Scenario, the_answer_was
from conversation_contract import FailedSoFar
from core.stored import NewerShape, RowUnreadable
from message_intent.retrying import (
    A_CLAIM,
    A_WAIT,
    LONGEST_ASKED,
    LONGEST_TRIED,
    MOST_COUNTED_FAILURES,
    claimed_until,
    counted_in_answering,
    counted_in_understanding,
    given_up,
    is_the_models,
    tried_again_at,
)

SOME_NOW = datetime(2026, 10, 11, 1, 0, tzinfo=UTC)
A_MOMENT = timedelta(seconds=1)


@pytest.mark.unit
@pytest.mark.parametrize(("failure", "the_models"), [
    (ModelUnavailable("overloaded"), True),
    (OutOfTime("no answer in a minute"), True),
    # A revoked key, a model the key may not use and the spending cap all
    # reach the reader as a rejection - the deployment's fault, not the
    # message's.
    (RequestRejected("401 invalid x-api-key"), True),
    (ConnectionError("the database could not be reached"), False),
    (ValueError("a fault in Argus"), False)
], ids=["unavailable", "too-slow", "rejected", "the-database", "a-fault"])
def test_only_the_models_failures_are_the_models(failure: Exception, *, the_models: bool) -> None:
    Scenario() \
        .when(lambda: is_the_models(failure)) \
        .then(the_answer_was(the_models))


@pytest.mark.unit
@pytest.mark.parametrize(("failure", "in_understanding", "in_answering"), [
    (ModelUnavailable("overloaded"), False, False),
    (OutOfTime("no answer in a minute"), False, False),
    (RequestRejected("401 invalid x-api-key"), False, False),
    # Met before the model is asked for an answer, and after it has said what
    # a message meant - where each retry pays for that again.
    (NewerShape("event kind [handed-over]"), True, False),
    # Nobody can read it, so no later try will.
    (RowUnreadable("the field [said] is missing"), True, True),
    (ConnectionError("the database could not be reached"), True, True)
], ids=["unavailable", "too-slow", "rejected", "a-newer-row",
        "a-row-nobody-can-read", "the-database"])
def test_a_newer_row_counts_against_a_message_and_not_against_a_question(
        failure: Exception, *, in_understanding: bool, in_answering: bool) -> None:
    Scenario() \
        .when(lambda: (counted_in_understanding(failure), counted_in_answering(failure))) \
        .then(the_answer_was((in_understanding, in_answering)))


@pytest.mark.unit
def test_a_message_that_failed_is_tried_again_a_while_later() -> None:
    Scenario() \
        .when(lambda: tried_again_at(SOME_NOW)) \
        .then(the_answer_was(SOME_NOW + A_WAIT))


@pytest.mark.unit
def test_a_claim_outlasts_the_longest_the_model_may_take() -> None:
    # Run out while the model is still asked, the message is another reader's to ask
    # about too, and both are paid for.
    Scenario() \
        .when(lambda: claimed_until(SOME_NOW, in_real_time=_on_the_real_clock)) \
        .then(_is_later_than(SOME_NOW + LONGEST_ASKED))


@pytest.mark.unit
def test_a_claim_lasts_as_long_in_real_time_on_a_faster_clock() -> None:
    # The model is waited for in real time. A claim kept in a fast stack's own seconds
    # would run out in a tenth of them, with the model still being asked.
    times_faster = 10

    def on_a_faster_clock(seconds: float) -> float:
        return seconds / times_faster

    Scenario() \
        .when(lambda: claimed_until(SOME_NOW, in_real_time=on_a_faster_clock)) \
        .then(the_answer_was(SOME_NOW + A_CLAIM * times_faster))


@pytest.mark.unit
@pytest.mark.parametrize(("counted", "given_up_on"), [
    (MOST_COUNTED_FAILURES - 1, False),
    (MOST_COUNTED_FAILURES, True)
], ids=["one-short", "enough"])
def test_a_message_is_given_up_on_after_enough_counted_failures(counted: int,
                                                                *, given_up_on: bool) -> None:
    Scenario() \
        .when(lambda: given_up(FailedSoFar(counted=counted, since=SOME_NOW), SOME_NOW)) \
        .then(the_answer_was(given_up_on))


@pytest.mark.unit
@pytest.mark.parametrize(("failing_for", "given_up_on"), [
    (LONGEST_TRIED - A_MOMENT, False),
    (LONGEST_TRIED, True)
], ids=["a-moment-short", "a-day"])
def test_a_message_is_given_up_on_a_day_after_its_first_failure_whatever_failed(
        failing_for: timedelta, *, given_up_on: bool) -> None:
    # Counting none: every failure the model's, which alone never gives it up.
    Scenario() \
        .when(lambda: given_up(FailedSoFar(counted=0, since=SOME_NOW - failing_for), SOME_NOW)) \
        .then(the_answer_was(given_up_on))


def _on_the_real_clock(seconds: float) -> float:
    return seconds


def _is_later_than(moment: datetime) -> Assertion[datetime]:
    def assertion(actual: datetime) -> bool:
        if actual <= moment:
            raise AssertionError(f"Expected a moment later than {moment}, got {actual}.")

        return True

    return assertion
