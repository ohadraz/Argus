"""An action put on record for a case to read back: claimed, or claimed and
completed.

The walk writes the two halves apart, so that a crash between them is visible. A
case about a finished action wants the row whole, and says only what it is about:
the rest is an ordinary flag change, made and left as it was made.
"""

from __future__ import annotations

from datetime import UTC, datetime

import psycopg
from incident_record.repository import taken_actions
from mitigation_contract import (
    REVERT_FEATURE_FLAG,
    ActionType,
    Claimed,
    Outcome,
    UndoDescriptor,
    Undone,
    Verdict,
)

DONT_CARE_MOMENT = datetime(2026, 10, 11, 23, 38, tzinfo=UTC)
DONT_CARE_FLAG = "dont-care-flag"


def a_claim_on_record(conn: psycopg.Connection,
                      incident_id: str,
                      hypothesis_id: str,
                      *,
                      action_type: ActionType = REVERT_FEATURE_FLAG,
                      subject: str = DONT_CARE_FLAG,
                      at: datetime = DONT_CARE_MOMENT) -> None:
    """The action claimed for this candidate, and nothing said of it since.

    Raises `AssertionError` where the claim wrote nothing - the candidate already
    claimed, or another change open on the subject - since the case would go on
    to read a row that is not there.
    """
    answered = taken_actions.claim(conn, incident_id, hypothesis_id, action_type, subject, at,
                                   subject_of=None, planned=None)

    if not isinstance(answered, Claimed):
        raise AssertionError(
            f"Expected the action on [{subject}] claimed for candidate [{hypothesis_id}], and "
            f"the claim was answered [{answered!r}]."
        )


def a_finished_action_on_record(conn: psycopg.Connection,
                                incident_id: str,
                                hypothesis_id: str,
                                *,
                                outcome: Verdict,
                                undo_descriptor: UndoDescriptor | None,
                                action_type: ActionType = REVERT_FEATURE_FLAG,
                                subject: str = DONT_CARE_FLAG,
                                at: datetime = DONT_CARE_MOMENT,
                                performed: bool = True,
                                undone: Undone | None = None) -> None:
    """The action claimed for this candidate and completed with this outcome.
    Raises as `a_claim_on_record` does."""
    a_claim_on_record(conn, incident_id, hypothesis_id,
                      action_type=action_type, subject=subject, at=at)
    taken_actions.complete(conn, incident_id, hypothesis_id,
                           an_outcome(outcome, undo_descriptor=undo_descriptor,
                                      performed=performed, left_behind_known=True,
                                      undone=undone))


def an_outcome(verdict: Verdict,
               *,
               undo_descriptor: UndoDescriptor | None,
               performed: bool,
               left_behind_known: bool,
               undone: Undone | None = None,
               reconciliation_put_back: bool | None = None) -> Outcome:
    """What an attempt answered with, as far as its row keeps it: nothing put back
    unless the case says so, and nothing said to have been judged, which no row of an
    action keeps."""
    return Outcome(verdict=verdict, detail="dont-care-detail", judged=False,
                   undo_descriptor=undo_descriptor, performed=performed,
                   left_behind_known=left_behind_known, undone=undone,
                   reconciliation_put_back=reconciliation_put_back)
