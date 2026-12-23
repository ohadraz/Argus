"""The candidate an investigation forms where it names no cause, and how any
candidate it forms is said.

Shared by the two places an investigation concludes - the loop's endings and
the onset's - and held by neither. Not by the loop, because the onset would
then have to import the loop, which imports it. Not by the onset, because the
loop also says with it the candidates of an answer it accepts, and how an
accepted answer's candidates are said is no part of the onset.
"""

from __future__ import annotations

from core.models import Alert
from incident_events import HypothesisFormed, Narrator
from investigation_contract import Hypothesis


def undetermined_hypothesis(alert: Alert,
                            incident_id: str,
                            earlier_candidates: int,
                            reason: str) -> Hypothesis:
    """The honest outcome: no cause, and no confidence to go with it.

    Carries no `failure_mode` and no `confidence` at all - a hypothesis refuses
    to hold one without the other - so that whoever picks the incident up can
    tell "nothing identified" from a real diagnosis. The summary says *why* it
    stopped, since "I ran out of time" and "I read everything I was allowed to
    and still could not tell" call for different next steps.
    """
    return Hypothesis(
        incident_id=incident_id,
        summary=(
            f"no cause determined for {alert.alert_name} on {alert.service}: {reason}"
        ),
        failure_mode=None,
        confidence=None,
        supporting_evidence=[],
        number=earlier_candidates + 1
    )


def say_formed(narrator: Narrator, hypothesis: Hypothesis) -> None:
    """One candidate as the narration carries it.

    The candidate's own id travels with it, so the story and the walk are the
    same hypothesis seen twice rather than two accounts to be reconciled.
    """
    narrator.say(
        HypothesisFormed,
        incident_id=narrator.incident_id,
        hypothesis_id=hypothesis.id,
        summary=hypothesis.summary,
        failure_mode=hypothesis.failure_mode,
        confidence=hypothesis.confidence,
        subject=hypothesis.subject,
        from_state=hypothesis.from_state,
        to_state=hypothesis.to_state,
        rank=hypothesis.rank,
        number=hypothesis.number,
        evidence=hypothesis.supporting_evidence
    )
