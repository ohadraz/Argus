"""One incident's stored actions, built as the rows a finished walk left behind.

A `TakenAction` carries eleven fields and a memory record reads three of them.
Spelled out per test, the other eight are noise a reader scans past to find the
one the test is about - so they are fixed here, and each builder names only what
its caller cares about.

The incident's identity is fixed too. Every action in one test belongs to one
incident, and a test that had to thread an id through three builders to say so
would be about the threading.

Beside them, the keeper both halves of the delivery suite hand the deliverer,
and the model it embeds with - which the component half also searches the
store by.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock, create_autospec

from core import new_id
from core.embedding import Embedder
from core.models import Alert
from core.vector_store import VectorIndex
from incident_memory.filing import file_a_memory
from incident_memory.keeping import Keeper, kept_in
from incident_memory.records import RememberedIncident
from investigation_contract import Evidence, FailureMode, Hypothesis
from mitigation_contract import (
    REVERT_FEATURE_FLAG,
    ActionIdentity,
    ActionType,
    TakenAction,
    UndoDescriptor,
    Verdict,
    WhatWasTried,
)
from postgres import connect_from_env

SOME_INCIDENT = "0f5c4d6e-3a1b-4c2d-8e9f-1a2b3c4d5e6f"

DONT_CARE_DESCRIPTION = "checkout began failing after a flag was switched on"

# Both fixed, and neither read by anything under test. An action's moment and
# the tier it was taken at belong to the incident record; a memory of what was
# tried keeps the subject, the verdict, what a rollback took away and which way a flag was
# switched, and nothing else.
DONT_CARE_MOMENT = datetime(2026, 8, 30, 10, 14, tzinfo=UTC)

# What the investigation concluded, where a test is about something else. It is
# prose in every case that reads it, so one sentence serves them all.
DONT_CARE_CONCLUSION = "the new-checkout-flow flag was switched on"

# What a candidate is about, and how sure the model was, where a test is about
# neither. The ordering's cases name both; nothing else does.
DONT_CARE_SUBJECT = "new-checkout-flow"
DONT_CARE_CONFIDENCE = 0.82
DONT_CARE_SERVICE = "io-shop"
DONT_CARE_ALERT_NAME = "HighErrorRate"


def an_alert(alert_name: str = "HighErrorRate",
             service: str = "io-shop",
             summary: str | None = None,
             stale_entry_keys: tuple[str, ...] | None = None) -> Alert:
    """The alert that opened an incident, named only where the name matters.

    `stale_entry_keys` is absent by default because every alert but one mode's
    says nothing about a cache. It is a parameter at all because the addresses
    an alert carries are the one payload that must not reach the text an
    incident is found by, and a case about that has to be able to put real ones
    on the alert. The count goes with them because the model refuses a pair
    that does not account for itself.
    """
    return Alert(
        service=service,
        alert_name=alert_name,
        severity="critical",
        summary=summary,
        started_at=DONT_CARE_MOMENT,
        stale_entry_keys=stale_entry_keys,
        stale_entries_found=None if stale_entry_keys is None else len(stale_entry_keys)
    )


def a_hypothesis(summary: str = DONT_CARE_CONCLUSION,
                 observations: list[str] | None = None,
                 subject: str | None = DONT_CARE_SUBJECT,
                 confidence: float = DONT_CARE_CONFIDENCE) -> Hypothesis:
    """What the investigation concluded, and what it said it rests on.

    `observations` are the claims alone. An observation's instant is a field a
    reader follows back to the minute it rests on, and nothing that describes an
    incident for searching reads it - so a test naming one per claim would be
    saying it mattered.

    `subject` and `confidence` are named by the ordering's tests and by nobody
    else: what a candidate is about and how sure the model was are the two
    things an order is decided from, and the cases that are not about ordering
    should not have to state either.
    """
    return Hypothesis(
        incident_id=SOME_INCIDENT,
        summary=summary,
        failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
        confidence=confidence,
        supporting_evidence=[
            Evidence(claim=claim, at=DONT_CARE_MOMENT)
            for claim in (observations if observations is not None else [])
        ],
        subject=subject
    )


def an_identity(subject: str,
                action_type: ActionType = REVERT_FEATURE_FLAG) -> ActionIdentity:
    """The pair an action is known by, with the kind defaulted.

    Defaulted because most of these cases are about a flag and would spell the
    same tag on every line; named wherever the case is about the kind mattering,
    which is exactly where the two halves stop agreeing.
    """
    return ActionIdentity(action_type=action_type, subject=subject)


def a_remembered_incident(incident_id: str = SOME_INCIDENT,
                          tried: list[tuple[ActionIdentity, Verdict]] | None = None,
                          service: str = DONT_CARE_SERVICE,
                          took_away: str | None = None,
                          *,
                          switched_on: bool | None = False) -> RememberedIncident:
    """One past incident, as long-term memory holds it.

    What an ordering reads is `tried` and nothing else, so everything a search
    would have needed to find this record is fixed here. `took_away` is the
    revision that what it tried undid, for an incident that tried a rollback.
    `switched_on` is read of a flag's revert alone, and says off unless a case is
    about the direction, as `test_ordering.py`'s candidates do.
    """
    return RememberedIncident(
        incident_id=incident_id,
        described_as=DONT_CARE_DESCRIPTION,
        service=service,
        alert_name=DONT_CARE_ALERT_NAME,
        tried=[
            WhatWasTried(identity=identity, verdict=verdict, took_away=took_away,
                         switched_on=switched_on)
            for identity, verdict in (tried if tried is not None else [])
        ]
    )


def an_action(subject: str | None,
              verdict: Verdict | None = None,
              incident_id: str = SOME_INCIDENT,
              action_type: ActionType = REVERT_FEATURE_FLAG,
              undo_descriptor: UndoDescriptor | None = None) -> TakenAction:
    """One action as the `action` table holds it.

    `verdict` is optional because a row with no outcome is a real state and one
    the composer has to answer for: the action was claimed and the walk stopped
    between taking it and saying what happened. `undo_descriptor` is what the
    action left to put back, read of a rollback and of a flag's revert.
    """
    return TakenAction(
        id=new_id(),
        incident_id=incident_id,
        hypothesis_id=new_id(),
        type=action_type,
        subject=subject,
        has_a_way_back=True,
        undo_descriptor=undo_descriptor,
        outcome=verdict,
        taken_at=DONT_CARE_MOMENT
    )


def an_action_on_nothing(verdict: Verdict = Verdict.REFUTED) -> TakenAction:
    """An action whose subject was never recorded.

    Nothing later can match on it, so it is the one row a memory record has no
    use for however determined its outcome was.
    """
    return an_action(subject=None, verdict=verdict)


def an_embedder() -> Embedder:
    """A model with one arrangement instead of weights.

    Every record here is described the same way, so the one text it is given
    is the one the search asks with.
    """
    embed: Mock = create_autospec(Embedder, instance=True)
    embed.passages.side_effect = lambda texts: [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    return embed


def a_keeper_in(store: VectorIndex,
                then_refiling: RememberedIncident | None = None) -> Keeper:
    """The store's own keeper - and, where asked, the walk refiling the same
    incident while the record is on its way."""
    keep = kept_in(store, an_embedder())

    def keeping(record: RememberedIncident) -> None:
        keep(record)

        if then_refiling is not None:
            with connect_from_env() as the_walks:
                file_a_memory(the_walks, then_refiling)

    return keeping
