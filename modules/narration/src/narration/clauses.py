"""A line of the narration as a sentence goes on with it.

The few lines a sentence cannot go on with as they are written are said in
other words, and each such wording is kept beside the one it stands in for:
the line's own, which its context writes it with, and the clause's.
"""

from __future__ import annotations

from typing import Final

from incident_events import AlarmDisproven, AwaitingRecovery, CandidateSelected, OfferExpired
from wording import as_a_sentence_goes_on

# The lines written as no clause in the past, each beside the words a sentence
# going on with it says in their place (`as_a_clause`): a move to a candidate
# and a wait are under way as their lines are written, and a disproof and an
# offer that ran out open with what they are about rather than what was done.
MOVING_ON_TO: Final = "Moving on to "
_MOVED_ON_TO: Final = "moved on to "
WAITING_TO_SEE: Final = "Waiting to see whether "
_WAITED_TO_SEE: Final = "waited to see whether "
READABLE_AGAIN: Final = "its metrics can be read again"
_READABLE_AGAIN_THEN: Final = "its metrics could be read again"
STILL_AT_THE_LEVEL: Final = "the service is still at the incident's level"
_STILL_AT_THE_LEVEL_THEN: Final = "the service was still at the incident's level"
NOTHING_MATCHED: Final = "Nothing in the window matched the alarm's own claim"
_FOUND_NOTHING_MATCHED: Final = "found nothing in the window that matched the alarm's own claim"
NOT_CONFIRMED_IN_TIME: Final = "not confirmed in time"
THE_OFFER_RAN_OUT: Final = f"The offer was {NOT_CONFIRMED_IN_TIME} - carried on"
_CARRIED_ON: Final = f"carried on - the offer was {NOT_CONFIRMED_IN_TIME}"
_CANDIDATE_SELECTED: Final[str] = CandidateSelected.model_fields["kind"].default
_AWAITING_RECOVERY: Final[str] = AwaitingRecovery.model_fields["kind"].default
_ALARM_DISPROVEN: Final[str] = AlarmDisproven.model_fields["kind"].default
_OFFER_EXPIRED: Final[str] = OfferExpired.model_fields["kind"].default


def as_a_clause(kind: str | None, line: str) -> str:
    """A line of the kind `kind` as a sentence goes on with it after whoever
    said it - "moved on to C2", after "Argus" - with no full stop: the sentence
    it goes into ends it.

    Most lines are a clause in the past already, and are said with their
    opening word lowered - a capitalised word that is no acronym: "CPU" stays
    as it is written. The few written otherwise are said in the words kept
    beside their own, by their kind: what the line says, in the past, and
    nothing it does not say. A line of one of those kinds worded as none of
    them - a document written before - is lowered as the rest are."""
    said = line.rstrip().rstrip(".")

    if kind == _CANDIDATE_SELECTED and said.startswith(MOVING_ON_TO):
        return f"{_MOVED_ON_TO}{said.removeprefix(MOVING_ON_TO)}"

    if kind == _AWAITING_RECOVERY and said.startswith(WAITING_TO_SEE):
        waited = said.removeprefix(WAITING_TO_SEE)
        for now, then in ((READABLE_AGAIN, _READABLE_AGAIN_THEN),
                          (STILL_AT_THE_LEVEL, _STILL_AT_THE_LEVEL_THEN)):
            if waited.startswith(now):
                return f"{_WAITED_TO_SEE}{then}{waited.removeprefix(now)}"

    if kind == _ALARM_DISPROVEN and said.startswith(NOTHING_MATCHED):
        return f"{_FOUND_NOTHING_MATCHED}{said.removeprefix(NOTHING_MATCHED)}"

    if kind == _OFFER_EXPIRED and said == THE_OFFER_RAN_OUT:
        return _CARRIED_ON

    opening = said[:2]
    if opening[:1].isupper() and not opening[1:2].isupper():
        return as_a_sentence_goes_on(said)

    return said
