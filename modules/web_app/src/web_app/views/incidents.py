"""An incident's rows, arranged into the walk a reader follows.

Every argument arrives already ordered by the repository that returned it, and
that order is kept rather than re-imposed: ranking candidates and sequencing
actions are decisions the investigation made, and a view that sorted them again
would be a second opinion about them.

Attempts hang on the candidate they name, because "what did we try for this
explanation?" is the question a reader has while looking at one.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Final

from core import UuidStr, to_iso, utc_now
from core.models import Alert, IncidentStatus
from incident_events import IncidentEvent, when_it_was_taken
from incident_record import Incident
from investigation_contract import FailureMode, Hypothesis
from mitigation_contract import TakenAction, Undone, Verdict
from narration import (
    Finding,
    ShownRevision,
    a_finding,
    said_as_a_state,
    said_as_shown,
    said_plainly,
    the_links_in,
)
from postmortem_contract import NoVerdict
from pydantic import BaseModel, Field

# A walk shown with no revision the incident read to say short.
_NO_REVISIONS: Final[Mapping[str, ShownRevision]] = MappingProxyType({})

# How long after an incident ends its page goes on asking for more, whether or
# not Argus is still at work on it.
_STILL_TOLD_FOR: Final = timedelta(minutes=30)


class Attempt(BaseModel):
    """One action the walk took, as a reader sees it."""

    action_type: str
    outcome: str | None
    # What putting the change back did, as the row records it - the walk's own
    # undo or the cleanup after the incident: restored, or left as it was
    # found, changed since, with the reconciliation Argus suspended still
    # suspended or not - and `None` where nothing put it back.
    undone: Undone | None
    # Refuted, with something to put back, and nothing ever put it back: a
    # person ended the incident before the walk's own put-back ran. Read off
    # the row's record of a put-back, never off how far the walk got.
    not_put_back: bool = False
    taken_at: datetime
    # Whether a verdict may still come: none is recorded and the incident is
    # still being worked. With the incident over, a missing verdict is one that
    # never will be.
    awaiting_a_verdict: bool = False


class Candidate(BaseModel):
    """One explanation the investigation formed, with what became of it.

    The evidence travels on the candidate rather than in a collection beside
    it: a reader who has to match claims to evidence by timestamp is doing the
    investigation over again.
    """

    # Which candidate of the incident it is (`Hypothesis.number`), as the
    # timeline and the chat say it.
    number: int
    summary: str
    failure_mode: FailureMode | None
    confidence: float | None
    subject: str | None
    # The two ends of the change blamed on that subject, said the way the flag
    # table says them. Already in the page's voice, unlike `confidence` beside
    # it: the template asks whether there is a confidence before its filter
    # says it to two places, so it needs the number, where a state is only
    # ever shown.
    moved_from: str = ""
    moved_to: str = ""
    # Each in the words the timeline says it in: a finding is shown, never the
    # record it is kept in.
    evidence: list[Finding]
    tested: bool
    result: str | None
    # How the page says a candidate never tried, in the postmortem's words for
    # it - `None` for one tested, and for one whose attempt the walk stopped
    # before its verdict, which was reached and has its attempt beneath.
    untried: NoVerdict | None = None
    attempts: list[Attempt]
    # Each revision its claim, subject, move, findings and reason name, by the
    # short form they say it by, and where it opens - as a line of the timeline
    # leads.
    links: dict[str, str] = Field(default_factory=dict)


class IncidentSummary(BaseModel):
    """An incident as it appears in a list of them."""

    id: UuidStr
    alert: Alert
    status: IncidentStatus
    created_at: datetime


class IncidentDetail(BaseModel):
    """One incident's whole walk, in one response.

    `unattributed_attempts` exists because `action.hypothesis_id` is nullable:
    an action that names no candidate has nowhere to hang, and dropping it
    would erase a change Argus made to the service from the only account of
    what it did.
    """

    id: UuidStr
    alert: Alert
    status: IncidentStatus
    created_at: datetime
    # When it ended, or `None` while it runs. The page counts the elapsed time
    # itself from these two; the seconds are what it shows until it does, and
    # out of what the page's version is made of, or every poll would be a change.
    finished_at: datetime | None
    elapsed_seconds: int = Field(exclude=True)
    # Whether Argus has work left on it, which it may past the ending: putting
    # a change back, Code-Fix and the write-up all come after it.
    still_at_work: bool
    # Whether there may be more to tell: Argus is still at work on it, or it
    # ended lately. A page asks on while it holds.
    still_told: bool
    candidates: list[Candidate]
    unattributed_attempts: list[Attempt]


def build_incident_summary(incident: Incident) -> IncidentSummary:
    """Shapes one incident row for a list of them."""
    return IncidentSummary(
        id=incident.id,
        alert=incident.alert,
        status=incident.status,
        created_at=incident.created_at
    )


def build_incident_detail(
    incident: Incident,
    candidates: list[Hypothesis],
    attempts: list[TakenAction],
    account: Sequence[IncidentEvent],
    minutes: Sequence[str] = (),
    logged: Sequence[str] = (),
    revisions: Mapping[str, ShownRevision] = _NO_REVISIONS,
    now: Callable[[], datetime] = utc_now,
    *,
    still_at_work: bool
) -> IncidentDetail:
    """Arranges an incident's rows into the walk a reader follows.

    Every argument is already ordered by the repository that returned it, and
    that order is kept rather than re-imposed: ranking candidates and sequencing
    actions are decisions the investigation made, and a view that sorted them
    again would be a second opinion about them.

    Attempts are attached to the candidate they name, because "what did we try
    for this explanation?" is the question a reader has while looking at one.
    Each is dated as the postmortem dates it, by `account` - the incident's
    events - through `when_it_was_taken`: dated by its row, the page put a
    roll-back a second before the postmortem did.

    `minutes` and `logged` are the rows the page holds - the minutes read and
    the minutes logged - so a finding naming one of them leads to it, as the
    same finding does in the timeline. Empty, a finding leads nowhere.

    A candidate's words are said as the timeline says them, an instant in
    them on the clock and read against the day the incident opened, and each
    of `revisions` - the ones the incident read - by its short form, leading
    to its commit.

    `still_at_work` is whether Argus has work left on the incident, ended or
    not, which the incident's own row does not say.

    `now` is injected because how long the incident has been going, and whether
    it is still told, are the values here that do not come out of the rows.
    """
    attached: dict[str, list[Attempt]] = {}
    unattributed: list[Attempt] = []

    for taken_action in attempts:
        shown = _an_attempt(taken_action, account,
                            still_worked=not incident.status.is_terminal())
        if taken_action.hypothesis_id is None:
            unattributed.append(shown)
        else:
            attached.setdefault(taken_action.hypothesis_id, []).append(shown)

    return IncidentDetail(
        id=incident.id,
        alert=incident.alert,
        status=incident.status,
        created_at=incident.created_at,
        finished_at=incident.ended_at,
        elapsed_seconds=how_long_it_has_taken(incident, now()),
        still_at_work=still_at_work,
        still_told=still_at_work or _is_still_told(incident, now()),
        candidates=[
            _a_candidate(candidate, attached.get(candidate.id, []), minutes, logged,
                         opened=to_iso(incident.created_at), revisions=revisions)
            for candidate in candidates
        ],
        unattributed_attempts=unattributed
    )


def how_long_it_has_taken(incident: Incident, now: datetime) -> int:
    """The seconds from an incident's opening to its end, or to `now` while it
    runs: counted on after it ended, they would be the age of the record rather
    than the length of the incident."""
    return int(((incident.ended_at or now) - incident.created_at).total_seconds())


def _is_still_told(incident: Incident, now: datetime) -> bool:
    """Whether an incident may have more to say for itself, whoever is at work
    on it: always until it ends, and for a while after."""
    return incident.ended_at is None or now - incident.ended_at < _STILL_TOLD_FOR


def _an_attempt(taken_action: TakenAction,
                account: Sequence[IncidentEvent],
                *,
                still_worked: bool) -> Attempt:
    """One action row, as a reader sees it.

    An action with no outcome on an incident still being worked is undecided
    rather than undone: it was taken a moment ago and the service has not
    answered. That is a state to show, not an absence to hide - the same way the
    shop's console shows a minute still in progress. On an incident that is
    over it is the opposite: no verdict is coming, because the worker taking it
    stopped - and "yet" would promise one.

    What putting it back did is the row's own record of it - the walk's undo
    or the cleanup's - not an inference from the verdict: a refuted restart put
    nothing back, and a refuted flag changed since was left as it was found -
    both `REFUTED`, and neither put back. Nor from the verdict the
    other way: a change a withdrawal put back is `STOPPED`, and was put back.
    And a refuted change with a way back that nothing put back is said to be
    not put back: shown as refuted alone, it read as one put back. Never for
    an attempt with no verdict, whose put-back may have run before its run was
    lost.

    The outcome is shown as the page was handed it, which is the spelling the
    column holds even where no verdict spells it. A row an older version wrote
    is still an action a human is looking at, and blanking it would hide the
    one part of it nobody can otherwise recover.
    """
    return Attempt(
        action_type=taken_action.type,
        outcome=taken_action.outcome,
        undone=taken_action.undone,
        not_put_back=(taken_action.outcome is Verdict.REFUTED
                      and taken_action.has_a_way_back
                      and taken_action.undone is None),
        taken_at=when_it_was_taken(taken_action, account),
        awaiting_a_verdict=taken_action.outcome is None and still_worked
    )


def _a_candidate(hypothesis: Hypothesis,
                 attempts: list[Attempt],
                 minutes: Sequence[str],
                 logged: Sequence[str],
                 opened: str,
                 revisions: Mapping[str, ShownRevision]) -> Candidate:
    """One hypothesis row, with the attempts made for it.

    A candidate the walk never reached comes back with no attempts and
    `tested` false, which is the difference between an investigation that ran
    out of options and one that stopped because it was right.
    """
    summary = said_as_shown(said_plainly(hypothesis.summary, beside=opened), revisions)
    subject = (said_as_shown(hypothesis.subject, revisions)
               if hypothesis.subject is not None else None)
    moved_from = said_as_shown(said_as_a_state(hypothesis.from_state), revisions)
    moved_to = said_as_shown(said_as_a_state(hypothesis.to_state), revisions)
    result = (said_as_shown(hypothesis.result, revisions)
              if hypothesis.result is not None else None)
    evidence = [finding.model_copy(update={"text": said_as_shown(finding.text, revisions)})
                for finding in (a_finding(cited, minutes, logged, beside=opened)
                                for cited in hypothesis.supporting_evidence)]

    return Candidate(
        number=hypothesis.number,
        summary=summary,
        failure_mode=hypothesis.failure_mode,
        confidence=hypothesis.confidence,
        subject=subject,
        moved_from=moved_from,
        moved_to=moved_to,
        evidence=evidence,
        tested=hypothesis.tested,
        result=result,
        untried=_how_it_went_untried(hypothesis, attempts),
        attempts=attempts,
        links=the_links_in([summary, subject or "", moved_from, moved_to, result or "",
                            *(finding.text for finding in evidence)], revisions)
    )


def _how_it_went_untried(hypothesis: Hypothesis, attempts: list[Attempt]) -> NoVerdict | None:
    """Whether a candidate was never tried, in the words the postmortem says it
    in: its action not taken where a tier had nowhere to take it - its attempt
    beneath, and the tier's words for why on its row - and never tried where
    the gate held its test back, or nobody reached it. `None` for one tested,
    and for one untested with no words for why and an attempt beneath: the
    walk stopped while its action was out, and it was reached."""
    if hypothesis.tested:
        return None

    if hypothesis.result:
        return NoVerdict.ACTION_NOT_TAKEN if attempts else NoVerdict.NEVER_TRIED

    return None if attempts else NoVerdict.NEVER_TRIED
