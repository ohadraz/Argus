"""What putting a refuted change back did is read back on the claim it was made under, so
that a walk resumed on it knows there is a put-back to wait for. Over a real postgres."""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from core import utc_now
from core.stored import NOT_RECORDED
from incident_events import VerdictReached
from incident_record import AttemptsOnRecord, events_into_connection
from incident_record.repository import hypotheses, taken_actions
from investigation_contract import FailureMode, Hypothesis
from mitigation_contract import REVERT_FEATURE_FLAG, ClaimedAction, FlagUndo, Undone, Verdict
from postgres import connect_from_env

from incident_record_test.framework.builders import DONT_CARE_ALERT, an_incident_created_for
from incident_record_test.framework.finished_actions import an_outcome

DONT_CARE_FLAG = "dont-care-flag"


@pytest.mark.component
@pytest.mark.parametrize("undone", [Undone.RESTORED, Undone.LEFT_AS_FOUND, None],
                         ids=["restored", "left-as-found", "nothing-put-back"])
def test_a_settled_claim_says_what_its_put_back_did(undone: Undone | None) -> None:
    ledger = AttemptsOnRecord(connect_from_env, publisher_for=events_into_connection)

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        a_candidate = Hypothesis(incident_id=incident_id, summary="kukibuki hypothesis",
                                 failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
                                 confidence=0.75, supporting_evidence=[])
        hypotheses.record(conn, a_candidate)
        taken_actions.claim(conn, incident_id, hypothesis_id=a_candidate.id,
                            action_type=REVERT_FEATURE_FLAG, subject=DONT_CARE_FLAG,
                            at=utc_now(), subject_of=None,
                                               planned=None)

    def settled_and_read_back() -> Undone | None:
        ledger.settle(
            incident_id, hypothesis_id=a_candidate.id,
            settled=an_outcome(
                Verdict.REFUTED, undo_descriptor=FlagUndo(flag=DONT_CARE_FLAG, was_enabled=True),
                performed=True, left_behind_known=True, undone=undone
            ),
            learnt=None,
            untold=None,
            narrating=VerdictReached(incident_id=incident_id, hypothesis_id=a_candidate.id,
                                     outcome=Verdict.REFUTED,
                                     candidate_number=None,
                                     action_type=NOT_RECORDED,
                                     subject=NOT_RECORDED,
                                     performed=True)
        )

        return _the_claim_on(ledger, a_candidate).undone

    Scenario() \
        .when(settled_and_read_back) \
        .then(the_answer_was(undone))


def _the_claim_on(ledger: AttemptsOnRecord, candidate: Hypothesis) -> ClaimedAction:
    claimed = ledger.claimed_action(candidate.incident_id, candidate.id)

    if claimed is None:
        raise AssertionError(f"Expected a claim on candidate [{candidate.id}], got none.")

    return claimed
