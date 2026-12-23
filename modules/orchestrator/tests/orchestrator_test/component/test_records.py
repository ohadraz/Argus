"""That a decision and the account of it are one write.

The incident tables record what Argus concluded; the event stream is what a
human reads the incident from. Written separately they can disagree: a crash
between the two leaves a mitigation nobody can see, or a line about a decision
that was never recorded.

So they share a transaction. What that must not cost is the promise in §4
principle 8 - publishing cannot fail the work it describes - which is why the
narration is written inside a savepoint of its own: it commits with the
transition, and it fails alone.

The same holds for a step run again taking back what its interrupted attempt
wrote: the rows go and the line saying so is written in one write.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Final

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from core import utc_now
from core.models import (
    Actor,
    Alert,
    Hypothesis,
    IncidentStatus,
    Meaning,
    Standing,
    ThreadMessage,
    Weighing,
)
from incident_events import (
    ActionTaken,
    ExecutiveSynopsisWithheld,
    ExecutiveSynopsisWritten,
    IncidentEvent,
    LeadWeighed,
    PostmortemWritten,
    Publisher,
    StatusChanged,
    StepRunAgain,
    VerdictReached,
)
from incident_memory.filing import UnreadableRecord, get_undelivered
from incident_memory.records import RememberedIncident
from incident_record import within_step
from incident_record.publishing import events_into_connection
from incident_record.repository import (
    conversation,
    events,
    hypotheses,
    incidents,
    synopses,
    taken_actions,
)
from mitigation_contract import (
    REVERT_FEATURE_FLAG,
    ActionIdentity,
    ActionProgress,
    AlreadyClaimed,
    ClaimAnswer,
    Claimed,
    FlagUndo,
    Planned,
    SubjectOpen,
    UndoDescriptor,
    Undone,
    Verdict,
    WhatArgusDid,
    WhatWasTried,
)
from orchestrator.records import Records
from orchestrator.walk.ports import ClaimedAction
from postgres import connect_from_env
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument
from postmortem_writing import said_off_the_page
from psycopg import Connection

from orchestrator_test.framework.builders import a_determined_hypothesis, a_lead, reverting

DONT_CARE_ACTOR = Actor.MITIGATION
DONT_CARE_ACTION: Final = REVERT_FEATURE_FLAG
SOME_STATUS = IncidentStatus.MITIGATING

DONT_CARE_ALERT = Alert(service="kuki-service", alert_name="HighErrorRate")
DONT_CARE_FLAG = "dont-care-flag"
# What the watch found that left a change owing its put-back, in its words.
SOME_FINDING = "the rule that fired was still firing when the time it allows ran out"
DONT_CARE_UNDO_DESCRIPTOR = FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True)
DONT_CARE_WORDS = "the kuki flag was flipped at noon"
DONT_CARE_OTHER_WORDS = "it is the database again"

# How the record says an action's change stands, in the write-up's words.
PUT_BACK = "put back when it did not help"
STILL_IN_PLACE = "still in place"

# Who the cases read what waits to be delivered as: no deliverer, so nothing is
# parked for it.
A_READER_THAT_PARKS_NOTHING = "the walk's suite"
# Whose collection the cases ask after: any model's, since no deliverer runs
# here and every collection is still owed what the walk filed.
SOME_EMBEDDING_MODEL = "some-embedding-model"

# The step of the walk a case's interrupted attempt was, and one the walk took
# before it - whose rows stand.
SOME_STEP = 5
AN_EARLIER_STEP = SOME_STEP - 1
# The step's name in the walk, which the line saying it was run again carries.
SOME_NODE = "investigator"


@pytest.mark.component
def test_a_transition_survives_a_narration_that_could_not_be_written(
    a_clean_database: None
) -> None:
    # The half that must not regress. An account that could take a mitigation
    # down with it would make the story load-bearing, and the story is never
    # load-bearing: the flag is already off in production by the time this row
    # is written, and losing it loses the only record of how to put it back.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    records = Records(connect_from_env, publisher_for=lambda dont_care_conn: _nobody_can_write)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: records.transition(
                incident_id,
                SOME_STATUS,
                narrating=_a_status_change_for(incident_id, SOME_STATUS)
            )
        ) \
        .then(all_of(
            _the_incident_is(incident_id, SOME_STATUS),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_a_transition_that_ends_an_incident_ends_it_at_the_moment_it_is_narrated(
    a_clean_database: None
) -> None:
    # The summary said Argus stopped a second before the line saying it had:
    # the row's end was the database's transaction start.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_narration := _a_status_change_for(incident_id, IncidentStatus.ESCALATED)
        ) \
        .when(
            lambda: records.transition(incident_id, IncidentStatus.ESCALATED,
                                       narrating=a_narration)
        ) \
        .then(
            _the_incident_ended_at(incident_id, a_narration.at)
        )


@pytest.mark.component
def test_a_transition_is_not_durable_before_the_line_that_narrates_it(
    a_clean_database: None
) -> None:
    # The other half, and the whole reason the event table lives in this
    # database: one transaction, so there is no moment at which a reader sees a
    # decision that nothing yet accounts for. Asserted from a second connection
    # asked *while* the narration is being written - the only vantage point
    # from which two writes and one write look different.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    seen_mid_write: list[IncidentStatus] = []

    records = Records(
        connect_from_env,
        publisher_for=lambda conn: _a_publisher_that_looks_from_outside(
            seen_mid_write, events_into_connection(conn)
        )
    )

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: records.transition(
                incident_id,
                SOME_STATUS,
                narrating=_a_status_change_for(incident_id, SOME_STATUS)
            )
        ) \
        .then(all_of(
            _nothing_outside_saw(seen_mid_write, SOME_STATUS),
            _the_incident_is(incident_id, SOME_STATUS),
            _the_narration_records(incident_id, SOME_STATUS)
        ))


@pytest.mark.component
def test_a_withdrawn_incident_is_neither_moved_nor_said_to_have_moved(
    a_clean_database: None
) -> None:
    # The step that finished after a person withdrew the incident. Its status is
    # not written, and neither is the line about it: a stream saying the
    # incident went on to be mitigated would be the account disagreeing with
    # the row it accounts for.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        incidents.withdraw(conn, incident_id, at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: records.transition(
                incident_id,
                SOME_STATUS,
                narrating=_a_status_change_for(incident_id, SOME_STATUS)
            )
        ) \
        .then(all_of(
            _the_transition_reported(expected=False),
            _the_incident_is(incident_id, IncidentStatus.WITHDRAWN),
            _the_stream_never_said(incident_id, SOME_STATUS)
        ))


@pytest.mark.component
def test_a_verdict_is_not_durable_before_the_line_that_narrates_it(
    a_clean_database: None
) -> None:
    # The same rule where the fact is what the action settled rather than where
    # the incident stands. An outcome recorded and not yet narrated is a verdict
    # a reader would find with nothing beside it saying what reached it.
    some_outcome = Verdict.CONFIRMED

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(
            conn,
            incident_id,
            hypothesis_id=a_candidate.id,
            action_type=DONT_CARE_ACTION,
            subject=DONT_CARE_FLAG,
            at=utc_now()
        )

    seen_mid_write: list[str | None] = []

    records = Records(
        connect_from_env,
        publisher_for=lambda conn: _a_publisher_that_looks_at_the_action(
            seen_mid_write, incident_id, a_candidate.id, events_into_connection(conn)
        )
    )

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.complete_action(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=some_outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                left_behind_known=True,
                narrating=VerdictReached(
                    incident_id=incident_id,
                    hypothesis_id=a_candidate.id,
                    outcome=some_outcome
                )
            )
        ) \
        .then(all_of(
            _nothing_outside_saw_the_outcome(seen_mid_write, some_outcome),
            _the_action_records_the_outcome(incident_id, a_candidate.id, some_outcome),
            _the_narration_reports_the_verdict(incident_id, some_outcome)
        ))


@pytest.mark.component
def test_a_verdict_survives_a_narration_that_could_not_be_written(
    a_clean_database: None
) -> None:
    # The savepoint, from the side that costs something. The flag has already
    # been put back or left as it was by the time this row is written, and the
    # verdict is what says which - losing it to a sentence nobody could write
    # would make the account load-bearing (spec §4 principle 8).
    some_outcome = Verdict.REFUTED

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(
            conn,
            incident_id,
            hypothesis_id=a_candidate.id,
            action_type=DONT_CARE_ACTION,
            subject=DONT_CARE_FLAG,
            at=utc_now()
        )

    records = Records(connect_from_env, publisher_for=lambda dont_care_conn: _nobody_can_write)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.complete_action(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=some_outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                left_behind_known=True,
                narrating=VerdictReached(
                    incident_id=incident_id,
                    hypothesis_id=a_candidate.id,
                    outcome=some_outcome
                )
            )
        ) \
        .then(all_of(
            _the_action_records_the_outcome(incident_id, a_candidate.id, some_outcome),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_a_verdict_keeps_whether_its_put_back_restored_the_reconciliation(
    a_clean_database: None
) -> None:
    # A put-back not established may have left either half: the row keeps
    # whether the sync came back, beside what putting it back did.
    some_outcome = Verdict.ESCALATED

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(
            conn,
            incident_id,
            hypothesis_id=a_candidate.id,
            action_type=DONT_CARE_ACTION,
            subject=DONT_CARE_FLAG,
            at=utc_now()
        )

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.complete_action(
                incident_id,
                hypothesis_id=a_candidate.id,
                outcome=some_outcome,
                undo_descriptor=DONT_CARE_UNDO_DESCRIPTOR,
                left_behind_known=True,
                undone=Undone.NOT_ESTABLISHED,
                reconciliation_put_back=True,
                narrating=VerdictReached(
                    incident_id=incident_id,
                    hypothesis_id=a_candidate.id,
                    outcome=some_outcome
                )
            )
        ) \
        .then(
            _the_action_keeps_its_reconciliation_as(incident_id, a_candidate.id, expected=True)
        )


@pytest.mark.component
def test_a_change_made_is_on_the_claim_for_anybody_who_reads_it_next(
    a_clean_database: None
) -> None:
    # Written before the wait so that a worker dying during it leaves the change
    # on record - which is only so if it is committed by the time the wait
    # begins, and so seen from another connection.
    some_flag = "monthly-spend-feature"
    some_way_back = FlagUndo(flag=some_flag, was_enabled=True)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=some_flag,
                            at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.advance_action(incident_id, hypothesis_id=a_candidate.id,
                                           to=ActionProgress.PERFORMED,
                                           undo_descriptor=some_way_back)
        ) \
        .then(all_of(
            _the_action_is_seen_as(incident_id, ActionProgress.PERFORMED, some_way_back),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_a_claim_found_by_a_resumed_walk_says_how_far_it_got(
    a_clean_database: None
) -> None:
    # What the resumed walk decides on: a change already told as made needs
    # nobody asked about it.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                            at=utc_now())
        taken_actions.advance(conn, incident_id, hypothesis_id=a_candidate.id,
                              to=ActionProgress.PERFORMED, undo_descriptor=None)

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.claimed_action(incident_id, hypothesis_id=a_candidate.id)
        ) \
        .then(
            _it_got_as_far_as(ActionProgress.PERFORMED)
        )


@pytest.mark.component
def test_a_claim_won_answers_with_the_row_it_wrote(a_clean_database: None) -> None:
    # The id the walk marks the action's writes with, which is only worth
    # anything if it is the row's own.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.claim_action(incident_id, hypothesis_id=a_candidate.id,
                                         action_type=DONT_CARE_ACTION,
                                         subject=DONT_CARE_FLAG, at=utc_now())
        ) \
        .then(
            _the_id_of_the_row_for(incident_id, a_candidate.id)
        )


@pytest.mark.component
def test_a_claim_lost_to_an_earlier_attempt_answers_with_no_row(
    a_clean_database: None
) -> None:
    # The row is the earlier attempt's: a walk handed its id would mark its
    # writes as somebody else's action.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                            at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.claim_action(incident_id, hypothesis_id=a_candidate.id,
                                         action_type=DONT_CARE_ACTION,
                                         subject=DONT_CARE_FLAG, at=utc_now())
        ) \
        .then(
            _no_row_was_answered()
        )


@pytest.mark.component
def test_a_claim_on_a_subject_another_incident_holds_open_answers_naming_it(
    a_clean_database: None
) -> None:
    # The repository's answer reaches the walk as it was given: which incident
    # holds the subject open is what the walk says to a person.
    with connect_from_env() as conn:
        holding_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        its_candidate = a_determined_hypothesis(holding_incident_id)
        hypotheses.record(conn, its_candidate)
        taken_actions.claim(conn, holding_incident_id, hypothesis_id=its_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                            at=utc_now())
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.claim_action(incident_id, hypothesis_id=a_candidate.id,
                                         action_type=DONT_CARE_ACTION,
                                         subject=DONT_CARE_FLAG, at=utc_now())
        ) \
        .then(
            the_answer_was(SubjectOpen(open_in=holding_incident_id))
        )


@pytest.mark.component
def test_a_claim_found_by_a_resumed_walk_names_its_row(a_clean_database: None) -> None:
    # A resumed walk that acts again acts for the earlier attempt's row, and
    # marks its writes with it - so the row has to come back with the claim.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                            at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.claimed_action(incident_id, hypothesis_id=a_candidate.id)
        ) \
        .then(
            _it_names_the_row_for(incident_id, a_candidate.id)
        )


@pytest.mark.component
def test_a_weighing_is_kept_on_the_lead_and_said(
    a_clean_database: None
) -> None:
    # Kept on the row, because the row is what a later round, Code-Fix and the
    # postmortem read a lead's standing from; and said, because the person who
    # wrote it is owed an answer in the thread they wrote in.
    some_weighing = Weighing(standing=Standing.SUPPORTED, reason="the flag history agrees")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    a_lead_written = _a_lead_written_in(incident_id, DONT_CARE_WORDS)
    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_weighed_lead := a_lead_written.model_copy(update={"weighing": some_weighing})
        ) \
        .when(
            lambda: records.weighing(a_weighed_lead)
        ) \
        .then(all_of(
            _the_lead_stands(a_lead_written, some_weighing),
            _the_narration_reports_the_weighing(incident_id, some_weighing)
        ))


@pytest.mark.component
def test_a_weighing_survives_a_narration_that_could_not_be_written(
    a_clean_database: None
) -> None:
    # The work, from the side the sentence must never cost. A standing lost to
    # an event nobody could write would be a lead the next round shows as never
    # weighed, and Code-Fix reads as unweighed (spec §4 principle 8).
    some_weighing = Weighing(standing=Standing.REFUTED, reason="the database answered throughout")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    a_lead_written = _a_lead_written_in(incident_id, DONT_CARE_OTHER_WORDS)
    records = Records(connect_from_env, publisher_for=lambda dont_care_conn: _nobody_can_write)

    Scenario() \
        .given(
            a_weighed_lead := a_lead_written.model_copy(update={"weighing": some_weighing})
        ) \
        .when(
            lambda: records.weighing(a_weighed_lead)
        ) \
        .then(all_of(
            _the_lead_stands(a_lead_written, some_weighing),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_a_lead_nobody_weighed_is_refused_rather_than_said_to_be_weighed(
    a_clean_database: None
) -> None:
    # A lead with no standing has nothing to keep, and an event saying it was
    # weighed would tell its writer something nobody concluded.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    a_lead_written = _a_lead_written_in(incident_id, DONT_CARE_WORDS)
    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_lead_written
        ) \
        .when(
            attempting(lambda: records.weighing(a_lead_written))
        ) \
        .then(all_of(
            an_error_was_raised(ValueError),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
def test_the_leads_read_are_what_people_told_this_incident(
    a_clean_database: None
) -> None:
    # Another incident's thread is somebody else's conversation, and a lead
    # from it would have the model weighing what was said about a different
    # fault.
    some_ts = "1760000100.000200"
    some_other_ts = "1760000200.000300"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        another_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    a_lead_here = _a_lead_written_in(incident_id, DONT_CARE_WORDS, ts=some_ts)
    _a_lead_written_in(another_incident_id, DONT_CARE_OTHER_WORDS, ts=some_other_ts)
    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: records.leads(incident_id)
        ) \
        .then(
            _the_leads_are([a_lead_here])
        )


@pytest.mark.component
def test_a_write_up_is_said_by_its_summary_as_it_reads_off_the_page_with_its_cause(
    a_clean_database: None
) -> None:
    # Said in a channel, the summary's "(C1)" leads nowhere: there is no row
    # there for it to name. The cause in plain words travels beside it, as the
    # part of it a reader scanning a list of endings is looking for.
    some_cause = "A flag change turned off the fallback checkout relies on."
    some_summary = (f"{some_cause} Argus did not test the first candidate it formed (C1): "
                    f"it was held back.")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_document := _a_document_saying(some_cause, some_summary)
        ) \
        .when(
            lambda: records.postmortem(incident_id, a_document)
        ) \
        .then(
            _the_write_up_was_said(incident_id, some_cause,
                                   said_off_the_page(a_document.executive_summary or ""))
        )


@pytest.mark.component
def test_a_synopsis_with_an_overview_is_stored_and_said_written(
    a_clean_database: None
) -> None:
    # Said with no word of it: the synopsis shows pay, and the timeline is for
    # everyone.
    some_overview = "Checkout failed for 7m 12s."

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_synopsis := ExecutiveSynopsisDocument(overview=some_overview)
        ) \
        .when(
            lambda: records.synopsis(incident_id, a_synopsis)
        ) \
        .then(all_of(
            _the_synopsis_stored_is(incident_id, a_synopsis),
            _said_written_once(incident_id)
        ))


@pytest.mark.component
def test_a_synopsis_given_up_is_stored_without_an_overview_and_said_withheld_with_why(
    a_clean_database: None
) -> None:
    # Nothing is sent for it, so the timeline is where anybody waiting for one
    # finds out why.
    some_reason = "the overview was refused twice"

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_synopsis := ExecutiveSynopsisDocument(overview=None, withheld_because=some_reason)
        ) \
        .when(
            lambda: records.synopsis(incident_id, a_synopsis)
        ) \
        .then(all_of(
            _the_synopsis_stored_is(incident_id, a_synopsis),
            _said_withheld_once_because(incident_id, some_reason)
        ))


@pytest.mark.component
def test_what_an_incident_tried_is_filed_for_the_store_to_be_given(
    a_clean_database: None
) -> None:
    # The walk's one write to long-term memory, and a row rather than the store:
    # a row is a write the fence can refuse for a run a newer claim holds, and
    # the store is filled from the rows by a process of its own.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_record := _a_record_of(incident_id)
        ) \
        .when(
            lambda: records.memory(a_record)
        ) \
        .then(
            _it_waits_to_be_delivered(a_record)
        )


@pytest.mark.component
def test_what_argus_did_is_each_judged_action_with_whether_its_change_still_stands(
    a_clean_database: None
) -> None:
    # What Code-Fix is told an incident did. A revert said as refuted and no
    # more reads as a flag still off, when Mitigation put it back on finding it
    # did not help - so each action carries its standing, in the words the
    # write-up says it in. In the order taken, whatever order the rows were
    # written in. An action that reached no verdict says nothing about the
    # cause, and is left out; another incident's is about a different fault.
    some_moment = datetime(2026, 9, 27, 9, 25, tzinfo=UTC)
    some_step = timedelta(minutes=2)
    some_flag_that_did_not_help = "kuki-flag"
    some_flag_of_another_incident = "tuki-flag"
    some_flag_that_settled_nothing = "buki-flag"
    some_flag_that_helped = "muki-flag"
    # Taken in the order the expected list names them, and written in another.
    taken_first = some_moment
    taken_elsewhere = taken_first + some_step
    taken_unjudged = taken_elsewhere + some_step
    taken_last = taken_unjudged + some_step

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=some_moment)
        another_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=some_moment)

    _a_revert_reaching(incident_id, some_flag_that_helped, Verdict.CONFIRMED, at=taken_last)
    _a_revert_reaching(incident_id, some_flag_that_settled_nothing, Verdict.ESCALATED,
                       at=taken_unjudged)
    _a_revert_reaching(incident_id, some_flag_that_did_not_help, Verdict.REFUTED,
                       at=taken_first, undone=Undone.RESTORED)
    _a_revert_reaching(another_incident_id, some_flag_of_another_incident, Verdict.REFUTED,
                       at=taken_elsewhere, undone=Undone.RESTORED)
    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            incident_id
        ) \
        .when(
            lambda: records.what_argus_did(incident_id)
        ) \
        .then(
            _argus_did([
                WhatArgusDid(identity=reverting(some_flag_that_did_not_help),
                             verdict=Verdict.REFUTED,
                             standing=PUT_BACK),
                WhatArgusDid(identity=reverting(some_flag_that_helped),
                             verdict=Verdict.CONFIRMED,
                             standing=STILL_IN_PLACE)
            ])
        )


def _a_revert_reaching(incident_id: str,
                       flag: str,
                       verdict: Verdict,
                       *,
                       at: datetime,
                       undone: Undone | None = None) -> None:
    """A revert of `flag`, taken at `at` for a candidate of its own, and what it
    came to."""
    candidate = a_determined_hypothesis(incident_id)

    with connect_from_env() as conn:
        hypotheses.record(conn, candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=candidate.id,
                            action_type=REVERT_FEATURE_FLAG, subject=flag, at=at)
        taken_actions.complete(conn, incident_id, hypothesis_id=candidate.id,
                               outcome=verdict,
                               undo_descriptor=FlagUndo(flag=flag, was_enabled=True),
                               left_behind_known=True,
                               undone=undone)


def _argus_did(expected: list[WhatArgusDid]) -> Assertion[list[WhatArgusDid]]:
    def assertion(done: list[WhatArgusDid]) -> bool:
        if done != expected:
            raise AssertionError(
                f"Expected the record to say Argus did {expected}, and it said {done}."
            )

        return True

    return assertion


def _a_record_of(incident_id: str) -> RememberedIncident:
    """What an incident tried, as a finished walk composes it - of the alert
    every incident here is opened for."""
    dont_care_description = "checkout began failing after a flag was switched on"

    return RememberedIncident(
        incident_id=incident_id,
        described_as=dont_care_description,
        service=DONT_CARE_ALERT.service,
        alert_name=DONT_CARE_ALERT.alert_name,
        tried=[
            WhatWasTried(
                identity=ActionIdentity(action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG),
                verdict=Verdict.REFUTED
            )
        ]
    )


def _it_waits_to_be_delivered(record: RememberedIncident) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        expected = [record]

        # One more than is expected, so a record filed twice is read back twice.
        with connect_from_env() as conn:
            # One that cannot be read is listed as what stopped it.
            waiting = [filed if isinstance(filed, UnreadableRecord) else filed.record
                       for filed in get_undelivered(conn, limit=len(expected) + 1,
                                                    deliverer=A_READER_THAT_PARKS_NOTHING,
                                                    embedded_with=SOME_EMBEDDING_MODEL)]

        if waiting != expected:
            raise AssertionError(
                f"Expected [{record}] filed and waiting to be delivered, and the "
                f"record holds {waiting}."
            )

        return True

    return assertion


def _a_document_saying(cause: str, summary: str) -> PostmortemDocument:
    """A write-up whose cause and summary are these, and nothing else of it
    measured."""
    dont_care_root_cause = "a flag toggle disabled the checkout fallback"

    return PostmortemDocument(
        root_cause=dont_care_root_cause,
        cause_in_plain_words=cause,
        executive_summary=summary,
        customer_loss_estimate=None,
        estimate_currency=None,
        engineer_minutes=None,
        responders=None,
        tokens_spent=None,
        assumptions=[]
    )


def _the_write_up_was_said(incident_id: str,
                           cause: str,
                           summary: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            narrated = events.get_by_incident(conn, incident_id)

        said = [(event.cause_in_plain_words, event.executive_summary)
                for event in narrated
                if isinstance(event, PostmortemWritten)]

        if said != [(cause, summary)]:
            raise AssertionError(
                f"Expected the stream to say the postmortem was written once, by the "
                f"cause [{cause}] and the summary [{summary}], and it said {said}."
            )

        return True

    return assertion


def _the_synopsis_stored_is(incident_id: str,
                            expected: ExecutiveSynopsisDocument) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            stored = synopses.get_by_incident(conn, incident_id)

        kept = (stored.model_dump(include=set(ExecutiveSynopsisDocument.model_fields))
                if stored is not None else None)
        if kept != expected.model_dump():
            raise AssertionError(f"Expected the synopsis {expected.model_dump()} stored, "
                                 f"and the record holds {kept}.")

        return True

    return assertion


def _the_synopsis_lines_of(incident_id: str) -> list[IncidentEvent]:
    """What the stream says of the incident's synopsis."""
    with connect_from_env() as conn:
        narrated = events.get_by_incident(conn, incident_id)

    return [event for event in narrated
            if isinstance(event, ExecutiveSynopsisWritten | ExecutiveSynopsisWithheld)]


def _said_written_once(incident_id: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        said = _the_synopsis_lines_of(incident_id)
        if [type(event) for event in said] != [ExecutiveSynopsisWritten]:
            raise AssertionError(f"Expected the stream to say the synopsis was written "
                                 f"once, and it said {said}.")

        return True

    return assertion


def _said_withheld_once_because(incident_id: str, reason: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        said = _the_synopsis_lines_of(incident_id)
        reasons = [event.reason for event in said
                   if isinstance(event, ExecutiveSynopsisWithheld)]
        if len(said) != 1 or reasons != [reason]:
            raise AssertionError(f"Expected the stream to say the synopsis was withheld "
                                 f"once, because [{reason}], and it said {said}.")

        return True

    return assertion


def _a_lead_written_in(incident_id: str,
                       words: str,
                       ts: str | None = None) -> ThreadMessage:
    """A message a person wrote in the incident's thread, on the record and
    understood as information - the one `a_lead` names by default, unless `ts`
    names another."""
    written = a_lead(words) if ts is None else a_lead(words, ts=ts)
    lead = written.model_copy(update={"incident_id": incident_id})

    with connect_from_env() as conn:
        conversation.write(conn, lead)
        conversation.understood(conn, lead.message, Meaning.INFORMATION)

    return lead


def _nobody_can_write(dont_care_event: IncidentEvent) -> None:
    """A subscriber having the worst day it can have."""
    raise RuntimeError("the event store refused the write")


def _a_status_change_for(incident_id: str,
                         status: IncidentStatus) -> StatusChanged:
    dont_care_detail = "shuki tuki"
    return StatusChanged(
        incident_id=incident_id,
        to_status=status,
        detail=dont_care_detail
    )


def _the_incident_is(incident_id: str, status: IncidentStatus) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.status != status:
            raise AssertionError(
                f"Expected the incident to be [{status}], got [{incident.status}]."
            )

        return True

    return assertion


def _the_incident_ended_at(incident_id: str, moment: datetime) -> Assertion[bool]:
    def assertion(_moved: object) -> bool:
        with connect_from_env() as conn:
            incident = incidents.get(conn, incident_id)

        ended_at = incident.ended_at if incident is not None else None
        if ended_at != moment:
            raise AssertionError(
                f"Expected the incident to end at [{moment}], got [{ended_at}]."
            )

        return True

    return assertion


def _nothing_was_narrated(incident_id: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            narrated = events.get_by_incident(conn, incident_id)

        if narrated:
            raise AssertionError(
                f"Expected a refused narration to leave no event behind, got "
                f"{[type(event).__name__ for event in narrated]}."
            )

        return True

    return assertion


def _the_narration_records(incident_id: str,
                           status: IncidentStatus) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            narrated = events.get_by_incident(conn, incident_id)

        told = [event.to_status
                for event in narrated
                if isinstance(event, StatusChanged)]

        if status not in told:
            raise AssertionError(
                f"Expected the stream to say the incident reached [{status}], got "
                f"{told}."
            )

        return True

    return assertion


def _nothing_outside_saw(seen: list[IncidentStatus],
                         status: IncidentStatus) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        if not seen:
            raise AssertionError(
                "Expected the narration to have been written at all - nothing "
                "looked from outside, so nothing was asserted."
            )

        if status in seen:
            raise AssertionError(
                f"Expected a reader outside the transaction to see no [{status}] "
                f"while it was still being written, got {seen}."
            )

        return True

    return assertion


def _a_publisher_that_looks_from_outside(seen: list[IncidentStatus],
                                         then_publishing: Publisher) -> Publisher:
    """Reads the incident from a second connection while the first is still
    holding the transition open, then lets the real subscriber write."""
    def publisher(event: IncidentEvent) -> None:
        with connect_from_env() as another_connection:
            looking = incidents.get(another_connection, event.incident_id)

            if looking is None:
                raise AssertionError(
                    f"No incident found with id [{event.incident_id}] to look at."
                )

            seen.append(looking.status)

        then_publishing(event)

    return publisher


def _a_publisher_that_looks_at_the_action(seen: list[str | None],
                                          incident_id: str,
                                          hypothesis_id: str,
                                          then_publishing: Publisher) -> Publisher:
    """Reads the action back from a second connection while the first still
    holds the outcome open, then lets the real subscriber write."""
    def publisher(event: IncidentEvent) -> None:
        with connect_from_env() as another_connection:
            taken = taken_actions.get_action_for_hypothesis(
                another_connection, incident_id, hypothesis_id
            )

            if taken is None:
                raise AssertionError(
                    f"No action found for candidate [{hypothesis_id}] to look at."
                )

            seen.append(taken.outcome)

        then_publishing(event)

    return publisher


def _nothing_outside_saw_the_outcome(seen: list[str | None],
                                     outcome: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        if not seen:
            raise AssertionError(
                "Expected the narration to have been written at all - nothing "
                "looked from outside, so nothing was asserted."
            )

        if outcome in seen:
            raise AssertionError(
                f"Expected a reader outside the transaction to see no [{outcome}] "
                f"while it was still being written, got {seen}."
            )

        return True

    return assertion


def _the_action_records_the_outcome(incident_id: str,
                                    hypothesis_id: str,
                                    outcome: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            taken = taken_actions.get_action_for_hypothesis(conn, incident_id, hypothesis_id)

        if taken is None:
            raise AssertionError(f"No action found for candidate [{hypothesis_id}].")

        if taken.outcome != outcome:
            raise AssertionError(
                f"Expected the action to record [{outcome}], got [{taken.outcome}]."
            )

        return True

    return assertion


def _the_action_keeps_its_reconciliation_as(incident_id: str,
                                  hypothesis_id: str,
                                  *, expected: bool | None) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            taken = taken_actions.get_action_for_hypothesis(conn, incident_id, hypothesis_id)

        if taken is None:
            raise AssertionError(
                f"Expected an action for candidate [{hypothesis_id}], got none."
            )

        if taken.reconciliation_put_back is not expected:
            raise AssertionError(
                f"Expected the action to keep its sync put back as [{expected}], got "
                f"[{taken.reconciliation_put_back}]."
            )

        return True

    return assertion


def _the_action_is_seen_as(incident_id: str,
                           progress: ActionProgress,
                           undo_descriptor: UndoDescriptor) -> Assertion[None]:
    """The incident's one action as a connection of its own reads it."""
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            seen = [(taken.progress, taken.undo_descriptor)
                    for taken in taken_actions.get_by_incident(conn, incident_id)]

        if seen != [(progress, undo_descriptor)]:
            raise AssertionError(f"Expected one action seen as [{progress}] carrying "
                                 f"[{undo_descriptor}], got {seen}.")

        return True

    return assertion


def _the_row_for(incident_id: str, hypothesis_id: str) -> str:
    """The id of the one action row the candidate has, read off the table."""
    with connect_from_env() as conn:
        row = taken_actions.get_action_for_hypothesis(conn, incident_id, hypothesis_id)

    if row is None:
        raise AssertionError(
            f"Expected an action row for candidate [{hypothesis_id}], got none."
        )

    return row.id


def _the_id_of_the_row_for(incident_id: str, hypothesis_id: str) -> Assertion[ClaimAnswer]:
    def assertion(answered: ClaimAnswer) -> bool:
        expected = Claimed(action_id=_the_row_for(incident_id, hypothesis_id))

        if answered != expected:
            raise AssertionError(
                f"Expected the claim answered [{expected}], got [{answered}]."
            )

        return True

    return assertion


def _no_row_was_answered() -> Assertion[ClaimAnswer]:
    def assertion(answered: ClaimAnswer) -> bool:
        if answered != AlreadyClaimed():
            raise AssertionError(
                f"Expected the claim answered as already claimed, got [{answered}]."
            )

        return True

    return assertion


def _it_names_the_row_for(incident_id: str,
                          hypothesis_id: str) -> Assertion[ClaimedAction | None]:
    def assertion(claimed: ClaimedAction | None) -> bool:
        expected = _the_row_for(incident_id, hypothesis_id)
        found = claimed.action_id if claimed is not None else None

        if found != expected:
            raise AssertionError(
                f"Expected the claim read back naming its row [{expected}], got [{found}]."
            )

        return True

    return assertion


def _it_got_as_far_as(expected: ActionProgress) -> Assertion[ClaimedAction | None]:
    def assertion(claimed: ClaimedAction | None) -> bool:
        found = claimed.progress if claimed is not None else None
        if found is not expected:
            raise AssertionError(f"Expected the claim read back as [{expected}], "
                                 f"got [{found}].")

        return True

    return assertion


def _the_narration_reports_the_verdict(incident_id: str,
                                       outcome: str) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            narrated = events.get_by_incident(conn, incident_id)

        reached = [event.outcome
                   for event in narrated
                   if isinstance(event, VerdictReached)]

        if outcome not in reached:
            raise AssertionError(
                f"Expected the stream to report the verdict [{outcome}], got "
                f"{reached}."
            )

        return True

    return assertion


def _the_transition_reported(*, expected: bool) -> Assertion[bool]:
    def assertion(moved: object) -> bool:
        if moved != expected:
            raise AssertionError(
                f"Expected the transition to report that it "
                f"{"took effect" if expected else "changed nothing"}, "
                f"got [{moved!r}]."
            )

        return True

    return assertion


def _the_stream_never_said(incident_id: str,
                           status: IncidentStatus) -> Assertion[bool]:
    def assertion(_result: object) -> bool:
        with connect_from_env() as conn:
            narrated = events.get_by_incident(conn, incident_id)

        told = [event.to_status
                for event in narrated
                if isinstance(event, StatusChanged)]

        if status in told:
            raise AssertionError(
                f"Expected the stream to say nothing about a move to [{status}] "
                f"that was never made, got {told}."
            )

        return True

    return assertion


def _the_lead_stands(lead: ThreadMessage, weighing: Weighing) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            kept = conversation.get(conn, lead.message)

        if kept is None:
            raise AssertionError(f"No message found named [{lead.message}].")

        if kept.weighing != weighing:
            raise AssertionError(
                f"Expected the lead to stand as {weighing}, and the record holds "
                f"{kept.weighing}."
            )

        return True

    return assertion


def _the_narration_reports_the_weighing(incident_id: str,
                                        weighing: Weighing) -> Assertion[None]:
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            narrated = events.get_by_incident(conn, incident_id)

        said = [Weighing(standing=event.standing, reason=event.reason)
                for event in narrated
                if isinstance(event, LeadWeighed)]

        if said != [weighing]:
            raise AssertionError(
                f"Expected the stream to say the lead was weighed once, as "
                f"{weighing}, and it said {said}."
            )

        return True

    return assertion


def _the_leads_are(expected: list[ThreadMessage]) -> Assertion[list[ThreadMessage]]:
    def assertion(leads: list[ThreadMessage]) -> bool:
        if [lead.message for lead in leads] != [lead.message for lead in expected]:
            raise AssertionError(
                f"Expected the leads {[lead.message for lead in expected]}, and "
                f"the record answered {[lead.message for lead in leads]}."
            )

        return True

    return assertion


@pytest.mark.component
def test_a_change_made_is_on_the_claim_with_the_moment_it_was_made(
    a_clean_database: None
) -> None:
    # The walk's moment for the change, committed with it before the wait, so a
    # walk resumed after a worker died there watches it afresh from then.
    some_flag = "monthly-spend-feature"
    some_way_back = FlagUndo(flag=some_flag, was_enabled=True)
    some_moment_it_was_made = utc_now()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=some_flag,
                            at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.advance_action(incident_id, hypothesis_id=a_candidate.id,
                                           to=ActionProgress.PERFORMED,
                                           undo_descriptor=some_way_back,
                                           performed_at=some_moment_it_was_made)
        ) \
        .then(
            _the_action_is_seen_made_at(incident_id, some_moment_it_was_made)
        )


@pytest.mark.component
def test_a_change_owed_back_is_on_the_claim_for_anybody_who_reads_it_next(
    a_clean_database: None
) -> None:
    # Written before the put-back so a worker dying during it leaves the change
    # owed back on record - which is only so if it is committed by then, and so
    # seen from another connection.
    some_flag = "monthly-spend-feature"
    some_way_back = FlagUndo(flag=some_flag, was_enabled=True)

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=some_flag,
                            at=utc_now())
        taken_actions.advance(conn, incident_id, hypothesis_id=a_candidate.id,
                              to=ActionProgress.PERFORMED, undo_descriptor=some_way_back,
                              performed_at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.owe_a_put_back(incident_id, hypothesis_id=a_candidate.id,
                                           because=SOME_FINDING)
        ) \
        .then(all_of(
            _the_action_is_seen_as(incident_id, ActionProgress.PUTTING_BACK, some_way_back),
            _nothing_was_narrated(incident_id)
        ))


# The plan a resumed walk takes its action on, read by the platform at its own
# moment - and the plan a claim already carried, read earlier.
THIS_WALK_S_PLAN: Planned[UndoDescriptor] = Planned(
    descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
    since=datetime(2026, 11, 18, 13, 4, tzinfo=UTC)
)
THE_PLAN_THE_CLAIM_CARRIES: Planned[UndoDescriptor] = Planned(
    descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=False),
    since=THIS_WALK_S_PLAN.since - timedelta(minutes=1)
)


@pytest.mark.component
def test_this_walk_s_plan_is_on_a_claim_written_with_none_for_anybody_who_reads_it_next(
    a_clean_database: None
) -> None:
    # A claim whose plan was refused carries none, and the resumed walk plans
    # for itself: that plan is committed onto the claim before the write, so
    # the write compares with what the claim holds - and seen from another
    # connection, with nothing said about it.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                            at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.plan_the_claim(incident_id, hypothesis_id=a_candidate.id,
                                           planned=THIS_WALK_S_PLAN)
        ) \
        .then(all_of(
            _the_claim_is_planned_as(incident_id, THIS_WALK_S_PLAN),
            _nothing_was_narrated(incident_id)
        ))


@pytest.mark.component
@pytest.mark.parametrize(
    ("a_plan_already_on_it", "moved_on"),
    [
        pytest.param(THE_PLAN_THE_CLAIM_CARRIES, False, id="a-claim-carrying-a-plan"),
        pytest.param(None, True, id="a-row-moved-past-its-claim")
    ]
)
def test_this_walk_s_plan_leaves_a_planned_or_moved_on_row_as_it_was(
    a_plan_already_on_it: Planned[UndoDescriptor] | None,
    *, moved_on: bool,
    a_clean_database: None
) -> None:
    # A plan already on a claim is the one its write compares with, and a row
    # past its claim says more than a plan: neither is written over.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                            at=utc_now(), planned=a_plan_already_on_it)
        if moved_on:
            taken_actions.advance(conn, incident_id, hypothesis_id=a_candidate.id,
                                  to=ActionProgress.UNKNOWN, undo_descriptor=None)

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.plan_the_claim(incident_id, hypothesis_id=a_candidate.id,
                                           planned=THIS_WALK_S_PLAN)
        ) \
        .then(
            _the_claim_is_planned_as(incident_id, a_plan_already_on_it)
        )


def _the_claim_is_planned_as(incident_id: str,
                             expected: Planned[UndoDescriptor] | None) -> Assertion[None]:
    """The plan the incident's one claim carries, as a connection of its own
    reads it."""
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            seen = [taken.planned
                    for taken in taken_actions.get_by_incident(conn, incident_id)]

        if seen != [expected]:
            raise AssertionError(f"Expected one claim carrying the plan [{expected}], "
                                 f"got {seen}.")

        return True

    return assertion


def _the_action_is_seen_made_at(incident_id: str, expected: datetime) -> Assertion[None]:
    """When the incident's one action was made, as a connection of its own reads it."""
    def assertion(_result: None) -> bool:
        with connect_from_env() as conn:
            seen = [taken.performed_at
                    for taken in taken_actions.get_by_incident(conn, incident_id)]

        if seen != [expected]:
            raise AssertionError(f"Expected one action seen as made at [{expected}], "
                                 f"got {seen}.")

        return True

    return assertion


# ---------------------------------------------------------------------------
# What a resumed walk reads off the claim and the account
# ---------------------------------------------------------------------------


@pytest.mark.component
def test_a_claim_owed_back_comes_back_with_its_way_back_when_it_was_made_and_why(
    a_clean_database: None
) -> None:
    # Putting-back (held): a resumed walk puts the change back from what the
    # claim says - the way back, the watch's finding - and dates it by when it
    # was made. Each has to come back with the claim, as the row holds it.
    some_flag = "monthly-spend-feature"
    some_way_back = FlagUndo(flag=some_flag, was_enabled=True)
    some_moment_it_was_made = utc_now()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=some_flag,
                            at=utc_now())
        taken_actions.advance(conn, incident_id, hypothesis_id=a_candidate.id,
                              to=ActionProgress.PERFORMED, undo_descriptor=some_way_back,
                              performed_at=some_moment_it_was_made)
        taken_actions.owe_a_put_back(conn, incident_id, hypothesis_id=a_candidate.id,
                                     because=SOME_FINDING)

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.claimed_action(incident_id, hypothesis_id=a_candidate.id)
        ) \
        .then(
            _it_came_back_carrying(undo_descriptor=some_way_back,
                                   performed_at=some_moment_it_was_made,
                                   put_back_because=SOME_FINDING)
        )


@pytest.mark.component
def test_a_claim_and_nothing_more_comes_back_carrying_nothing_of_a_change(
    a_clean_database: None
) -> None:
    # The other half: a claim the walk never got past says nothing of a
    # change, rather than carrying one somebody could read as made.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=DONT_CARE_ACTION, subject=DONT_CARE_FLAG,
                            at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.claimed_action(incident_id, hypothesis_id=a_candidate.id)
        ) \
        .then(
            _it_came_back_carrying(undo_descriptor=None, performed_at=None,
                                   put_back_because=None)
        )


@pytest.mark.component
def test_an_action_announced_for_a_candidate_is_on_file_for_that_candidate_alone(
    a_clean_database: None
) -> None:
    # A resumed walk announces a change only where
    # none is on file for its claim - and a claim is one candidate's on one
    # incident, so the account is asked by both and answers for nothing else.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        another_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        hypotheses.record(conn, another_candidate)
        events.record(conn, ActionTaken(incident_id=incident_id,
                                        hypothesis_id=a_candidate.id,
                                        candidate_number=a_candidate.number,
                                        action_type=DONT_CARE_ACTION,
                                        subject=DONT_CARE_FLAG))

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: (records.action_announced(incident_id, a_candidate.id),
                     records.action_announced(incident_id, another_candidate.id))
        ) \
        .then(
            _the_answers_were((True, False))
        )


@pytest.mark.component
def test_no_action_is_on_file_for_an_incident_that_announced_none(
    a_clean_database: None
) -> None:
    # Another incident's line naming the same candidate is no line of this
    # one's.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        another_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        a_candidate = a_determined_hypothesis(incident_id)
        hypotheses.record(conn, a_candidate)
        events.record(conn, ActionTaken(incident_id=another_incident_id,
                                        hypothesis_id=a_candidate.id,
                                        candidate_number=a_candidate.number,
                                        action_type=DONT_CARE_ACTION,
                                        subject=DONT_CARE_FLAG))

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate.id
        ) \
        .when(
            lambda: records.action_announced(incident_id, a_candidate.id)
        ) \
        .then(
            _the_answers_were(expected=False)
        )


@pytest.mark.component
def test_a_step_run_again_takes_back_what_its_interrupted_attempt_wrote_and_says_so(
    a_clean_database: None
) -> None:
    # The lines it said and the candidates it formed, at that step of that
    # incident alone: an earlier step's stand, and so does another incident's
    # at the same number. Said by the line the step is run again under, which
    # is all that is left of the interrupted attempt.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        another_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        an_interrupted_candidate = a_determined_hypothesis(incident_id)
        an_earlier_candidate = a_determined_hypothesis(incident_id)
        another_incidents_candidate = a_determined_hypothesis(another_incident_id)
        an_interrupted_line = _a_status_change_for(incident_id, SOME_STATUS)
        an_earlier_line = _a_status_change_for(incident_id, IncidentStatus.INVESTIGATING)
        another_incidents_line = _a_status_change_for(another_incident_id, SOME_STATUS)
        _written_at_step(conn, SOME_STEP, an_interrupted_candidate, an_interrupted_line)
        _written_at_step(conn, AN_EARLIER_STEP, an_earlier_candidate, an_earlier_line)
        _written_at_step(conn, SOME_STEP, another_incidents_candidate, another_incidents_line)

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_step_run_again := StepRunAgain(incident_id=incident_id, step=SOME_NODE)
        ) \
        .when(
            lambda: records.discard_the_interrupted_attempt(incident_id, SOME_STEP,
                                                            a_step_run_again)
        ) \
        .then(all_of(
            the_answer_was(expected=True),
            _the_candidates_are(incident_id, [an_earlier_candidate.id]),
            _the_lines_are(incident_id, [an_earlier_line.id, a_step_run_again.id]),
            _the_candidates_are(another_incident_id, [another_incidents_candidate.id]),
            _the_lines_are(another_incident_id, [another_incidents_line.id])
        ))


@pytest.mark.component
def test_a_step_whose_interrupted_attempt_wrote_nothing_is_run_again_without_a_word(
    a_clean_database: None
) -> None:
    # A step that never got as far as its first line has nothing to say twice,
    # and a line saying it was run again would explain nothing to anybody.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        an_earlier_candidate = a_determined_hypothesis(incident_id)
        an_earlier_line = _a_status_change_for(incident_id, IncidentStatus.INVESTIGATING)
        _written_at_step(conn, AN_EARLIER_STEP, an_earlier_candidate, an_earlier_line)

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_step_run_again := StepRunAgain(incident_id=incident_id, step=SOME_NODE)
        ) \
        .when(
            lambda: records.discard_the_interrupted_attempt(incident_id, SOME_STEP,
                                                            a_step_run_again)
        ) \
        .then(all_of(
            the_answer_was(expected=False),
            _the_candidates_are(incident_id, [an_earlier_candidate.id]),
            _the_lines_are(incident_id, [an_earlier_line.id])
        ))


@pytest.mark.component
def test_what_a_step_takes_back_is_not_gone_before_the_line_saying_so_is_written(
    a_clean_database: None
) -> None:
    # One write. Published separately, a worker stopping between the two would
    # leave the next attempt nothing to take back - and so nothing to say - and
    # the channel would hear the step told twice with nothing saying why.
    # Asserted from a second connection asked while the line is being written.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        an_interrupted_candidate = a_determined_hypothesis(incident_id)
        _written_at_step(conn, SOME_STEP, an_interrupted_candidate,
                         _a_status_change_for(incident_id, SOME_STATUS))

    seen_mid_write: list[list[str]] = []
    records = Records(
        connect_from_env,
        publisher_for=lambda conn: _a_publisher_that_counts_the_candidates(
            seen_mid_write, events_into_connection(conn)
        )
    )

    Scenario() \
        .given(
            a_step_run_again := StepRunAgain(incident_id=incident_id, step=SOME_NODE)
        ) \
        .when(
            lambda: records.discard_the_interrupted_attempt(incident_id, SOME_STEP,
                                                            a_step_run_again)
        ) \
        .then(all_of(
            _outside_still_saw(seen_mid_write, [an_interrupted_candidate.id]),
            _the_candidates_are(incident_id, [])
        ))


@pytest.mark.component
def test_a_candidate_formed_outside_any_step_is_refused_and_not_written(
    a_clean_database: None
) -> None:
    # A row with no step is one a step run again never takes back, so the
    # interrupted attempt's candidates would stand beside the second's.
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate := a_determined_hypothesis(incident_id)
        ) \
        .when(
            attempting(lambda: records.hypothesis(a_candidate))
        ) \
        .then(all_of(
            an_error_was_raised(RuntimeError),
            _the_candidates_are(incident_id, [])
        ))


@pytest.mark.component
def test_a_candidate_formed_inside_a_step_is_written(a_clean_database: None) -> None:
    with connect_from_env() as conn:
        incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())

    records = Records(connect_from_env, publisher_for=events_into_connection)

    Scenario() \
        .given(
            a_candidate := a_determined_hypothesis(incident_id)
        ) \
        .when(
            lambda: _inside_step(SOME_STEP, lambda: records.hypothesis(a_candidate))
        ) \
        .then(
            _the_candidates_are(incident_id, [a_candidate.id])
        )


def _written_at_step(conn: Connection,
                     step: int,
                     candidate: Hypothesis,
                     line: IncidentEvent) -> None:
    """A candidate and a line, as a step of the walk writes them."""
    with within_step(step):
        hypotheses.record(conn, candidate)
        events.record(conn, line)


def _inside_step[T](step: int, call: Callable[[], T]) -> T:
    with within_step(step):
        return call()


def _a_publisher_that_counts_the_candidates(seen: list[list[str]],
                                            then_publishing: Publisher) -> Publisher:
    """Reads the incident's candidates from a second connection while the
    first still holds the discard open, then lets the real subscriber write."""
    def publisher(event: IncidentEvent) -> None:
        with connect_from_env() as another_connection:
            seen.append([candidate.id for candidate
                         in hypotheses.get_all_by_incident(another_connection,
                                                           event.incident_id)])

        then_publishing(event)

    return publisher


def _outside_still_saw(seen: list[list[str]], expected: list[str]) -> Assertion[bool]:
    def assertion(dont_care_answer: object) -> bool:
        if seen != [expected]:
            raise AssertionError(
                f"Expected a reader outside the discard to see the candidates {expected} "
                f"while the line was written, once; it saw {seen}."
            )

        return True

    return assertion


def _the_candidates_are(incident_id: str, expected: list[str]) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        with connect_from_env() as conn:
            kept = [candidate.id
                    for candidate in hypotheses.get_all_by_incident(conn, incident_id)]

        if sorted(kept) != sorted(expected):
            raise AssertionError(
                f"Expected incident [{incident_id}] to keep the candidates {expected}, "
                f"it keeps {kept}."
            )

        return True

    return assertion


def _the_lines_are(incident_id: str, expected: list[str]) -> Assertion[object]:
    """The account by each line's id, in the order it was written."""
    def assertion(dont_care_result: object) -> bool:
        with connect_from_env() as conn:
            told = [event.id for event in events.get_by_incident(conn, incident_id)]

        if told != expected:
            raise AssertionError(
                f"Expected incident [{incident_id}] to tell the lines {expected}, in that "
                f"order, it tells {told}."
            )

        return True

    return assertion


def _it_came_back_carrying(*,
                           undo_descriptor: UndoDescriptor | None,
                           performed_at: datetime | None,
                           put_back_because: str | None
                           ) -> Assertion[ClaimedAction | None]:
    def assertion(claimed: ClaimedAction | None) -> bool:
        wanted = {"undo_descriptor": undo_descriptor, "performed_at": performed_at,
                  "put_back_because": put_back_because}
        if claimed is None:
            raise AssertionError(f"Expected the claim read back carrying {wanted}, got none.")

        wrong = {name: (expected, getattr(claimed, name))
                 for name, expected in wanted.items() if getattr(claimed, name) != expected}
        if wrong:
            raise AssertionError(
                f"Expected the claim read back carrying {wanted}, and {wrong} differed "
                f"(expected, got)."
            )

        return True

    return assertion


def _the_answers_were(expected: object) -> Assertion[object]:
    def assertion(answered: object) -> bool:
        if answered != expected:
            raise AssertionError(f"Expected [{expected}], got [{answered}].")

        return True

    return assertion
