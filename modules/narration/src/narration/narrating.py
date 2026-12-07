"""An incident's recorded account, shaped into the lines a reader follows.

Every event becomes exactly one line. Nothing here decides what an event meant,
groups two of them into a conclusion, or drops one it finds uninteresting - the
moment this module had an opinion about the investigation, the page would be a
second investigator.

Two exceptions, and both are counting rather than judging: candidates formed in
one breath are gathered onto one line, because an investigation ranks them
against one another and split apart they read as separate findings; and
identical looks at a service that has not recovered are counted rather than
repeated, because a dozen rows saying one unchanged thing push everything else
off the screen.

Who did it is decided here because it is a fact about which component publishes
which event - a fact about this system rather than about the incident. Putting
an actor field on the events themselves would make every publisher restate its
own name on every line it wrote.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Final, NamedTuple, assert_never

from core import to_iso
from core.events import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    AgentInvoked,
    AlarmDisproven,
    AlertAcknowledged,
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
    LeadWeighed,
    LogsRetrieved,
    MessageUnderstood,
    MetricsRetrieved,
    MitigationResumed,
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
from core.models import (
    RULE_READING_FIELD,
    ActionType,
    Actor,
    ChangeEvent,
    ChangeKind,
    DeploymentComparison,
    FixOutcome,
    FlagChange,
    IncidentStatus,
    Meaning,
    PodPlacement,
    RecalledIncident,
    RecordedPlacement,
    Refusal,
    Report,
    RetrievalChannel,
    RolloutAccount,
    Verdict,
    flag_state_name,
    whose_open_change,
    why_it_was_refused,
)
from pydantic import BaseModel, Field

from narration.clock import a_minute, a_moment, a_moment_with_its_day, a_window
from narration.findings import Finding, a_finding
from narration.flags import said_as_a_state
from narration.levels import said_as_a_confidence
from narration.logs import LogLine, a_log_line
from narration.metrics import BucketRow, a_bucket_row
from narration.prose import said_plainly

# Who a reader sees on each line. The orchestrator narrates as Argus itself,
# because from outside "the orchestrator called in the Investigator" is one
# system talking about its own internals - what happened is that Argus did.
_ARGUS = "Argus"
_INVESTIGATOR = "Investigator Agent"

# What a read of Argus's own found none of, as a document leads a rule-out with
# it: the class of change, named by what came back empty. A changes read takes
# in deploys - a release is one - and flag changes together, so its class is
# whichever of the two it found none of.
NO_CHANGE_OF_ANY_KIND: Final = "A deploy, release or flag change on the service"
NO_DEPLOY: Final = "A deploy or release on the service"
NO_FLAG_CHANGE: Final = "A flag change on the service"
_NONE_OF: Final = {
    frozenset(ChangeKind): NO_CHANGE_OF_ANY_KIND,
    frozenset({ChangeKind.DEPLOY}): NO_DEPLOY,
    frozenset({ChangeKind.FLAG_TOGGLE}): NO_FLAG_CHANGE
}
# The flag provider's read counts every change but Argus's own, so that is the
# class it rules out - and only over a window it says.
NO_FLAG_CHANGE_BY_ANYONE_ELSE: Final = "A flag change by anyone but Argus"
# A rollout read showing one revision on every replica.
NO_ROLLOUT_UNDER_WAY: Final = "A rollout still under way"
# A placement whose every replica started after the onset: none ran from
# before it, so no restart of them set it off.
NO_RESTART: Final = "A restart of the replicas"

# The lines written as no clause in the past, each beside the words a sentence
# going on with it says in their place (`as_a_clause`): a move to a candidate
# and a wait are under way as their lines are written, and a disproof and an
# offer that ran out open with what they are about rather than what was done.
_MOVING_ON_TO: Final = "Moving on to "
_MOVED_ON_TO: Final = "moved on to "
_WAITING_TO_SEE: Final = "Waiting to see whether "
_WAITED_TO_SEE: Final = "waited to see whether "
_READABLE_AGAIN: Final = "its metrics can be read again"
_READABLE_AGAIN_THEN: Final = "its metrics could be read again"
_STILL_AT_THE_LEVEL: Final = "the service is still at the incident's level"
_STILL_AT_THE_LEVEL_THEN: Final = "the service was still at the incident's level"
_NOTHING_MATCHED: Final = "Nothing in the window matched the alarm's own claim"
_FOUND_NOTHING_MATCHED: Final = "found nothing in the window that matched the alarm's own claim"
_NOT_CONFIRMED_IN_TIME: Final = "not confirmed in time"
_THE_OFFER_RAN_OUT: Final = f"The offer was {_NOT_CONFIRMED_IN_TIME} - carried on"
_CARRIED_ON: Final = f"carried on - the offer was {_NOT_CONFIRMED_IN_TIME}"
_CANDIDATE_SELECTED: Final[str] = CandidateSelected.model_fields["kind"].default
_AWAITING_RECOVERY: Final[str] = AwaitingRecovery.model_fields["kind"].default
_ALARM_DISPROVEN: Final[str] = AlarmDisproven.model_fields["kind"].default
_OFFER_EXPIRED: Final[str] = OfferExpired.model_fields["kind"].default

_MITIGATION = "Mitigator"
_CODEFIX = "Code-Fix Agent"
_COMMUNICATOR = "Communicator"
_POSTMORTEM = "Postmortem Writer"
_INTENT = "Intent Reader"
# Argus's own parts, as a line names whoever said it - the names a clause gives
# "the" to, "the Mitigator restarted io-pricing", where Argus and a person go by
# their names. Public because the postmortem goes on with a line mid-sentence,
# and a name is not a part of Argus by how it happens to end.
THE_PARTS_OF_ARGUS: Final = frozenset({_INVESTIGATOR, _MITIGATION, _CODEFIX, _COMMUNICATOR,
                                       _POSTMORTEM, _INTENT})
# Whoever wrote in the incident's thread, before anybody has looked their name
# up. Not their platform id: an id is a lookup key, and a reader handed one has
# been handed a chore rather than a person. Public because a destination going
# on with a line mid-sentence says it lowered, and must know it from a name.
A_PERSON: Final = "A person"

# Why an alarm was closed as disproven, said wherever the ending is - the move's
# own line, the channel's announcement and the postmortem's head - in one set of
# words, so a reader matching them reads one finding rather than two.
THE_CLAIM_WAS_NOT_IN_THE_WINDOW: Final = "the alarm's own claim was not in the window"

# Each signal a window is judged on, by the heading of its column in the walk
# page's metrics table (`web_app`'s `evidence.html`). The rule's series as a
# noun a sentence can end on, where the column heading drops the article.
_A_SIGNAL_AS_THE_TABLE_HEADS_IT: Final[dict[str, str]] = {
    "error_rate": "errors",
    "p50_ms": "p50",
    "p95_ms": "p95",
    "p99_ms": "p99",
    "memory_used_bytes": "memory",
    RULE_READING_FIELD: "the alert rule's series"
}

# How what Code-Fix said of the code is introduced beside its line: a static
# reading, which no test or run confirmed, and Code-Fix's rather than Argus's.
_A_READING_NOTHING_RAN = "Code-Fix's reading of the code, which nothing ran"

_AGENTS = {
    Actor.ORCHESTRATOR: _ARGUS,
    Actor.INVESTIGATOR: _INVESTIGATOR,
    Actor.MITIGATION: _MITIGATION,
    Actor.CODEFIX: _CODEFIX,
    Actor.COMMUNICATOR: _COMMUNICATOR,
    Actor.POSTMORTEM: _POSTMORTEM
}

# What each retrieval channel is, said so that somebody who has never read the
# spec knows what was asked for. "changes" in particular: it means deploys,
# releases and flag changes that landed on the service, not changes Argus made -
# the flag changes named as the flag provider's history they are read from,
# since Argus reads that history itself too, and a write-up shown the two under
# different names took them for two sources and blamed the shorter read.
_CHANNELS = {
    RetrievalChannel.METRICS: "the service's per-minute metrics",
    RetrievalChannel.LOGS: "the service's log lines",
    RetrievalChannel.CHANGES: ("production change events - deploys and releases, and flag "
                               "changes from the flag provider's history")
}

# Where a person's report reached Argus when it came through Argus's own page,
# said as the place a reader would go to find whoever made it. A platform's
# report is said by the platform's own name, which its adapter gave the report.
_ARGUS_UI = "the Argus UI"

# What a person's message was read as, said as what it is rather than as the
# label. "Other" is said as what it means for the person who wrote it.
_A_MEANING = {
    Meaning.RESOLVE: "a resolution",
    Meaning.QUESTION: "a question",
    Meaning.INFORMATION: "new information",
    Meaning.WITHDRAW: "a request to stand down",
    Meaning.OTHER: "nothing to act on"
}

_HYPOTHESIS_FORMED: Final[str] = HypothesisFormed.model_fields["kind"].default
_RECOVERY_CHECKED: Final[str] = RecoveryChecked.model_fields["kind"].default


class CandidateLine(BaseModel):
    """One explanation, with what it was formed from.

    The findings travel with the claim rather than in a paragraph before it: a
    reader asking "why does it think that" is looking at the claim when they
    ask, and the answer belongs where they are looking.
    """

    # The hypothesis this is, so whatever lays the candidates out elsewhere -
    # the write-up, under labels of its own - can tell which line formed which.
    hypothesis_id: str
    # Which candidate of the incident it is (`HypothesisFormed.number`), which
    # every destination says it by.
    number: int
    summary: str
    subject: str | None
    confidence: str | None
    # The two ends of the change this candidate blamed, said the way the flag
    # table says them - struck through and picked out - so that a change reads
    # as a change wherever on the page it appears.
    moved_from: str = ""
    moved_to: str = ""
    evidence: list[Finding]


class CandidateNamed(BaseModel):
    """The candidate a line acted for, and the words the line names it in."""

    hypothesis_id: str
    said_as: str


class NarrationLine(BaseModel):
    """One thing that happened, as a reader sees it.

    `who` is on every line because "what did Argus do" is really "which of
    Argus's agents did what": a story where every sentence has the same silent
    subject reads as one program doing everything, which is the opposite of
    what this system is.

    The evidence a line read travels on it - the retrieval knows what came back
    - while the page lays those out in tables of their own. `links_to_minute`
    is how the two are joined: the line naming a minute points at that minute's
    row rather than making a reader find it.

    `kind` is carried through from the event so the page can style a line by
    what it is without matching on its prose.
    """

    at: datetime
    kind: str
    who: str
    text: str
    # One word inside `text` that the page sets apart - the flag a line is
    # about, the status an incident moved to. Split here rather than marked up
    # here: a view that returned HTML would be a view that could inject it, and
    # the template can put a tag around three strings perfectly well.
    before_emphasis: str = ""
    emphasis: str = ""
    after_emphasis: str = ""
    # A state the line's subject left and the state it arrived in, said the way
    # the flag table says them: struck through and picked out, so a change
    # reads as a change wherever it appears on the page.
    moved_from: str = ""
    moved_to: str = ""
    # The minute this line is about, where it is about one - the onset names a
    # single minute out of ninety. Carried as the value it is rather than as a
    # link: a destination with a table of minutes points at the row, and one
    # without simply reads the sentence.
    names_minute: str = ""
    # The address this line is about, where it is about one - so far, the pull
    # request a proposed fix can be read at. Carried for the same reason as the
    # minute, and separate from the marked word for a sharper one: on a failed
    # attempt the marked word is the refusal, so a destination that linked
    # whatever a line happened to mark would offer a reader prose to click on.
    names_url: str = ""
    # The other incident this line is about, where it is about one - so far, the
    # closest match memory found. Carried as the id rather than as a link, as the
    # minute is: a destination with a page per incident leads there, and one
    # without simply reads the sentence.
    names_incident: str = ""
    # The candidate this line acted for, where it names one - which hypothesis,
    # and the words naming it in `text`. Carried so a destination with labels
    # of its own for the candidates - the write-up's `C3` - can say it by the
    # label, rather than beside a row going by one name in words of another.
    names_candidate: CandidateNamed | None = None
    # A sentence to show under the line rather than in it - so far, what
    # Code-Fix said of the code where no pull request holds its explanation,
    # labelled as a reading nothing ran so it is not taken for a plan of
    # Argus's. Markdown, as Code-Fix wrote it for a pull request's body. Left
    # out of `said_in_full`: the postmortem carries it already.
    aside: str = ""
    # Each word of the line as it is shown that opens somewhere, and where - so
    # far, a revision the incident read, said short and leading to its commit.
    # Set where a line is shown (`shown`) and nowhere else: the record and what
    # a model is told name the revision as written, and link nothing.
    links: dict[str, str] = Field(default_factory=dict)
    # Whether this line is outside the walk: there because a person wrote or
    # pressed something, or because the relay could not post, rather than at a
    # step the walk takes whoever is watching. Where such a line lands among the
    # walk's - and whether it is there at all - is a matter of timing, so a
    # destination numbering the walk's lines numbers these apart: counted with
    # them, a message written a second earlier renumbers everything after it.
    outside_the_walk: bool = False
    # Whether the marked part was written in Markdown - so far, a model's answer
    # to a question from the thread. Said rather than rendered here: each
    # destination renders it in its own markup, and one that set it apart as a
    # word would wrap paragraphs and lists in one emphasis.
    emphasis_is_markdown: bool = False
    # How many identical looks this line stands for. The wait polls every few
    # seconds and says the same thing each time; a dozen rows saying it is
    # noise, and none at all is a page that looks stuck.
    repeated: int = 1
    buckets: list[BucketRow] = []
    log_lines: list[LogLine] = []
    changes: list[ChangeEvent] = []
    flag_changes: list[FlagChange] = []
    # The explanations formed in one breath. A list rather than a line each,
    # because an investigation arrives at its candidates together and ranks
    # them against one another - split apart they read as three separate
    # findings, and the ranking loses the comparison it was made in.
    candidates: list[CandidateLine] = []
    # What a request for evidence asked for, where the line is one - so a
    # destination can pair it with the read that answered it without matching
    # on its words, as `kind` lets it style a line.
    channel: RetrievalChannel | None = None
    # The class of change a read of Argus's own found none of, where it found
    # none (`NO_CHANGE_OF_ANY_KIND` and the rest) - what a document that rules
    # it out leads with. Left out of `text`: the line says what came back, and
    # this is what that rules out.
    rules_out: str = ""
    # Whether a document may rest a rule-out on this line, as the event it was
    # said from declares (`may_rule_out`). Required: every line is said from an
    # event, and a default would hide a line that forgot to carry it.
    may_rule_out: bool
    # What the undo of an action judged refuted did, in its own words, where the
    # line says one - "monthly-spend-feature was put back ON" - and nothing on
    # every other line. Said in `text` after the verdict as well: a document
    # crediting the put-back alone says this, since the verdict beside it is the
    # one thing on the line a document may fault.
    put_back: str = ""


def build_narration(events: Sequence[IncidentEvent]) -> list[NarrationLine]:
    """Shapes an incident's recorded account into the lines a reader follows.

    The order is the one the events were published in, kept rather than
    re-imposed: the account is a sequence, and a view that sorted it again
    would be telling a different story from the one that happened.

    Every event becomes exactly one line. Nothing here decides what an event
    meant, groups two of them into a conclusion, or drops one it finds
    uninteresting - the moment this function had an opinion about the
    investigation, the page would be a second investigator.
    """
    narration: list[NarrationLine] = []

    for event in events:
        if isinstance(event, HypothesisFormed) and _still_the_same_finding(narration):
            narration[-1] = _also_carrying(narration[-1], event)
            continue

        line = a_narration_line(event)

        if _says_the_same_as_the_last_look(line, narration):
            narration[-1] = _looked_again(narration[-1])
            continue

        narration.append(line)

    return narration


def each_wait_told_once(narration: list[NarrationLine]) -> list[NarrationLine]:
    """The narration with every wait for recovery told by its last look alone.

    For a destination that numbers the walk's lines. How many looks a wait
    took, and which of them a person's message fell between, is a matter of
    timing - so told look by look, one walk numbers differently from one run to
    the next. The last look is the one that says what the wait came to; the
    looks before it said only that it had not yet.

    A wait is the run of looks with no other line of the walk's between them.
    A line outside the walk stays where it fell and ends no wait.
    """
    return [line for position, line in enumerate(narration)
            if not (line.kind == _RECOVERY_CHECKED
                    and _the_walk_looks_again(narration[position + 1:]))]


def said_as_meant(line: NarrationLine, meaning: Meaning, name: str | None) -> NarrationLine:
    """A person's message said as what it turned out to mean, by the person
    who wrote it - for a destination telling the incident once it is over.

    Told as it arrived, the line can say only that somebody wrote; what it
    meant is decided after, and said on a line of its own. A telling written
    afterwards has both, and a report said as no more than something written
    reads as one Argus was free to pass over - so the two that end an incident
    are said as the report and the request they were. Any other meaning is said
    as written: what came of it is its own line.

    `name` is who the chat platform says wrote it, `None` where it could not
    say, and then the line keeps the person unnamed.
    """
    match meaning:
        case Meaning.RESOLVE:
            text = f"Reported the incident resolved in the thread: {line.emphasis}"
        case Meaning.WITHDRAW:
            text = f"Asked Argus to stand down in the thread: {line.emphasis}"
        case Meaning.QUESTION | Meaning.INFORMATION | Meaning.OTHER:
            return line
        case _:
            assert_never(meaning)

    before, marked, after = _set_apart(text, line.emphasis)

    return line.model_copy(update={"who": name or A_PERSON,
                                   "text": text,
                                   "before_emphasis": before,
                                   "emphasis": marked,
                                   "after_emphasis": after})


def a_narration_line(event: IncidentEvent) -> NarrationLine:
    """One event, said in words, by somebody.

    A `match` over the event types rather than a lookup keyed on `kind`, so a
    new event type that nobody wrote a line for is a type error rather than a
    line that silently reads "unknown".
    """
    match event:
        case AlertAcknowledged():
            said = _said_of_alert_acknowledged(event)
        case AgentInvoked():
            said = _said_of_agent_invoked(event)
        case StatusChanged() if event.reported is not None:
            said = _said_of_status_changed_on_a_report(event, event.reported)
        case StatusChanged():
            said = _said_of_status_changed(event)
        case RetrievalRequested():
            said = _said_of_retrieval_requested(event)
        case MetricsRetrieved():
            said = _said_of_metrics_retrieved(event)
        case LogsRetrieved():
            said = _said_of_logs_retrieved(event)
        case ChangesRetrieved():
            said = _said_of_changes_retrieved(event)
        case DeploymentChangesRead():
            said = _said_of_deployment_changes_read(event)
        case RolloutRead():
            said = _said_of_rollout_read(event)
        case ServiceRegisterRead():
            said = _said_of_service_register_read(event)
        case FlagChangesRetrieved():
            said = _said_of_flag_changes_retrieved(event)
        case ChannelsUnread():
            said = _said_of_channels_unread(event)
        case OnsetDetected():
            said = _said_of_onset_detected(event)
        case AnchoredOnTheAlarm():
            said = _said_of_anchored_on_the_alarm(event)
        case PlacementRecorded():
            said = _said_of_placement_recorded(event)
        case HypothesisFormed():
            said = _said_of_hypothesis_formed(event)
        case ActionTaken():
            said = _said_of_action_taken(event)
        case AwaitingRecovery():
            said = _said_of_awaiting_recovery(event)
        case RecoveryChecked():
            said = _said_of_recovery_checked(event)
        case VerdictReached():
            said = _said_of_verdict_reached(event)
        case FixAttempted():
            said = _said_of_fix_attempted(event)
        case PostmortemWritten():
            said = _said_of_postmortem_written(event)
        case ExecutiveSynopsisWritten():
            said = _said_of_executive_synopsis_written(event)
        case ExecutiveSynopsisWithheld():
            said = _said_of_executive_synopsis_withheld(event)
        case CandidateSelected():
            said = _said_of_candidate_selected(event)
        case ActionRefused():
            said = _said_of_action_refused(event)
        case ActionRecommended():
            said = _said_of_action_recommended(event)
        case AlarmDisproven():
            said = _said_of_alarm_disproven(event)
        case MitigationResumed():
            said = _said_of_mitigation_resumed(event)
        case ChangeUndone():
            said = _said_of_change_undone(event)
        case SimilarIncidentsRecalled():
            said = _said_of_similar_incidents_recalled(event)
        case CandidatesReordered():
            said = _said_of_candidates_reordered(event)
        case IncidentRemembered():
            said = _said_of_incident_remembered(event)
        case RememberingFailed():
            said = _said_of_remembering_failed(event)
        case StepRunAgain():
            said = _said_of_step_run_again(event)
        case RetrievalUnanswered():
            said = _said_of_retrieval_unanswered(event)
        case ResultWithheld():
            said = _said_of_result_withheld(event)
        case PlatformUnavailable():
            said = _said_of_platform_unavailable(event)
        case CommunicationFailed():
            said = _said_of_communication_failed(event)
        case PersonWrote():
            said = _said_of_person_wrote(event)
        case MessageUnderstood():
            said = _said_of_message_understood(event)
        case ResolutionOffered():
            said = _said_of_resolution_offered(event)
        case WithdrawalOffered():
            said = _said_of_withdrawal_offered(event)
        case OfferExpired():
            said = _said_of_offer_expired(event)
        case LeadWeighed():
            said = _said_of_lead_weighed(event)
        case QuestionAnswered():
            said = _said_of_question_answered(event)
        case _:
            assert_never(event)

    return _the_line(event, said)


class _Said(NamedTuple):
    """What one event's line says and who says it - the part of a line
    that differs by the kind of event. Only an action taken moves anything,
    and not every line marks something, so those three default to nothing."""

    who: str
    text: str
    emphasis: str = ""
    moved_from: str = ""
    moved_to: str = ""


def _the_line(event: IncidentEvent, said: _Said) -> NarrationLine:
    """The line an event is told as: what was said of it, set apart around
    its mark, beside every other fact the line carries, each read off the
    event itself."""
    before, marked, after = _set_apart(said.text, said.emphasis)

    return NarrationLine(
        at=event.at,
        kind=event.kind,
        who=said.who,
        text=said.text,
        before_emphasis=before,
        emphasis=marked,
        after_emphasis=after,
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
            [a_log_line(line) for line in event.lines]
            if isinstance(event, LogsRetrieved)
            else []
        ),
        changes=event.changes if isinstance(event, ChangesRetrieved) else [],
        flag_changes=event.changes if isinstance(event, FlagChangesRetrieved) else [],
        candidates=(
            [a_candidate_line(event)] if isinstance(event, HypothesisFormed) else []
        ),
        channel=event.channel if isinstance(event, RetrievalRequested) else None,
        rules_out=_what_it_rules_out(event),
        may_rule_out=event.may_rule_out,
        put_back=_what_its_undo_did(event)
    )


def _said_of_alert_acknowledged(event: AlertAcknowledged) -> _Said:
    who = _ARGUS
    text = f"Received {event.alert.alert_name} on {event.alert.service}"

    return _Said(who=who, text=text)


def _said_of_agent_invoked(event: AgentInvoked) -> _Said:
    who = _ARGUS
    text = f"Called in the {_an_agent(event.agent)}"

    return _Said(who=who, text=text)


def _said_of_status_changed_on_a_report(event: StatusChanged, reported: Report) -> _Said:
    # The one move Argus did not make, so said in the name of the person
    # who made it. Their note stands where Argus's reason would: it is
    # the only account of why there is.
    who = reported.by
    emphasis = str(event.to_status).upper()
    text = (f"Moved the incident to {emphasis} from "
            f"{where_a_report_came_from(reported)}"
            f"{f' - {reported.note}' if reported.note else ''}")

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_status_changed(event: StatusChanged) -> _Said:
    who = _ARGUS
    emphasis = str(event.to_status).upper()
    text = f"Moved the incident to {emphasis}{_why_it_moved(event)}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_retrieval_requested(event: RetrievalRequested) -> _Said:
    who = _INVESTIGATOR
    text = (
        f"Asked for {_CHANNELS[event.channel]}{_narrowed(event.containing)}, "
        f"{a_window(event.window_start, event.window_end, beside=to_iso(event.at))}"
    )

    return _Said(who=who, text=text)


def _narrowed(containing: str | None) -> str:
    """The text a read was narrowed to, as a phrase to follow what it read -
    nothing for a whole read. Said wherever the read is: a timeline that says
    "read the logs" of a narrowed read says the logs held nothing else."""
    return f' containing "{containing}"' if containing is not None else ""


def _said_of_metrics_retrieved(event: MetricsRetrieved) -> _Said:
    who = _INVESTIGATOR
    # A count where the rows run on, and an absence where they stop. The
    # count is true either way and it describes the wrong thing in the
    # second case: every minute it counts is from before the incident, and
    # the incident is that there are none after. The end is the start
    # of the last minute read, so said as a minute that was read:
    # "stop at" it reads as though that minute were missing too. A read
    # that stopped with no end read no minute, and its count says so.
    text = (
        f"Read the service's metrics - they stop after the minute at "
        f"{a_minute(event.window_end, beside=to_iso(event.at))}, and nothing "
        f"covers the minutes since"
        if event.stopped_before_the_alert and event.window_end is not None else
        f"Read back {len(event.buckets)} minutes of metrics"
    )

    return _Said(who=who, text=text)


def _said_of_logs_retrieved(event: LogsRetrieved) -> _Said:
    who = _INVESTIGATOR
    read = len(event.lines)
    text = f"Read back {read} log line{'s' if read != 1 else ''}{_narrowed(event.containing)}"

    return _Said(who=who, text=text)


def _said_of_changes_retrieved(event: ChangesRetrieved) -> _Said:
    who = _INVESTIGATOR
    read = len(event.changes)
    text = f"Read back {read} production change{'s' if read != 1 else ''}"

    return _Said(who=who, text=text)


def _said_of_deployment_changes_read(event: DeploymentChangesRead) -> _Said:
    who = _INVESTIGATOR
    text = _what_a_deployment_read_found(event)

    return _Said(who=who, text=text)


def _said_of_rollout_read(event: RolloutRead) -> _Said:
    who = _INVESTIGATOR
    text = (f"Read how far the deployment had rolled out - "
            f"{_how_far_it_rolled_out(event.account, beside=to_iso(event.at))}")

    return _Said(who=who, text=text)


def _said_of_service_register_read(event: ServiceRegisterRead) -> _Said:
    who = _INVESTIGATOR
    # Whose each dependency is, beside its name: a cause resting on one
    # rests on whose it is, which decided whether anything could be done.
    text = ("Read the service register - " + (
        "the service calls " + ", ".join(
            f"{dependency.name} ({dependency.ownership}, owned by {dependency.owner})"
            for dependency in event.dependencies)
        if event.dependencies else
        "it records nothing the service calls"))

    return _Said(who=who, text=text)


def _said_of_flag_changes_retrieved(event: FlagChangesRetrieved) -> _Said:
    # The walk's own read, made every round before any agent is called
    # in to act on it.
    # Over the window it was read, and by whom: "none changed lately"
    # has no span, and the read leaves Argus's own toggles out. An
    # event written before the window was carried says "recent", as it
    # always did, rather than a span made up for it.
    who = _ARGUS
    read = len(event.changes)
    changes = f"flag change{'s' if read != 1 else ''}"
    text = (
        f"Read the flag provider's history - {read} {changes} by anyone but Argus, "
        f"{a_window(event.window_start, event.window_end, beside=to_iso(event.at))}"
        if event.window_start is not None and event.window_end is not None
        else f"Read the flag provider's history - {read} recent {changes}"
    )

    return _Said(who=who, text=text)


def _said_of_channels_unread(event: ChannelsUnread) -> _Said:
    who = _INVESTIGATOR
    # Said out loud because the page cannot show it any other way: a
    # channel nobody asked for leaves exactly the same gap as one that
    # was read and had nothing in it, and a reader who cannot tell
    # them apart cannot tell an incomplete investigation from an
    # inconclusive one.
    unread = ", ".join(channel.value for channel in event.channels)
    text = (
        f"Did not read {unread}" if event.channels
        else "Read every channel available"
    )

    return _Said(who=who, text=text)


def _said_of_onset_detected(event: OnsetDetected) -> _Said:
    who = _INVESTIGATOR
    # Beside the line's own moment: a fault found a week after it began
    # has an onset that, as a clock time alone, reads as this morning.
    text = (
        f"Placed the start of the incident at "
        f"{a_minute(event.onset, beside=to_iso(event.at))}"
    )

    return _Said(who=who, text=text)


def _said_of_anchored_on_the_alarm(event: AnchoredOnTheAlarm) -> _Said:
    who = _INVESTIGATOR
    # Where it looked from and, in the same breath, that this is not
    # when it began: said as a start, it dated the incident from the
    # moment the alarm went off.
    text = (
        f"Looked from {a_minute(event.minute, beside=to_iso(event.at))}, the "
        f"minute the alarm fired in - nothing dates when the incident began"
    )

    return _Said(who=who, text=text)


def _said_of_placement_recorded(event: PlacementRecorded) -> _Said:
    who = _INVESTIGATOR
    emphasis, text = _where_the_replicas_ran(event.placement)

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_hypothesis_formed(event: HypothesisFormed) -> _Said:
    who = _INVESTIGATOR
    text = _how_many_candidates(1)

    return _Said(who=who, text=text)


def _said_of_action_taken(event: ActionTaken) -> _Said:
    moved_from = moved_to = ""
    who = _MITIGATION
    emphasis = event.subject or ""
    text = _an_action_taken(event)
    if event.enabled is not None:
        moved_from = flag_state_name(enabled=not event.enabled)
        moved_to = flag_state_name(enabled=event.enabled)

    return _Said(who=who, text=text, emphasis=emphasis, moved_from=moved_from, moved_to=moved_to)


def _said_of_awaiting_recovery(event: AwaitingRecovery) -> _Said:
    who = _MITIGATION
    # A blind spot's wait as what it waits for: no level was read while
    # its minutes were missing, so none is left to be still at.
    waiting_for = (_READABLE_AGAIN if event.until_read_again
                   else _STILL_AT_THE_LEVEL)
    text = (
        f"{_WAITING_TO_SEE}{waiting_for}, "
        f"from {a_minute(event.from_minute)} - "
        f"up to {int(event.seconds_allowed)}s"
    )

    return _Said(who=who, text=text)


def _said_of_recovery_checked(event: RecoveryChecked) -> _Said:
    who = _MITIGATION
    # Without the minute the look is judged *from* - `event.minute`.
    # That one is in the future when the look happens, since it is the
    # minute being waited for, and a line stamped 19:21 that talks about
    # 19:22 reads as a page that cannot tell the time. The line above it
    # already says what is being waited for and for how long.
    #
    # The minute the service came back at is the opposite case on every
    # count, which is why it is said. It is in the past, it is the one
    # thing here a reader cannot work out from the lines around it, and
    # where it precedes the action it is the only place a reader can see
    # that the service recovered before Argus touched it.
    text = f"Looked at the service - {_what_the_look_settled(event)}"

    return _Said(who=who, text=text)


def _said_of_verdict_reached(event: VerdictReached) -> _Said:
    who = _MITIGATION
    # Red or green, and in capitals: this is the sentence the whole
    # mitigation was for, and a reader scanning a screen from across a
    # room should be able to find it without reading the line.
    emphasis = event.outcome.upper()
    text = f"Judged the action {emphasis}"
    # Nothing was judged: a person ended the incident while the service
    # was watched, and a verdict in capitals would read as one reached.
    if event.outcome is Verdict.STOPPED:
        emphasis = ("Stopped before judging the action" if event.performed
                    else "Stopped before taking the action")
        text = f"{emphasis} - a person ended the incident"
    # Nothing was done either: the attempt ended before its write, so
    # no line above announced it, and "judged" would claim a test.
    # Why, in the tier's words, where a tier said: the only reason
    # this line has for an explanation passed over untested.
    elif not event.performed:
        why = (f": {event.not_performed_because}"
               if event.not_performed_because else "")
        text = (f"{_what_was_reached_for_and_not_done(event)}"
                f"{_for_its_candidate(event.candidate_number)} - {emphasis}{why}")
    # Done, and never read: every look at the service went unanswered,
    # or somebody overtook the change before it was watched.
    elif not event.judged:
        text = f"Could not judge the action - {emphasis}"
    # Refuted, and the change put back or left as found: in the undo's
    # own words, the cleanup line's, since nothing else live says it.
    # Not an escalated undo's, whose words the move line beside it
    # already says.
    elif put_back := _what_its_undo_did(event):
        text = f"Judged the action {emphasis} - {put_back}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_fix_attempted(event: FixAttempted) -> _Said:
    who = _CODEFIX
    emphasis, text = _what_came_of_looking_at_the_code(event)

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_postmortem_written(event: PostmortemWritten) -> _Said:
    who = _POSTMORTEM
    # The cause is marked because it is what a reader scanning a list
    # of endings is looking for - inside the summary, which says it.
    # Where there is none the line still exists, and an empty mark
    # simply marks nothing.
    emphasis = event.cause_in_plain_words or ""
    text = _the_postmortem_in_short(event)

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_executive_synopsis_written(event: ExecutiveSynopsisWritten) -> _Said:
    who = _POSTMORTEM
    # No word of it: it shows pay, and is for the people it is sent to.
    text = "Wrote the executive synopsis"

    return _Said(who=who, text=text)


def _said_of_executive_synopsis_withheld(event: ExecutiveSynopsisWithheld) -> _Said:
    who = _POSTMORTEM
    text = f"Withheld the executive synopsis - {event.reason}"

    return _Said(who=who, text=text)


def _said_of_candidate_selected(event: CandidateSelected) -> _Said:
    who = _ARGUS
    # The number rather than the summary, as every line acting for the
    # candidate names it. The summary is the Investigator's claims, and
    # said on Argus's own line they read as what happened; they stay in
    # the candidate's row, which the number leads to. The number is the
    # candidate's from when it was formed, so a list added to since
    # does not move it.
    text = (f"{_MOVING_ON_TO}{a_candidate_cause(event.candidate_number)}"
            if event.candidate_number is not None else
            f"{_MOVING_ON_TO}the next candidate cause")

    return _Said(who=who, text=text)


def _said_of_action_refused(event: ActionRefused) -> _Said:
    who = _ARGUS
    # The reason, for the same reason a refused message marks its
    # refusal: the two are different findings, and which of them
    # happened is the only part a person can act on.
    emphasis = why_it_was_refused(event.refusal)
    text = (f"Refused to act on {a_candidate_cause(event.candidate_number)} - {emphasis}"
            if event.candidate_number is not None else
            f"Refused to act - {emphasis}")
    # Where the failure is another company's, the one line that says
    # it is theirs says why no change to this code follows - and whom
    # to ask, where the register says whose. Nothing else on the page
    # or in the thread says either.
    if event.refusal is Refusal.SOMEBODY_ELSES_SERVICE:
        text += (f" - ask {event.dependency.owner} to restore "
                 f"{event.dependency.name}, and no code fix is looked for"
                 if event.dependency is not None else
                 " - no code fix is looked for")
    # Whose change is open on the subject, where the claim refused it:
    # the sentence before this has no event to name an incident from.
    if event.refusal is Refusal.SUBJECT_ALREADY_OPEN:
        text += whose_open_change(event.open_in, event.incident_id)

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_action_recommended(event: ActionRecommended) -> _Said:
    who = _ARGUS
    # The subject rather than the kind, because the kind is not
    # something anybody can go and do: "revert a feature flag" is a
    # category, and the flag's name is the instruction.
    emphasis = event.subject or ""
    # The gerund the demotion line, the tried-and-filed line and the
    # recall share, rather than another spelling of the same action.
    # This is one more place the same fact is said - Argus would have
    # done this - and a reader matching them should not have to read
    # two tenses.
    text = (
        f"Left for a person to do - "
        f"{what_the_action_does(event.action_type, emphasis)}"
        f"{_for_its_candidate(event.candidate_number)}"
    )

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_alarm_disproven(event: AlarmDisproven) -> _Said:
    who = _ARGUS
    # The condition the rule reported, because that is the thing found
    # not to be there. Marking the service or the status instead would
    # leave a reader knowing Argus stopped and not what it ruled out -
    # and what they do next depends on which series the rule was about.
    emphasis = event.condition
    # The span and the count both, in the one line, for the reason the
    # event carries both: nothing later checks a disproof, so a reader
    # scanning the timeline is the last check there is. A window that
    # holds fewer minutes than its ends suggest is the one a disproof
    # should be doubted over, and that is invisible unless both are said.
    # Its ends as every other row says a minute, and its signals as the
    # metrics table beside it heads them.
    text = (
        f"{_NOTHING_MATCHED} - "
        f"{emphasis} - in {_any_of(event.signals_judged)}, over "
        f"{event.minutes_judged} minute"
        f"{'' if event.minutes_judged == 1 else 's'} read between "
        f"{a_minute(event.earliest_minute, beside=event.latest_minute)} and "
        f"{a_minute(event.latest_minute, beside=event.earliest_minute)}. "
        f"The rule fired rather than the service failing"
    )

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_mitigation_resumed(event: MitigationResumed) -> _Said:
    who = _ARGUS
    emphasis = str(event.outcome).upper()
    text = (
        f"Picked the incident back up and read the verdict already "
        f"recorded for this candidate: {emphasis}"
    )

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_change_undone(event: ChangeUndone) -> _Said:
    who = _ARGUS
    # The subject, as an action marks it: the restore and the change
    # it reverses are the same subject a page apart, and a reader
    # matching them up should not have to read two spellings.
    emphasis = event.subject
    # What became of it is the answer's own detail, verb and all: only
    # the kind of change knows which verb fits - a flag was put back ON,
    # a write that failed could not be put back, one half done was only
    # partly put back. A heading of this line's own in front of it said
    # the outcome twice, and over a failed write said "could not be read".
    text = f"{emphasis} {event.detail}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_similar_incidents_recalled(event: SimilarIncidentsRecalled) -> _Said:
    who = _ARGUS
    # How many, marked, rather than the ids. The count is what a reader
    # scanning a timeline can act on - whether memory had anything to say
    # about this incident at all - and a row of identifiers is a lookup
    # nobody performs mid-incident. The closest one is named in the
    # sentence, because it is the record the line after this may move a
    # candidate on the strength of.
    #
    # Named as the closest match rather than as the head of an order. One
    # match is the ordinary case, and "nearest first" is a claim about a
    # sequence that a single incident does not have.
    #
    # With what the closest one tried and what came of each, because
    # that is what a reader can use: an id alone sends them to look it
    # up, and an action this incident is about to take again, refuted
    # there, is a recurrence - the evidence that bears most on whether
    # the cause it answers is the cause at all. Said in the words the
    # line that filed it used, so the two read as one fact.
    found = len(event.recalled)
    closest = event.recalled[0]
    emphasis = f"{found} earlier incident{'s' if found != 1 else ''}"
    text = (
        f"Found {emphasis} like this one in memory, the closest match "
        f"being incident {closest.incident_id}{_what_it_tried(closest)}"
    )

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_candidates_reordered(event: CandidatesReordered) -> _Said:
    who = _ARGUS
    # The action, because what moved the candidate is that this action
    # was taken before and did not help - and the subject alone leaves
    # a reader unable to tell which experiment is being skipped. The
    # past incident is in the sentence rather than marked: it is where
    # the reason lives, not what the line is about.
    emphasis = what_the_action_does(event.action_type, event.subject)
    text = (
        f"Moved {emphasis} down the list - it was tried on incident "
        f"{event.on_the_strength_of} and refuted there"
    )

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_incident_remembered(event: IncidentRemembered) -> _Said:
    who = _ARGUS
    # The actions, because they are the whole content of what was
    # filed: a later incident reads this record to find out what was
    # done here, and the description it was found by is a fact about
    # searching rather than about the incident.
    #
    # Said the way the reordering above says one, because the two
    # lines are about the same thing a record away from each other -
    # what this incident filed, and what a later one was spared.
    emphasis = ", ".join(
        what_the_action_does(identity.action_type, identity.subject)
        for identity in event.tried
    )
    text = f"Filed what was tried on this incident: {emphasis}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_remembering_failed(event: RememberingFailed) -> _Said:
    who = _ARGUS
    # The reason is set apart for the reason a refused message sets one
    # apart: a store that is down and a store nobody configured are
    # fixed by different people, and neither is fixed by knowing that
    # something failed.
    emphasis = event.refusal
    text = f"Could not file what was tried - {emphasis}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_step_run_again(event: StepRunAgain) -> _Said:
    who = _ARGUS
    # Said for whoever already heard the interrupted attempt: a channel
    # carried its lines, and the lines after this one tell the same
    # step again. The step as the walk names it, in words rather than
    # as an identifier.
    emphasis = event.step.replace("_", " ")
    text = (
        f"Running the {emphasis} step again from its start - it was "
        f"interrupted, and what follows replaces what it had said"
    )

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_retrieval_unanswered(event: RetrievalUnanswered) -> _Said:
    who = _ARGUS
    # Argus's voice for all three publishers, though one of them is a
    # mitigation waiting on the service and another is a tool the model
    # asked for. `PlatformUnavailable` below is credited the same way and
    # for the same reason: the tier reported a call that failed, and what
    # is said here is the walk's conclusion about what it therefore does
    # not know.
    #
    # What was asked is set apart rather than the minute. The minute
    # places the gap and what was asked is the thing somebody has to go
    # and look at - the same division the two lines above draw.
    emphasis = event.what_was_asked
    # The minute only where there is one, and said as the thing being
    # judged rather than as the moment of the read. A verification's
    # failed pass is about a minute in the near future - the one being
    # waited for - so "for" reads correctly and "at" would not.
    about = (
        "" if event.minute is None else f" for {a_minute(event.minute)}"
    )
    # The reason last, and only where there is one. It is the half a
    # reader acts on, and it goes after the minute so that neither reads
    # as qualifying the other.
    why = "" if event.because is None else f" - {event.because}"
    text = f"Could not read {emphasis}{about}{why}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_result_withheld(event: ResultWithheld) -> _Said:
    who = _ARGUS
    # Argus's voice rather than the agent's: the agent asked and was answered,
    # and it is the run's room, kept by Argus, that would not take the answer.
    # The tool is set apart, as what was asked is where a read went unanswered.
    emphasis = event.what_was_asked
    text = (f"Did not show the agent what {emphasis} answered - it was too large "
            f"for the tokens the run had left")

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_platform_unavailable(event: PlatformUnavailable) -> _Said:
    who = _ARGUS
    # The platform is set apart rather than the actions, because it is
    # the half somebody has to go and look at: the actions are what it
    # cost this incident, and the platform is what is broken.
    emphasis = event.platform
    # Said from what the event carries rather than from the mapping that
    # holds it today. An incident read months later has to say what went
    # away then - and a line generated from the current mapping would
    # quietly re-describe an old incident every time a mitigation is
    # added.
    #
    # Named one by one rather than counted. "Four actions" tells a reader
    # how much was lost and not what, and what is the half that says
    # whether the thing they are holding could have been acted on at all.
    text = (
        f"Could not reach {emphasis} - "
        f"{_and_then_some(event.actions_unavailable)} unavailable"
    )

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_communication_failed(event: CommunicationFailed) -> _Said:
    who = _COMMUNICATOR
    # The one line on the page about the page's own rival: everything
    # else here was read in Slack too, and this says which line was
    # not. The refusal is set apart because it is the actionable half
    # - a renamed channel and a revoked token are fixed by different
    # people, and neither is fixed by knowing that something failed.
    emphasis = event.refusal
    text = f"Could not tell {event.channel} - {emphasis}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_person_wrote(event: PersonWrote) -> _Said:
    who = A_PERSON
    # Their words, untouched and set apart. What Argus made of them is
    # the next line, in the intent reader's voice, so that the person and
    # Argus's classification of them are never one sentence.
    emphasis = event.text
    text = f"Wrote in the incident's thread: {emphasis}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_message_understood(event: MessageUnderstood) -> _Said:
    who = _INTENT
    emphasis = _A_MEANING[event.meaning]
    # One nobody could classify is said as such, not as the model's reading
    # of it: "nothing to act on" was a judgement, and here nobody made one.
    text = (f"Could not classify the message, so took it as {emphasis}" if event.unclassified
            else f"Classified the message as {emphasis}")

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_resolution_offered(event: ResolutionOffered) -> _Said:
    who = _INTENT
    # Named, because only that person's press counts. Somebody the chat
    # platform could not name was still asked, and is said as such
    # rather than left out of the sentence.
    emphasis = event.person_name or "whoever wrote it"
    text = f"Asked {emphasis} to confirm the incident is resolved"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_withdrawal_offered(event: WithdrawalOffered) -> _Said:
    who = _INTENT
    # Named for the reason a resolution offer is, and saying what the
    # press does, because it does something a person might not expect:
    # Argus puts back what it changed on the way out.
    emphasis = event.person_name or "whoever wrote it"
    text = (f"Asked {emphasis} to confirm Argus should stand down "
            f"and put back what it changed")

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_offer_expired(event: OfferExpired) -> _Said:
    who = _ARGUS
    # Argus's line, not the intent reader's: carrying on is the walk's
    # decision. It says why the next step came, so it does not read as
    # one taken over the head of a person who asked for an ending.
    # Whichever ending: the expiry names only the message.
    emphasis = _NOT_CONFIRMED_IN_TIME
    text = _THE_OFFER_RAN_OUT

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_lead_weighed(event: LeadWeighed) -> _Said:
    who = _INVESTIGATOR
    # The answer owed to whoever wrote it, in their own thread: what the
    # Investigator made of it, set apart, and why - a standing with no
    # reason is a verdict nobody can check.
    emphasis = event.standing.value
    text = f"Weighed the lead from the thread as {emphasis} - {event.reason}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _said_of_question_answered(event: QuestionAnswered) -> _Said:
    who = _INTENT
    # The reply owed to whoever asked, in their own thread: the answer
    # whole and set apart, because a shortened answer sends the reader
    # looking for the rest of it somewhere else.
    emphasis = event.answer
    text = f"Answered the question from the thread: {emphasis}"

    return _Said(who=who, text=text, emphasis=emphasis)


def _what_its_undo_did(event: IncidentEvent) -> str:
    """What the undo of an action judged refuted did, as the verdict's line says
    it after the verdict - or nothing, where the line says no such undo."""
    if (isinstance(event, VerdictReached) and event.outcome is Verdict.REFUTED
            and event.performed and event.judged and event.undone_detail and event.subject):
        return f"{event.subject} {event.undone_detail}"

    return ""


def _what_it_rules_out(event: IncidentEvent) -> str:
    """The class of change a read of Argus's own found none of, said as a
    document leads a rule-out with it - or nothing, where the read found what
    it looked for or the event is no such read.

    By what the read found, not by what it was: a changes read that came back
    with the flag that caused the incident rules out a deploy, and said as
    ruling out "a deploy, release or flag change" it would rule out the cause.
    A verdict is never one - a revert judged refuted that never reached the
    service left its flag the cause.
    """
    match event:
        case ChangesRetrieved():
            found = {change.kind for change in event.changes}
            return _NONE_OF.get(frozenset(ChangeKind) - found, "")
        case FlagChangesRetrieved() if (not event.changes and event.window_start is not None
                                        and event.window_end is not None):
            return NO_FLAG_CHANGE_BY_ANYONE_ELSE
        case RolloutRead() if event.account.progress.has_converged:
            return NO_ROLLOUT_UNDER_WAY
        case PlacementRecorded() if (event.placement.pods
                                     and not event.placement.against_the_alarm
                                     and len(event.placement.started_after_the_onset())
                                     == len(event.placement.pods)):
            return NO_RESTART
        case _:
            return ""


def _what_a_deployment_read_found(event: DeploymentChangesRead) -> str:
    """A read of what a deployment changed, said as what came back: a diff
    read, or the fact about the history that stood in for one - for where
    nothing was compared, "read what it changed" would say a diff was read."""
    asked = f"Asked what the deployment of {event.revision} changed"

    match event.comparison:
        case DeploymentComparison.COMPARED:
            return f"Read what the deployment of {event.revision} changed"
        case DeploymentComparison.NOTHING_BEFORE_IT:
            return (f"{asked} - it is the earliest deployment of {event.service} the "
                    f"history holds, so there was nothing before it to compare it against")
        case DeploymentComparison.NOT_DEPLOYED:
            return f"{asked} - no deployment of {event.service} has that revision"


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


def _still_the_same_finding(narration: list[NarrationLine]) -> bool:
    """Whether the line just written is the candidates this one belongs with.

    Consecutive only. Two candidates with something in between were formed in
    two different rounds of the walk - the second after the first was tried and
    refuted - and folding those together would say the investigation had known
    both at once.
    """
    return bool(narration) and narration[-1].kind == _HYPOTHESIS_FORMED


def _says_the_same_as_the_last_look(line: NarrationLine,
                                    narration: list[NarrationLine]) -> bool:
    """Whether this look at the service found what the one before it found.

    The wait re-reads every few seconds and, until the moment it recovers, has
    the same thing to say each time. A dozen identical rows push everything
    else off the screen to report one unchanged fact.
    """
    return (
        line.kind == _RECOVERY_CHECKED
        and bool(narration)
        and narration[-1].kind == _RECOVERY_CHECKED
        and narration[-1].text == line.text
    )


def _the_walk_looks_again(after: list[NarrationLine]) -> bool:
    """Whether the walk's next line, whatever lies outside the walk before it,
    is another look."""
    following = next((line for line in after if not line.outside_the_walk), None)

    return following is not None and following.kind == _RECOVERY_CHECKED


def _looked_again(line: NarrationLine) -> NarrationLine:
    """One more identical look, counted rather than repeated.

    The count is kept because it is the sign of life: "looked six times" says
    Argus is waiting and working, where a single unrepeated line at the bottom
    of a still page reads as one that has stopped.
    """
    return line.model_copy(update={"repeated": line.repeated + 1})


def _also_carrying(line: NarrationLine, event: HypothesisFormed) -> NarrationLine:
    """The candidates line, with one more candidate on it."""
    candidates = [*line.candidates, a_candidate_line(event)]

    return line.model_copy(update={
        "candidates": candidates,
        "text": _how_many_candidates(len(candidates))
    })


def what_was_done(action_type: ActionType, subject: str, accelerator: str | None = None) -> str:
    """An action Argus took, said the way the account's own line opens.

    For a document listing what was done - its resolution, its action items -
    long after anybody reads the action's tag: the same words the line about
    it used, so the two read as one fact. With the card a pin held the pods to,
    as the line says it: held without it, an overview that also spoke of
    purchases held for review read the pin as a pause.
    """
    return f"{_an_action_said(action_type)} {subject}{_to_the_card(accelerator)}"


def _to_the_card(accelerator: str | None) -> str:
    """The card a pin held the pods to, as the end of the sentence saying it -
    or nothing, for every other action."""
    return f" to {accelerator}" if accelerator else ""


def what_was_not_done(action_type: ActionType, subject: str) -> str:
    """An action Argus reached for and never performed, said as not done.

    The words `what_was_done` uses, negated, so the attempt and the change it
    would have been read as one action. Never the past tense on its own: an
    attempt that ended before its write - a platform that did not answer, an
    action with nowhere left to go - said as "Rolled back" tells a reader the
    service was changed when nothing was.
    """
    return f"{_an_action_not_said(action_type)} {subject}"


def what_to_do(action_type: ActionType, subject: str) -> str:
    """An action left for a person, said as the instruction an action item is.

    The verb `what_the_action_does` uses, so the item and the line that left
    it read as one action; but told rather than named, since the list it sits
    in says everything else as something to do - "Review and merge the
    proposed fix" - and a gerund there reads as a phrase left unfinished.

    Exhaustive on the tag, with no fallback, for the reason that one is.
    """
    match action_type:
        case "revert-feature-flag":
            return f"Revert {subject}"
        case "restart-service":
            return f"Restart {subject}"
        case "roll-back-deployment":
            return f"Roll {subject} back"
        case "scale-out":
            return f"Scale {subject} out"
        case "pin-autoscaler":
            return f"Hold {subject}'s autoscaler still"
        case "discard-cache-entries":
            return f"Discard {subject}'s stale cached figures"
        case "pin-to-accelerator":
            return f"Hold {subject}'s pods to one accelerator card"

    assert_never(action_type)


def said_in_full(line: NarrationLine) -> str:
    """One line as a single sentence, for a destination with no page around it.

    A page shows a line's move as two struck-through and picked-out states and
    lays its candidates out beneath it; a document or a message has only the
    sentence, so both are said in words there - or the line ends on "moved"
    and on a colon promising a list that never comes.
    """
    said = line.text.rstrip()

    if line.moved_to:
        said = f"{said} from {line.moved_from} to {line.moved_to}"

    if line.candidates:
        said = f"{said} " + "; ".join(candidate.summary for candidate in line.candidates)

    return said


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

    if kind == _CANDIDATE_SELECTED and said.startswith(_MOVING_ON_TO):
        return f"{_MOVED_ON_TO}{said.removeprefix(_MOVING_ON_TO)}"

    if kind == _AWAITING_RECOVERY and said.startswith(_WAITING_TO_SEE):
        waited = said.removeprefix(_WAITING_TO_SEE)
        for now, then in ((_READABLE_AGAIN, _READABLE_AGAIN_THEN),
                          (_STILL_AT_THE_LEVEL, _STILL_AT_THE_LEVEL_THEN)):
            if waited.startswith(now):
                return f"{_WAITED_TO_SEE}{then}{waited.removeprefix(now)}"

    if kind == _ALARM_DISPROVEN and said.startswith(_NOTHING_MATCHED):
        return f"{_FOUND_NOTHING_MATCHED}{said.removeprefix(_NOTHING_MATCHED)}"

    if kind == _OFFER_EXPIRED and said == _THE_OFFER_RAN_OUT:
        return _CARRIED_ON

    opening = said[:2]
    if opening[:1].isupper() and not opening[1:2].isupper():
        return said[:1].lower() + said[1:]

    return said


def _how_many_candidates(formed: int) -> str:
    return f"Formed {formed} candidate cause{'s' if formed != 1 else ''}, best first:"


def _outside_the_walk(event: IncidentEvent) -> bool:
    """Whether something other than the walk's own steps put this event in
    the account.

    What a person wrote or reported, what the intent reader made of it, an offer
    and its expiry, and the relay failing to post. A status move is outside
    only when a person reported it; the walk's own moves are its steps. A lead
    weighed is not: it answers a person, at a step the walk takes either way.
    """
    match event:
        case StatusChanged():
            return event.reported is not None
        case (PersonWrote() | MessageUnderstood() | ResolutionOffered() | WithdrawalOffered()
              | OfferExpired() | QuestionAnswered() | CommunicationFailed()):
            return True
        case _:
            return False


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
    subject frees.
    """
    if isinstance(event, SimilarIncidentsRecalled):
        return event.recalled[0].incident_id

    if (isinstance(event, ActionRefused) and event.refusal is Refusal.SUBJECT_ALREADY_OPEN
            and event.open_in is not None and event.open_in != event.incident_id):
        return event.open_in

    return ""


def _what_it_tried(recalled: RecalledIncident) -> str:
    """What an incident memory found tried, and what each came to - ", which
    tried reverting checkout (refuted)" - or nothing where it tried nothing.

    Each action as `what_the_action_does` says it, the gerund the line filing
    it used; each verdict as the record has it, which is only ever one that was
    reached."""
    if not recalled.tried:
        return ""

    said = ", ".join(
        f"{what_the_action_does(attempt.identity.action_type, attempt.identity.subject)} "
        f"({attempt.verdict.value})"
        for attempt in recalled.tried
    )

    return f", which tried {said}"


def _what_the_look_settled(event: RecoveryChecked) -> str:
    """What one look during a verification wait came to.

    Three answers rather than two, because a recovery that can be dated and one
    that cannot are different findings. The wait reaches its verdict on a window
    whose departure need not have persisted, so a look can find the service back
    and have nothing to date that by - and a line inventing a minute there would
    be stating as measured the one thing nothing measured.

    Said as what the look judged - off the incident's own level - and not as the
    service back to normal, which is a different question and is not asked here:
    a fix landing mid-minute leaves that minute off the incident's level and still
    outside the range the service keeps when nothing is wrong.

    A look with no minute since the change to judge says that rather than a
    level: nothing was measured, so neither answer is.

    Nor a level where the look found a blind spot's minutes published again:
    no level was read while they were missing, so none was left, and what came
    back is the metrics themselves.
    """
    if event.saw_no_minute:
        return "no new minute read yet"

    if event.read_again:
        return ("its metrics could be read again" if event.recovered_minute is None
                else f"its metrics could be read again from {a_minute(event.recovered_minute)}")

    if not event.recovered:
        return "still at the incident's level"

    if event.recovered_minute is None:
        return "no longer at the incident's level"

    return f"no longer at the incident's level since {a_minute(event.recovered_minute)}"


def _how_far_it_rolled_out(account: RolloutAccount, beside: str) -> str:
    """A rollout said from the read tier's value: how many replicas run which
    revision, and whether the update is paused - described, never judged,
    since a rollout part way through is the ordinary state of every deployment
    for a minute or two.

    A revision the history does not hold is said not to be named, rather than
    left out: a split said with one subject reads as no split at all."""
    progress = account.progress
    serving = progress.replicas_serving

    if progress.has_converged:
        every = "its 1 replica runs" if serving == 1 else f"all {serving} replicas run"
        if account.going_out is None:
            return f"{every} one revision, which the history does not name"

        return (f"{every} revision {account.going_out.reference}, "
                f"deployed at {a_moment(account.going_out.occurred_at, beside=beside)}")

    updated = progress.replicas_updated
    going_out = (f"revision {account.going_out.reference}, deployed at "
                 f"{a_moment(account.going_out.occurred_at, beside=beside)},"
                 if account.going_out is not None
                 else "a revision the history does not name")
    before_it = (f"revision {account.before_it.reference}" if account.before_it is not None
                 else "an earlier revision the history does not name")
    # The size where the update runs more or fewer than it: the count serving
    # alone reads as the fleet the rollout finishes with.
    sized = (f", of a deployment sized for {progress.replicas_wanted}"
             if serving != progress.replicas_wanted else "")
    paused = "; its rolling update is paused" if progress.is_paused else ""

    behind = serving - updated

    return (f"{updated} of {serving} replica{'' if serving == 1 else 's'} "
            f"run{'s' if updated == 1 else ''} {going_out} and {behind} "
            f"still run{'s' if behind == 1 else ''} {before_it}{sized}{paused}")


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


def _what_came_of_looking_at_the_code(event: FixAttempted) -> tuple[str, str]:
    """What Code-Fix found, and the one word on the line worth marking.

    Three sentences rather than one with the outcome appended, because the
    three are read by different people for different reasons: a proposal sends
    somebody to a pull request, a verdict on the code closes the question, and
    a refusal is a thing to go and repair. The marked word follows the same
    logic - the address where there is one, the reason where there is not, and
    nothing at all where the finding is the whole line.
    """
    match event.outcome:
        case FixOutcome.PROPOSED:
            # The URL rather than the number: a number identifies a pull
            # request to the API that issued it and to nobody reading this.
            where = event.pull_request.url if event.pull_request else ""
            return where, f"Proposed a fix as a draft pull request - {where}"
        case FixOutcome.NOT_WARRANTED:
            return "", "Read the code and found no code-level fix to make"
        case FixOutcome.NOT_POSSIBLE:
            return event.detail, f"Could not propose a fix - {event.detail}"
        case FixOutcome.NOT_ANSWERED:
            # Said as what it is: the looking stopped, not the question. A
            # reader who took this for "there is nothing to fix" would close an
            # incident on code nobody finished reading.
            #
            # Which bound ran out comes from the detail rather than the
            # sentence. It used to say "turns", which was the only way to run
            # out until the answer itself could be too large to write - and a
            # fix that overflowed the model's whole output ceiling reported as
            # having run out of turns would send somebody to widen a budget
            # that was never the problem.
            return "", f"Stopped before proposing a fix - {event.detail}"
        case FixOutcome.DECLINED:
            # Neither an outage nor a verdict. Said plainly so that nobody
            # goes looking for something to repair: the model was asked and
            # said no, and the same question would be declined again. A
            # refusal comes with no reason, so there is usually none to add.
            declined = "The model declined to propose a fix"
            return "", f"{declined} - {event.detail}" if event.detail else declined
        case FixOutcome.NOT_OPENED:
            # Neither a proposal nor a verdict: a fix was written and none of it
            # kept, and what else it needs is the reason. Said as not kept: "did not
            # open it" read as a draft waiting somewhere, and two write-ups asked for
            # it to be opened.
            return "", f"Wrote a fix and kept none of it - {event.detail}"
        case unreachable:
            assert_never(unreachable)


def _the_postmortem_in_short(event: PostmortemWritten) -> str:
    """The write-up in the few lines a reader stops at: its summary, and the
    minutes people spent on it.

    The summary and no more of the document: it already says the cause in
    plain words and what customers lost, as the page says it - and said again
    beside it, each was said twice, the loss the second time as a final
    figure where the summary says a floor. A postmortem with no summary is
    still a postmortem, and the line says it was written and nothing it did
    not say.
    """
    said = [
        f"Wrote the postmortem - {event.executive_summary}" if event.executive_summary
        else "Wrote the postmortem"
    ]

    # Not at zero: nobody paged, or nobody engaged, is no news in a channel.
    if event.engineer_minutes:
        said.append(f"{event.engineer_minutes} engineer minutes spent on it")

    return "\n".join(said)


def _set_apart(text: str, emphasis: str) -> tuple[str, str, str]:
    """`text` split around the one word the page marks, as three plain strings.

    Three strings rather than a marked-up one, because a view that returned
    HTML would be a view that could inject it - and the template can put a tag
    around the middle of three perfectly well.

    A word that is not in the sentence is not marked: the whole line comes back
    as the first part, which renders exactly as it reads now.
    """
    if not emphasis or emphasis not in text:
        return text, "", ""

    before, _, after = text.partition(emphasis)

    return before, emphasis, after


def _why_it_moved(event: StatusChanged) -> str:
    """The reason a status change carries, said as a clause.

    Mitigation is the one move worth explaining in the view's own words: the
    detail on that transition is the candidate's summary, and "moved to
    mitigating - <a paragraph about a flag>" reads as though the paragraph were
    the reason for moving rather than the thing being acted on.

    "A candidate" and not which: the move is made once a round, as the walk
    first reaches for one, and the walk passes over a candidate it has no
    action for without moving again - so a move naming the leading candidate
    named one nobody acted on. The action's own line says which it was for.
    """
    if event.to_status is IncidentStatus.MITIGATING:
        return " to act on a candidate"

    return f" - {event.detail}" if event.detail else ""


def where_a_report_came_from(report: Report) -> str:
    """Where a person's report reached Argus, said as the place a reader would
    go to find whoever made it: Argus's own page, or the platform by its own
    name.

    Public because the postmortem page says it too, beside the document, and
    two spellings of one door are two things a reader has to recognise as the
    same.
    """
    if report.platform is None:
        return _ARGUS_UI

    return report.platform


def _an_agent(agent: Actor) -> str:
    """One of Argus's sub-agents, named as a reader would name it."""
    return _AGENTS[agent]


def _an_action_said(action_type: ActionType) -> str:
    """An action type as a sentence opens.

    A `match` rather than the lookup table this was, and with no fallback: an
    action nobody has written words for used to render as its own identifier,
    which read as a bug in the page and compiled perfectly. Matching the tag
    exhaustively puts the error where the words are missing instead.
    """
    match action_type:
        case "revert-feature-flag":
            return "Reverted the feature flag"
        case "restart-service":
            return "Restarted"
        case "roll-back-deployment":
            return "Rolled back the deployment of"
        case "scale-out":
            # Said of the deployment, as the rollback's is. What a reader has to
            # take from the line is that the deployment is now larger than the
            # one anybody declared - which is also what a withdrawal puts back.
            return "Scaled out the deployment of"
        case "pin-autoscaler":
            # A floor raised, never a count set, and the distinction is the whole
            # reason this kind exists. Two actions in this estate now decide how
            # many replicas run: one asks for more of them, and this one stops
            # something else taking them away. A line that called both scaling
            # would leave a reader unable to say which owns the number - and the
            # number is what separates a capacity that was outgrown from one that
            # will not settle.
            return "Raised the autoscaler floor of"
        case "discard-cache-entries":
            # Said of the copies rather than of the store, and "stale" is doing
            # the work. A line reporting that Argus removed entries from a cache
            # tells a reader the alarming half of a harmless act: what went was
            # derived from records nothing touched, and the next read of each one
            # works it out again. "Deleted" would be the wrong verb for the same
            # reason - it is what one says about the thing itself.
            return "Discarded the stale cached figures of"
        case "pin-to-accelerator":
            # Said of the pods rather than of the selector it writes: what a
            # reader has to take from the line is where the replicas may now
            # run, and the card itself follows the subject.
            return "Held the pods of"

    assert_never(action_type)


def _an_action_not_said(action_type: ActionType) -> str:
    """An action type as a sentence opens that says it was not done - the
    verbs `_an_action_said` uses, and exhaustive on the tag for its reason."""
    match action_type:
        case "revert-feature-flag":
            return "Did not revert the feature flag"
        case "restart-service":
            return "Did not restart"
        case "roll-back-deployment":
            return "Did not roll back the deployment of"
        case "scale-out":
            return "Did not scale out the deployment of"
        case "pin-autoscaler":
            return "Did not raise the autoscaler floor of"
        case "discard-cache-entries":
            return "Did not discard the stale cached figures of"
        case "pin-to-accelerator":
            return "Did not hold the pods of"

    assert_never(action_type)


def _and_then_some(action_types: Sequence[ActionType]) -> str:
    """The actions a platform carries, said as a list a person reads.

    Each named through `what_the_action_does`, so a line about a platform that
    went down says an action the same way the line demoting a candidate does. A
    reader matching the two should not have to read two spellings.

    The subject is the platform's own word rather than a service or a flag,
    because there is no subject: nothing was attempted, and what is being said is
    which *kinds* of thing could not be done. "Restarting anything" is the honest
    reading of a restart nobody could address.
    """
    said = [
        what_the_action_does(action_type, "anything")
        for action_type in action_types
    ]

    if len(said) == 1:
        return f"{said[0]} was"

    return f"{', '.join(said[:-1])} and {said[-1]} were"


def _any_of(signals: Sequence[str]) -> str:
    """The signals a disproof was judged on, each by the heading of its column
    in the metrics table, said as a list a person reads.

    The table's word rather than the field's: the line and the table sit on one
    page, and `p95_ms` above a column headed `p95` is one signal said two ways.
    A signal the table has no column for is said as it arrived, as `clock` says
    a value that is not a time.
    """
    said = [_A_SIGNAL_AS_THE_TABLE_HEADS_IT.get(signal, signal) for signal in signals]

    if len(said) == 1:
        return said[0]

    return f"{', '.join(said[:-1])} or {said[-1]}"


def what_the_action_does(action_type: ActionType, subject: str) -> str:
    """An action named as the thing it does, whenever it was done.

    A gerund rather than the past tense `_an_action_said` opens with, and the
    tense is the reason several lines share this. Among them, one is about an
    action Argus is declining to take again, one about actions it took and
    filed, and one about what an earlier incident memory found had tried: past
    tense would make the first say the restart happened on this incident, and
    the gerund leaves each free to say when in its own words.

    It also keeps them saying an action the same way. The line that files what
    was tried, the line that recalls it on a later incident, the line that
    demotes a candidate on the strength of it and the line that tells a later
    round of the investigation it was already tried (`what_was_tried`) are the
    same fact a record apart, and a reader matching them up - the model among
    them - should not have to read two spellings.

    Exhaustive on the tag, and with no fallback, for the reason that one is:
    a kind nobody has written words for rendering as its own identifier reads
    as a bug in the page and compiles perfectly.
    """
    match action_type:
        case "revert-feature-flag":
            # "Reverting", as the account's own line says "Reverted". "Putting
            # it back" is what undoing a change is called, and a revert beside
            # its own undo would read as two of one thing.
            return f"reverting {subject}"
        case "restart-service":
            return f"restarting {subject}"
        case "roll-back-deployment":
            return f"rolling {subject} back"
        case "scale-out":
            return f"scaling {subject} out"
        case "pin-autoscaler":
            # Named for what it stops rather than for the field it writes. "Raising
            # a floor" is the mechanism and reads, in a line about a candidate being
            # demoted, as though Argus were adding capacity again - which is the
            # other action and the other mode.
            return f"holding {subject}'s autoscaler still"
        case "discard-cache-entries":
            # Named for what is thrown away rather than for the store it is
            # thrown out of. In a line about a candidate being demoted, "clearing
            # the cache" would read as the whole store going - which is the one
            # thing this action deliberately does not do. And copies, never data:
            # told data was cleared, a model reasons about what is missing from
            # the shop, where the records behind those figures never moved. It has
            # to be able to read what a refuted discard argues - stale copies
            # already thrown away and the figures still disagreeing is evidence
            # against a divergence being the cause.
            return f"discarding {subject}'s stale cached figures"
        case "pin-to-accelerator":
            # Without the card. Both lines that say an action this way are about
            # its identity - what memory reorders by and what a platform cost -
            # and the card is not part of it.
            return f"holding {subject}'s pods to one accelerator card"

    assert_never(action_type)


def what_was_tried(action_type: ActionType, subject: str, *, enabled: bool | None) -> str:
    """An action already taken on this incident and refuted, said for a later
    round of the investigation.

    In the words of the kind of thing it was, through `what_the_action_does`.
    Every attempt was once said as "set <subject> on/off", which is true of a
    flag and false of everything else: told that a heap had been set off, a
    real investigation reasoned about the switch - it proposed that a toggle
    had been flipped, found no record of one, and spent a round of its budget
    on a cause that had never existed. A model reasons about the action it is
    told about, so the line has to describe the action that was taken.

    With the state it was left in, where the attempt had one to leave. A flag
    is reverted by switching it off and a withdrawn fallback by switching it
    on, and a model told only that it was reverted cannot say which state is
    now in effect. `enabled` is the state the attempt set, and is absent for
    every kind with no direction to go in - which is every kind but the flag.
    """
    tried = f"tried {what_the_action_does(action_type, subject)}"

    if enabled is None:
        return tried

    return f"{tried}, leaving it {'on' if enabled else 'off'}"


def _what_was_reached_for_and_not_done(event: VerdictReached) -> str:
    """The action an attempt that ended before its write was for, said as not
    done - or that an action was not taken, where an older event named none."""
    if event.action_type is None:
        return "Did not take the action"

    subject = f" {event.subject}" if event.subject else ""

    return f"{_an_action_not_said(event.action_type)}{subject}"


def _an_action_taken(event: ActionTaken) -> str:
    """What was done to the service.

    The direction is not in the sentence: it is rendered as the same struck-out
    transition the flag table shows, because a change said the same way
    wherever it appears is one fact rather than two descriptions of one.

    Whose dependency the subject is, where it is one. A restart addressed
    somewhere other than the service that alerted names a service appearing
    nowhere else in the incident, and a reader's only other way to find out why
    Argus was allowed to touch it is to go and read the register themselves.
    """
    said = _an_action_said(event.action_type)
    subject = f" {event.subject}" if event.subject else ""
    # Only where the action went somewhere the incident was not about. Said of
    # every action the clause would distinguish nothing, and the line a
    # responder reads under pressure would carry a sentence explaining the
    # unremarkable.
    whose = f", a dependency of {event.a_dependency_of}" if event.a_dependency_of else ""
    # The card a pin held the pods to. The subject says only that they were
    # held somewhere, and which card is what a reader checks against the
    # placement line above.
    card = _to_the_card(event.accelerator)

    return f"{said}{subject}{card}{whose}{_for_its_candidate(event.candidate_number)}" \
           f"{', moved ' if event.enabled is not None else ''}"


def a_candidate_cause(number: int) -> str:
    """A candidate as every destination names it - the line that formed it,
    and the lines acting on it. Public because the chat says the formed line
    itself, and two spellings of one candidate read as two."""
    return f"candidate cause #{number}"


def _the_candidate_it_names(event: IncidentEvent, text: str) -> CandidateNamed | None:
    """The candidate a line acting for one names, where `text` names it - the
    move on to it, an action taken or reached for, a refusal, a recommendation."""
    match event:
        case (CandidateSelected() | ActionTaken() | VerdictReached() | ActionRefused()
              | ActionRecommended()):
            if event.hypothesis_id is None or event.candidate_number is None:
                return None
            said_as = a_candidate_cause(event.candidate_number)
            return (CandidateNamed(hypothesis_id=event.hypothesis_id, said_as=said_as)
                    if said_as in text else None)
        case _:
            return None


def _for_its_candidate(number: int | None) -> str:
    """Which candidate an action was for, said after the action - or nothing,
    where its event names none. The move to mitigating names none, so this is
    the one place a reader learns which cause an action answered."""
    return f" for {a_candidate_cause(number)}" if number is not None else ""


def _where_the_replicas_ran(placement: RecordedPlacement) -> tuple[str, str]:
    """Every pod and the card it ran on, and the pods started at the onset set
    apart as the part worth marking.

    The pods started at the onset are gathered at the end rather than flagged
    where they fall, so the marked part is one stretch of the sentence however
    many of them there are. Where none was, the onset goes unmentioned: a clause
    naming nobody would read as a finding about it. A pod placed well after the
    onset is said as that, and unmarked: a week after it is not at it.

    A placement of no pods is said as that. It is the platform answering, which
    is a different thing from a platform that would not, and said as an empty
    list the line ends on a dash and reads as one that lost what followed it.

    Several pods all on one card, every one serving long before the onset, are
    said as how many and which card: listed pod by pod the line is a paragraph
    telling nothing apart, and every destination carries it. So are several on
    one card all started together well after the onset, with when: the same
    card and the same moment said once for each was the same paragraph. The
    moment sits beside "started" and the onset after it: "started after the
    onset at" a moment reads as when the onset was.

    Recorded against the alarm's minute, where nothing dated the incident, the
    minute is said as that and never as the onset: a pod placed then was placed
    as the alarm went off, and said as started at the onset it reads as
    the cause.
    """
    if not placement.pods:
        return "", "Recorded where the service's replicas run - the platform reported no pods"

    the_minute = "the alarm" if placement.against_the_alarm else "the onset"
    cards = {pod.accelerator for pod in placement.pods}
    card = next(iter(cards))
    how_many = len(placement.pods)
    on_one_card = how_many > 1 and len(cards) == 1 and card is not None
    if on_one_card and not placement.started_at_the_onset():
        return "", f"Recorded where the {how_many} replicas run - all on {card}"

    after = placement.started_after_the_onset()
    if (on_one_card and len(after) == how_many
            and len({pod.started_at for pod in placement.pods}) == 1):
        return "", (f"Recorded where the {how_many} replicas run - all on {card}, "
                    f"started at "
                    f"{a_moment_with_its_day(to_iso(placement.pods[0].started_at))}, "
                    f"after {the_minute}")

    before = ", ".join(_a_pod_said(pod) for pod in placement.started_before_the_onset())
    at_the_onset = ", ".join(_a_pod_said(pod) for pod in placement.started_at_the_onset()
                             if pod not in after)
    # Each with when it came up, because "after the onset" alone reads as any
    # time after it - a pod placed a week later was taken for the rollout
    # that began the incident. With its day whichever day that is: the line
    # is dated by when it was recorded, and a time alone in it reads as that
    # day's.
    since = ", ".join(f"{_a_pod_said(pod)} at {a_moment_with_its_day(to_iso(pod.started_at))}"
                      for pod in after)

    clauses = (before,
               f"started at {the_minute}: {at_the_onset}" if at_the_onset else "",
               f"started after {the_minute}: {since}" if since else "")
    first, *rest = [told for told in clauses if told]

    return at_the_onset, (f"Recorded where the service's replicas run - {first}"
                          + "".join(f". {told[0].upper()}{told[1:]}" for told in rest))


def _a_pod_said(pod: PodPlacement) -> str:
    # What the platform reported, said as that. A blank where the card goes
    # cannot be told from a line that lost it, and a pod with no card is the
    # one thing that stops a pin.
    if pod.accelerator is None:
        return f"{pod.pod}, with no accelerator reported"

    return f"{pod.pod} on {pod.accelerator}"
