"""What Argus says about its own work as it does it (spec §4 principle 8).

The incident tables record conclusions - which candidate was blamed, what was
done, where the incident ended. These record the work: which window was asked
for, what came back, which minute was called the onset, what was formed from
it. Nothing here is read by anything that decides: an event is an account, and
an account that could change the outcome would be a participant.

Each event is its own type rather than a `kind` with a bag of fields, because a
reader has to be able to hold one and know what it is holding. `kind` is on
each of them all the same - it is what a stored row is read back by.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal, Protocol, get_args

from pydantic import BaseModel, Field, TypeAdapter, model_validator

from core.fencing import was_lost
from core.ids import UuidStr, new_id
from core.models.action import (
    ActionIdentity,
    ActionType,
    Platform,
    Verdict,
)
from core.models.actor import Actor
from core.models.alert import Alert
from core.models.change_event import ChangeEvent
from core.models.deployment_changes import DeploymentComparison, FileRead, Side
from core.models.evidence import Evidence
from core.models.failure_mode import FailureMode
from core.models.fix import CodeUse, FileAsItRan, FixOutcome
from core.models.flag_change import FlagChange
from core.models.incident_status import IncidentStatus
from core.models.meaning import Meaning
from core.models.metrics import MetricBucket
from core.models.placement import RecordedPlacement
from core.models.pull_request import OpenedPullRequest
from core.models.reading import RetrievalChannel
from core.models.reference import Reference
from core.models.refusal import Refusal
from core.models.remembered import RecalledIncident
from core.models.report import Report
from core.models.rollout import RolloutAccount
from core.models.service_dependency import ServiceDependency
from core.models.thread_message import Standing
from core.models.undone import Undone
from core.stored import SHIPPED, NewerShape, Shapes, Unreadable, up_to_date
from core.telemetry import ARGUS_INCIDENT_ID
from core.timestamps import utc_now

_logger = logging.getLogger(__name__)


class _Event(BaseModel):
    """What every event carries, whatever it is about.

    `at` is the moment of the thing that happened, because a narration ordered
    by when rows reached the database is a narration of the database's day
    rather than the incident's. Taken here by default, which is that moment for
    everything Argus does itself; an event reporting something another party
    stamped - a message, written when its platform says - is handed that
    moment instead.

    `MAY_RULE_OUT` is whether a line said from an event of this kind may be
    what a document rests a rule-out on, declared by every kind: a write-up
    saying a cause was ruled out on lines that rule nothing out - the metrics
    read, the onset - has said nothing, and is dropped. False here, so a kind
    added later supports no rule-out until it says it may. A class fact rather
    than a field, so no event's row, dump or schema carries it. Readers ask
    `may_rule_out`, the line's own answer; `MAY_RULE_OUT` is what a kind says
    without its line.
    """

    MAY_RULE_OUT: ClassVar[bool] = False

    id: UuidStr = Field(default_factory=new_id)
    incident_id: UuidStr
    at: datetime = Field(default_factory=utc_now)

    @property
    def may_rule_out(self) -> bool:
        """Whether a line said from this event may be what a rule-out rests on -
        its kind's `MAY_RULE_OUT`, unless the kind says it depends on more."""
        return self.MAY_RULE_OUT


class AlertAcknowledged(_Event):
    """Argus has the alert and has looked at nothing yet - the first line of
    every incident's story.

    An event and not a status: the status machine (spec §10) says where an
    incident can go next, and acknowledging adds nowhere to go.
    """

    kind: Literal["alert-acknowledged"] = "alert-acknowledged"
    # What the alert said, which every rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    alert: Alert


class AgentInvoked(_Event):
    """The Orchestrator handed the incident to one of its sub-agents."""

    kind: Literal["agent-invoked"] = "agent-invoked"
    # Who was called in, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    agent: Actor


class StatusChanged(_Event):
    """The incident moved, and what moved it said why.

    `reported` names the person whose report moved it, where a person's did -
    a withdrawal or a resolution - and is `None` for every move the walk made
    itself. On the change rather than in a table beside it, because the account
    is where a reader looks, and a second record of who ended the incident is a
    second one that can disagree with the first. A row written before anybody
    could be named reads back with `None`, which is what it was: Argus's own
    move, or one nobody recorded a name for.
    """

    kind: Literal["status-changed"] = "status-changed"
    # Where the incident went and on whose word, which may rule a cause out.
    MAY_RULE_OUT: ClassVar[bool] = True
    to_status: IncidentStatus
    detail: str | None = None
    reported: Report | None = None


class RetrievalRequested(_Event):
    """A channel was asked about a span of time.

    Both bounds where the request has them, because a bounded window with one
    of them is a window nobody can check an answer against. A metrics read is
    anchored on the alert rather than bounded (spec §16), so it names where it
    was anchored and leaves the end open - which is the truth about that call,
    and better than a second bound invented here to fill the field.
    """

    kind: Literal["retrieval-requested"] = "retrieval-requested"
    # Without its line, a request is not known to support a rule-out: whether
    # it does is what it asked for (`may_rule_out`).
    MAY_RULE_OUT: ClassVar[bool] = False
    channel: RetrievalChannel
    window_start: str | None = None
    window_end: str | None = None
    # The text a log read was narrowed to, where it was - a read that asked
    # for the lines holding it, and nothing about the rest.
    containing: str | None = None

    @property
    def may_rule_out(self) -> bool:
        """Only a request for changes: it is said with the read that answered
        it, and that read's class is what is ruled out. A request for the logs
        or the metrics asks after what the service did, which rules nothing out
        whatever comes back."""
        return self.channel is RetrievalChannel.CHANGES


class MetricsRetrieved(_Event):
    """The buckets a metrics read returned, stored whole.

    The span is the one the buckets actually cover rather than one asked for -
    the read is anchored, not bounded - so it is absent exactly when nothing
    came back, which is a span no answer has.

    `stopped_before_the_alert` is the other thing a reader needs and the span
    cannot say. A window ending well before the alert fired is a service that
    stopped reporting, and a count of the minutes it did report is a true figure
    about the time before the incident - so the count alone reads as a short
    window in the three places this event is narrated to. Carried beside the span
    rather than inferred from it, because the alert's own firing time is not in
    this event and a reader comparing one to the other would need both.
    """

    kind: Literal["metrics-retrieved"] = "metrics-retrieved"
    # What the service did, which rules nothing out whatever it shows.
    MAY_RULE_OUT: ClassVar[bool] = False
    window_start: str | None = None
    window_end: str | None = None
    buckets: list[MetricBucket]
    stopped_before_the_alert: bool = False


class LogsRetrieved(_Event):
    """The lines a log window returned, stored whole.

    Whole rather than as a reference to fetch again: the log store moves on,
    and a page that re-asked would show what the service says now instead of
    what Argus read - which is the difference between an account and a guess.

    `containing` is the text the read was narrowed to, where it was: its lines
    are every one holding that text, and say nothing of the lines that do not -
    so what is absent from them is absent only from the narrowing.
    """

    kind: Literal["logs-retrieved"] = "logs-retrieved"
    # What the service said, which rules nothing out whatever it shows.
    MAY_RULE_OUT: ClassVar[bool] = False
    window_start: str
    window_end: str
    lines: list[str]
    containing: str | None = None


class ChangesRetrieved(_Event):
    """What changed on the service over the window that was asked about."""

    kind: Literal["changes-retrieved"] = "changes-retrieved"
    # A read of what changed: a class it found none of is ruled out.
    MAY_RULE_OUT: ClassVar[bool] = True
    window_start: str
    window_end: str
    changes: list[ChangeEvent]


class DeploymentChangesRead(_Event):
    """What one deployment changed, as the Investigator read it.

    The lines whole, as the read tier said them - the revision it was compared
    against among them, in the first. What a deployment carried is the one thing
    that tells a broken configuration from bad code, and the write-up names the
    deploy that carried a change by what its own diff shows: a summary would
    leave it nothing to find that in, and the transcript the model read is not
    something the write-up holds.

    Published only where the read tier answered about the deployment. A
    refusal, a comparison nobody could make and an answer of nothing are none
    of them that.

    `lists_every_file` is whether the lines name every file the deployed
    revision differs in from the one compared against - where they do, a file
    they leave out is as it was there. `False`, claiming nothing, on an event
    written before it was carried.

    `comparison` is whether the lines are a diff at all: an answer that no
    deployment has the revision, or that none came before it, is a fact about
    the history, which every reader but the model says in its own words - of
    `service`, the one whose history was read. Compared, and of no service
    named, on an event written before they were carried, as every one of
    those claimed to be a diff.
    """

    kind: Literal["deployment-changes-read"] = "deployment-changes-read"
    # What a deployment changed, and so what it did not.
    MAY_RULE_OUT: ClassVar[bool] = True
    revision: str
    said: list[str]
    lists_every_file: bool = False
    comparison: DeploymentComparison = DeploymentComparison.COMPARED
    service: str | None = None
    # The comparison as the value the lines were rendered from: what a reader
    # asks which files a deploy changed and what changed inside them. `None` on
    # an event written before it was carried, which names no file to a reader
    # and so claims to list none (`_claims_no_file_without_its_sides`). The lines
    # stay stored beside it: they are what the model read.
    sides: list[Side] | None = None

    @model_validator(mode="before")
    @classmethod
    def _claims_no_file_without_its_sides(cls, data: Any) -> Any:
        """An event stored before its sides were carried says every file is
        named only where a reader can find the files: with no sides, a file it
        names in its lines would read as one no deploy changed."""
        if isinstance(data, dict) and data.get("sides") is None:
            return {**data, "lists_every_file": False}

        return data

    @property
    def files(self) -> list[FileRead]:
        """Every file the comparison named, both sides, in order - none where
        the event carries no sides."""
        return [read for side in self.sides or [] for read in side.files]

    @model_validator(mode="after")
    def _names_its_service_where_nothing_was_compared(self) -> DeploymentChangesRead:
        """In the type rather than in the one caller that publishes it, as
        `SimilarIncidentsRecalled` holds its incidents: a row is read back by every
        reader that says it, and one with no service would say it of nothing."""
        if self.comparison is not DeploymentComparison.COMPARED and self.service is None:
            raise ValueError(f"An answer that is {self.comparison.value}, not a diff, "
                             f"names the service whose history was read.")

        return self


class RolloutRead(_Event):
    """How far the deployment had rolled out, as the Investigator read it.

    The read tier's value whole - the counts, the revision going out and the
    one before it - rather than the sentences the model was shown. Those are
    the model's, and every other reader says the rollout in its own words:
    which it can do from the value, and could only do from the sentences by
    searching them for a revision and a moment.

    Published only where the tier answered. A rollout nobody could read says
    nothing about the deployment, and is said as unanswered instead.
    """

    kind: Literal["rollout-read"] = "rollout-read"
    # How far a rollout got: one that converged rules out one under way.
    MAY_RULE_OUT: ClassVar[bool] = True
    account: RolloutAccount


class ServiceRegisterRead(_Event):
    """What the service register says the service calls, as the Investigator
    read it.

    The entries whole, because a cause resting on a dependency rests on this
    read: whose the dependency is decided whether anything could be done about
    it, and an account that left the read out would leave a reader with the
    conclusion and not the fact under it.

    Published wherever the register answered, an empty answer among them -
    that the service calls nothing, as far as the register knows, is a finding.
    Not where it could not be read, which is said as unanswered instead.
    """

    kind: Literal["service-register-read"] = "service-register-read"
    # Who owns what, which may rule a service out.
    MAY_RULE_OUT: ClassVar[bool] = True
    dependencies: list[ServiceDependency]


class ChannelsUnread(_Event):
    """The channels an investigation never asked about.

    Absence is the one thing an append-only account cannot state by itself. A
    channel nobody asked for and a channel that was read and came back empty
    leave the same silence behind, and they mean opposite things: the first is
    a gap in the investigation, the second is a finding about the service. A
    reader inferring that from what is *missing* would have to know what could
    have been there, and be right about it.

    Published once, when the investigation ends, because that is the first
    moment "never asked" is true of anything - mid-run, every unread channel is
    only unread so far.
    """

    kind: Literal["channels-unread"] = "channels-unread"
    # The reads that went unanswered, which a rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    channels: list[RetrievalChannel]


class RetrievalUnanswered(_Event):
    """Something Argus asked for and could not be told.

    The third silence, and the one `ChannelsUnread` above sets up without
    covering. A channel nobody asked about and a channel that answered with
    nothing already mean opposite things; a channel that was asked and would not
    answer means a third, and without a line of its own it reads as the second -
    as a finding about the service rather than a gap in what Argus knows.

    Published from wherever the asking happens, which is three places that know
    different amounts. So `what_was_asked` is a plain string rather than a tag:
    its publishers speak three vocabularies - a tool the model named, a channel
    the walk read, the shop's own metrics - and a single enumeration over them
    would be a fourth vocabulary that none of them uses.

    `minute` is the one a verdict is being judged on, where there is one. A read
    that failed inside a verification window is not merely a read that failed:
    it is the reason a confirmation took longer than the window it was measured
    over, and a person reading the incident cannot work that out from a line
    that names no minute. `None` everywhere else, for the reason
    `RecoveryChecked` carries its own - the minute belongs to the judgement, not
    to the asking.

    It says nothing about what happens next, and must not: the same fact is a
    pass of a poll that will be tried again, an investigation continuing without
    one channel, and a model recovering on its next turn. Whoever asked decides,
    and this is only the record that they were not answered.

    `because` is what the asking failed with, kept apart from what was asked for
    the reason `RememberingFailed` keeps its refusal apart: a read that timed out
    and one that was refused are fixed by different people, and a subject with
    the reason folded into it reads as neither ("the service's metrics: timed out
    for 10:14" says the timing out lasted a minute).
    """

    kind: Literal["retrieval-unanswered"] = "retrieval-unanswered"
    # A read that did not answer, which a rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    what_was_asked: str
    because: str | None = None
    minute: str | None = None


class ResultWithheld(_Event):
    """Something a tool answered that the model was not shown, because sending
    it would have taken the run past the tokens it may spend.

    In place of the account the answer would otherwise have left - its lines -
    since every reader of those takes them as what the model saw. Without a
    line of its own the answer would leave no trace on the incident's page,
    and a reader could not tell a read that was withheld from one never made.
    Its receipt is kept all the same: it records a call Argus made, and this
    one was made.

    `what_was_asked` is the tool the model called, spelt as `RetrievalUnanswered`
    spells a tool the model named. Not a failure of the channel: it answered,
    and it is the run's room that could not take the answer.
    """

    kind: Literal["result-withheld"] = "result-withheld"
    # An answer nobody read, which a rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    what_was_asked: str


class OnsetDetected(_Event):
    """The minute the incident is judged to have started, named as the bucket
    it was found in."""

    kind: Literal["onset-detected"] = "onset-detected"
    # When the incident began, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    onset: str


class AnchoredOnTheAlarm(_Event):
    """The minute an investigation looked from where nothing dated the incident:
    the one the alarm fired in, named as a bucket.

    Its own event rather than an `OnsetDetected` carrying a grade, because it is
    the opposite claim. An onset says when the incident began; this says nobody
    knows, and names the minute every window was anchored on only so that the
    reads after it are not windows around nothing. Said as an onset, a page and
    a postmortem dated the incident from the moment the alarm went off.
    """

    kind: Literal["anchored-on-the-alarm"] = "anchored-on-the-alarm"
    # When the incident began, as the alarm dated it, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    minute: str


class HypothesisFormed(_Event):
    """One explanation the Investigator arrived at, as it arrived at it.

    Carries the candidate's own id, so the narration and the walk are the same
    hypothesis seen twice rather than two accounts that have to be reconciled.
    """

    kind: Literal["hypothesis-formed"] = "hypothesis-formed"
    # What Argus made of the evidence, which rules nothing out by being formed.
    MAY_RULE_OUT: ClassVar[bool] = False
    hypothesis_id: UuidStr
    summary: str
    failure_mode: FailureMode | None
    confidence: float | None
    subject: str | None
    # The two ends of the change the candidate blamed, as the Investigator was
    # told them. Values rather than words in `summary`: the narration draws a
    # transition struck-through and picked out, the way the flag table does,
    # and a renderer picking the states out of a sentence cannot tell one from
    # a sentence that merely uses the word.
    from_state: str | None = None
    to_state: str | None = None
    rank: int
    # Which candidate of the incident this is, across every round
    # (`Hypothesis.number`): what the line says it as, here and in the chat,
    # where `rank` restarts with each round and two rounds' first would read
    # as one.
    number: int
    # What the candidate rests on, as the Investigator cited it. A claim
    # published without its evidence is an assertion, and an account of an
    # investigation that shows only conclusions asks its reader to take them on
    # trust - which is the one thing an autonomous agent cannot be given.
    evidence: list[Evidence] = []


class FlagChangesRetrieved(_Event):
    """What the flag provider says has changed lately, as the walk read it.

    Its own event rather than a `ChangesRetrieved` with a different kind: this
    is read to *act* on, not to reason with. It carries which flag moved and
    which way, which is what an action is chosen from, where a change event
    carries prose for a model.

    Published only where a history was actually read. A provider that could not
    be reached reports nothing, and nothing is not an empty history - "nobody
    could say what changed" and "nothing changed" lead to the same place and
    are not the same fact.

    The window it was read over rides with it, in wire format as a retrieval's
    does: "none changed" is only true of those minutes. Absent only on an event
    written before it was carried.
    """

    kind: Literal["flag-changes-retrieved"] = "flag-changes-retrieved"
    # The flag provider's history: none by anyone but Argus rules one out.
    MAY_RULE_OUT: ClassVar[bool] = True
    changes: list[FlagChange]
    window_start: str | None = None
    window_end: str | None = None


class PlacementRecorded(_Event):
    """Where the alerting service's pods were running, recorded against the
    onset before anything was done.

    Published because it is the basis of an action and the one reading nothing
    else in the record holds: a deployment history says what was deployed, and a
    replica moved to another card with nothing deployed is visible only here. The
    onset travels with it because which pods started at the onset is what the
    placement is read for, and a reader has the event and not the walk.
    """

    kind: Literal["placement-recorded"] = "placement-recorded"
    # Where the replicas ran: none started after the onset rules out a restart.
    MAY_RULE_OUT: ClassVar[bool] = True
    placement: RecordedPlacement


class ActionTaken(_Event):
    """A change Argus made to the service, for a candidate.

    Published once the change is made and never before: said ahead of the write,
    an attempt the platform refused was told as done. An attempt that ended
    before its write has no such line; its verdict says what was not done.
    """

    kind: Literal["action-taken"] = "action-taken"
    # What Argus changed and when, which may rule its own change out as the
    # cause of what came before it.
    MAY_RULE_OUT: ClassVar[bool] = True
    hypothesis_id: UuidStr | None
    # The number of the candidate it was for (`Hypothesis.number`), so the line
    # says which: the move to mitigating cannot, and an action read against
    # the wrong candidate is a verdict credited to the wrong cause. `None`
    # where it was for none, and on an event written before it was carried.
    candidate_number: int | None = None
    # The tag, not a free string: every renderer of this event matches on it
    # exhaustively, so a second kind of action is a type error where the words
    # for it are written rather than a row that renders as its own identifier.
    action_type: ActionType
    subject: str | None
    # Which way the subject was moved. Carried because "a flag was changed" is
    # the half of the sentence a reader cannot act on: whether the shop is now
    # serving with the fallback on or off is the whole point of the change, and
    # an account that leaves it out describes a button being pressed. `None`
    # where the action is not a two-state one.
    enabled: bool | None = None
    # The service this action's subject is a dependency of, where it is one -
    # which is to say, where Argus acted on something it was never paged about.
    # `None` is the ordinary incident, in which the subject is the service that
    # alerted and there is nothing to explain.
    #
    # Carried rather than worked out by whoever renders the line. The comparison
    # needs the incident's own alerting service, which an account rendered from
    # events alone does not have, and putting it on every action line so that
    # one kind of line could compare against it would have every publisher
    # restate a fact about the incident on every row it wrote.
    a_dependency_of: str | None = None
    # The card a pin held the deployment to, and `None` for every other kind.
    # Carried beside the subject rather than in it, because the subject of a pin
    # is the application: which card is the half a reader checks against the
    # placement recorded at the onset, and nothing else on the line says it.
    accelerator: str | None = None


class AwaitingRecovery(_Event):
    """An action has been taken and the verification wait has begun.

    Published at the moment production has already changed, because that is
    where the account would otherwise go quiet: the flag has moved and nothing
    further is decided until a whole minute has passed and been judged. A
    reader with no line here cannot tell a slow verification from a stuck one.

    `from_minute` is the first minute that began after the change was in force -
    not the one the action fell inside, which is aggregated over seconds either
    side of the change and can only blur the two states together, and not the
    minute after the action where a change takes time to reach the service.

    Published once the service has been read, because `seconds_allowed` is
    measured off its window (§16) rather than configured: said before the first
    reading it would be a guess, and this line is the one a reader takes the
    length of the wait from.

    `until_read_again` is a wait on a blind spot - no minute published from the
    onset to the action - which waits for the minutes to be published again, as
    the look that settles it asks (`RecoveryChecked.read_again`): no level was
    read while they were missing, so none is left to come down from.
    """

    kind: Literal["awaiting-recovery"] = "awaiting-recovery"
    # That a wait on the service began, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    from_minute: str
    # A float, because it is a span between two instants - how long the clear
    # minutes a recovery must hold run for, from the moment the change arrived.
    seconds_allowed: float
    until_read_again: bool = False


class RecoveryChecked(_Event):
    """One look at the service while waiting, and what it saw.

    Carries the judgement rather than the buckets it was made from. A wait
    polls every few seconds over a couple of minutes, and storing the whole
    metrics window each time would record the same numbers a dozen times to
    say one thing that fits in a boolean.

    Two minutes travel here and they are different facts. `minute` is the one
    the verdict is read from - the first whole minute the change was in force
    for, which is about Argus - and `recovered_minute` is the one the metrics
    date the recovery at, which is about the service. Keeping both is what lets
    a reader see that a shop came back at 11:08 and Argus acted at 11:10, and
    the write-up is the only place that difference can currently be seen at all.

    `recovered_minute` is recorded rather than re-derived because it is the one
    measurement nothing downstream can repeat. The postmortem reads a window
    bounded by the incident's close, not the window this wait polled, so a
    second answer computed there would be computed over different minutes - and
    two windows are how one incident comes to carry two recovery times. Read
    from the account, as the onset already is (spec §16).

    Absent on every look that found the service still failing, since those have
    nothing to date, and absent too on a confirmation nothing can date: the
    verdict is reached on a window whose departure need not have persisted.

    `saw_no_minute` is a look that found no minute since the change to judge -
    in the metrics, or in an alert rule's evaluation whose range began before
    it: neither recovered nor still at the incident's level, because nothing
    since the change was measured to say either.

    `read_again` is a look that found the service's minutes published again
    where none had been from the onset to the action - a blind spot's
    recovery, which is its rows returning rather than a level falling. There
    `recovered_minute` is the first minute carrying a row again, and the line
    says that rather than a level the service was never read at.
    """

    kind: Literal["recovery-checked"] = "recovery-checked"
    # A look at the service after an action, which may rule out a
    # recovery that came before it.
    MAY_RULE_OUT: ClassVar[bool] = True
    minute: str
    recovered: bool
    recovered_minute: str | None = None
    saw_no_minute: bool = False
    read_again: bool = False


class VerdictReached(_Event):
    """What the service said about an action once it had been measured.

    The verdict is carried as the value rather than as its spelling: the four
    answers already have a name in this system, and an event typed `str` is
    one every reader downstream has to recognise a word in - which is how a
    page and a policy end up matching on different sets of four.

    Which action it was, and whether it was performed at all. An attempt that
    ended before its write is announced by nothing else - the announcement is
    made only once a change is - so this is the one line that says what was
    reached for and not done. Defaulted for an event written before they were
    carried: what it named then was a performed action's verdict.
    """

    kind: Literal["verdict-reached"] = "verdict-reached"
    # What an action came to, which the write-up leaves the model to weigh.
    MAY_RULE_OUT: ClassVar[bool] = True
    hypothesis_id: UuidStr | None
    # The number of the candidate the action was for, as `ActionTaken` carries
    # it: an attempt that ended before its write is said by this line alone.
    candidate_number: int | None = None
    outcome: Verdict
    action_type: ActionType | None = None
    subject: str | None = None
    performed: bool = True
    # Why it was not performed, in the tier's own words, where it was not and a
    # tier said: the one reason a reader of this line has for an explanation
    # passed over untested. `None` for a performed action and a person's stop.
    not_performed_because: str | None = None
    # What putting the change back did, where the attempt was refuted and put
    # it back, and the undo's own words for it - said on this line because
    # nothing else live says it: "monthly-spend-feature was put back ON".
    # `None` where no undo was attempted.
    undone: Undone | None = None
    undone_detail: str | None = None
    # Whether this attempt judged the action: false where the wait never read
    # the service, and for a stop whatever it read before it. A wait whose
    # every look went unanswered escalates with the word a refutation whose
    # undo failed escalates with, and only the second judged anything.
    judged: bool = True


class CandidateSelected(_Event):
    """The walk moved on to the next explanation worth testing.

    Which candidate is under test now is not derivable from the ranked list the
    investigation published: the walk skips any it cannot act on, so a reader
    following along has no way to work out which explanation an attempt belongs
    to.

    Not its words: they are the Investigator's claims, said by the candidate's
    own line, which the id finds however much the list has grown since.
    """

    kind: Literal["candidate-selected"] = "candidate-selected"
    # Which candidate is tried next, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    hypothesis_id: UuidStr
    # The number of the candidate (`Hypothesis.number`), so the line names it as
    # every line acting for it does. `None` on an event written before it was
    # carried.
    candidate_number: int | None = None


class ActionRefused(_Event):
    """An action was proposed and Argus declined to take it - at the gate, or
    at the claim, where another change to the same subject may still stand.

    The autonomy boundary holding is the most important thing Argus publishes
    about itself (spec §13): every other event says what it did, and this says
    what it declined to do and why. The reason is carried as the value for the
    reason a verdict is - two refusals mean different things to whoever reads
    them, and a page comparing sentences would eventually match neither.
    """

    kind: Literal["action-refused"] = "action-refused"
    # Why the gate declined an action, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    # Absent where the walk reached the gate with no candidate at all: the
    # proposal answers a hypothesis it does not have with no action, and the
    # gate then refuses an action nobody proposed. Nullable for the reason
    # `ActionTaken` and `VerdictReached` are - a refusal with nothing to pin it
    # to is still a refusal, and skipping it would leave the gap this event
    # exists to close.
    hypothesis_id: UuidStr | None
    # The number of the candidate the refused action was for, as `ActionTaken`
    # carries it: a chat with no candidate panel cannot tell a later round's
    # refusal from the first's otherwise, nor two refused for one reason apart.
    candidate_number: int | None = None
    refusal: Refusal
    # The register's entry for the service whose fault it is, where the refusal
    # is that the failure is another company's and the register lists the
    # service the candidate blames: whom to ask is the one thing anybody can act
    # on. Absent for every other refusal, and for one whose service the register
    # does not list.
    dependency: ServiceDependency | None = None
    # The incident whose change is open on the subject, where the refusal is the
    # claim's (`SUBJECT_ALREADY_OPEN`) and one was found to name - this
    # incident's own included. Absent for every other refusal. The page links
    # it, which is where a reader sees when the subject frees.
    open_in: UuidStr | None = None


class ActionRecommended(_Event):
    """An action Argus worked out, declined to take, and is handing on.

    The other half of the refusal beside it. That one says something did not
    happen and why; this is the only thing that says what should. An incident
    that published the refusal alone would report a cause, a reason for
    inaction, and no next step - which is worse than escalating, because
    escalation at least announces that a person is needed.

    Its own event rather than a field on `ActionRefused`, because five of the
    six refusals have nothing to recommend: they reject the action itself, and
    a reader told to go and do the thing Argus was stopped from doing would be
    told to cross the boundary Argus just held.

    `action_type` and `subject` mirror `ActionTaken` for the reason that one
    carries them - the tag is what a renderer matches on, and the subject is
    the half a person can act on. "Revert a feature flag" is not something
    anybody can go and do; the flag's name is.
    """

    kind: Literal["action-recommended"] = "action-recommended"
    # A next step handed to a person, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    hypothesis_id: UuidStr | None
    # The number of the candidate the recommendation answers, for the reason
    # the refusal beside it carries one.
    candidate_number: int | None = None
    action_type: ActionType
    subject: str | None


class AlarmDisproven(_Event):
    """The window held none of what the alarm claimed, and what it was judged on.

    The one event here that reports the absence of an incident. Everything else
    on a timeline says what Argus found or did about something that was
    happening; this says the rule fired about a series the service never moved,
    and that the rule rather than the service is what to look at.

    Its own event rather than a kind of `StatusChanged`, for the reason
    `ActionRecommended` is not a field on `ActionRefused`: a reader given the
    status alone learns that Argus stopped and not why it was entitled to.

    `signals_judged`, the two minutes and `minutes_judged` are the whole of why
    the event exists. A disproof is the only claim in a walk that nothing later
    can check - no recovery confirms it and no next poll contradicts it - so the
    grounds travel with it or they are not recorded anywhere. The count is not
    the span: a window whose readings stop part way through holds fewer minutes
    than its ends suggest, and a reader has to be able to see which they were
    handed.
    """

    kind: Literal["alarm-disproven"] = "alarm-disproven"
    # An alarm found false, which rules its own claim out.
    MAY_RULE_OUT: ClassVar[bool] = True
    condition: str
    signals_judged: tuple[str, ...]
    earliest_minute: str
    latest_minute: str
    minutes_judged: int


class PlatformUnavailable(_Event):
    """A platform Argus acts through did not answer, and what went with it.

    The account of a thing that is never about one action. Five of the seven
    generic mitigations reach the estate through the deployment platform, so a
    platform that is not answering has taken five away at once - and an incident
    that was then mitigated by the one action on a live platform reads, without
    this, as though Argus simply preferred that action. Which is the record
    misstating the reasoning it exists to hold.

    One per incident and not one per candidate passed over. The fact is about the
    platform, and repeated against each candidate it teaches a reader to skim
    exactly the sentence that explains the outcome.

    Named for the platform rather than for the exception a tool raised.
    `PlatformUnreachable` is that exception and lives in `mcp_transport`; this is
    what the incident's record says happened, and one name for both is one a
    reader will eventually take for the other.

    `actions_unavailable` is carried rather than looked up from the mapping that
    holds it, though the two agree today. An event is read months later without
    the code that published it, and a further mitigation added in between changes
    what the platform carries *now* - it must not change what an incident from
    before it says went away then.
    """

    kind: Literal["platform-unavailable"] = "platform-unavailable"
    # A platform that did not answer, which a rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    platform: Platform
    actions_unavailable: list[ActionType]


class MitigationResumed(_Event):
    """A restarted walk found this candidate's verdict already recorded.

    The account of a gap rather than of a decision. The verdict was reached and
    published by the walk that took the action; this says that a second walk
    picked the incident up and read that answer back rather than acting again -
    which is how a reader tells "Argus tried once" from "Argus tried twice".
    """

    kind: Literal["mitigation-resumed"] = "mitigation-resumed"
    # A resumed walk catching up with its verdict, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    hypothesis_id: UuidStr
    outcome: Verdict


class ChangeUndone(_Event):
    """One change an incident made, put back - or found not to be Argus's to
    put back.

    Published per change rather than per withdrawal, because an incident that
    changed three flags and restored two of them is not a withdrawal that
    worked. The outcome is carried as the value: "nothing was written" has two
    meanings here, and they are the difference between somebody else owning the
    flag now and nobody being able to read it.
    """

    kind: Literal["change-undone"] = "change-undone"
    # What a put-back did, which may rule out Argus's change as still
    # standing.
    MAY_RULE_OUT: ClassVar[bool] = True
    # What was put back, whatever kind of thing it is. `subject` rather than
    # `flag` because it is the word the rest of the model already uses for
    # this - `ActionIdentity.subject`, `ActionKind.subject` - and a flag was only
    # ever one of the things an action acts on. A rolled-back deployment is
    # put back by application.
    subject: str
    outcome: Undone
    detail: str


class FixAttempted(_Event):
    """Argus looked at the code, and this is what came of it (spec §7.4).

    The one step whose outcome the status cannot carry. A mitigated incident is
    mitigated whether a fix was proposed, was not warranted, or could not be
    proposed at all (§10) - so without this, the only step that ends with
    somebody else's turn leaves no account of itself, and "Argus read the code
    and found nothing to change" arrives looking exactly like "Argus could not
    reach the repository".

    The pull request travels whole rather than as a link, because what a reader
    does next is open it, and the number alone identifies it to the API that
    issued it and to nobody else. It is absent for both of the outcomes that
    proposed nothing, which is why the outcome is a value of its own rather
    than something derived from whether this field is set.

    `detail` is what happened said once, in the words of whichever branch
    produced it - the address for a proposal, the refusal for a failure. It is
    not the sentence a destination shows: that is the renderer's, and three
    destinations rendering the same event differently is the point of keeping
    them apart.

    `explanation` is what Code-Fix said of the code - why this change, or why
    there was nothing to change - and `None` wherever it said nothing: the one
    account of the mechanism the walk holds, and a static reading nothing ran.

    `branch_read` is the branch Code-Fix read, and `holds_what_ran` whether it
    contains the revision running when the alert fired - `None` for either
    where it was not established. The write-up reads them: a fix written
    against a branch that does not hold what ran changes nothing that runs once
    merged, not until a deploy carries it.

    `as_it_ran` is each file the explanation names, read again at the revision
    that ran - what settles a reading made on a branch that is other text.

    `uses_outside` is how the code the patch does not touch uses what it
    changes, said by the syntax tree: what a model got wrong when it surveyed
    those readers in its own words.

    `unproposed` is a fix Code-Fix wrote that the repository would not take a
    proposal of, and `branch_written` the branch it is on - `None` where the
    branch was refused too. GitHub answered 500 to a pull request once, and
    the fix sat on its branch with nothing saying it was there to open.
    """

    kind: Literal["fix-attempted"] = "fix-attempted"
    # What Code-Fix found in the code, which may rule a change out.
    MAY_RULE_OUT: ClassVar[bool] = True
    outcome: FixOutcome
    pull_request: OpenedPullRequest | None = None
    detail: str
    explanation: str | None = None
    branch_read: str | None = None
    holds_what_ran: bool | None = None
    as_it_ran: list[FileAsItRan] = []
    uses_outside: list[CodeUse] = []
    unproposed: bool = False
    branch_written: str | None = None


class PostmortemWritten(_Event):
    """The incident written up, in the few lines somebody would read first.

    The summary rather than the document. The whole postmortem is a row of its
    own and a page of its own; what an account needs is the paragraph a reader
    stops at - when and for how long, how bad, why, what was done and what is
    left - and a destination that wanted more has somewhere to send them.

    The summary as it is said off the page, without the labels that lead to
    the document's rows: an account has no rows for them to lead to. Not the
    root cause or the loss beside it, which the summary already says - the
    loss as a floor where the service was not seen back, which a figure said
    on its own would state as final. The cause in plain words is carried apart
    from the summary that contains it, as the part a reader scanning a list of
    endings is looking for.

    Every field is optional because the document's are: a postmortem written
    from an incident nobody recorded hours against is still a postmortem, and
    a zero here would claim a figure that was never measured.
    """

    kind: Literal["postmortem-written"] = "postmortem-written"
    # That the write-up was written, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    cause_in_plain_words: str | None = None
    executive_summary: str | None = None
    engineer_minutes: int | None = None


class ExecutiveSynopsisWritten(_Event):
    """The executive synopsis was written, and waits to be sent.

    Carries no word of it. The synopsis shows what the response cost, and is
    for the people it is sent to; the account is read by everyone. A
    destination that sends it reads the stored synopsis itself.
    """

    kind: Literal["executive-synopsis-written"] = "executive-synopsis-written"
    # That the synopsis was written, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True


class ExecutiveSynopsisWithheld(_Event):
    """The executive synopsis was given up, so nothing will be sent for it, and
    why - its overview could not be had. The reason names no figure: the model
    is never given an amount of pay, so nothing it wrote quotes one."""

    kind: Literal["executive-synopsis-withheld"] = "executive-synopsis-withheld"
    # That the synopsis was withheld, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    reason: str


class SimilarIncidentsRecalled(_Event):
    """Memory was searched for incidents like this one, and these were found.

    The search rather than what came of it, and the two are different facts. A
    reordering is visible only where a round offered a candidate to move something
    behind, and how many candidates a round offers is the model's to decide - so a
    timeline whose only account of memory is `CandidatesReordered` says nothing at
    all about the walks where memory was read, found something, and had nowhere to
    move it. This is the line that says it was read.

    Nearest first, as the search returned them, because the order is the only
    thing here a reader could act on: the incident at the front is the one whose
    record most resembles this one, and a set would throw that away.

    Every match rather than one, which is the opposite of the choice
    `CandidatesReordered` makes, and for a reason that survives both: that line
    names the record a walk *acted on*, where this one accounts for what was
    available to act on. A reader asking why a candidate was spared wants one
    incident; a reader asking whether memory had anything to say wants all of
    them.

    Silent on an empty search, for the reason a reordering that moved nothing is
    silent: a line on every walk saying memory held nothing is a timeline nobody
    reads.
    """

    kind: Literal["similar-incidents-recalled"] = "similar-incidents-recalled"
    # What earlier incidents tried, which may rule a candidate out.
    MAY_RULE_OUT: ClassVar[bool] = True
    # Each incident with what it had tried when the walk read it. Not a copy of
    # the record to go stale when it is written to again: it is what this walk
    # was shown, which no later write changes. And it is the part a reader can
    # use - an id alone sends them to look the incident up, and what they would
    # find there is an action and whether it helped.
    #
    # At least one, in the type rather than in the caller that publishes this. The
    # silence on an empty search is a decision one publisher makes, and a row is
    # read back by everything that renders a timeline - which reads the nearest
    # incident off the front of this list, and would raise on a page and in a
    # postmortem a long way from whoever wrote the row.
    recalled: list[RecalledIncident] = Field(min_length=1)


class CandidatesReordered(_Event):
    """Long-term memory moved this incident's candidates, and what moved them.

    Written only where the order actually changed. A walk that tried its
    second-best candidate first, with nothing saying why, is a walk a human
    reading the incident back cannot account for - and a walk that said so on
    every incident would be a timeline nobody reads.

    One past incident rather than all of them that matched. This line is read
    during an incident, and "because of these four" is a list nobody scanning a
    timeline follows.
    """

    kind: Literal["candidates-reordered"] = "candidates-reordered"
    # The order the candidates are tried in, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    # The action that was tried before, not the candidate that would take it
    # again. Both halves, because the subject alone does not say what was done
    # to it: "moved checkout down the list" is true of a service somebody
    # restarted and of a flag somebody reverted, and a reader cannot tell from
    # the line which experiment this incident is being spared.
    action_type: ActionType
    subject: str
    on_the_strength_of: str


class IncidentRemembered(_Event):
    """What was filed about this incident for the next one to read.

    The actions rather than the record. What a later walk gets from this is
    which things were done and how each turned out, and the description the
    record is found by is a fact about searching rather than about the incident.

    Each as its identity rather than as the subject it acted on, because the
    subject alone is half of what was filed: "filed what was tried: io-shop"
    says nothing about whether io-shop was a service somebody restarted or a
    flag somebody reverted, and a reader cannot tell one incident's record
    from the other's. It is the same halving `CandidatesReordered` carries the
    kind to avoid.

    Its own event rather than a clause on the postmortem's, because the two are
    written by different steps for different readers: one is a document a person
    opens, and this is a row nobody reads until an incident like this one
    happens again.
    """

    kind: Literal["incident-remembered"] = "incident-remembered"
    # That the incident was filed for later ones, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    tried: list[ActionIdentity]


class RememberingFailed(_Event):
    """The incident ended and nothing was filed about what was tried.

    Costs this incident nothing - it is over - and costs the next one an
    advantage, which is exactly why it is said out loud. Silence here is
    indistinguishable from an incident that had nothing worth filing, and the
    two call for different things from whoever reads it.
    """

    kind: Literal["remembering-failed"] = "remembering-failed"
    # That filing the incident failed, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    refusal: str


class StepRunAgain(_Event):
    """A step of the walk was interrupted, and is being run again from its
    start.

    The record keeps one account of a step: what the interrupted attempt wrote
    is discarded as the step runs again, and this opens the account the second
    attempt writes. The page reads the second attempt alone. A channel does
    not: it already carried the first attempt's lines, and without this it
    would carry a second account of the same step with nothing saying why.

    Published only where the interrupted attempt had written something - a
    step that never got as far as its first line has nothing to say twice.

    `step` is the step's name in the walk, as its trace names it.
    """

    kind: Literal["step-run-again"] = "step-run-again"
    # That a step is being run again, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    step: str


class CommunicationFailed(_Event):
    """A line of the account that a destination would not carry, and why.

    The account's own record of its gaps. Everything else here is something
    Argus did to the incident; this is something that failed to reach a person
    about it - and the timeline is the only place left to say so, the place it
    was going to be said being the one that refused.

    Written only where trying again would meet the same answer. A throttle
    waits and is said a moment later, and an event for every one of those
    would be a timeline about the messaging rather than about the incident.

    `about_kind` is the kind of the line that was lost rather than the line
    itself: the sentence is still on the timeline, a few rows up, and copying
    it here would leave two versions of it to disagree.
    """

    kind: Literal["communication-failed"] = "communication-failed"
    # That a message did not reach its channel, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    channel: str
    refusal: str
    about_kind: str


class PersonWrote(_Event):
    """A person wrote about the incident, where the incident is talked about.

    The one input to an incident that Argus did not produce, so it is kept
    whole: who wrote it, which message it was, and exactly what it said. Who is
    the chat platform's id for them rather than their name, because the id is
    what a later press of a button is checked against and the name is looked up
    only when something is offered to them.

    Recorded as ingested, before anything has been made of it. What it meant
    is a separate line, written by whoever classified it, so that a message
    nobody has classified yet is visibly so rather than missing.
    """

    kind: Literal["person-wrote"] = "person-wrote"
    # A person's word, which a rule-out may rest on.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    person_id: str
    text: str


class MessageUnderstood(_Event):
    """What a person's message was classified as.

    Every message gets one, whatever it was classified as, so that the timeline
    says Argus understood it and what it made of it - including that it made nothing of
    it, which is an answer a person who wrote "thanks" is owed as much as one
    who wrote "it's fixed".

    `unclassified` is a message nobody could classify - the model gave no
    usable answer, or the intent reader gave up asking - taken as asking for
    nothing so it holds nothing up, and said as such: one the model read as
    nothing to act on is another thing.
    """

    kind: Literal["message-understood"] = "message-understood"
    # What Argus made of a person's word, cited beside it.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    meaning: Meaning
    unclassified: bool = False


class ResolutionOffered(_Event):
    """Argus asked the person who said the incident was over to confirm it.

    The account of an offer the incident record keeps (`ThreadMessage.offer`),
    which is what the press reads. This says whose press counts, the name the
    resolution will be credited to, and the words that become its note, so the
    timeline and the thread can say what was offered without reading the
    record. `None` is a person the chat platform could not name, and the offer
    stands all the same.
    """

    kind: Literal["resolution-offered"] = "resolution-offered"
    # An offer to end the incident as resolved, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    person_id: str
    person_name: str | None
    said: str


class WithdrawalOffered(_Event):
    """Argus asked the person who told it to stand down to confirm it.

    The resolution offer's sibling, and carrying the same things for the same
    reason: whose press counts, the name the withdrawal will be credited to,
    and the words that become its note. Kept apart from the resolution offer
    rather than folded into one offer with an ending, because the two are
    confirmed into different endings and said differently, and a reader
    matching on the class is told which without reading a field.
    """

    kind: Literal["withdrawal-offered"] = "withdrawal-offered"
    # An offer to end the incident as withdrawn, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    person_id: str
    person_name: str | None
    said: str


# An offer a person may confirm, whatever it offers - what the intent reader
# publishes when it offers an ending.
type Offered = ResolutionOffered | WithdrawalOffered


class OfferExpired(_Event):
    """An offer was not confirmed in time, and the walk carried on.

    Published by the walk that was waiting on it, once the expiry is kept on
    the incident record, so that the timeline says why Argus went on after a
    person said the incident was over. Names the message the offer was about,
    which is how the relay finds the offer's button to take away.
    """

    kind: Literal["offer-expired"] = "offer-expired"
    # An offer nobody confirmed in time, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference


class LeadWeighed(_Event):
    """The Investigator weighed something a person told it, and found it
    supported, refuted or unverified by what it read - and why.

    Published once the weighing is kept on the incident record, which is what
    a later investigation, Code-Fix and the postmortem read. This is for the
    person who wrote it, who is owed an answer in the thread they wrote in, and
    for the timeline. A lead weighed again is a second event: the record keeps
    the latest, and this keeps every one.
    """

    kind: Literal["lead-weighed"] = "lead-weighed"
    # A lead from the thread, weighed, which a rule-out may rest on.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    standing: Standing
    reason: str


class QuestionAnswered(_Event):
    """Argus answered a question a person asked in the incident's thread, from
    what the incident's record says.

    An account and nothing more: no wait, press or agent decides on an answer,
    so nothing of it is kept on the record. This is how it reaches the thread
    the question was asked in, and the timeline.
    """

    kind: Literal["question-answered"] = "question-answered"
    # The record said again, in answer to a question, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    answer: str


type IncidentEvent = Annotated[
    (
        AlertAcknowledged
        | AgentInvoked
        | AwaitingRecovery
        | RecoveryChecked
        | StatusChanged
        | RetrievalRequested
        | MetricsRetrieved
        | LogsRetrieved
        | ChangesRetrieved
        | DeploymentChangesRead
        | RolloutRead
        | ServiceRegisterRead
        | ChannelsUnread
        | FlagChangesRetrieved
        | PlacementRecorded
        | OnsetDetected
        | AnchoredOnTheAlarm
        | HypothesisFormed
        | CandidateSelected
        | ActionRefused
        | ActionRecommended
        | AlarmDisproven
        | PlatformUnavailable
        | RetrievalUnanswered
        | ResultWithheld
        | ActionTaken
        | VerdictReached
        | MitigationResumed
        | ChangeUndone
        | FixAttempted
        | PostmortemWritten
        | ExecutiveSynopsisWritten
        | ExecutiveSynopsisWithheld
        | SimilarIncidentsRecalled
        | CandidatesReordered
        | IncidentRemembered
        | RememberingFailed
        | StepRunAgain
        | CommunicationFailed
        | PersonWrote
        | MessageUnderstood
        | ResolutionOffered
        | WithdrawalOffered
        | OfferExpired
        | LeadWeighed
        | QuestionAnswered
    ),
    Field(discriminator="kind")
]

_events = TypeAdapter[IncidentEvent](IncidentEvent)

# Every kind of event this release publishes, read off the union itself so
# the two cannot disagree.
_KINDS: frozenset[str] = frozenset(
    member.model_fields["kind"].default
    for member in get_args(get_args(IncidentEvent.__value__)[0])
)


def parse_event(row: dict[str, Any]) -> IncidentEvent:
    """Reads a stored event back as the type it was published as.

    Discriminated on `kind`, so a reader holds a `LogsRetrieved` rather than a
    dictionary it has to match on strings to interpret.
    """
    return _events.validate_python(row)


def parse_stored_event(kind: str,
                       shape: int,
                       row: dict[str, Any],
                       shapes: Shapes = SHIPPED) -> IncidentEvent:
    """Reads an event as the log stored it - its `kind` and the `shape` it was
    written in beside it - brought up to the shape its kind is at now.

    A kind this release does not publish was written by a newer one, and is
    `NewerShape` rather than a row nobody can read: a release adding a kind of
    event is the commonest way one writes what an older reader cannot read,
    and the release that knows the kind reads it. Told from the `kind` beside
    the row, before anything is parsed.
    """
    if kind not in _KINDS:
        raise NewerShape(f"event kind [{kind}], which this reader does not know")

    event = up_to_date(kind, shape, row, shapes)

    if not isinstance(event, dict):
        raise TypeError(f"the [{kind}] event was brought up as {type(event).__name__}, "
                        f"where its fields by name are held")

    return parse_event(event)


def the_escalations(recorded: Sequence[IncidentEvent]) -> list[StatusChanged]:
    """Argus's own moves of an incident to escalated, in the order recorded.

    Said once, because the page's head and the postmortem both ask whether
    Argus handed an incident over, and two copies of the rule are two answers.
    A person's report never escalates - it withdraws or resolves - so a
    reported move there is not Argus handing over, and is left out.
    """
    return [event for event in recorded
            if isinstance(event, StatusChanged)
            and event.to_status is IncidentStatus.ESCALATED
            and event.reported is None]


class RecordedEvent(BaseModel):
    """One event as the log holds it: what was published, and where it sits.

    The place travels with the event because a reader following the log has to
    keep it. Where `get_by_incident` answers a question about an incident -
    whose answer is complete the moment it is given - a relay's question is
    "what has happened since", and the only thing that can be asked again is
    the place it got to.

    Here rather than with the table it is read from, because the relay that
    follows the log names it as well, and a type kept inside the repository is
    one a reader has to install the repository to name. It sits in `events`
    rather than in `models` for the plainest of reasons: it holds an
    `IncidentEvent`, and `events` already reaches `models` - the other way
    round would be a circle.
    """

    seq: int
    event: IncidentEvent


@dataclass(frozen=True)
class UnreadableEvent:
    """An event the log holds that a reader could not read, and where it sits.

    The place travels with it for the reason it travels with a
    `RecordedEvent`: a reader following the log decides whether to move past
    it - past a row nobody can read, but not past one a newer release wrote,
    which the release that knows it will read. And the incident it belongs to,
    which is what a reader says it about.
    """

    seq: int
    incident_id: str
    unreadable: Unreadable


class Publisher(Protocol):
    """Where an event goes. Says nothing about how it travels.

    In-process dispatch today, a broker later: the point of the Protocol is
    that neither the components publishing nor the readers of what was
    recorded can tell the difference.
    """

    # Positional-only: a publisher is called with the event and nothing else,
    # so any single-argument function is one, whatever it happens to have
    # named its parameter.
    def __call__(self, event: IncidentEvent, /) -> None: ...


def nobody(event: IncidentEvent) -> None:
    """The default: publishing that reaches no one.

    A component publishes whether or not anything is listening, and behaves
    identically either way - which is easiest to guarantee when the ordinary
    default is nobody listening at all.
    """


def publish(event: IncidentEvent, publisher: Publisher = nobody) -> None:
    """Hands one event to a publisher, and fails only for a lost run.

    One of the few places in this codebase where an exception is caught and
    not raised again, each with a reason of its own written beside it. This
    one's is that the account of the work is never part of the work. An
    incident that would have resolved must
    resolve even when nobody could write down that it was resolving, so a
    subscriber having a bad day costs the story a line and costs the
    investigation nothing.

    Logged at warning rather than silently, so a stream that has stopped
    recording is discoverable without reading the page and noticing a gap.

    All but a store refusing the write because the run was lost
    (`core.fencing`), which is no bad day: the walk publishing no longer
    holds its run, and is told so here as every other write would tell it.
    """
    try:
        publisher(event)
    except Exception as error:
        if was_lost(error):
            raise

        # The incident named here as well as stamped: a publish before any work
        # on the incident has begun - its alert acknowledged - has no baggage to
        # stamp it from.
        _logger.warning("event could not be published", exc_info=True, extra={
            "event": type(event).__name__, ARGUS_INCIDENT_ID: event.incident_id
        })


class Narrator:
    """Everything one incident says about itself, in one place.

    A component that narrates does two things at every step: name the incident
    the event belongs to, and hand it to whoever is listening. Both are the
    same for every event it will ever publish, so both are said once here
    rather than at each call - which is what keeps an incident id from being
    threaded through every function that has something to report.

    Nothing here can fail: `publish` swallows a subscriber's exception, and a
    narrator with no publisher reaches nobody by design. A component holding
    one behaves identically whether or not anybody is listening (spec §4
    principle 8), and that is easiest to guarantee when the ordinary default is
    that nobody is.
    """

    def __init__(self, incident_id: str, publisher: Publisher = nobody) -> None:
        self._incident_id = incident_id
        self._publisher = publisher

    def say(self, event: Callable[..., IncidentEvent], **about: Any) -> None:
        """Publishes one event about this incident.

        The event type is passed rather than an instance, so that the incident
        it belongs to is supplied here and cannot be omitted or got wrong at a
        call site. `about` is the rest of that event's own fields, and it is
        the event's model that validates them - this is a seam, not a schema.
        """
        publish(event(incident_id=self._incident_id, **about), self._publisher)

    def holding(self) -> tuple[Narrator, Callable[[], None]]:
        """A narrator for this incident whose events wait, and what publishes
        them where this one would have, in the order they were said.

        For an account that is true only once something later is decided: a
        read the model may yet not be shown says it was read only if it was
        shown. Never published, what waits is never said.
        """
        held: list[IncidentEvent] = []

        def release() -> None:
            for event in held:
                publish(event, self._publisher)

            held.clear()

        return Narrator(self._incident_id, held.append), release
