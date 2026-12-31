"""Turning the recorded account into the lines a reader sees.

Every event becomes exactly one line. Nothing here decides what an event meant,
groups two of them into a conclusion, or drops one it finds uninteresting - the
moment this had an opinion about the investigation, the page would be a second
investigator.

Two exceptions, and both are counting rather than judging: candidates formed in
one breath are gathered onto one line, and identical looks at a service that
has not recovered are counted rather than repeated. Both are here, and so is
the case each must not swallow - candidates formed in two different rounds, and
a look that found something different.

What is said of an event is its context's subject, and tested under that
context's name.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import new_id
from core.models import IncidentStatus
from core.stored import NOT_RECORDED
from fix_contract import FixOutcome
from incident_events import (
    ActionTaken,
    AlertAcknowledged,
    AwaitingRecovery,
    IncidentEvent,
    OnsetDetected,
    RecoveryChecked,
    StatusChanged,
    VerdictReached,
)
from mitigation_contract import REVERT_FEATURE_FLAG, Verdict
from narration.lines import NarrationLine
from narration.narrating import build_narration, each_wait_told_once, said_in_full

from narration_test.framework.assertions import ends_with, the_only
from narration_test.framework.builders import (
    a_fix_attempt,
    a_hypothesis,
    a_person_writing,
    an_alert,
)
from narration_test.framework.values import (
    DONT_CARE_SECONDS_ALLOWED,
    SAID_OFF,
    SAID_ON,
    SOME_CANDIDATE_NUMBER,
    SOME_EXPLANATION,
    SOME_FALLBACK_FLAG,
    SOME_FLAG,
    SOME_MINUTE,
    SOME_MINUTE_AT,
    THE_LEADING_RANK,
)


@pytest.mark.unit
def test_the_narration_keeps_the_order_the_events_were_published_in() -> None:
    # The account is a sequence, and its order is the order things happened in.
    # A view that re-sorted it would be telling a different story from the one
    # that was recorded.
    some_incident = new_id()

    an_account_of_three_things: list[IncidentEvent] = [
        AlertAcknowledged(incident_id=some_incident, alert=an_alert()),
        OnsetDetected(incident_id=some_incident, onset=SOME_MINUTE),
        StatusChanged(
            incident_id=some_incident, to_status=IncidentStatus.MITIGATING, reported=None
        )
    ]

    Scenario() \
        .given(an_account_of_three_things) \
        .when(lambda: build_narration(an_account_of_three_things)) \
        .then(_the_kinds_are(
            ["alert-acknowledged", "onset-detected", "status-changed"]
        ))


@pytest.mark.unit
def test_every_line_is_timed_by_the_moment_its_event_happened() -> None:
    # Not by when the page was rendered, and not by when the row was written:
    # the moment belongs to the thing that happened.
    some_event = OnsetDetected(incident_id=new_id(), onset=SOME_MINUTE)

    Scenario() \
        .given(some_event) \
        .when(lambda: build_narration([some_event])) \
        .then(_the_only_line_happened_at(some_event.at))


@pytest.mark.unit
def test_the_candidates_formed_together_are_one_line() -> None:
    # An investigation forms its explanations in one breath, and a story that
    # spent a line on each would bury what it did next under a list. They are
    # one finding with a ranking inside it - each said by its number, which a
    # later round's carry on from the rounds before, where its rank starts at
    # one again.
    some_incident = new_id()
    some_number = SOME_CANDIDATE_NUMBER
    the_leading_candidate = a_hypothesis(rank=THE_LEADING_RANK, incident_id=some_incident,
                                          number=some_number)
    the_candidate_after_it = a_hypothesis(rank=THE_LEADING_RANK + 1, incident_id=some_incident,
                                           number=some_number + 1)
    something_else = OnsetDetected(incident_id=some_incident, onset=SOME_MINUTE)

    a_round_of_two_candidates_then_something_else: list[IncidentEvent] = [
        the_leading_candidate,
        the_candidate_after_it,
        something_else
    ]

    Scenario() \
        .given(a_round_of_two_candidates_then_something_else) \
        .when(lambda: build_narration(a_round_of_two_candidates_then_something_else)) \
        .then(all_of(_the_kinds_are(["hypothesis-formed", "onset-detected"]),
                     _the_first_line_numbers_the_causes([some_number, some_number + 1])))


@pytest.mark.unit
def test_candidates_formed_in_two_rounds_are_two_lines() -> None:
    # Consecutive only. Two candidates with something in between were formed in
    # two different rounds of the walk - the second after the first was tried
    # and refuted - and folding those together would say the investigation had
    # known both at once.
    some_incident = new_id()

    a_candidate_a_refutation_and_another: list[IncidentEvent] = [
        a_hypothesis(incident_id=some_incident),
        VerdictReached(
            incident_id=some_incident, hypothesis_id=new_id(), outcome=Verdict.REFUTED,
            candidate_number=None,
            action_type=NOT_RECORDED,
            subject=NOT_RECORDED,
            performed=True
        ),
        a_hypothesis(incident_id=some_incident)
    ]

    Scenario() \
        .given(a_candidate_a_refutation_and_another) \
        .when(lambda: build_narration(a_candidate_a_refutation_and_another)) \
        .then(_the_kinds_are(
            ["hypothesis-formed", "verdict-reached", "hypothesis-formed"]
        ))


@pytest.mark.unit
def test_identical_looks_at_a_service_that_has_not_recovered_are_counted() -> None:
    # The wait re-reads every few seconds and, until the moment it recovers,
    # has the same thing to say each time. A dozen identical rows push
    # everything else off the screen to report one unchanged fact - and none at
    # all is a page that looks stuck, which is why the count is kept.
    some_incident = new_id()
    how_many_times_it_looked = 3

    Scenario() \
        .given(
            a_run_of_looks_that_found_the_same_thing := [
                RecoveryChecked(
                    incident_id=some_incident, minute=SOME_MINUTE, recovered=False
                )
                for _ in range(how_many_times_it_looked)
            ]
        ) \
        .when(lambda: build_narration(a_run_of_looks_that_found_the_same_thing)) \
        .then(_the_only_line_stands_for(how_many_times_it_looked))


@pytest.mark.unit
def test_identical_looks_are_counted_wherever_in_the_account_they_fall() -> None:
    # A wait is never the first thing an account says, so what a look is held
    # against is the line just written and not the one the account opens with.
    some_incident = new_id()
    one_onset = 1
    how_many_times_it_looked = 3

    an_account_whose_wait_comes_later: list[IncidentEvent] = [
        OnsetDetected(incident_id=some_incident, onset=SOME_MINUTE),
        *(RecoveryChecked(incident_id=some_incident, minute=SOME_MINUTE, recovered=False)
          for _ in range(how_many_times_it_looked))
    ]

    Scenario() \
        .given(an_account_whose_wait_comes_later) \
        .when(lambda: build_narration(an_account_whose_wait_comes_later)) \
        .then(_the_lines_each_stand_for([one_onset, how_many_times_it_looked]))


@pytest.mark.unit
def test_a_look_that_found_something_different_is_a_line_of_its_own() -> None:
    # The moment the whole wait was for. Folded into the count above it, the
    # page would report that Argus looked twice and never that the service came
    # back.
    some_incident = new_id()
    one_look = 1

    Scenario() \
        .given(
            a_pair_of_looks_whose_answer_changed := [
                RecoveryChecked(
                    incident_id=some_incident, minute=SOME_MINUTE, recovered=False
                ),
                RecoveryChecked(
                    incident_id=some_incident, minute=SOME_MINUTE, recovered=True
                )
            ]
        ) \
        .when(lambda: build_narration(a_pair_of_looks_whose_answer_changed)) \
        .then(_the_lines_each_stand_for(
            [one_look] * len(a_pair_of_looks_whose_answer_changed)
        ))


@pytest.mark.unit
def test_each_line_names_every_event_it_tells() -> None:
    # What a destination joins a fact to its line by. Candidates formed together
    # and looks that found the same thing are one line each, so that line names
    # them all: an event folded into another's line still has to find it.
    some_incident = new_id()
    the_onset = OnsetDetected(incident_id=some_incident, onset=SOME_MINUTE)
    a_candidate, another_candidate = (a_hypothesis(incident_id=some_incident),
                                      a_hypothesis(incident_id=some_incident))
    a_look, the_same_look_again = (
        RecoveryChecked(incident_id=some_incident, minute=SOME_MINUTE, recovered=False),
        RecoveryChecked(incident_id=some_incident, minute=SOME_MINUTE, recovered=False)
    )

    an_account: list[IncidentEvent] = [the_onset, a_candidate, another_candidate,
                                       a_look, the_same_look_again]

    Scenario() \
        .given(an_account) \
        .when(lambda: [line.tells for line in build_narration(an_account)]) \
        .then(
            the_answer_was([[the_onset.id],
                            [a_candidate.id, another_candidate.id],
                            [a_look.id, the_same_look_again.id]])
        )


@pytest.mark.unit
def test_an_action_said_in_full_says_which_way_the_flag_moved() -> None:
    # A destination with no flag table to strike a state through - a document,
    # a message - still owes the reader the move, in words.
    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=REVERT_FEATURE_FLAG,
        subject=SOME_FLAG,
        enabled=False,
        candidate_number=None
    )

    Scenario() \
        .given(
            some_line := the_only(build_narration([some_action]))
        ) \
        .when(
            lambda: said_in_full(some_line)
        ) \
        .then(
            ends_with(f"moved from {SAID_ON} to {SAID_OFF}")
        )


@pytest.mark.unit
def test_the_candidates_said_in_full_are_named_after_the_count() -> None:
    # "best first:" introduces the list a page lays out beneath the line. Said
    # alone, the colon has to be followed by what it promised.
    some_cause = f"{SOME_FALLBACK_FLAG} was enabled"
    some_candidate = a_hypothesis(summary=some_cause)

    Scenario() \
        .given(
            some_line := the_only(build_narration([some_candidate]))
        ) \
        .when(
            lambda: said_in_full(some_line)
        ) \
        .then(
            ends_with(f"best first: {some_cause}")
        )


@pytest.mark.unit
def test_each_wait_is_told_once_by_the_look_that_settled_it() -> None:
    # For a destination that numbers the walk's lines. How many looks a wait
    # took, and which of them a person's message fell between, is timing: told
    # look by look, one walk numbers differently from one run to the next. The
    # last look is the one that says what the wait came to, and a line outside
    # the walk stays where it fell without ending the wait around it.
    some_incident = new_id()
    some_moment_the_wait_began = SOME_MINUTE_AT + timedelta(minutes=2)
    a_look_while_it_was_not_back = RecoveryChecked(
        incident_id=some_incident, at=some_moment_the_wait_began + timedelta(seconds=10),
        minute=SOME_MINUTE, recovered=False
    )
    a_message_written_mid_wait = a_person_writing().model_copy(update={
        "incident_id": some_incident,
        "at": some_moment_the_wait_began + timedelta(seconds=15)
    })
    the_look_that_ended_the_first_wait = RecoveryChecked(
        incident_id=some_incident, at=some_moment_the_wait_began + timedelta(seconds=20),
        minute=SOME_MINUTE, recovered=False
    )
    the_second_wait = AwaitingRecovery(
        incident_id=some_incident, at=some_moment_the_wait_began + timedelta(minutes=1),
        from_minute=SOME_MINUTE, seconds_allowed=DONT_CARE_SECONDS_ALLOWED
    )
    another_look_while_it_was_not_back = RecoveryChecked(
        incident_id=some_incident,
        at=some_moment_the_wait_began + timedelta(minutes=1, seconds=10),
        minute=SOME_MINUTE, recovered=False
    )
    the_look_that_found_it_back = RecoveryChecked(
        incident_id=some_incident,
        at=some_moment_the_wait_began + timedelta(minutes=2, seconds=10),
        minute=SOME_MINUTE, recovered=True, recovered_minute=SOME_MINUTE
    )

    Scenario() \
        .given(a_narration := build_narration([a_look_while_it_was_not_back,
                                               a_message_written_mid_wait,
                                               the_look_that_ended_the_first_wait,
                                               the_second_wait,
                                               another_look_while_it_was_not_back,
                                               the_look_that_found_it_back])) \
        .when(lambda: each_wait_told_once(a_narration)) \
        .then(_the_lines_are_dated([a_message_written_mid_wait.at,
                                    the_look_that_ended_the_first_wait.at,
                                    the_second_wait.at,
                                    the_look_that_found_it_back.at]))


@pytest.mark.unit
def test_a_line_said_in_full_leaves_its_aside_out() -> None:
    # Said in full is how the postmortem's model reads the timeline, and the
    # document already carries what Code-Fix said in a finding of its own:
    # said here as well, the same paragraph would reach it twice.
    some_fix = a_fix_attempt(FixOutcome.NOT_WARRANTED, explanation=SOME_EXPLANATION)

    Scenario() \
        .given(
            some_line := the_only(build_narration([some_fix]))
        ) \
        .when(
            lambda: said_in_full(some_line)
        ) \
        .then(
            _does_not_say(SOME_EXPLANATION)
        )


def _the_kinds_are(expected: list[str]) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        kinds = [line.kind for line in narration]

        if kinds != expected:
            raise AssertionError(f"Expected the lines {expected}, got {kinds}.")

        return True

    return assertion


def _the_only_line_happened_at(expected: datetime) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.at != expected:
            raise AssertionError(f"Expected the line timed [{expected}], got [{line.at}].")

        return True

    return assertion


def _the_first_line_numbers_the_causes(expected: list[int]) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        numbered = [candidate.number for candidate in narration[0].candidates]

        if numbered != expected:
            raise AssertionError(f"Expected the numbers {expected}, got {numbered}.")

        return True

    return assertion


def _the_only_line_stands_for(expected: int) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.repeated != expected:
            raise AssertionError(
                f"Expected one line standing for {expected} looks, "
                f"it stands for {line.repeated}."
            )

        return True

    return assertion


def _the_lines_are_dated(expected: list[datetime]) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        dated = [line.at for line in narration]

        if dated != expected:
            raise AssertionError(f"Expected the lines dated {expected}, got {dated}.")

        return True

    return assertion


def _the_lines_each_stand_for(expected: list[int]) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        counted = [line.repeated for line in narration]

        if counted != expected:
            raise AssertionError(f"Expected the counts {expected}, got {counted}.")

        return True

    return assertion


def _does_not_say(unwanted: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if unwanted in said:
            raise AssertionError(f"Expected no [{unwanted}] in [{said}].")

        return True

    return assertion
