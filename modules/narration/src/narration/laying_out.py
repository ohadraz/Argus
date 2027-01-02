"""What was said of an event, laid out as the line a reader follows: set apart
around its mark, beside every other fact the line carries.
"""

from __future__ import annotations

from typing import Final, assert_never

from core.stored import known
from fix_contract import FixOutcome
from incident_events import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    AgentInvoked,
    AlarmDisproven,
    AlertAcknowledged,
    AlertJoined,
    AnchoredOnTheAlarm,
    AwaitingRecovery,
    CandidateSelected,
    CandidatesReordered,
    ChangesRetrieved,
    ChangeUndone,
    ChannelsUnread,
    CommunicationFailed,
    DeploymentChangesRead,
    ExecutiveSynopsisWithheld,
    ExecutiveSynopsisWritten,
    FixAttempted,
    FlagChangesRetrieved,
    HypothesisFormed,
    IncidentEvent,
    IncidentRemembered,
    JoinedAlertSettled,
    LeadWeighed,
    LogsRetrieved,
    MessageUnderstood,
    MetricsRetrieved,
    MitigationResumed,
    NobodyHasStarted,
    OfferExpired,
    OnsetDetected,
    PersonWrote,
    PlacementRecorded,
    PlatformUnavailable,
    PostmortemWritten,
    QuestionAnswered,
    RecoveryChecked,
    RememberingFailed,
    ResolutionOffered,
    ResultWithheld,
    RetrievalRequested,
    RetrievalUnanswered,
    RolloutRead,
    ServiceRegisterRead,
    SimilarIncidentsRecalled,
    StatusChanged,
    StepRunAgain,
    VerdictReached,
    WithdrawalOffered,
)
from mitigation_contract import WHAT_IS_TRUE_OF, SaidBeside

from narration.candidates import a_candidate_cause, a_candidate_line
from narration.lines import CandidateNamed, NarrationLine, Said, set_apart
from narration.logs import a_log_line
from narration.metrics import a_bucket_row
from narration.mitigation import what_its_undo_did
from narration.ruling_out import what_it_rules_out

# How what Code-Fix said of the code is introduced beside its line: a static
# reading, which no test or run confirmed, and Code-Fix's rather than Argus's.
_A_READING_NOTHING_RAN: Final = "Code-Fix's reading of the code, which nothing ran"


def the_line(event: IncidentEvent, said: Said) -> NarrationLine:
    """The line an event is told as: what was said of it, set apart around
    its mark, beside every other fact the line carries, each read off the
    event itself."""
    before, marked, after = set_apart(said.text, said.emphasis)

    return NarrationLine(
        at=event.at,
        kind=event.kind,
        who=said.who,
        text=said.text,
        tells=[event.id],
        before_emphasis=before,
        emphasis=marked,
        after_emphasis=after,
        note=_the_note_it_ends_in(event),
        moved_from=said.moved_from,
        moved_to=said.moved_to,
        names_minute=_the_minute_it_names(event),
        names_url=_the_address_it_names(event),
        names_incident=_the_incident_it_names(event),
        names_candidate=_the_candidate_it_names(event, said.text),
        aside=_what_it_says_beside_itself(event),
        outside_the_walk=_outside_the_walk(event),
        emphasis_is_markdown=isinstance(event, QuestionAnswered),
        buckets=(
            [a_bucket_row(bucket) for bucket in event.buckets]
            if isinstance(event, MetricsRetrieved)
            else []
        ),
        log_lines=(
            [a_log_line(entry) for entry in event.entries]
            if isinstance(event, LogsRetrieved)
            else []
        ),
        changes=event.changes if isinstance(event, ChangesRetrieved) else [],
        flag_changes=event.changes if isinstance(event, FlagChangesRetrieved) else [],
        candidates=(
            [a_candidate_line(event)] if isinstance(event, HypothesisFormed) else []
        ),
        channel=event.channel if isinstance(event, RetrievalRequested) else None,
        rules_out=what_it_rules_out(event),
        put_back=what_its_undo_did(event)
    )


def _the_note_it_ends_in(event: IncidentEvent) -> str:
    """What the person who reported the incident over added to it, or nothing
    where they added nothing or no person did."""
    reported = known(event.reported) if isinstance(event, StatusChanged) else None

    return (reported.note or "") if reported is not None else ""


def _outside_the_walk(event: IncidentEvent) -> bool:
    """Whether something other than the walk's own steps put this event in
    the account.

    What a person wrote or reported, what the intent reader made of it, an offer
    and its expiry, the relay failing to post, the relay's word that nobody has
    started, and another rule's alert joining and what became of it. A status move is
    outside only when a person reported it; the walk's own moves are its steps. A lead
    weighed is not: it answers a person, at a step the walk takes either way.

    Every kind is named, so one added later is a type error here until somebody
    says which it is. Taken for the walk's by default, a new kind of chat event
    would move the label of every line of the walk after it.
    """
    match event:
        case StatusChanged():
            return known(event.reported) is not None
        case (PersonWrote() | MessageUnderstood() | ResolutionOffered() | WithdrawalOffered()
              | OfferExpired() | QuestionAnswered() | CommunicationFailed()
              | NobodyHasStarted() | AlertJoined() | JoinedAlertSettled()):
            return True
        case (AlertAcknowledged() | AgentInvoked() | StepRunAgain()
              | RetrievalRequested() | MetricsRetrieved() | LogsRetrieved()
              | ChangesRetrieved() | DeploymentChangesRead() | RolloutRead()
              | ServiceRegisterRead() | ChannelsUnread() | RetrievalUnanswered()
              | ResultWithheld() | OnsetDetected() | AnchoredOnTheAlarm()
              | HypothesisFormed() | AlarmDisproven() | LeadWeighed()
              | CandidateSelected() | ActionRefused() | ActionRecommended()
              | ActionTaken() | AwaitingRecovery() | RecoveryChecked() | VerdictReached()
              | MitigationResumed() | ChangeUndone() | FlagChangesRetrieved()
              | PlacementRecorded() | PlatformUnavailable() | FixAttempted()
              | PostmortemWritten() | ExecutiveSynopsisWritten() | ExecutiveSynopsisWithheld()
              | SimilarIncidentsRecalled() | CandidatesReordered() | IncidentRemembered()
              | RememberingFailed()):
            return False
        case _:
            assert_never(event)


def _the_minute_it_names(event: IncidentEvent) -> str:
    """The one minute a line is about, where it is about one.

    Three events name one: the onset names where the incident began, the anchor
    where the investigation looked from when nothing dated it, and a look that
    found the service back names where it ended. Each is a single minute picked
    out of a window of ninety, which is what a destination with a table of
    minutes anchors on, and none is reachable from the prose - the sentence says
    `10:13` where the table is keyed by the whole instant.

    A look that is still waiting names none, and a confirmation nothing could
    date names none either: the field is the minute this line is *about*, and a
    line with no minute in it must not offer a reader a row to jump to.
    """
    if isinstance(event, OnsetDetected):
        return event.onset

    if isinstance(event, AnchoredOnTheAlarm):
        return event.minute

    if isinstance(event, RecoveryChecked) and event.recovered_minute is not None:
        return event.recovered_minute

    return ""


def _the_incident_it_names(event: IncidentEvent) -> str:
    """The one other incident a line is about, where it is about one.

    The closest match memory found: the record the line after it may move a
    candidate on the strength of, and named by a whole id - a name a reader can
    only use where a destination leads them to it. And the incident whose
    change is open on a subject the claim was refused for, where it is another
    incident's: the page leads there, which is where a reader sees when the
    subject frees. And the one that took up an alert that had joined this one.
    """
    if isinstance(event, JoinedAlertSettled) and event.taken_up_by is not None:
        return event.taken_up_by

    if isinstance(event, SimilarIncidentsRecalled):
        return event.recalled[0].incident_id

    if (isinstance(event, ActionRefused)
            and WHAT_IS_TRUE_OF[event.refusal].beside is SaidBeside.WHOSE_OPEN_CHANGE
            and event.open_in is not None and event.open_in != event.incident_id):
        return event.open_in

    return ""


def _the_address_it_names(event: IncidentEvent) -> str:
    """Somewhere a reader can go, where the line offers one.

    Read off the pull request rather than off the sentence: the URL is already
    a field on the event, and a destination recovering it by scanning the prose
    for something beginning `http` would be parsing its own output.
    """
    if isinstance(event, FixAttempted) and event.pull_request:
        return event.pull_request.url

    return ""


def _what_it_says_beside_itself(event: IncidentEvent) -> str:
    """What Code-Fix said of the code, where no pull request holds it.

    By whether a pull request holds the explanation rather than by a list of
    outcomes: a proposal's explanation is in the pull request it opened, and
    every other outcome that carries one - nothing to change, a fix not kept,
    a model that declined and said why - is the one place a reader learns what
    would have to change instead.
    """
    if (not isinstance(event, FixAttempted)
            or event.outcome is FixOutcome.PROPOSED
            or not event.explanation):
        return ""

    return f"{_A_READING_NOTHING_RAN}: {event.explanation}"


def _the_candidate_it_names(event: IncidentEvent, text: str) -> CandidateNamed | None:
    """The candidate a line acting for one names, where `text` names it - the
    move on to it, an action taken or reached for, a refusal, a recommendation."""
    match event:
        case (CandidateSelected() | ActionTaken() | VerdictReached() | ActionRefused()
              | ActionRecommended()):
            number = known(event.candidate_number)
            if event.hypothesis_id is None or number is None:
                return None
            said_as = a_candidate_cause(number)
            return (CandidateNamed(hypothesis_id=event.hypothesis_id, said_as=said_as)
                    if said_as in text else None)
        case _:
            return None
