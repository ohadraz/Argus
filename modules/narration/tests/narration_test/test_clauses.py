"""How a sentence goes on with a line of the narration."""

from __future__ import annotations

import pytest
from anomaly import THE_JUDGED_SIGNALS
from argus_testkit import Scenario, the_answer_was
from core import new_id, to_iso
from core.stored import NOT_RECORDED
from incident_events import AlarmDisproven, AwaitingRecovery, CandidateSelected
from narration.clauses import as_a_clause
from narration.narrating import build_narration

from narration_test.framework.builders import an_offer_expired
from narration_test.framework.values import (
    DONT_CARE_SECONDS_ALLOWED,
    SOME_CANDIDATE_NUMBER,
    SOME_CANDIDATE_SAID_AS,
    SOME_FIRST_MINUTE_JUDGED_AT,
    SOME_LAST_MINUTE_JUDGED_AT,
    SOME_MINUTE,
    SOME_MINUTES_JUDGED,
)


@pytest.mark.unit
def test_a_line_written_in_the_past_goes_on_in_a_sentence_lowered() -> None:
    # After whoever said it - "the Mitigator restarted io-pricing" - and
    # with no full stop: the sentence it goes into ends it.
    some_line = "Restarted io-pricing"

    Scenario() \
        .when(
            lambda: as_a_clause(None, f"{some_line}.")
        ) \
        .then(
            the_answer_was(some_line[:1].lower() + some_line[1:]))


@pytest.mark.unit
def test_a_line_opening_with_an_acronym_goes_on_in_a_sentence_as_written() -> None:
    some_line = "CPU rose on every replica"

    Scenario() \
        .when(
            lambda: as_a_clause(None, some_line)
        ) \
        .then(
            the_answer_was(some_line))


@pytest.mark.unit
def test_a_move_to_a_candidate_goes_on_in_a_sentence_as_having_moved_on() -> None:
    # Under way as its line is written: "Argus moving on to C2" is no sentence.
    Scenario() \
        .given(
            a_move := build_narration([CandidateSelected(incident_id=new_id(),
                                                         hypothesis_id=new_id(),
                                                         candidate_number=SOME_CANDIDATE_NUMBER)
                                       ])[0]
        ) \
        .when(
            lambda: as_a_clause(a_move.kind, a_move.text)
        ) \
        .then(
            the_answer_was(f"moved on to {SOME_CANDIDATE_SAID_AS}"))


@pytest.mark.unit
@pytest.mark.parametrize(("until_read_again", "waiting_for", "waited_for"), [
    (False, "the service is still at the incident's level",
     "the service was still at the incident's level"),
    (True, "its metrics can be read again", "its metrics could be read again")
], ids=["still-at-the-incident-s-level", "metrics-readable-again"])
def test_a_wait_goes_on_in_a_sentence_as_having_waited(*, until_read_again: bool,
                                                       waiting_for: str,
                                                       waited_for: str) -> None:
    # Under way as its line is written, and what it waits for in the present:
    # both said in the past, or the sentence mixes its tenses. The rest of the
    # line - from when, and for how long - as it was written.
    Scenario() \
        .given(
            a_wait := build_narration([AwaitingRecovery(incident_id=new_id(),
                                                        from_minute=SOME_MINUTE,
                                                        seconds_allowed=DONT_CARE_SECONDS_ALLOWED,
                                                        until_read_again=until_read_again)])[0]
        ) \
        .when(
            lambda: as_a_clause(a_wait.kind, a_wait.text)
        ) \
        .then(
            the_answer_was(f"waited to see whether {waited_for}"
                           + a_wait.text.removeprefix(f"Waiting to see whether {waiting_for}")))


@pytest.mark.unit
def test_a_disproof_goes_on_in_a_sentence_as_what_argus_found() -> None:
    # The line opens with what it is about - "Nothing in the window matched" -
    # and Argus is who found it: "Argus nothing in the window..." is no
    # sentence. The rest of the line as it was written.
    dont_care_condition = "dont care"

    Scenario() \
        .given(
            a_disproof := build_narration([AlarmDisproven(
                incident_id=new_id(),
                condition=dont_care_condition,
                signals_judged=THE_JUDGED_SIGNALS,
                earliest_minute=to_iso(SOME_FIRST_MINUTE_JUDGED_AT),
                latest_minute=to_iso(SOME_LAST_MINUTE_JUDGED_AT),
                minutes_judged=SOME_MINUTES_JUDGED)])[0]
        ) \
        .when(
            lambda: as_a_clause(a_disproof.kind, a_disproof.text)
        ) \
        .then(
            the_answer_was("found nothing in the window that matched the alarm's own claim"
                           + a_disproof.text.removeprefix(
                               "Nothing in the window matched the alarm's own claim")))


@pytest.mark.unit
def test_an_offer_that_ran_out_goes_on_in_a_sentence_as_having_carried_on() -> None:
    # The line opens with the offer; what Argus did was carry on.
    Scenario() \
        .given(
            an_expiry := build_narration([an_offer_expired()])[0]
        ) \
        .when(
            lambda: as_a_clause(an_expiry.kind, an_expiry.text)
        ) \
        .then(
            the_answer_was("carried on - the offer was not confirmed in time"))


@pytest.mark.unit
def test_a_line_of_a_kind_said_otherwise_worded_as_none_of_them_goes_on_lowered() -> None:
    # A document written before keeps its own wording, and is said as any
    # line in the past is.
    some_line = "Picked the next candidate cause"

    Scenario() \
        .given(
            a_move := build_narration([CandidateSelected(incident_id=new_id(),
                                                         hypothesis_id=new_id(),
                                                         candidate_number=NOT_RECORDED)])[0]
        ) \
        .when(
            lambda: as_a_clause(a_move.kind, some_line)
        ) \
        .then(
            the_answer_was(some_line[:1].lower() + some_line[1:]))
