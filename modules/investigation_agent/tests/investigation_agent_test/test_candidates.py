"""The candidate an investigation forms where it names no cause, and how any
candidate it forms is said.

Called directly. Which endings form the candidate, and that each says it, is
asked of the loop in `test_investigation.py` and of the onset's endings in
`test_onset.py`.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import new_id
from core.models import Alert
from incident_events import HypothesisFormed, IncidentEvent, Narrator
from investigation_agent.candidates import say_formed, undetermined_hypothesis
from investigation_contract import Evidence, FailureMode, Hypothesis

from investigation_agent_test.framework.builders.incident import AN_ALERT_TIME, an_alert

DONT_CARE_INCIDENT_ID = new_id()
DONT_CARE_EARLIER_CANDIDATES = 0
DONT_CARE_REASON = "kuki ran out of time"


@pytest.mark.unit
def test_a_candidate_naming_no_cause_carries_neither_a_mode_nor_a_confidence() -> None:
    # So that whoever picks the incident up can tell "nothing identified" from a
    # real diagnosis - and the summary says which alert on which service it
    # gave up on, and why it stopped, since each reason calls for a different
    # next step.
    some_reason = "kuki read everything it was allowed to"
    some_alert_name = "CheckoutLatencyHigh"
    some_service = "checkout"
    some_alert = Alert(service=some_service, alert_name=some_alert_name)

    Scenario() \
        .given(
            some_alert
        ) \
        .when(
            lambda: undetermined_hypothesis(some_alert, DONT_CARE_INCIDENT_ID,
                                            DONT_CARE_EARLIER_CANDIDATES, some_reason)
        ) \
        .then(
            all_of(
                _no_cause_is_named(),
                _the_summary_says(some_alert_name, some_service, some_reason)
            )
        )


@pytest.mark.unit
def test_a_candidate_naming_no_cause_is_numbered_on_from_the_earlier_rounds() -> None:
    # Said by its number in the chat, where nothing said can be renumbered.
    some_earlier_candidates = 2

    Scenario() \
        .given(
            some_earlier_candidates
        ) \
        .when(
            lambda: undetermined_hypothesis(an_alert(), DONT_CARE_INCIDENT_ID,
                                            some_earlier_candidates, DONT_CARE_REASON)
        ) \
        .then(
            _the_candidate_is_numbered(some_earlier_candidates + 1)
        )


@pytest.mark.unit
def test_a_candidate_is_said_as_the_same_hypothesis_the_walk_records() -> None:
    # Its own id and number travel with it, so the story and the walk are the
    # same hypothesis seen twice rather than two accounts to be reconciled - and
    # everything else it says travels too, since the chat and the timeline are
    # written from what was said. Every field set, and each unlike the others
    # (the number unlike the rank), so one dropped or swapped shows.
    published: list[IncidentEvent] = []
    some_summary = "the checkout-v2 flag sent checkout requests into the new path"
    some_confidence = 0.8
    some_claim = "checkout-v2 evaluated on for every request"
    some_minute_it_was_seen = AN_ALERT_TIME
    some_subject = "checkout-v2"
    some_from_state = "off"
    some_to_state = "on"
    some_earlier_candidates = 3
    some_rank = 2
    # Numbered on from the earlier rounds' candidates, as a candidate is - so the
    # number is never the rank, and the two swapped shows.
    some_number = some_earlier_candidates + some_rank
    some_candidate = Hypothesis(
        incident_id=DONT_CARE_INCIDENT_ID,
        summary=some_summary,
        failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
        confidence=some_confidence,
        supporting_evidence=[Evidence(claim=some_claim, at=some_minute_it_was_seen)],
        subject=some_subject,
        from_state=some_from_state,
        to_state=some_to_state,
        rank=some_rank,
        number=some_number
    )

    Scenario() \
        .given(
            some_candidate
        ) \
        .when(
            lambda: say_formed(Narrator(DONT_CARE_INCIDENT_ID, published.append), some_candidate)
        ) \
        .then(
            _the_one_candidate_said_was(published, some_candidate)
        )


def _no_cause_is_named() -> Assertion[Hypothesis]:
    def assertion(hypothesis: Hypothesis) -> bool:
        if hypothesis.failure_mode is not None or hypothesis.confidence is not None:
            raise AssertionError(
                f"Expected a candidate naming no cause to carry no failure mode and "
                f"no confidence, and it carries [{hypothesis.failure_mode!r}] at "
                f"[{hypothesis.confidence!r}] - so it reads as a diagnosis."
            )

        return True

    return assertion


def _the_summary_says(*expected: str) -> Assertion[Hypothesis]:
    """Which alert, on which service, and why the investigation stopped."""
    def assertion(hypothesis: Hypothesis) -> bool:
        missing = [mention for mention in expected if mention not in hypothesis.summary]
        if missing:
            raise AssertionError(
                f"Expected the summary to say [{list(expected)}], and it leaves out "
                f"[{missing}]: it says [{hypothesis.summary}]."
            )

        return True

    return assertion


def _the_candidate_is_numbered(number: int) -> Assertion[Hypothesis]:
    def assertion(hypothesis: Hypothesis) -> bool:
        if hypothesis.number != number:
            raise AssertionError(
                f"Expected the candidate numbered [{number}], and it is numbered "
                f"[{hypothesis.number}]."
            )

        return True

    return assertion


def _the_one_candidate_said_was(published: list[IncidentEvent],
                                candidate: Hypothesis) -> Assertion[None]:
    """Said once, and as every field of the candidate - each wrong one named."""
    def assertion(dont_care_result: None) -> bool:
        said = [event for event in published if isinstance(event, HypothesisFormed)]
        if len(said) != 1:
            raise AssertionError(
                f"Expected the candidate to be said once, and [{len(said)}] were said."
            )

        wanted = {
            "hypothesis_id": candidate.id,
            "summary": candidate.summary,
            "failure_mode": candidate.failure_mode,
            "confidence": candidate.confidence,
            "subject": candidate.subject,
            "from_state": candidate.from_state,
            "to_state": candidate.to_state,
            "rank": candidate.rank,
            "number": candidate.number,
            "evidence": candidate.supporting_evidence
        }
        wrong = {
            field: (expected, getattr(said[0], field))
            for field, expected in wanted.items()
            if getattr(said[0], field) != expected
        }
        if wrong:
            raise AssertionError(
                f"Expected the candidate said as [{wanted}], and [{wrong}] differed "
                f"(expected, got)."
            )

        return True

    return assertion
