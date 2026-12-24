"""How a candidate cause is laid out on the line that formed it.

Asked through `build_narration`, since it is seen in a finished line alone.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from core import to_iso
from narration.lines import NarrationLine
from narration.narrating import build_narration

from narration_test.framework.assertions import the_only
from narration_test.framework.builders import a_hypothesis
from narration_test.framework.values import (
    OPENED_AT,
    SAID_OFF,
    SAID_ON,
    SOME_FALLBACK_FLAG,
    SOME_MINUTE_A_WEEK_EARLIER_AT,
    SOME_SPEND_FLAG,
    WITH_ITS_DAY,
)


@pytest.mark.unit
def test_a_candidate_is_the_hypothesis_that_was_recorded() -> None:
    # Not restated and not re-derived: the narration and the walk have to be
    # the same hypothesis seen twice, rather than two accounts to reconcile.
    some_cause = f"{SOME_FALLBACK_FLAG} was enabled"
    some_candidate = a_hypothesis(summary=some_cause)

    Scenario() \
        .given(some_candidate) \
        .when(lambda: build_narration([some_candidate])) \
        .then(_the_only_line_offers_the_causes([some_cause]))


@pytest.mark.unit
def test_a_candidate_carries_the_hypothesis_it_was_recorded_as() -> None:
    # So whatever lays the candidates out somewhere else - the write-up, under
    # labels of its own - can tell which line formed which.
    some_candidate = a_hypothesis()

    Scenario() \
        .given(some_candidate) \
        .when(lambda: [candidate.hypothesis_id
                       for candidate in build_narration([some_candidate])[0].candidates]) \
        .then(the_answer_was([some_candidate.hypothesis_id]))


@pytest.mark.unit
def test_a_candidate_quoting_an_instant_on_another_day_keeps_its_date() -> None:
    # Said beside the line it was formed on: a deploy a week before that line,
    # written as a clock time alone, reads as one this morning.
    some_candidate = a_hypothesis(
        summary=f"The deploy at {to_iso(SOME_MINUTE_A_WEEK_EARLIER_AT)} broke it"
    ).model_copy(update={"at": OPENED_AT})

    Scenario() \
        .given(some_candidate) \
        .when(lambda: build_narration([some_candidate])) \
        .then(_the_only_line_offers_the_causes(
            [f"The deploy at {SOME_MINUTE_A_WEEK_EARLIER_AT:{WITH_ITS_DAY}} broke it"]
        ))


@pytest.mark.unit
def test_a_candidate_shows_the_move_it_blamed_the_way_the_flag_table_does() -> None:
    # One spelling for a flag's position across the whole page, so a change
    # reads as the same kind of thing whether it appears in the flag table or
    # under a candidate. The states arrive as the model wrote them - the page
    # is what decides how they are said.
    some_state_as_the_model_wrote_it = "off"
    another_state_as_the_model_wrote_it = "on"
    some_candidate_blaming_a_toggle = a_hypothesis(
        from_state=some_state_as_the_model_wrote_it,
        to_state=another_state_as_the_model_wrote_it
    )

    Scenario() \
        .given(some_candidate_blaming_a_toggle) \
        .when(lambda: build_narration([some_candidate_blaming_a_toggle])) \
        .then(_the_only_candidate_moved(was=SAID_OFF, now=SAID_ON))


@pytest.mark.unit
def test_a_candidate_believed_not_at_all_says_so() -> None:
    # A confidence of nothing is a confidence the investigation gave - the
    # candidate kept and believed not at all - and a line that dropped it
    # would read as one given none.
    believed_not_at_all = 0.0
    a_candidate_believed_not_at_all = a_hypothesis(confidence=believed_not_at_all)

    Scenario() \
        .given(a_candidate_believed_not_at_all) \
        .when(lambda: build_narration([a_candidate_believed_not_at_all])) \
        .then(_the_only_candidate_is_held_at("0.00"))


@pytest.mark.unit
def test_a_candidate_shows_what_it_was_formed_from() -> None:
    # The findings are what make a claim checkable. Without them the page asks
    # an audience to take Argus's word for the whole investigation.
    what_it_rests_on = f"{SOME_SPEND_FLAG} began evaluating ON at 10:05"
    some_candidate = a_hypothesis(evidence=[what_it_rests_on])

    Scenario() \
        .given(some_candidate) \
        .when(lambda: build_narration([some_candidate])) \
        .then(_the_only_line_cites([what_it_rests_on]))


@pytest.mark.unit
def test_a_finding_quoting_an_instant_on_another_day_keeps_its_date() -> None:
    # Said beside the line its candidate was formed on, as the candidate's own
    # summary is: a deploy a week before that line, written as a clock time
    # alone, reads as one this morning.
    a_candidate_citing_an_instant = a_hypothesis(
        evidence=[f"The deploy at {to_iso(SOME_MINUTE_A_WEEK_EARLIER_AT)} broke it"]
    ).model_copy(update={"at": OPENED_AT})

    Scenario() \
        .given(a_candidate_citing_an_instant) \
        .when(lambda: build_narration([a_candidate_citing_an_instant])) \
        .then(_the_only_line_cites(
            [f"The deploy at {SOME_MINUTE_A_WEEK_EARLIER_AT:{WITH_ITS_DAY}} broke it"]
        ))


def _the_only_line_offers_the_causes(expected: list[str]) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        offered = [candidate.summary for candidate in the_only(narration).candidates]

        if offered != expected:
            raise AssertionError(f"Expected the causes {expected}, got {offered}.")

        return True

    return assertion


def _the_only_line_cites(expected: list[str]) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        cited = [
            finding.text
            for candidate in the_only(narration).candidates
            for finding in candidate.evidence
        ]

        if cited != expected:
            raise AssertionError(f"Expected the findings {expected}, got {cited}.")

        return True

    return assertion


def _the_only_candidate_moved(was: str, now: str) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        candidate = the_only(narration).candidates[0]

        if (candidate.moved_from, candidate.moved_to) != (was, now):
            raise AssertionError(
                f"Expected the candidate to have moved [{was}] to [{now}], "
                f"got [{candidate.moved_from}] to [{candidate.moved_to}]."
            )

        return True

    return assertion


def _the_only_candidate_is_held_at(expected: str) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        held_at = the_only(narration).candidates[0].confidence

        if held_at != expected:
            raise AssertionError(
                f"Expected the candidate to be held at [{expected}], got [{held_at}]."
            )

        return True

    return assertion
