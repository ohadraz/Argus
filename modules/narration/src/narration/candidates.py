"""A candidate cause, as every line that has to do with one says it."""

from __future__ import annotations

from core import to_iso
from incident_events import HypothesisFormed

from narration.findings import a_finding
from narration.flags import said_as_a_state
from narration.levels import said_as_a_confidence
from narration.lines import CandidateLine
from narration.prose import said_plainly


def a_candidate_line(event: HypothesisFormed) -> CandidateLine:
    """One explanation the investigation formed, with what it cited for it -
    the findings said beside the line's moment, as the summary is."""
    formed_at = to_iso(event.at)

    return CandidateLine(
        hypothesis_id=event.hypothesis_id,
        number=event.number,
        summary=said_plainly(event.summary, beside=formed_at),
        subject=event.subject,
        confidence=(said_as_a_confidence(event.confidence) if event.confidence is not None
                    else None),
        moved_from=said_as_a_state(event.from_state),
        moved_to=said_as_a_state(event.to_state),
        evidence=[a_finding(cited, beside=formed_at) for cited in event.evidence]
    )


def how_many_candidates(formed: int) -> str:
    return f"Formed {formed} candidate cause{'s' if formed != 1 else ''}, best first:"


def a_candidate_cause(number: int) -> str:
    """A candidate as every destination names it - the line that formed it,
    and the lines acting on it. Public because the chat says the formed line
    itself, and two spellings of one candidate read as two."""
    return f"candidate cause #{number}"


def for_its_candidate(number: int | None) -> str:
    """Which candidate an action was for, said after the action - or nothing,
    where its event names none. The move to mitigating names none, so this is
    the one place a reader learns which cause an action answered."""
    return f" for {a_candidate_cause(number)}" if number is not None else ""
