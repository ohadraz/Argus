from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    the_answer_was,
)
from core.models import Alert
from core.stored import NewerShape, RowUnreadable, Shapes, Stored
from incident_record import within_step
from incident_record.repository import hypotheses
from incident_record.repository.shapes import EVIDENCE
from investigation_contract import Evidence, FailureMode, Hypothesis
from postgres import connect_from_env

from incident_record_test.framework import no_column_is_empty, written_and_rolled_back
from incident_record_test.framework.builders import an_incident_created_for

# A step of a walk, and the one after it. Which steps they are is not what any
# case here turns on - only that they are two.
SOME_STEP = 3
THE_STEP_AFTER = SOME_STEP + 1
# The number an incident's first candidate is formed under.
A_FIRST_NUMBER = 1


@pytest.mark.integration
def test_a_recorded_hypothesis_comes_back_with_the_evidence_it_was_formed_from() -> None:
    # The evidence is the only field that crosses the boundary as JSON rather
    # than as a column type, so it is the only one that can come back a string
    # that merely looks like a list.
    some_evidence = [
        "2026-08-20T11:05:00Z WARN target-service: flag 'checkout-v2' toggled on",
        "2026-08-20T11:06:00Z ERROR target-service: request failed"
    ]

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        some_hypothesis = _a_determined_hypothesis(incident_id, some_evidence)
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .when(
                lambda: hypotheses.record(conn, some_hypothesis)
            ) \
            .then(
                the_stored_hypothesis_is(some_hypothesis)
            )


@pytest.mark.integration
def test_an_undetermined_hypothesis_comes_back_naming_no_cause() -> None:
    # Both nullable columns are null together. If either came back as a
    # default - 0.0, an empty string - the model's own validator would reject
    # the row on the way out, which is the failure this guards.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        an_unexplained_hypothesis = _an_undetermined_hypothesis(incident_id)
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)
        the_stored_hypothesis_names_no_cause = partial(
            _the_stored_hypothesis_names_no_cause, conn, incident_id
        )

        Scenario() \
            .when(
                lambda: hypotheses.record(conn, an_unexplained_hypothesis)
            ) \
            .then(all_of(
                the_stored_hypothesis_is(an_unexplained_hypothesis),
                the_stored_hypothesis_names_no_cause()
            ))


@pytest.mark.integration
def test_a_hypothesis_comes_back_naming_the_subject_it_blamed() -> None:
    # The record of an incident should say *what* was blamed, not only that
    # something was. It is also what a later phase reads to act - a subject
    # that survived the model and then died in the table would leave the
    # reasoning intact and the conclusion gone.
    some_flag = "monthly-spend-feature"

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        some_hypothesis = _a_determined_hypothesis(
            incident_id, ["some log line"], subject=some_flag
        )
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .when(
                lambda: hypotheses.record(conn, some_hypothesis)
            ) \
            .then(
                the_stored_hypothesis_is(some_hypothesis)
            )


@pytest.mark.integration
def test_a_hypothesis_comes_back_carrying_the_transition_it_blamed() -> None:
    # Two columns rather than one: a row keeping only the state it arrived at
    # records a position, and the page draws a change. Both have to survive the
    # table, or the model's own validator refuses the row on the way back out.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        some_hypothesis = _a_determined_hypothesis(
            incident_id,
            ["some log line"],
            subject="monthly-spend-feature",
            from_state="off",
            to_state="on"
        )
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .when(
                lambda: hypotheses.record(conn, some_hypothesis)
            ) \
            .then(
                the_stored_hypothesis_is(some_hypothesis)
            )


@pytest.mark.integration
def test_a_hypothesis_comes_back_naming_the_service_it_blamed() -> None:
    # The dynamic half of the column guard, and the field with the most riding
    # on surviving the table: a mitigation is *addressed* to this. A walk that
    # resumed against a row whose service had died would read a diagnosis about
    # a dependency and then restart the service the alert named, which is the
    # one thing this incident's mitigation must not do.
    the_dependency_that_is_slow = "io-pricing"

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        some_hypothesis = Hypothesis(
            incident_id=incident_id,
            summary="the pricing service is answering slowly and the shop waits",
            failure_mode=FailureMode.INTERNAL_DEPENDENCY_FAILURE,
            confidence=0.88,
            supporting_evidence=[Evidence(claim="some log line", at=None)],
            faulting_service=the_dependency_that_is_slow
        )
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .when(
                lambda: hypotheses.record(conn, some_hypothesis)
            ) \
            .then(
                the_stored_hypothesis_is(some_hypothesis)
            )


@pytest.mark.integration
def test_a_hypothesis_comes_back_at_the_rank_it_was_recorded_at() -> None:
    # An investigation that named several explanations wrote them down in its
    # own order, best first. Rows come back from a table in no order at all, so
    # that ordering only survives as data - and a rank that died in the table
    # would leave a walk trying the candidates in whatever order Postgres felt
    # like returning them.
    a_third_choice = 3

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        some_hypothesis = _a_determined_hypothesis(
            incident_id, ["some log line"], rank=a_third_choice
        )
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .when(
                lambda: hypotheses.record(conn, some_hypothesis)
            ) \
            .then(
                the_stored_hypothesis_is(some_hypothesis)
            )


@pytest.mark.integration
def test_a_hypothesis_comes_back_at_the_number_it_was_recorded_at() -> None:
    # The number the chat said the candidate by when it was formed, and the
    # walk page reads. Lost in the table, the page would count again - and a
    # count can say a number the chat never did.
    a_second_rounds_first = 3

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        some_hypothesis = _a_determined_hypothesis(
            incident_id, ["some log line"], number=a_second_rounds_first
        )
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .when(
                lambda: hypotheses.record(conn, some_hypothesis)
            ) \
            .then(
                the_stored_hypothesis_is(some_hypothesis)
            )


@pytest.mark.integration
def test_a_candidate_the_walk_reached_comes_back_carrying_what_happened_to_it() -> None:
    # A candidate is written down when the investigation forms it, before
    # anyone knows whether it holds. What the walk found out arrives later and
    # belongs on the same row: a list of explanations with no record of which
    # were tried is a list a human cannot read the incident from.
    some_result = "refuted"

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        a_candidate = _a_determined_hypothesis(incident_id, ["some log line"])
        a_hypothesis_was_recorded = partial(_a_hypothesis_was_recorded, conn)
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .given(
                calling(a_hypothesis_was_recorded(a_candidate))
            ) \
            .when(
                lambda: hypotheses.record_outcome(
                    conn, a_candidate.id, tested=True, result=some_result
                )
            ) \
            .then(
                the_stored_hypothesis_is(
                    a_candidate.model_copy(update={"tested": True, "result": some_result})
                )
            )


@pytest.mark.integration
def test_a_candidate_that_was_never_tried_comes_back_saying_why() -> None:
    # The gate refusing an action is not the candidate being wrong; it is the
    # candidate never having been put to the question. The row has to tell
    # those two apart, or an explanation nobody tested reads afterwards like
    # one that was tested and failed.
    some_reason = "no reversible action was proposed for this cause"

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        an_untried_candidate = _a_determined_hypothesis(incident_id, ["some log line"])
        a_hypothesis_was_recorded = partial(_a_hypothesis_was_recorded, conn)
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .given(
                calling(a_hypothesis_was_recorded(an_untried_candidate))
            ) \
            .when(
                lambda: hypotheses.record_outcome(
                    conn, an_untried_candidate.id, tested=False, result=some_reason
                )
            ) \
            .then(
                the_stored_hypothesis_is(
                    an_untried_candidate.model_copy(
                        update={"tested": False, "result": some_reason}
                    )
                )
            )


@pytest.mark.integration
def test_the_latest_hypothesis_for_an_incident_is_the_one_returned() -> None:
    # An incident can be investigated more than once; "latest" is what the
    # orchestrator reads back, so the order has to be the write order.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        the_first_hypothesis = _a_determined_hypothesis(incident_id, ["an early guess"])
        the_second_hypothesis = _a_determined_hypothesis(incident_id, ["a later guess"])
        a_hypothesis_was_recorded = partial(_a_hypothesis_was_recorded, conn)
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .given(
                calling(a_hypothesis_was_recorded(the_first_hypothesis)),
                # Each round ends before the next begins, as it does in a walk:
                # two rows from one transaction share their moment, and
                # nothing then says which came later.
                calling(conn.commit)
            ) \
            .when(
                lambda: hypotheses.record(conn, the_second_hypothesis)
            ) \
            .then(
                the_stored_hypothesis_is(the_second_hypothesis)
            )


@pytest.mark.integration
def test_the_best_candidate_of_a_verdict_is_the_one_returned() -> None:
    # A verdict carries its runners-up, and each candidate is written in its
    # own transaction, so the newest *row* of a verdict is its weakest - the
    # alternative that names no cause at all.
    #
    # "Latest" has to mean the newest round's best answer, not the newest row.
    # A reader handed the alternative is told the investigation determined
    # nothing, by an investigation that determined something and acted on it.
    dont_care_evidence = ["2026-08-20T11:06:00Z ERROR target-service: request failed"]

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        the_best_candidate = _a_determined_hypothesis(incident_id, dont_care_evidence)
        the_alternative_it_carried = _an_alternative_within(incident_id, rank=2)
        a_hypothesis_was_recorded = partial(_a_hypothesis_was_recorded, conn)
        the_stored_hypothesis_is = partial(_the_stored_hypothesis_is, conn, incident_id)

        Scenario() \
            .given(
                calling(a_hypothesis_was_recorded(the_best_candidate))
            ) \
            .when(
                lambda: hypotheses.record(conn, the_alternative_it_carried)
            ) \
            .then(
                the_stored_hypothesis_is(the_best_candidate)
            )


@pytest.mark.integration
def test_an_incident_with_no_hypothesis_has_none_to_return() -> None:
    with connect_from_env() as conn:
        Scenario() \
            .given(
                an_incident_nothing_concluded_about := an_incident_created_for(conn, _an_alert())
            ) \
            .when(
                lambda: hypotheses.get_latest_by_incident(
                    conn, an_incident_nothing_concluded_about
                )
            ) \
            .then(
                _no_hypothesis_came_back()
            )


@pytest.mark.integration
def test_every_candidate_of_an_incident_comes_back_in_the_order_it_was_formed() -> None:
    # `get_latest_by_incident` answers with one hypothesis, which is exactly the
    # shape that hides a walk: an incident resolved on its second candidate
    # looks, through that lens, like an incident with one candidate.
    #
    # By number, the order formed across rounds, and not by rank: a second
    # round's first ranks with the first round's first, and read by rank it
    # sits between the first round's own - so the number the chat said when it
    # was formed would name another candidate on the page. Not by when each was
    # written either: memory may put a round's runner-up first.
    with connect_from_env() as conn:
        a_candidate_recorded_for = partial(_a_candidate_recorded_for, conn)
        the_candidates_read_back_are = partial(_the_candidates_read_back_are, conn)

        incident_id = an_incident_created_for(conn, _an_alert())

        def two_rounds_are_recorded_out_of_order() -> None:
            a_candidate_recorded_for(incident_id, subject="third", rank=1, number=3)
            a_candidate_recorded_for(incident_id, subject="second", rank=2, number=2)
            a_candidate_recorded_for(incident_id, subject="first", rank=1, number=1)

        Scenario() \
            .when(
                two_rounds_are_recorded_out_of_order
            ) \
            .then(
                the_candidates_read_back_are(incident_id, ["first", "second", "third"])
            )


@pytest.mark.integration
def test_an_untried_candidate_comes_back_as_untried() -> None:
    # An incident resolved before its lowest-ranked candidates were reached
    # still has them, and the difference between "tried and refuted" and "never
    # reached" is the difference between a walk and a lucky guess.
    with connect_from_env() as conn:
        a_candidate_recorded_for = partial(_a_candidate_recorded_for, conn)
        the_candidate_ranked = partial(_the_candidate_ranked, conn)

        incident_id = an_incident_created_for(conn, _an_alert())
        tried = a_candidate_recorded_for(incident_id, subject="tried", rank=1)
        a_candidate_recorded_for(incident_id, subject="never reached", rank=2)

        Scenario() \
            .when(
                lambda: hypotheses.record_outcome(
                    conn, tried, tested=True, result="refuted"
                )
            ) \
            .then(all_of(
                the_candidate_ranked(incident_id, 1, tested=True, result="refuted"),
                the_candidate_ranked(incident_id, 2, tested=False, result=None)
            ))


@pytest.mark.integration
def test_an_incident_with_no_candidates_reads_as_empty_rather_than_missing() -> None:
    # An incident that escalated before forming a hypothesis is a real incident
    # with nothing to show, which is not the same as an unknown incident.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                incident_id
            ) \
            .when(
                lambda: hypotheses.get_all_by_incident(conn, incident_id)
            ) \
            .then(
                _the_candidates_read_back_are(conn, incident_id, [])
            )


@pytest.mark.integration
def test_evidence_written_in_an_older_shape_is_brought_up_before_it_is_read() -> None:
    # Read with the shapes of a release one step on: the row is at the shape
    # this release writes, which that release reads as one step behind. The
    # step keeps only the first piece, which no release would - so evidence
    # with one piece came through it.
    some_evidence = [
        "2026-08-20T11:05:00Z WARN target-service: flag 'checkout-v2' toggled on",
        "2026-08-20T11:06:00Z ERROR target-service: request failed"
    ]
    one_step_on = Shapes(upcasters={EVIDENCE: [_a_step_keeping_the_first_piece]})

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        some_hypothesis = _a_determined_hypothesis(incident_id, some_evidence)

        Scenario() \
            .given(
                calling(lambda: hypotheses.record(conn, some_hypothesis))
            ) \
            .when(
                lambda: hypotheses.get_all_by_incident(conn, incident_id, one_step_on)
            ) \
            .then(
                _the_evidence_read_back_is(some_hypothesis.supporting_evidence[:1])
            )


@pytest.mark.integration
@pytest.mark.parametrize("read", [
    hypotheses.get_all_by_incident, hypotheses.get_latest_by_incident
], ids=["every-candidate", "the-latest"])
def test_a_candidate_that_cannot_be_read_is_said_to_be_one(
    read: Callable[[psycopg.Connection, str], object]
) -> None:
    # Passed over, the incident's candidates would be told wrong.
    some_evidence = ["2026-08-20T11:06:00Z ERROR target-service: request failed"]

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(lambda: hypotheses.record(
                    conn, _a_determined_hypothesis(incident_id, some_evidence)
                )),
                calling(lambda: conn.execute(
                    "UPDATE hypothesis SET supporting_evidence = '[{}]' WHERE incident_id = %s",
                    (incident_id,)
                ))
            ) \
            .when(
                attempting(lambda: read(conn, incident_id))
            ) \
            .then(
                an_error_was_raised(RowUnreadable)
            )


@pytest.mark.integration
def test_a_candidate_formed_within_a_step_carries_that_step() -> None:
    # What a step run again from its checkpoint finds the candidates by that it
    # formed when it was interrupted, before it forms them again under ids of
    # their own.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        some_candidate = _a_determined_hypothesis(incident_id, ["some log line"])

        def it_is_formed_within_the_step() -> None:
            with within_step(SOME_STEP):
                hypotheses.record(conn, some_candidate)

        Scenario() \
            .when(
                it_is_formed_within_the_step
            ) \
            .then(
                _the_steps_formed_in_are(conn, incident_id, [SOME_STEP])
            )


@pytest.mark.integration
def test_a_candidate_formed_outside_any_step_is_kept_carrying_none() -> None:
    # Refusing one is the walk's writer's, not the table's: a candidate written
    # outside a walk belongs to no step, and no step run again takes it back.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        some_candidate = _a_determined_hypothesis(incident_id, ["some log line"])

        Scenario() \
            .when(
                lambda: hypotheses.record(conn, some_candidate)
            ) \
            .then(
                _the_steps_formed_in_are(conn, incident_id, [None])
            )


@pytest.mark.integration
def test_taking_a_step_back_takes_back_only_what_that_step_of_that_incident_formed() -> None:
    # The step after it, candidates no step formed, and another incident's step
    # of the same number all stand.
    with connect_from_env() as conn:
        a_candidate_formed_within = partial(_a_candidate_formed_within, conn)

        incident_id = an_incident_created_for(conn, _an_alert())
        another_incident_id = an_incident_created_for(conn, _an_alert())
        # Numbered in the order formed, because the steps are read back in the
        # candidates' order: the step after's candidate, then the step-less one.
        its_first, its_second, the_step_afters, a_step_less_ones = (
            A_FIRST_NUMBER + formed for formed in range(4)
        )
        what_the_step_formed = [
            _a_determined_hypothesis(incident_id, [], number=its_first),
            _a_determined_hypothesis(incident_id, [], number=its_second)
        ]

        Scenario() \
            .given(
                calling(lambda: a_candidate_formed_within(SOME_STEP, *what_the_step_formed)),
                calling(lambda: a_candidate_formed_within(
                    THE_STEP_AFTER,
                    _a_determined_hypothesis(incident_id, [], number=the_step_afters)
                )),
                calling(_a_hypothesis_was_recorded(
                    conn, _a_determined_hypothesis(incident_id, [], number=a_step_less_ones)
                )),
                calling(lambda: a_candidate_formed_within(
                    SOME_STEP, _a_determined_hypothesis(another_incident_id, [])
                ))
            ) \
            .when(
                lambda: hypotheses.delete_by_step(conn, incident_id, SOME_STEP)
            ) \
            .then(all_of(
                the_answer_was(len(what_the_step_formed)),
                _the_steps_formed_in_are(conn, incident_id, [THE_STEP_AFTER, None]),
                _the_steps_formed_in_are(conn, another_incident_id, [SOME_STEP])
            ))


@pytest.mark.integration
def test_a_step_that_formed_nothing_takes_nothing_back() -> None:
    # Every step but the investigator's, and the investigator's first attempt.
    nothing = 0

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(lambda: _a_candidate_formed_within(
                    conn, THE_STEP_AFTER, _a_determined_hypothesis(incident_id, [])
                ))
            ) \
            .when(
                lambda: hypotheses.delete_by_step(conn, incident_id, SOME_STEP)
            ) \
            .then(all_of(
                the_answer_was(nothing),
                _the_steps_formed_in_are(conn, incident_id, [THE_STEP_AFTER])
            ))


@pytest.mark.integration
def test_candidates_taken_back_and_rolled_back_by_their_caller_stand() -> None:
    # Committing is the caller's: the walk's discard of the lines and of the
    # candidates is one write, and half of it standing would leave candidates
    # no line formed, or lines naming candidates that are gone.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        the_candidate = _a_determined_hypothesis(incident_id, ["some log line"])

        Scenario() \
            .given(
                calling(lambda: _a_candidate_formed_within(conn, SOME_STEP, the_candidate)),
                calling(written_and_rolled_back(
                    conn, lambda: hypotheses.delete_by_step(conn, incident_id, SOME_STEP)
                ))
            ) \
            .when(
                lambda: hypotheses.get_latest_by_incident(conn, incident_id)
            ) \
            .then(
                the_answer_was(the_candidate)
            )


@pytest.mark.integration
def test_a_candidate_naming_a_failure_mode_only_a_newer_argus_knows_is_said_to_be_newer() -> None:
    # The likeliest new word there is. Asked before the evidence, which here
    # nobody can read: the release that knows the mode may read that as well.
    some_alert = Alert(service="kuki-service", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, some_alert)
        a_candidate = Hypothesis(incident_id=incident_id, summary="a deploy broke it",
                                 failure_mode=FailureMode.BAD_DEPLOYMENT, confidence=0.9,
                                 supporting_evidence=[])

        Scenario() \
            .given(
                calling(lambda: hypotheses.record(conn, a_candidate)),
                calling(lambda: conn.execute(
                    "UPDATE hypothesis SET failure_mode = 'a-word-yet-to-come', "
                    "       supporting_evidence = '{}' WHERE id = %s",
                    (a_candidate.id,)
                ))
            ) \
            .when(attempting(
                lambda: hypotheses.get_all_by_incident(conn, incident_id)
            )) \
            .then(
                an_error_was_raised(NewerShape)
            )


def _an_alert() -> Alert:
    return Alert(service="kuki-service", alert_name="HighErrorRate")


def _a_candidate_formed_within(conn: psycopg.Connection,
                               step: int,
                               *formed: Hypothesis) -> None:
    """Writes candidates as one step of a walk forms them."""
    with within_step(step):
        for candidate in formed:
            hypotheses.record(conn, candidate)


def _the_steps_formed_in_are(conn: psycopg.Connection,
                             incident_id: str,
                             expected: list[int | None]) -> Assertion[Any]:
    """The step each of the incident's candidates carries, in the order they
    were numbered - read with SQL of its own, since no reader of a candidate
    reads the column."""
    def assertion(_result: Any) -> bool:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT walk_step FROM hypothesis WHERE incident_id = %s ORDER BY number",
                (incident_id,)
            )
            formed_in = [row[0] for row in cursor.fetchall()]

        if formed_in != expected:
            raise AssertionError(
                f"Expected the candidates of [{incident_id}] to carry the steps "
                f"{expected}, they carried {formed_in}."
            )

        return True

    return assertion


def _no_hypothesis_came_back() -> Assertion[Hypothesis | None]:
    """That an incident nothing has concluded about says so with `None`.

    An absence rather than an undetermined hypothesis: those are two different
    facts, and only one of them means a model was asked. Every caller reads
    this with `is None`, so anything falsy-but-present would sail past the
    check and be rendered as a conclusion nobody reached.
    """
    def assertion(found: Hypothesis | None) -> bool:
        if found is not None:
            raise AssertionError(f"Expected no hypothesis to come back, got [{found}].")

        return True

    return assertion


@pytest.mark.integration
def test_a_candidate_the_walk_reached_leaves_no_column_of_its_row_empty() -> None:
    # A determined candidate the walk went on to test: a cause, a subject, the
    # states it moved between, the service blamed, the evidence it was formed
    # from, and what came of trying it. Every column the table has, in one row.
    #
    # Deliberately a row no investigation would produce. A flag toggle names a
    # flag and not a service, so nothing real fills both `subject` and
    # `faulting_service` - but what this case is for is that every column has a
    # writer, and a fixture split across two plausible rows could not say that
    # about either of them.
    some_evidence = ["2026-08-20T11:05:00Z WARN target-service: flag toggled on"]

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        the_candidate = _a_determined_hypothesis(
            incident_id,
            evidence=some_evidence,
            subject="monthly-spend-feature",
            from_state="off",
            to_state="on",
            faulting_service="io-pricing"
        )

        # Formed within a step, as a walk's candidates are: one formed outside
        # any carries no step, as asserted above.
        def it_is_recorded_and_then_tested() -> None:
            with within_step(SOME_STEP):
                hypotheses.record(conn, the_candidate)
            hypotheses.record_outcome(
                conn, the_candidate.id, tested=True, result="confirmed"
            )

        Scenario() \
            .when(
                it_is_recorded_and_then_tested
            ) \
            .then(
                no_column_is_empty(conn, "hypothesis", "incident_id", incident_id)
            )


@pytest.mark.integration
def test_a_hypothesis_rolled_back_by_its_caller_leaves_none_recorded() -> None:
    # Committing is the caller's. A candidate that committed on its own would
    # stand after its caller rolled back, and a later walk would try what no
    # investigation kept.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        dont_care_candidate = _a_determined_hypothesis(incident_id, ["some log line"])

        Scenario() \
            .given(
                calling(written_and_rolled_back(
                    conn, lambda: hypotheses.record(conn, dont_care_candidate)
                ))
            ) \
            .when(
                lambda: hypotheses.get_latest_by_incident(conn, incident_id)
            ) \
            .then(
                _no_hypothesis_came_back()
            )


@pytest.mark.integration
def test_an_outcome_rolled_back_by_its_caller_leaves_the_candidate_as_it_was() -> None:
    # Committing is the caller's. An outcome that committed on its own would
    # stand after its caller rolled back, and the candidate would read as tried
    # by a walk that rolled its trying back.
    dont_care_result = "refuted"

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        the_candidate = _a_determined_hypothesis(incident_id, ["some log line"])

        Scenario() \
            .given(
                calling(_a_hypothesis_was_recorded(conn, the_candidate)),
                calling(written_and_rolled_back(
                    conn, lambda: hypotheses.record_outcome(
                        conn, the_candidate.id, tested=True, result=dont_care_result
                    )
                ))
            ) \
            .when(
                lambda: hypotheses.get_latest_by_incident(conn, incident_id)
            ) \
            .then(
                the_answer_was(the_candidate)
            )


def _a_determined_hypothesis(incident_id: str,
                             evidence: list[str],
                             subject: str | None = None,
                             rank: int = 1,
                             number: int = 1,
                             from_state: str | None = None,
                             to_state: str | None = None,
                             faulting_service: str | None = None) -> Hypothesis:
    return Hypothesis(
        incident_id=incident_id,
        summary="a feature flag was toggled on just before the errors began",
        failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
        confidence=0.94,
        supporting_evidence=[Evidence(claim=cited, at=None) for cited in evidence],
        subject=subject,
        rank=rank,
        number=number,
        from_state=from_state,
        to_state=to_state,
        faulting_service=faulting_service
    )


def _an_undetermined_hypothesis(incident_id: str) -> Hypothesis:
    return Hypothesis(
        incident_id=incident_id,
        summary="no cause determined from the evidence retrieved",
        failure_mode=None,
        confidence=None,
        supporting_evidence=[Evidence(
            claim="2026-08-20T11:06:00Z ERROR target-service: request failed", at=None
        )]
    )


def _an_alternative_within(incident_id: str, rank: int) -> Hypothesis:
    """A runner-up of the same verdict - a competing account of one evidence set.

    Ranked below the answer it accompanies and written after it, as a verdict's
    candidates are, which is exactly what makes it the newest row and the wrong
    answer to "the latest hypothesis".
    """
    return Hypothesis(
        incident_id=incident_id,
        summary="an alternative reading of the same evidence",
        failure_mode=None,
        confidence=None,
        supporting_evidence=[],
        rank=rank
    )


def _a_hypothesis_was_recorded(
    conn: psycopg.Connection, hypothesis: Hypothesis
) -> Callable[[], None]:
    def step() -> None:
        hypotheses.record(conn, hypothesis)

    return step


def _the_stored_hypothesis_is(
    conn: psycopg.Connection, incident_id: str, expected: Hypothesis
) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        stored = hypotheses.get_latest_by_incident(conn, incident_id)

        if stored is None:
            raise AssertionError(f"No hypothesis found for incident [{incident_id}].")

        if stored != expected:
            raise AssertionError(f"Expected [{expected!r}], got [{stored!r}].")

        return True

    return assertion


def _the_stored_hypothesis_names_no_cause(
    conn: psycopg.Connection, incident_id: str
) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        stored = hypotheses.get_latest_by_incident(conn, incident_id)

        if stored is None:
            raise AssertionError(f"No hypothesis found for incident [{incident_id}].")

        if stored.failure_mode is not None or stored.confidence is not None:
            raise AssertionError(
                f"Expected no cause and no confidence, got "
                f"failure_mode=[{stored.failure_mode!r}], confidence=[{stored.confidence!r}]."
            )

        return True

    return assertion


def _a_candidate_recorded_for(conn: psycopg.Connection,
                              incident_id: str,
                              subject: str,
                              rank: int,
                              number: int = 1) -> str:
    """One candidate of a verdict, written down and identified by its id.

    Built from the same hypothesis the rest of this file uses, with no evidence
    and a subject of its own: what these tests are about is the rank a candidate
    was recorded at and what became of it, and evidence would be a second thing
    the assertions could accidentally be reading.
    """
    candidate = _a_determined_hypothesis(incident_id, evidence=[], subject=subject, rank=rank,
                                         number=number)
    hypotheses.record(conn, candidate)

    return candidate.id


def _the_candidates_read_back_are(conn: psycopg.Connection,
                                  incident_id: str,
                                  subjects: list[str]) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        found = [
            candidate.subject
            for candidate in hypotheses.get_all_by_incident(conn, incident_id)
        ]

        if found != subjects:
            raise AssertionError(f"Expected candidates {subjects}, got {found}.")

        return True

    return assertion


def _the_candidate_ranked(conn: psycopg.Connection,
                          incident_id: str,
                          rank: int,
                          *, tested: bool,
                          result: str | None) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        candidate = next(
            found
            for found in hypotheses.get_all_by_incident(conn, incident_id)
            if found.rank == rank
        )

        if candidate.tested is not tested:
            raise AssertionError(
                f"Expected rank {rank} tested={tested}, got {candidate.tested}."
            )

        if candidate.result != result:
            raise AssertionError(
                f"Expected rank {rank} result={result!r}, got {candidate.result!r}."
            )

        return True

    return assertion


def _a_step_keeping_the_first_piece(raw: Stored) -> Stored:
    """Passes on anything it cannot keep a piece of, as a shipped step does."""
    if not isinstance(raw, list):
        return raw

    return raw[:1]


def _the_evidence_read_back_is(expected: list[Evidence]) -> Assertion[list[Hypothesis]]:
    def assertion(read_back: list[Hypothesis]) -> bool:
        evidence = [hypothesis.supporting_evidence for hypothesis in read_back]

        if evidence != [expected]:
            raise AssertionError(
                f"Expected one candidate read back on {expected}, got {evidence}."
            )

        return True

    return assertion
